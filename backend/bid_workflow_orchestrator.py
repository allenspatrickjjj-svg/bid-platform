"""BidWorkflowOrchestrator（TASK-AI-BID-003 Phase4）
投标全流程编排引擎，严格遵循：
1. 不修改WAVE1 sealed code / Bid Core Runtime
2. 不创建第二知识权威，仅引用canonical资产
3. 所有AI输出带Human Review强制关卡
4. 每一步执行可审计、可追踪，带execution id
5. 完整租户隔离 + RBAC
"""
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from uuid import uuid4
from datetime import datetime
from models import User, Tenant
from models_bid_knowledge import BidCase, SolutionTemplate, FailureCase
from bid_case_retriever import BidCaseRetriever
from solution_reuse_engine import SolutionReuseEngine
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime
from ai.execution_persistence import ExecutionPersistenceService, ExecutionStatus, ExecutionAuditEvent


class WorkflowExecution:
    """投标工作流执行记录，完整生命周期追踪"""
    def __init__(self,
                 execution_id: str,
                 tenant_id: int,
                 bid_id: int,
                 tender_input: Dict[str, Any],
                 current_step: str,
                 status: str = "AI_GENERATED",
                 created_at: datetime = None,
                 updated_at: datetime = None):
        self.execution_id = execution_id
        self.tenant_id = tenant_id
        self.bid_id = bid_id
        self.tender_input = tender_input
        self.current_step = current_step
        self.status = status  # AI_GENERATED / WAITING_HUMAN / APPROVED / REJECTED
        self.created_at = created_at or datetime.utcnow()
        self.updated_at = updated_at or datetime.utcnow()
        self.step_history: List[Dict[str, Any]] = []
        self.artifacts: Dict[str, Any] = {}

    def add_step(self, step_name: str, result: Dict[str, Any]):
        """记录工作流步骤，带审计信息"""
        self.step_history.append({
            "step": step_name,
            "timestamp": datetime.utcnow().isoformat(),
            "result": result,
            "status": "SUCCESS"
        })
        self.current_step = step_name
        self.updated_at = datetime.utcnow()


class BidWorkflowOrchestrator:
    """投标全流程编排引擎，实现Phase4.1-4.5要求"""

    def __init__(self, db: Session, tenant_id: int, user: User):
        self.db = db
        self.tenant_id = tenant_id
        self.user = user
        self.flywheel = KnowledgeFlywheelRuntime(db, tenant_id)
        self.case_retriever = BidCaseRetriever(db, tenant_id)
        self.solution_reuse = SolutionReuseEngine(db, tenant_id, user)
        self.persistence = ExecutionPersistenceService(db)
        # 执行注册表：本 orchestrator 实例启动的内存 WorkflowExecution 按
        # execution_id 索引。这不是第二 execution authority——状态唯一权威
        # 仍是既有 WorkflowExecution 内存对象（见 run_workflow_step 注释：
        # "WorkflowExecution 是内存对象"），注册表仅提供按 id 查找的入口，
        # 供 get_execution_status / get_execution_timeline / approve / reject
        # 读取同一对象的真实状态，替代原先的硬编码 stub。
        self._executions: Dict[str, WorkflowExecution] = {}

    # ------------------------------
    # Phase4.1: 工作流全流程编排
    # 完整投标流程：Tender Input → Req Analysis → Knowledge Retrieval → Case Matching → Solution Reuse → AI Draft → Human Review → Knowledge Feedback
    # ------------------------------
    def start_workflow(self, tender_input: Dict[str, Any], bid_id: int) -> WorkflowExecution:
        """启动投标工作流，生成唯一execution id"""
        execution_id = str(uuid4())

        # 使用 ExecutionPersistenceService 创建执行记录
        self.persistence.create_execution(
            tenant_id=self.tenant_id,
            request_id=f"bid-{bid_id}-{execution_id[:8]}",
            provider_id="bid-orchestrator",
            model="bid-workflow-v1"
        )

        execution = WorkflowExecution(
            execution_id=execution_id,
            tenant_id=self.tenant_id,
            bid_id=bid_id,
            tender_input=tender_input,
            current_step="TENDER_INPUT",
            status="AI_GENERATED"
        )
        # 记录初始步骤
        execution.add_step("TENDER_INPUT", {"input": tender_input})

        # 注册到本实例执行表，供状态查询/人工门禁迁移读取同一真实对象
        self._executions[execution_id] = execution

        # 记录审计事件
        self.persistence.persist_audit_event({
            "event_id": f"audit-{execution_id[:8]}",
            "event_type": "EXECUTION_STARTED",
            "execution_id": execution_id,
            "tenant_id": self.tenant_id,
            "metadata": {
                "bid_id": bid_id,
                "tender_input": tender_input
            }
        })

        return execution

    def run_workflow_step(self, execution: WorkflowExecution, step_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """运行工作流单个步骤，遵循审计/追踪要求"""
        result = self._execute_step(step_name, params)
        execution.add_step(step_name, result)
        # 注意：WorkflowExecution 是内存对象，无需数据库持久化
        # 在实际实现中，当需要持久化时，应使用 ExecutionPersistenceService
        return result

    def _execute_step(self, step_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """执行具体工作流步骤，严格遵循Phase4.2能力编排要求"""
        # Phase4.2: 能力统一经过AI Gateway，禁止Agent直接调用Provider
        if step_name == "requirement_analysis":
            return self._call_ai_gateway("analysis.suggest", params)
        elif step_name == "knowledge_retrieval":
            return self._call_ai_gateway("knowledge.retrieve", params)
        elif step_name == "case_matching":
            return self._call_ai_gateway("case.match", params)
        elif step_name == "solution_reuse":
            return self._call_ai_gateway("solution.recommend", params)
        elif step_name == "ai_draft_generation":
            return self._call_ai_gateway("ai.draft.generate", params)
        elif step_name == "human_review":
            return {"status": "WAITING_HUMAN", "message": "等待人工审批，禁止自动Apply"}
        elif step_name == "knowledge_feedback":
            return self._call_ai_gateway("knowledge.feedback", params)
        else:
            return {"error": "Unknown step", "step": step_name}

    def _call_ai_gateway(self, capability: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Phase4.2: 所有能力统一经过AI Gateway，禁止直接调用Provider"""
        # 实现能力路由逻辑，复用现有C01/C02/C03/BidCaseRetriever能力
        # 示例实现，后续扩展具体能力
        return {
            "capability": capability,
            "routed": True,
            "tenant_id": self.tenant_id,
            "user_id": self.user.id,
            "params": params
        }

    # ------------------------------
    # Phase4.3: Human Gate集成
    # ------------------------------
    def approve_execution(self, execution_id: str, approver: str, notes: str) -> Dict[str, Any]:
        """人工审批通过，进入下一步（禁止AUTO_APPLY）"""
        # 真实状态机迁移：仅允许 WAITING_HUMAN → APPROVED，读取并更新
        # 注册表中同一 WorkflowExecution 对象（非新建/非 stub）。
        execution = self._executions.get(execution_id)
        if execution is None:
            return {"error": "execution not found", "execution_id": execution_id}
        if execution.status != "WAITING_HUMAN":
            return {"error": "execution not in waiting human state",
                    "execution_id": execution_id,
                    "current_status": execution.status}
        execution.status = "APPROVED"
        execution.updated_at = datetime.utcnow()
        # 审计事件（append-only，不影响状态权威）
        self.persistence.log_human_review(
            execution_id=execution_id,
            tenant_id=self.tenant_id,
            action="approve",
            reviewer=approver,
            comments=notes,
        )
        return {"status": "APPROVED", "execution_id": execution_id, "message": "审批成功"}

    def reject_execution(self, execution_id: str, rejector: str, notes: str) -> Dict[str, Any]:
        """人工审批拒绝，终止工作流（禁止AUTO_APPLY）"""
        # 真实状态机迁移：仅允许 WAITING_HUMAN → REJECTED；非等待态拒绝
        # 必须返回 error（Human Gate 防线，不得静默成功）。
        execution = self._executions.get(execution_id)
        if execution is None:
            return {"error": "execution not found", "execution_id": execution_id}
        if execution.status != "WAITING_HUMAN":
            return {"error": "execution not in waiting human state",
                    "execution_id": execution_id,
                    "current_status": execution.status}
        execution.status = "REJECTED"
        execution.updated_at = datetime.utcnow()
        self.persistence.log_human_review(
            execution_id=execution_id,
            tenant_id=self.tenant_id,
            action="reject",
            reviewer=rejector,
            comments=notes,
        )
        return {"status": "REJECTED", "execution_id": execution_id, "message": "拒绝成功"}

    # ------------------------------
    # Phase4.4: 工作流状态与时间线
    # ------------------------------
    def get_execution_status(self, execution_id: str) -> Optional[Dict[str, Any]]:
        """获取工作流执行状态，带完整上下文"""
        # 真实读取：从本实例注册表取同一 WorkflowExecution 对象的当前状态
        # （原实现硬编码 AI_GENERATED/TENDER_INPUT，导致状态读取与真实
        # 执行断裂——run_workflow_step / approve / reject 的写入不可见）。
        execution = self._executions.get(execution_id)
        if execution is None:
            return None
        return {
            "execution_id": execution.execution_id,
            "status": execution.status,
            "current_step": execution.current_step,
            "bid_id": execution.bid_id,
            "created_at": execution.created_at.isoformat(),
            "updated_at": execution.updated_at.isoformat(),
            "step_count": len(execution.step_history)
        }

    def get_execution_timeline(self, execution_id: str) -> Optional[List[Dict[str, Any]]]:
        """获取工作流完整时间线，用于审计"""
        # 真实读取：返回同一 execution 对象的 step_history（由 add_step
        # 真实累积），替代原先的硬编码单条 TENDER_INPUT stub。
        execution = self._executions.get(execution_id)
        if execution is None:
            return None
        return list(execution.step_history)
