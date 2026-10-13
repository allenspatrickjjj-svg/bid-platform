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
    ) -> models.AIExecution:
        """开始一次 AI 执行 — 创建执行记录，返回 pending 状态。
        
        参数：
            context: 执行上下文，含 tenant_id / request_id / trace_id
            request: AI 请求，含 task_type / input_text / system_prompt
        
        返回：
            刚创建的 AIExecution 记录（状态为 pending）
        """
        # 生成摘要（不可反推，安全）
        input_digest = hashlib.sha1(request.input_text.encode("utf-8")).hexdigest()[:20]
        # 创建执行记录
        execution = models.AIExecution(
            tenant_id=context.tenant_id,
            request_id=context.request_id,
            trace_id=context.trace_id,
            model_id=context.model_id,
            provider_id=context.provider_id,
            task_type=request.task_type,
            idempotency_key=context.idempotency_key,
            status="pending",
            started_at=datetime.datetime.now().isoformat(),
            input_digest=input_digest,
            created_at=datetime.datetime.now().isoformat(),
        )
        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def complete_execution(
        self,
        execution: models.AIExecution,
        response: AIInfraResponse,
    ) -> models.AIExecution:
        """完成一次 AI 执行 — 更新状态为 success，记录输出摘要、Token 使用、耗时。
        
        参数：
            execution: start_execution 返回的执行记录
            response: Provider 返回的 AI 响应，含 usage / finish_reason
        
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
