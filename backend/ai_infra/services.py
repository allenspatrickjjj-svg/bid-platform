"""AI Execution Service — Phase B 执行持久化层。

提供：
1. 租户隔离的执行记录持久化；
2. Token 记账与成本计算；
3. 执行状态追踪与审计；
4. 无明文密钥、无敏感内容落盘。

设计约束：
- 所有方法强制使用 tenant_id 做参数，无法绕过；
- 只记录摘要，不存完整 prompt/response 内容；
- 关联 TokenUsage 记录精确计费；
- 保持 AIGateway.execute() 接口兼容。
"""
from __future__ import annotations

import datetime
import hashlib
import json
from typing import Optional
import uuid
from uuid import uuid4

from sqlalchemy.orm import Session

# Import models from the root backend models module (not relative import to ai_infra)
try:
    from models import AIExecution, AIModelConfig, AIExecutionTokenUsage
except ImportError:
    # Fallback for when running tests in different contexts
    from ..models import AIExecution, AIModelConfig, AIExecutionTokenUsage
from .context import AIExecutionContext
from .entities import AIInfraRequest, AIInfraResponse
from .accounting import TokenUsage

# 兼容旧引用：models.AIExecution → AIExecution（同源，仅别名）
from types import SimpleNamespace as _SimpleNamespace
models = _SimpleNamespace(
    AIExecution=AIExecution,
    AIModelConfig=AIModelConfig,
    AIExecutionTokenUsage=AIExecutionTokenUsage,
)


class AIExecutionService:
    """AI Execution Service — 执行持久化与记账服务。
    
    用法：
    service = AIExecutionService(db: Session)
    execution = service.start_execution(context, request)
    # 执行 AI 调用...
    service.complete_execution(execution, response)
    # 或 service.fail_execution(execution, error)
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def start_execution(
        self,
        context: AIExecutionContext,
        request: AIInfraRequest,
        model_id: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> models.AIExecution:
        """开始一次 AI 执行 — 创建执行记录，返回 pending 状态。
        
        参数：
            context: 执行上下文，含 tenant_id / request_id / trace_id
            request: AI 请求，含 task_type / input_text / system_prompt
            model_id / provider_id: 路由决策坐标（Gateway 路由后传入）

        返回：
            刚创建的 AIExecution 记录（状态为 pending）

        C-5.4（D-12 scope ④）修订：model_id / provider_id 由调用方显式
        传入，idempotency_key 经 getattr 容缺——原实现引用
        ``context.model_id`` / ``context.provider_id`` /
        ``context.idempotency_key``（``AIExecutionContext`` 无此三字段，
        Phase B 存量缺陷：db 模式 ``execute()`` 必抛 AttributeError；
        该路径零调用方零测试故未暴露）。缺省 ``"unrouted"`` /
        ``None`` 仅防其他调用方静默入库。
        """
        # 生成摘要（不可反推，安全）
        input_digest = hashlib.sha1(request.input_text.encode("utf-8")).hexdigest()[:20]
        # 创建执行记录
        execution = models.AIExecution(
            tenant_id=context.tenant_id,
            request_id=context.request_id,
            trace_id=context.trace_id,
            model_id=model_id or "unrouted",
            provider_id=provider_id or "unrouted",
            task_type=request.task_type,
            idempotency_key=getattr(context, "idempotency_key", None),
            status="pending",
            started_at=datetime.datetime.now().isoformat(),
            input_digest=input_digest,
            created_at=datetime.datetime.now().isoformat(),
        )
        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def retry_execution(
        self,
        execution: models.AIExecution,
        model_id: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> models.AIExecution:
        """重试一次已失败执行 — 同行复位为 pending（latest-attempt-wins）。

        C-5.4（D-12 scope ④）随预算闸路径修复：原 Gateway「其他状态
        继续重试」分支对 error 行再插同 ``request_id`` 行——
        ``request_id`` UNIQUE 必冲突（Phase B 存量缺陷，同零覆盖）。
        改为同行复位：保留审计行与唯一约束；``started_at`` /
        ``created_at`` 刷新为重试时刻（重试即新发起——防止跨月重试
        把 token 记进已关闭的预算窗口，窗口归属随实际消耗时刻）。
        """
        now_iso = datetime.datetime.now().isoformat()
        execution.status = "pending"
        execution.error_code = None
        execution.error_message = None
        execution.model_id = model_id or execution.model_id or "unrouted"
        execution.provider_id = provider_id or execution.provider_id or "unrouted"
        execution.started_at = now_iso
        execution.created_at = now_iso
        execution.completed_at = None
        execution.duration_ms = None
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def complete_execution(
        self,
        execution: models.AIExecution,
        response: AIInfraResponse,
        failover_trail: Optional[list] = None,
    ) -> models.AIExecution:
        """完成一次 AI 执行 — 更新状态为 success，记录输出摘要、Token 使用、耗时。
        
        参数：
            execution: start_execution 返回的执行记录
            response: Provider 返回的 AI 响应，含 usage / finish_reason
            failover_trail: C-5.5（D-13 scope ④）回退轨迹（Gateway
                attempt 循环的失败/跳过条目列表）；空/None → 不写列
                （单 attempt 无回退零行为变化）。落库为 JSON 文本
                （与响应 metadata["failover_attempts"] 同源）。
        
        返回：
            更新后的 AIExecution 记录（状态为 success）
        """
        # 输出摘要（不可反推）
        output_digest = hashlib.sha1(response.content.encode("utf-8")).hexdigest()[:20]
        # 更新执行记录
        execution.status = "success"
        execution.finish_reason = response.finish_reason
        execution.output_digest = output_digest
        execution.total_input_tokens = response.usage.input_tokens if response.usage else 0
        execution.total_output_tokens = response.usage.output_tokens if response.usage else 0
        execution.total_tokens = execution.total_input_tokens + execution.total_output_tokens
        execution.estimated_cost = response.usage.estimated_cost if response.usage else 0.0
        execution.completed_at = datetime.datetime.now().isoformat()
        # C-5.5（D-13 scope ④）：回退轨迹落库（空则不写——列保持
        # NULL = 无回退）；JSON 序列化保键序确定性（可 diff）
        if failover_trail:
            execution.failover_trail = json.dumps(
                failover_trail, ensure_ascii=False, sort_keys=True
            )
        if execution.started_at:
            started = datetime.datetime.fromisoformat(execution.started_at)
            completed = datetime.datetime.fromisoformat(execution.completed_at)
            execution.duration_ms = int((completed - started).total_seconds() * 1000)
        # 创建 TokenUsage 记录
        if response.usage:
            token_usage = self._create_token_usage(execution, response.usage)
            self.db.add(token_usage)
        # 保存变更
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def fail_execution(
        self,
        execution: models.AIExecution,
        error: Exception,
    ) -> models.AIExecution:
        """标记执行失败 — 更新状态为 error，记录错误信息。
        
        参数：
            execution: start_execution 返回的执行记录
            error: 异常对象，错误信息会被截断（安全）
        
        返回：
            更新后的 AIExecution 记录（状态为 error）
        """
        execution.status = "error"
        execution.error_code = type(error).__name__
        execution.error_message = str(error)[:500]  # 限制长度，安全
        execution.completed_at = datetime.datetime.now().isoformat()
        if execution.started_at:
            started = datetime.datetime.fromisoformat(execution.started_at)
            completed = datetime.datetime.fromisoformat(execution.completed_at)
            execution.duration_ms = int((completed - started).total_seconds() * 1000)
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def _create_token_usage(
        self,
        execution: AIExecution,
        usage: TokenUsage,
    ) -> AIExecutionTokenUsage:
        """创建 Token 使用记录 — 内部方法，由 complete_execution 调用。"""
        return models.AIExecutionTokenUsage(
            tenant_id=execution.tenant_id,
            execution_id=execution.id,
            request_id=execution.request_id,
            provider_id=execution.provider_id,
            model_id=execution.model_id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.input_tokens + usage.output_tokens,
            input_cost=getattr(usage, "input_cost", 0.0),
            output_cost=getattr(usage, "output_cost", 0.0),
            total_cost=usage.estimated_cost if hasattr(usage, "estimated_cost") else 0.0,
            input_cost_per_1k=getattr(usage, "input_cost_per_1k", 0.0),
            output_cost_per_1k=getattr(usage, "output_cost_per_1k", 0.0),
            created_at=datetime.datetime.now().isoformat(),
        )

    # ---- 查询方法（Phase 4 API）----

    def get_execution_by_request_id(self, tenant_id: int, request_id: str) -> Optional[AIExecution]:
        """根据 request_id 查询执行记录（用于幂等与追溯）。"""
        return self.db.query(models.AIExecution).filter(
            models.AIExecution.tenant_id == tenant_id,
            models.AIExecution.request_id == request_id,
        ).first()

    def get_executions_by_tenant(self, tenant_id: int, limit: int = 100, offset: int = 0) -> list[AIExecution]:
        """查询租户的执行记录列表（分页）。"""
        return self.db.query(models.AIExecution).filter(
            models.AIExecution.tenant_id == tenant_id,
        ).order_by(models.AIExecution.created_at.desc()).offset(offset).limit(limit).all()

    def get_execution_stats_by_tenant(self, tenant_id: int) -> dict:
        """获取租户执行统计（用于 UI 展示）。"""
        from sqlalchemy import func
        total = self.db.query(func.count(models.AIExecution.id)).filter(
            models.AIExecution.tenant_id == tenant_id,
        ).scalar()
        success = self.db.query(func.count(models.AIExecution.id)).filter(
            models.AIExecution.tenant_id == tenant_id,
            models.AIExecution.status == "success",
        ).scalar()
        error = self.db.query(func.count(models.AIExecution.id)).filter(
            models.AIExecution.tenant_id == tenant_id,
            models.AIExecution.status == "error",
        ).scalar()
        total_tokens = self.db.query(func.sum(models.AIExecution.total_tokens)).filter(
            models.AIExecution.tenant_id == tenant_id,
            models.AIExecution.status == "success",
        ).scalar() or 0
        total_cost = self.db.query(func.sum(models.AIExecution.estimated_cost)).filter(
            models.AIExecution.tenant_id == tenant_id,
            models.AIExecution.status == "success",
        ).scalar() or 0.0
        return {
            "total_executions": total,
            "success_executions": success,
            "error_executions": error,
            "total_tokens": total_tokens,
            "total_cost": round(total_cost, 6),
        }
