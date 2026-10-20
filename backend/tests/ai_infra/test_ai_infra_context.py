"""ai_infra — Execution Context 隔离（Phase 9 / 覆盖点 4）。

零网络、零 DB：tenant 强制 / 字段校验 / 脱敏视图。
"""
import pytest

from ai_infra import AIExecutionContext
from ai_infra.context import ExecutionContextError


def test_tenant_id_mandatory():
    with pytest.raises(ExecutionContextError) as exc:
        AIExecutionContext(tenant_id="  ", task_type="bid_analysis", request_id="r1")
    assert "tenant_id" in str(exc.value)


def test_task_type_mandatory():
    with pytest.raises(ExecutionContextError):
        AIExecutionContext(tenant_id="t1", task_type="", request_id="r1")


def test_request_id_mandatory():
    with pytest.raises(ExecutionContextError):
        AIExecutionContext(tenant_id="t1", task_type="bid_analysis", request_id="")


def test_trace_id_defaults_to_request_id():
    ctx = AIExecutionContext(
        tenant_id="t1", task_type="bid_analysis", request_id="req-42")
    assert ctx.trace_id == "req-42"


def test_trace_id_can_be_overridden():
    ctx = AIExecutionContext(
        tenant_id="t1", task_type="bid_analysis", request_id="req-42",
        trace_id="trace-99")
    assert ctx.trace_id == "trace-99"


def test_context_is_frozen():
    ctx = AIExecutionContext(
        tenant_id="t1", task_type="bid_analysis", request_id="r1")
    with pytest.raises(Exception):
        ctx.tenant_id = "t2"  # type: ignore[misc]


def test_to_dict_is_redacted():
    ctx = AIExecutionContext(
        tenant_id="t1", task_type="bid_analysis", request_id="r1",
        user_id="u1", metadata={"note": "some prompt text"})
    view = ctx.to_dict()
    assert view == {
        "tenant_id": "t1",
        "user_id": "u1",
        "task_type": "bid_analysis",
        "request_id": "r1",
        "trace_id": "r1",
        "source": "business",
    }
    # 脱敏保证：metadata / prompt 内容绝不进入日志视图
    assert "note" not in view
    assert "prompt" not in str(view)


def test_distinct_tenants_produce_distinct_contexts():
    a = AIExecutionContext(tenant_id="t1", task_type="bid_analysis", request_id="r")
    b = AIExecutionContext(tenant_id="t2", task_type="bid_analysis", request_id="r")
    assert a.tenant_id != b.tenant_id
    assert a.to_dict()["tenant_id"] == "t1"
    assert b.to_dict()["tenant_id"] == "t2"
