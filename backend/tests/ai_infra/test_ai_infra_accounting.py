"""ai_infra — Token 记账（Phase 9 / 覆盖点 5）。

零网络、零 DB：TokenUsage 校验 / estimated_cost / 聚合 / 有界缓冲。
"""
import pytest

from ai_infra import TokenAccounting, TokenUsage


def _usage(**kw) -> TokenUsage:
    base = dict(
        input_tokens=100,
        output_tokens=50,
        provider_id="mock",
        model_id="mock-analysis",
        execution_id="req-1",
        estimated_cost=0.01,
    )
    base.update(kw)
    return TokenUsage(**base)  # type: ignore[arg-type]


def test_token_usage_required_fields_and_total():
    u = _usage()
    assert u.input_tokens == 100
    assert u.output_tokens == 50
    assert u.total_tokens == 150
    assert u.provider_id == "mock"
    assert u.model_id == "mock-analysis"
    assert u.execution_id == "req-1"
    assert u.estimated_cost == 0.01
    assert u.currency == "CNY"


def test_token_usage_rejects_invalid_values():
    with pytest.raises(ValueError):
        _usage(input_tokens=-1)
    with pytest.raises(ValueError):
        _usage(output_tokens=-5)
    with pytest.raises(ValueError):
        _usage(execution_id="")
    with pytest.raises(ValueError):
        _usage(estimated_cost=-0.1)


def test_accounting_record_and_count():
    acc = TokenAccounting()
    assert acc.count() == 0
    acc.record(_usage(execution_id="req-1"))
    acc.record(_usage(execution_id="req-2", model_id="mock-generation"))
    assert acc.count() == 2
    assert [r.execution_id for r in acc.records()] == ["req-1", "req-2"]


def test_accounting_rejects_non_usage():
    acc = TokenAccounting()
    with pytest.raises(TypeError):
        acc.record({"input_tokens": 1})  # type: ignore[arg-type]


def test_accounting_totals_aggregate():
    acc = TokenAccounting()
    acc.record(_usage(input_tokens=100, output_tokens=50, estimated_cost=0.01))
    acc.record(_usage(input_tokens=200, output_tokens=10, estimated_cost=0.02,
                      model_id="mock-generation"))
    totals = acc.totals()
    assert totals["input_tokens"] == 300
    assert totals["output_tokens"] == 60
    assert totals["total_tokens"] == 360
    assert totals["estimated_cost"] == 0.03
    assert totals["records"] == 2


def test_accounting_totals_by_model():
    acc = TokenAccounting()
    acc.record(_usage(execution_id="r1"))
    acc.record(_usage(execution_id="r2"))
    acc.record(_usage(execution_id="r3", model_id="mock-generation"))
    by_model = acc.totals_by_model()
    assert set(by_model) == {"mock-analysis", "mock-generation"}
    assert by_model["mock-analysis"]["records"] == 2
    assert by_model["mock-generation"]["records"] == 1
    assert by_model["mock-analysis"]["total_tokens"] == 300


def test_accounting_bounded_buffer():
    acc = TokenAccounting(max_records=3)
    for i in range(5):
        acc.record(_usage(execution_id=f"req-{i}"))
    assert acc.count() == 3
    assert [r.execution_id for r in acc.records()] == ["req-2", "req-3", "req-4"]


def test_accounting_max_records_must_be_positive():
    with pytest.raises(ValueError):
        TokenAccounting(max_records=0)
