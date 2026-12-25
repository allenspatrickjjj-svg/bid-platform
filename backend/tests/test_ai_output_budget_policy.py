"""C-5.15 — deterministic local request budget policy; no Provider calls."""
from __future__ import annotations

import pytest

from ai.budget_policy import (
    BudgetPolicyError,
    estimate_input_tokens,
    resolve_request_budget,
)
from ai.entities import Model


def _model(context_window=None, max_output=None) -> Model:
    return Model(
        model_id="offline-budget-model", provider_id="offline",
        display_name="Offline budget model", context_window=context_window,
        max_output=max_output,
    )


def test_rewrite_preserves_existing_3000_output_and_separates_input_limit():
    budget = resolve_request_budget(
        "module_rewrite", system_prompt="system", user_prompt="user",
        max_tokens=3000, model=_model(),
    )
    assert budget.max_output_tokens == 3000
    assert budget.max_input_tokens == 8192
    assert budget.model_context_window is None
    assert budget.model_max_output is None
    assert budget.input_tokens_is_estimate is True


def test_strategy_preserves_existing_1200_output_limit():
    budget = resolve_request_budget(
        "strategy_suggest", system_prompt="system", user_prompt="user",
        max_tokens=1200, model=_model(),
    )
    assert (budget.max_input_tokens, budget.max_output_tokens) == (4096, 1200)


def test_estimator_is_deterministic_conservative_and_never_provider_usage():
    empty = estimate_input_tokens("", "")
    baseline = estimate_input_tokens("abcd", "efgh")
    longer = estimate_input_tokens("abcd" * 20, "efgh")
    chinese = estimate_input_tokens("中文" * 100, "")
    assert empty == 8
    assert baseline == 10
    assert longer > baseline
    assert chinese > baseline


@pytest.mark.parametrize("max_tokens", [0, -1, 3001])
def test_output_policy_rejects_missing_positive_or_excessive_budget(max_tokens):
    with pytest.raises(BudgetPolicyError) as caught:
        resolve_request_budget(
            "module_rewrite", system_prompt="s", user_prompt="u",
            max_tokens=max_tokens, model=_model(),
        )
    assert caught.value.failure_stage == "OUTPUT_BUDGET_EXCEEDED"


def test_output_limit_may_be_clamped_down_by_declared_model_limit():
    budget = resolve_request_budget(
        "module_rewrite", system_prompt="s", user_prompt="u",
        max_tokens=3000, model=_model(max_output=2048),
    )
    assert budget.requested_output_tokens == 3000
    assert budget.max_output_tokens == 2048
    assert budget.model_max_output == 2048


def test_declared_context_requires_input_output_and_protocol_reserve():
    model = _model(context_window=4000, max_output=8192)
    with pytest.raises(BudgetPolicyError) as caught:
        resolve_request_budget(
            "module_rewrite", system_prompt="s" * 3600, user_prompt="u" * 3600,
            max_tokens=3000, model=model,
        )
    assert caught.value.failure_stage == "CONTEXT_BUDGET_EXCEEDED"


def test_unknown_model_limits_do_not_expand_or_invent_context_capacity():
    budget = resolve_request_budget(
        "module_rewrite", system_prompt="s", user_prompt="u",
        max_tokens=3000, model=_model(),
    )
    assert budget.model_context_window is None
    assert budget.model_max_output is None
    assert budget.max_output_tokens == 3000


def test_input_limit_boundary_is_inclusive_and_change_sensitive():
    system = "s" * 16000
    user = "u" * 16000
    allowed = resolve_request_budget(
        "module_rewrite", system_prompt=system, user_prompt=user,
        max_tokens=3000, model=_model(),
    )
    assert allowed.estimated_input_tokens == 8008
    with pytest.raises(BudgetPolicyError) as caught:
        resolve_request_budget(
            "module_rewrite", system_prompt=system, user_prompt=user + "u" * 800,
            max_tokens=3000, model=_model(),
        )
    assert caught.value.failure_stage == "INPUT_BUDGET_EXCEEDED"


def test_invalid_model_limits_fail_closed_instead_of_expanding_budget():
    with pytest.raises(BudgetPolicyError):
        resolve_request_budget(
            "module_rewrite", system_prompt="s", user_prompt="u",
            max_tokens=3000, model=_model(context_window=1),
        )
