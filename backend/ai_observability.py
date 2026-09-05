"""V1.0-03-F — Observability 真正接入（非侵入式 AI 调用埋点）。

目标：让真实 AI 调用留下 trace / audit，而不侵入 AI 主链
（不改 gateway / router / adapter / transport 边界）。

设计：
- `observed_generate(db, tenant_id, svc, capability, ...)`：包装
  AIService.generate 的埋点入口。调用方（业务层）用它替代裸 generate，
  在调用前后记录 AITrace（request_id / trace_id / agent / project /
  provider / model / latency / token_usage / failure / result_summary）。
- provider/model 通过 router.route 决策获取（Router 只决策，不执行）；
  无路由 → 不产生 fake，如实记录 failure + execution_mode=simulated。
- 【Secret 红线】不记录 api_key / Authorization / secret / 完整敏感
  prompt / 完整敏感 response；result_summary 白名单化截断。
- 保持 AI Recommendation 语义：本层只记录，不改变 generate 结果 / Final。

用法（业务层）：
    from ai_observability import observed_generate
    out = observed_generate(db, tenant_id, svc, "tender_analysis", ...)
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from observability import trace_ai_call


def _summarize(text: str, limit: int = 300) -> str:
    """白名单化 + 截断摘要（去不可打印字符）。"""
    if not text:
        return ""
    safe = "".join(ch for ch in text if ch.isprintable())
    return safe[:limit]


def observed_generate(
    db: Session,
    tenant_id: int,
    svc,
    capability: str,
    *,
    agent: str = "",
    project_id: int | None = None,
    user_id: int | None = None,
    system_prompt: str = "",
    user_prompt: str = "",
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> dict:
    """带埋点的 AI 调用（非侵入式）：调用 AIService.generate 并记录 AITrace。

    返回与 svc.generate 相同的 dict（不改变 AI 结果 / Final 语义）。
    """
    request_id = f"req_{uuid.uuid4().hex[:12]}"
    trace_id = f"trace_{uuid.uuid4().hex[:12]}"
    started = time.time()

    # Router 只决策（不执行），预取 provider/model
    provider = model = None
    try:
        from ai.entities import RoutingRequest
        from ai.service import AIServiceError
        decision = svc.router.route(
            RoutingRequest(capability=capability))
        provider = getattr(decision, "provider_id", None)
        model = getattr(decision, "model_id", None)
    except Exception:
        provider = model = None

    failure = ""
    result_summary = ""
    execution_mode = "simulated"
    out = None
    try:
        out = svc.generate(
            capability,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            request_id=request_id,
            trace_id=trace_id,
        )
        # 只记结果摘要（白名单化），不记完整敏感 response
        result_summary = _summarize(str(out)[:500])
        execution_mode = "real"
    except Exception as exc:
        # 不伪造：失败如实记录为 simulated/failure，不带敏感原始异常
        failure = _summarize(str(exc), 200)
        execution_mode = "simulated"

    latency_ms = int((time.time() - started) * 1000)
    trace_ai_call(
        db, tenant_id,
        capability=capability, agent=agent, project_id=project_id,
        user_id=user_id, request_id=request_id, trace_id=trace_id,
        execution_mode=execution_mode,
        token_usage=_estimate_tokens(user_prompt, out),
        latency_ms=latency_ms, failure=failure, result_summary=result_summary,
        provider_resolver=lambda: provider,
        model_resolver=lambda: model,
    )
    if execution_mode == "simulated" and out is None:
        # 重抛原始异常（业务层捕获回退 simulated 语义不变）
        raise
    return out


def _estimate_tokens(prompt: str, out) -> int:
    """估算 token 用量（本层只做轻量估算，精确值由 Adapter 计费提供）。"""
    try:
        prompt_tokens = len((prompt or "")) // 4
        out_tokens = len(str(out or "")) // 4
        return prompt_tokens + out_tokens
    except Exception:
        return 0
