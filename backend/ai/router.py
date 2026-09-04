"""Model Router Core — 只决策，不执行（TASK-004）。

职责链路：
    RoutingRequest → 解析 capability → 读取 routing policy →
    发现候选（只用 Registry 公开接口）→ 7 项过滤 → 确定性排序 →
    主模型 + fallback 链（生成不执行）→ RoutingDecision。

七项过滤（任一不过即淘汰）：
    1. Model enabled           5. required_capabilities 全满足
    2. Provider enabled        6. excluded_provider_ids
    3. capability 匹配         7. excluded_model_ids
       （有 policy 时，业务能力由 policy 承担解析，
        模型能力约束由 required_capabilities 承担；
        无 policy 时 capability 视为模型能力标签直接过滤）
    4. policy.max_cost_tier    （附：Provider 存在性防御）

确定性排序（禁随机，routing schema 无 priority 字段）：
    preferred_model 命中 → policy 链等级（primary=0, fallback=1..n,
    全局兜底链随后）→ preferred_provider 命中 → quality_tier 命中 →
    latency_tier 命中 → (provider_id, model_id) 字典序。

明确不做：
- 模型调用（属 Gateway + Adapter）；
- fallback 执行（决策只生成链，执行由上层负责）；
- external_ai / MCP 执行（execution_mode 仅记录在决策中）；
- 网络调用 / 真实密钥读取 / 数据库。
"""
from __future__ import annotations

import logging
import uuid
from typing import Dict, List, Optional, Tuple

from .entities import (
    COST_TIERS,
    UNRANKED_POLICY_RANK,
    FallbackTarget,
    RequestContext,
    RoutingCandidate,
    RoutingDecision,
    RoutingPolicy,
    RoutingRequest,
    parse_model_ref,
)
from .errors import (
    InvalidRoutingRequestError,
    NoRouteAvailableError,
    ProviderNotFoundError,
    RouterError,
    RoutingConfigurationError,
)
from .model_registry import ModelRegistry
from .provider_registry import ProviderRegistry

logger = logging.getLogger("ai.router")

#: cost_tier → 权重（very_low=0 … very_high=4），供 max_cost_tier 过滤
_COST_TIER_RANK = {tier: rank for rank, tier in enumerate(COST_TIERS)}


class DefaultModelRouter:
    """默认 Model Router 实现（内存决策，无状态、无副作用）。

    构造时解析 routing_config（来自 load_routing() 的 dict）为
    RoutingPolicy 表；未提供配置时按 Registry 候选做无 policy 路由。
    """

    def __init__(
        self,
        provider_registry: ProviderRegistry,
        model_registry: ModelRegistry,
        routing_config: Optional[dict] = None,
    ) -> None:
        self._providers = provider_registry
        self._models = model_registry

        config = routing_config if routing_config is not None else {}
        if not isinstance(config, dict):
            raise RoutingConfigurationError(
                "routing_config must be a dict (as returned by load_routing())"
            )
        self._config = config
        self._default_strategy = config.get("default_strategy", "balanced")
        self._default_execution_mode = config.get(
            "default_execution_mode", "internal_model"
        )
        self._default_degraded = (
            config.get("degraded_mode", {}) or {}
        ).get("strategy", "simulated")
        self._global_fallback_chain: Tuple[str, ...] = tuple(
            config.get("fallback_chain", []) or []
        )

        capabilities = config.get("capabilities", {}) or {}
        if not isinstance(capabilities, dict):
            raise RoutingConfigurationError(
                "routing_config.capabilities must be an object"
            )
        self._policies: Dict[str, RoutingPolicy] = {
            capability: RoutingPolicy.from_config(
                capability,
                entry,
                default_strategy=self._default_strategy,
                default_execution_mode=self._default_execution_mode,
                default_degraded=self._default_degraded,
            )
            for capability, entry in capabilities.items()
        }

    # ---------- 查询接口 ----------

    def get_policy(self, capability: str) -> Optional[RoutingPolicy]:
        """按能力 id 获取已解析的 RoutingPolicy（无则 None）。"""
        return self._policies.get(capability)

    def list_policies(self) -> Dict[str, RoutingPolicy]:
        """列出全部已解析的能力级路由策略。"""
        return dict(self._policies)

    # ---------- 主入口 ----------

    def route(
        self,
        request: RoutingRequest,
        context: Optional[RequestContext] = None,
    ) -> RoutingDecision:
        """执行路由决策。

        只决策不执行：返回的 RoutingDecision 含主模型与 fallback 链，
        不触发任何模型调用 / MCP / 网络请求。
        """
        if not isinstance(request, RoutingRequest):
            raise InvalidRoutingRequestError(
                f"route() expects RoutingRequest, got {type(request).__name__}"
            )
        request_id, trace_id = self._resolve_ids(request, context)

        try:
            decision = self._decide(request, request_id, trace_id)
        except RouterError as exc:
            logger.info(
                "ai.router route failed request_id=%s capability=%s error_code=%s",
                request_id, request.capability, exc.error_code,
            )
            raise

        logger.info(
            "ai.router decision request_id=%s capability=%s provider=%s model=%s "
            "reason=%s candidates=%d fallbacks=%d execution_mode=%s",
            request_id, request.capability, decision.provider_id,
            decision.model_id, decision.routing_reason,
            decision.metadata.get("candidates_considered", 0),
            len(decision.fallbacks), decision.execution_mode,
        )
        return decision

    # ---------- 内部：决策流程 ----------

    def _resolve_ids(
        self, request: RoutingRequest, context: Optional[RequestContext]
    ) -> Tuple[str, Optional[str]]:
        """解析 request_id / trace_id（请求优先，context 兜底，缺省生成）。"""
        if context is not None and not isinstance(context, RequestContext):
            raise InvalidRoutingRequestError(
                "context must be a RequestContext instance"
            )
        request_id = request.request_id
        trace_id = request.trace_id
        if context is not None:
            if (
                request_id
                and context.request_id
                and request_id != context.request_id
            ):
                raise InvalidRoutingRequestError(
                    f"request_id mismatch: request={request_id!r} "
                    f"context={context.request_id!r}"
                )
            request_id = request_id or context.request_id
            trace_id = trace_id or context.trace_id
        return (request_id or uuid.uuid4().hex), (trace_id or uuid.uuid4().hex)

    def _decide(
        self,
        request: RoutingRequest,
        request_id: str,
        trace_id: Optional[str],
    ) -> RoutingDecision:
        policy = self._policies.get(request.capability)

        # 请求级与配置级 required_capabilities 取并集（保持顺序去重）
        merged_required: Tuple[str, ...] = ()
        if policy is not None:
            merged_required = policy.required_capabilities
        if request.required_capabilities:
            merged_required = tuple(
                dict.fromkeys(merged_required + request.required_capabilities)
            )

        candidates, filter_report = self._discover(
            request, policy, merged_required
        )
        if not candidates:
            raise NoRouteAvailableError(
                request.capability,
                request_id=request_id,
                metadata={
                    "filters": filter_report,
                    "policy_defined": policy is not None,
                    "required_capabilities": list(merged_required),
                    "excluded_provider_ids": list(request.excluded_provider_ids),
                    "excluded_model_ids": list(request.excluded_model_ids),
                },
            )

        # 确定性排序（sort_key 元组比较，无随机成分）
        candidates.sort(key=lambda c: c.sort_key)
        primary = candidates[0]

        # fallback 链 = 排序后的其余候选（已通过全部过滤 → 满足全部约束；
        # 候选本身按 (provider_id, model_id) 唯一 → 天然去重，primary 不入链）
        fallbacks = tuple(
            FallbackTarget(
                provider_id=c.provider.provider_id,
                model_id=c.model.model_id,
                reason=(
                    "policy_chain"
                    if c.policy_rank < UNRANKED_POLICY_RANK
                    else "ranked_fallback"
                ),
            )
            for c in candidates[1:]
        )

        return RoutingDecision(
            request_id=request_id,
            trace_id=trace_id,
            capability=request.capability,
            provider_id=primary.provider.provider_id,
            model_id=primary.model.model_id,
            fallbacks=fallbacks,
            routing_reason=self._reason(primary, policy),
            execution_mode=(
                policy.execution_mode if policy else self._default_execution_mode
            ),
            degraded_strategy=(
                policy.degraded if policy else self._default_degraded
            ),
            strategy=policy.strategy if policy else self._default_strategy,
            metadata=self._decision_metadata(
                request, policy, candidates, merged_required
            ),
        )

    def _discover(
        self,
        request: RoutingRequest,
        policy: Optional[RoutingPolicy],
        required: Tuple[str, ...],
    ) -> Tuple[List[RoutingCandidate], dict]:
        """发现候选并执行七项过滤，返回 (候选列表, 过滤统计报告)。"""
        report = {
            "total_models": 0,
            "model_disabled": 0,
            "provider_missing": 0,
            "provider_disabled": 0,
            "capability_mismatch": 0,
            "required_capabilities_missing": 0,
            "excluded_provider": 0,
            "excluded_model": 0,
            "cost_tier_exceeded": 0,
            "candidates": 0,
        }
        max_cost_rank = (
            _COST_TIER_RANK.get(policy.max_cost_tier)
            if policy is not None and policy.max_cost_tier is not None
            else None
        )
        candidates: List[RoutingCandidate] = []

        for model in self._models.list():  # Registry 公开接口
            report["total_models"] += 1
            # 过滤 1：Model enabled
            if not model.enabled:
                report["model_disabled"] += 1
                continue
            # 防御：Provider 存在性（正常装配下不会发生）
            try:
                provider = self._providers.get(model.provider_id)
            except ProviderNotFoundError:
                report["provider_missing"] += 1
                continue
            # 过滤 2：Provider enabled
            if not provider.enabled:
                report["provider_disabled"] += 1
                continue
            # 过滤 3：capability 匹配。
            # 有 policy：业务能力（如 bid_doc_parse）由 policy 承担解析，
            #   模型能力约束由 required_capabilities 承担，此处不再按标签过滤；
            # 无 policy：capability 视为模型能力标签（如 chat）直接过滤。
            if policy is None and request.capability not in model.capabilities:
                report["capability_mismatch"] += 1
                continue
            # 过滤 4（策略级）：required_capabilities 全满足
            if not all(c in model.capabilities for c in required):
                report["required_capabilities_missing"] += 1
                continue
            # 过滤 5：excluded_provider_ids
            if model.provider_id in request.excluded_provider_ids:
                report["excluded_provider"] += 1
                continue
            # 过滤 6：excluded_model_ids
            if model.model_id in request.excluded_model_ids:
                report["excluded_model"] += 1
                continue
            # 过滤 7（策略级）：max_cost_tier（模型未标 cost_tier 时放行）
            if (
                max_cost_rank is not None
                and model.cost_tier is not None
                and _COST_TIER_RANK.get(model.cost_tier, 0) > max_cost_rank
            ):
                report["cost_tier_exceeded"] += 1
                continue

            candidates.append(
                RoutingCandidate(
                    provider=provider,
                    model=model,
                    preferred_model_match=(
                        request.preferred_model_id is not None
                        and model.model_id == request.preferred_model_id
                    ),
                    preferred_provider_match=(
                        request.preferred_provider_id is not None
                        and provider.provider_id == request.preferred_provider_id
                    ),
                    policy_rank=self._policy_rank(model, policy),
                    quality_match=(
                        request.quality_tier is not None
                        and model.quality_tier == request.quality_tier
                    ),
                    latency_match=(
                        request.latency_tier is not None
                        and model.latency_tier == request.latency_tier
                    ),
                )
            )

        report["candidates"] = len(candidates)
        return candidates, report

    def _policy_rank(
        self, model, policy: Optional[RoutingPolicy]
    ) -> int:
        """计算候选在 policy 链 / 全局兜底链中的等级（不在链中 → UNRANKED）。"""
        if policy is not None:
            if self._ref_matches(policy.primary, model):
                return 0
            for index, ref in enumerate(policy.fallback):
                if self._ref_matches(ref, model):
                    return index + 1
        chain_base = len(policy.fallback) + 1 if policy is not None else 0
        for index, ref in enumerate(self._global_fallback_chain):
            if self._ref_matches(ref, model):
                return chain_base + index
        return UNRANKED_POLICY_RANK

    @staticmethod
    def _ref_matches(ref: Optional[str], model) -> bool:
        """判断 'provider_id/model_id' 或裸 'model_id' 引用是否命中该模型。"""
        if not ref:
            return False
        provider_id, model_id = parse_model_ref(ref)
        if model.model_id != model_id:
            return False
        return provider_id is None or provider_id == model.provider_id

    @staticmethod
    def _reason(candidate: RoutingCandidate,
                policy: Optional[RoutingPolicy]) -> str:
        """主模型路由原因（与 sort_key 优先级一致）。"""
        if candidate.preferred_model_match:
            return "preferred_model"
        if policy is not None and policy.primary and candidate.policy_rank == 0:
            return "policy_primary"
        if policy is not None and 0 < candidate.policy_rank <= len(policy.fallback):
            return "policy_fallback"
        if candidate.policy_rank < UNRANKED_POLICY_RANK:
            return "global_fallback_chain"
        if candidate.preferred_provider_match:
            return "preferred_provider"
        if candidate.quality_match:
            return "quality_tier_match"
        if candidate.latency_match:
            return "latency_tier_match"
        return "best_available"

    @staticmethod
    def _decision_metadata(
        request: RoutingRequest,
        policy: Optional[RoutingPolicy],
        candidates: List[RoutingCandidate],
        required: Tuple[str, ...],
    ) -> dict:
        """决策 metadata（不含 prompt / 密钥等敏感内容）。"""
        metadata: dict = {
            "policy_defined": policy is not None,
            "strategy": policy.strategy if policy is not None else None,
            "required_capabilities": list(required),
            "candidates_considered": len(candidates),
        }
        if policy is not None:
            metadata["max_cost_tier"] = policy.max_cost_tier
            metadata["timeout_seconds"] = policy.timeout_seconds

        # preferred ≠ exclusive：偏好未命中 → 记录，不报错
        misses = []
        if request.preferred_model_id and not any(
            c.preferred_model_match for c in candidates
        ):
            misses.append(
                {"type": "preferred_model", "value": request.preferred_model_id}
            )
        if request.preferred_provider_id and not any(
            c.preferred_provider_match for c in candidates
        ):
            misses.append(
                {"type": "preferred_provider", "value": request.preferred_provider_id}
            )
        if misses:
            metadata["preferred_misses"] = misses
        return metadata
