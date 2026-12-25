"""Deterministic local request budgets, independent of Provider usage.

The byte heuristic is a conservative local guard, not a model tokenizer.
Configured model limits are used only to reduce budgets; unknown limits never
increase a capability's existing output ceiling.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .entities import Model

_DEFAULT_INPUT_LIMIT = 8192
_DEFAULT_OUTPUT_LIMIT = 3000
_CAPABILITY_LIMITS = {
    "module_rewrite": (8192, 3000),
    "strategy_suggest": (4096, 1200),
}
_MESSAGE_RESERVE_TOKENS = 4
_CONTEXT_PROTOCOL_RESERVE_TOKENS = 16


class BudgetPolicyError(ValueError):
    """A local request budget was invalid or exceeded before Provider execution."""

    def __init__(self, failure_stage: str, **metadata) -> None:
        super().__init__(failure_stage)
        self.failure_stage = failure_stage
        self.metadata = {"failure_stage": failure_stage, **metadata}


@dataclass(frozen=True)
class RequestBudget:
    requested_output_tokens: int
    max_output_tokens: int
    max_input_tokens: int
    estimated_input_tokens: int
    model_context_window: Optional[int]
    model_max_output: Optional[int]
    input_tokens_is_estimate: bool = True


def estimate_input_tokens(system_prompt: str, user_prompt: str) -> int:
    """Estimate request tokens conservatively; never use this as actual usage."""
    return sum(
        (len((prompt or "").encode("utf-8")) + 3) // 4 + _MESSAGE_RESERVE_TOKENS
        for prompt in (system_prompt, user_prompt)
    )


def resolve_request_budget(
    capability: str,
    *,
    system_prompt: str,
    user_prompt: str,
    max_tokens: Optional[int],
    model: Model,
) -> RequestBudget:
    max_input, output_ceiling = _CAPABILITY_LIMITS.get(
        capability, (_DEFAULT_INPUT_LIMIT, _DEFAULT_OUTPUT_LIMIT),
    )
    if max_tokens is None:
        max_tokens = output_ceiling
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or not (
        1 <= max_tokens <= output_ceiling
    ):
        raise BudgetPolicyError(
            "OUTPUT_BUDGET_EXCEEDED", capability=capability,
            requested_output_tokens=max_tokens,
            output_budget_ceiling=output_ceiling,
        )

    model_output = model.max_output
    model_context = model.context_window
    for name, value in (("max_output", model_output), ("context_window", model_context)):
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
        ):
            raise BudgetPolicyError(
                "OUTPUT_BUDGET_EXCEEDED" if name == "max_output"
                else "CONTEXT_BUDGET_EXCEEDED",
                capability=capability, invalid_model_limit=name,
            )

    # Only clamp downward. A declared model limit is never evidence for expansion.
    effective_output = min(max_tokens, model_output or max_tokens)
    estimated_input = estimate_input_tokens(system_prompt, user_prompt)
    common = {
        "capability": capability,
        "estimated_input_tokens": estimated_input,
        "effective_output_tokens": effective_output,
    }
    if estimated_input > max_input:
        raise BudgetPolicyError(
            "INPUT_BUDGET_EXCEEDED", input_budget=max_input, **common,
        )
    if model_context is not None and (
        estimated_input + effective_output + _CONTEXT_PROTOCOL_RESERVE_TOKENS
        > model_context
    ):
        raise BudgetPolicyError(
            "CONTEXT_BUDGET_EXCEEDED", model_context_window=model_context,
            protocol_reserve_tokens=_CONTEXT_PROTOCOL_RESERVE_TOKENS, **common,
        )
    return RequestBudget(
        requested_output_tokens=max_tokens,
        max_output_tokens=effective_output,
        max_input_tokens=max_input,
        estimated_input_tokens=estimated_input,
        model_context_window=model_context,
        model_max_output=model_output,
    )
