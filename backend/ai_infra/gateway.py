"""WAVE2 AI Gateway Foundation — 统一入口（Phase 7 + Phase B Execution Persistence）。

``AIGateway.execute()`` 固定流程（任务八步）::

    AIInfraRequest
      ↓ 1. Context Validate   tenant_id/task_type/request_id 已在
      |                        AIExecutionContext 构造时 fail-closed；
      |                        此处额外校验 request.task_type 与
      |                        context.task_type 一致。
      ↓ 2. Router             ModelRouter.route() → (provider, model)
      |                        （静态表 + 注册表解析 + 能力校验）
      ↓ 3. Provider           providers[provider_id].generate()
      |                        （缺失即失败，无静默回退）
      ↓ 4. Accounting         TokenAccounting.record()，
      |                        execution_id = context.request_id
      ↓ 5. Persist Start      Phase B: 执行开始时记录 pending 状态
      ↓ 5.5 Budget Gate       C-5.4 (D-12): db 模式下执行前租户月度
      |                        Token 预算闸（fail closed）；阻断经
      |                        except → fail_execution 落库
      |                        error_code=BudgetExceededError
      ↓ 6. Provider Response  获取 Provider 响应
      ↓ 7. Persist Complete   Phase B: 更新执行记录为 success，
      |                        记录 Token 使用量、耗时、输出摘要
      ↓ 8. Response           回填 request_id / trace_id 后返回

Phase B Execution Persistence 扩展：
- 自动记录执行到数据库（AIExecution / AIExecutionTokenUsage）；
- 租户隔离的执行审计与回溯；
- 无 prompt/response 内容落库（仅存 SHA-1 摘要）；
- 错误执行完整记录（状态为 error，含错误信息）；
- 支持幂等执行（request_id 唯一键）。

安全属性：
- 所有调用必须携带 ExecutionContext（tenant_id 非空）——**无法绕过
  Tenant Isolation**；
- Gateway 不保存任何 API Key（Provider 描述符不含凭证字段）；
- 日志/响应只暴露标识字段（context.to_dict()），prompt 不落日志。
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional
from sqlalchemy.orm import Session

from .accounting import TokenAccounting, TokenUsage
from .budget import TenantBudgetService
from .context import AIExecutionContext
from .entities import (
    CAPABILITIES,
    AIInfraRequest,
    AIInfraResponse,
    ModelDescriptor,
)
from .protocols import AIProvider, ProviderHealth
from .registry import ModelRegistry, build_default_registry
from .router import ModelRouter
from .services import AIExecutionService


class GatewayError(RuntimeError):
    """Gateway 执行失败。error_code 稳定，供 API/测试消费。"""

    error_code = "gateway_error"


class AIGateway:
    """AI Gateway 统一入口（WAVE2-A 骨架）。

    依赖全部显式注入（registry / router / accounting / providers），
    不隐式读环境变量、不建网络连接、不碰数据库。
    """

    def __init__(
        self,
        registry: ModelRegistry,
        router: ModelRouter,
        accounting: TokenAccounting,
        providers: Mapping[str, AIProvider],
    ) -> None:
        if not providers:
            raise GatewayError("AIGateway requires at least one provider")
        self._registry = registry
        self._router = router
        self._accounting = accounting
        self._providers: Dict[str, AIProvider] = dict(providers)

    # ---- 统一入口 ----

    def execute(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        db: Optional[Session] = None,
    ) -> AIInfraResponse:
        """执行 AI 请求（Phase B 支持可选 DB 持久化）。
        
        参数：
            request: 统一 AI 请求
            context: 执行上下文（强制含 tenant_id）
            db: 可选数据库会话（提供则自动记录执行到 DB，Phase B）
        
        返回：
            AI 响应（已规范化，含 request_id/trace_id）
        
        Phase B Execution Persistence（可选）：
        - 提供 db 会话时，自动记录执行到：
          1. AIExecution：执行记录（摘要、状态、耗时）
          2. AIExecutionTokenUsage：Token 使用明细
        - 支持完整审计与追溯（request_id 全局唯一）；
        - 失败执行也会完整记录（便于调试/重试）；
        - 无完整 prompt/response 内容落库（仅存 SHA-1 摘要）。

        C-5.4 Budget Gate（D-12，db 模式强制）：
        - provider 调用前执行租户月度 Token 预算检查（未配置/
          enabled=False/limit=None → 不强制；超限抛
          BudgetExceededError 并经既有失败路径落库）；
        - 检查自身异常（DB 故障等）→ BudgetCheckError 阻断
          （fail closed，支出管控不静默放行）；
        - 幂等重放（status=success 早返回）不受预算状态变化影响；
        - db=None 时无预算存储，跳过强制而非伪造。
        """
        # 1. Context Validate（tenant 强制已在 context 构造时保证）
        if not isinstance(context, AIExecutionContext):
            raise GatewayError("execute() requires an AIExecutionContext")
        if request.task_type != context.task_type:
            raise GatewayError(
                "task_type mismatch between request and execution context "
                f"({request.task_type!r} != {context.task_type!r})"
            )

        # Phase B: Execution Persistence（幂等检查先行——已成功执行的
        # 重放不受路由/预算状态变化影响）
        execution = None
        execution_service: Optional[AIExecutionService] = None
        if db is not None:
            execution_service = AIExecutionService(db)
            # 幂等检查：request_id 已存在则返回幂等结果
            existing = execution_service.get_execution_by_request_id(
                tenant_id=context.tenant_id,
                request_id=context.request_id,
            )
            if existing is not None:
                # 幂等返回已有执行记录
                if existing.status == "success":
                    # 从数据库加载最新响应（暂从 mock 返回，Phase B 完整实现需 DB 存响应摘要）
                    # W2-B03 P0 修复：删此处局部 import —— 它与模块级 import 同名，
                    # 使 AIInfraResponse 在整个 execute() 内成为局部变量，正常完成
                    # 路径（未经该分支）在下方 UnboundLocalError。
                    return AIInfraResponse(
                        content=f"[cached] execution already completed: request_id={context.request_id}",
                        provider_id="cache",
                        model_id=existing.model_id,
                        request_id=context.request_id,
                        trace_id=context.trace_id,
                    )
                elif existing.status == "pending":
                    raise GatewayError(
                        f"execution already in progress: request_id={context.request_id}"
                    )
                # 其他状态（error）继续重试：暂存待复位行，路由成功后
                # 同行复位（request_id UNIQUE——再插同键行必冲突，
                # Phase B 存量缺陷随 C-5.4 修复，见 services.retry_execution）
                execution = existing

        try:
            # 2. Router（静态决策 + 注册表解析，fail-closed）
            decision = self._router.route(request.task_type, self._registry)

            # 3. Provider（目标缺失即失败，无静默回退）
            provider = self._providers.get(decision.provider_id)
            if provider is None:
                raise GatewayError(
                    f"no provider instance registered for {decision.provider_id!r}"
                )
            model: ModelDescriptor = self._registry.get_model(decision.model_id)

            # 5. Persist Start（路由决策后落 pending：执行记录携带准确的
            # model/provider 坐标——原实现在路由前调用 start_execution
            # 且引用 context.model_id / context.provider_id /
            # context.idempotency_key（AIExecutionContext 无此三字段），
            # db 模式 execute 必抛 AttributeError；该路径零调用方零测试
            # 故未暴露，随 D-12 scope ④ 预算闸依赖一并修复）
            if execution_service is not None:
                if execution is not None:
                    # 重试复位（同行 latest-attempt-wins，保审计行）
                    execution = execution_service.retry_execution(
                        execution,
                        model_id=decision.model_id,
                        provider_id=decision.provider_id,
                    )
                else:
                    execution = execution_service.start_execution(
                        context,
                        request,
                        model_id=decision.model_id,
                        provider_id=decision.provider_id,
                    )

            # 5.5 Budget Gate（C-5.4, D-12）：db 模式下执行前预算闸。
            # 位置：幂等早返回 / start_execution 之后、provider 之前——
            # 已成功执行的重放不受预算状态变化影响；未配置租户不受影响
            # （三分强制语义，budget.py）。阻断与检查自身异常均经下方
            # except → fail_execution 落库（error_code 分别为
            # BudgetExceededError / BudgetCheckError，镜像 D-10/D-11
            # 门禁失败落库范式）；fail closed：预算检查失败不静默放行。
            # db=None 时无持久化、无预算存储 → 跳过强制而非伪造。
            if execution_service is not None:
                TenantBudgetService(db).check(
                    tenant_id=context.tenant_id,
                    estimate_tokens=request.max_tokens or 0,
                )

            response = provider.generate(request, context, model)

            # 4. Accounting（execution_id = request_id，租户标识随上下文带入）
            usage = response.usage
            if usage is None:
                usage = TokenUsage(
                    input_tokens=0,
                    output_tokens=0,
                    provider_id=decision.provider_id,
                    model_id=decision.model_id,
                    execution_id=context.request_id,
                    tenant_id=context.tenant_id,
                )
            elif usage.execution_id != context.request_id:
                usage = TokenUsage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    provider_id=usage.provider_id,
                    model_id=usage.model_id,
                    execution_id=context.request_id,
                    estimated_cost=usage.estimated_cost,
                    currency=usage.currency,
                    tenant_id=usage.tenant_id or context.tenant_id,
                )
            self._accounting.record(usage)

            # Phase B: Execution Persistence（完成）
            if db is not None and execution is not None and execution_service is not None:
                execution_service.complete_execution(execution, response)

            # 5. Response 规范化（回填 request_id / trace_id）
            if response.request_id and response.trace_id:
                return response
            return AIInfraResponse(
                content=response.content,
                provider_id=response.provider_id,
                model_id=response.model_id,
                finish_reason=response.finish_reason,
                request_id=response.request_id or context.request_id,
                trace_id=response.trace_id or context.trace_id,
                usage=usage,
                metadata=dict(response.metadata),
            )

        except Exception as e:
            # Phase B: Execution Persistence（失败）
            if db is not None and execution is not None and execution_service is not None:
                execution_service.fail_execution(execution, e)
            # 重新抛出异常，Gateway 保持错误接口兼容
            raise

    # ---- 基础设施查询（供 /api/ai/health、/api/ai/models 消费） ----

    def health(self) -> Dict[str, object]:
        providers_health: List[Dict[str, object]] = []
        all_healthy = True
        for provider_id in sorted(self._providers):
            health: ProviderHealth = self._providers[provider_id].health_check()
            all_healthy = all_healthy and health.healthy
            providers_health.append({
                "provider_id": health.provider_id,
                "healthy": health.healthy,
                "detail": health.detail,
            })
        return {
            "status": "ok" if all_healthy else "degraded",
            "providers": providers_health,
            "registered_providers": len(self._registry.list_providers()),
            "registered_models": len(self._registry.list_models()),
            "supported_task_types": list(self._router.supported_task_types()),
            "accounting_records": self._accounting.count(),
        }

    def describe_models(self, capability: Optional[str] = None) -> List[Dict[str, object]]:
        if capability is not None and capability not in CAPABILITIES:
            raise GatewayError(
                f"unknown capability {capability!r}; expected one of {list(CAPABILITIES)}"
            )
        models = self._registry.list_models(capability=capability)
        return [
            {
                "model_id": m.model_id,
                "provider_id": m.provider_id,
                "display_name": m.display_name,
                "capabilities": list(m.capabilities),
                "enabled": m.enabled,
            }
            for m in models
        ]

    # ---- 只读访问器（测试/诊断） ----

    @property
    def registry(self) -> ModelRegistry:
        return self._registry

    @property
    def router(self) -> ModelRouter:
        return self._router

    @property
    def accounting(self) -> TokenAccounting:
        return self._accounting


def build_default_gateway() -> AIGateway:
    """默认 Gateway：mock provider + 静态路由 + 内存记账（零网络零 DB）。"""
    from .providers import MockProvider

    return AIGateway(
        registry=build_default_registry(),
        router=ModelRouter(),
        accounting=TokenAccounting(),
        providers={"mock": MockProvider()},
    )
