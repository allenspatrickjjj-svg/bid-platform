"""V1.0-03-F — Observability 接入测试：埋点 / execution_mode / secret 保护 / tenant scope。

覆盖：
- observed_generate 记录 AITrace（trace_id/request_id/provider/model/latency/token）。
- execution_mode=real（成功）/ simulated（失败）严格区分，不伪造。
- 不记录 api_key/Authorization/完整敏感 prompt/response。
- get_trace 必须 tenant_id + trace_id（禁止跨租户读取）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import observability as obs
import ai_observability as aio
from models import AITrace


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


class FakeAI:
    """Fake AIService（记录调用，可配置成败）。"""

    class _Decision:
        provider_id = "test-provider"
        model_id = "test-model"

    class _Router:
        def route(self, req):
            return FakeAI._Decision()

    def __init__(self, fail=False):
        self.fail = fail
        self.router = self._Router()

    def generate(self, capability, **kwargs):
        if self.fail:
            raise RuntimeError("upstream failed")
        return {"ok": True, "capability": capability}


# =====================================================================
# 埋点
# =====================================================================

class TestObservedGenerate:

    def test_success_records_trace(self, db):
        t = _make_tenant(db)
        svc = FakeAI(fail=False)
        out = aio.observed_generate(db, t.id, svc, "tender_analysis",
                                    agent="agent-a", user_prompt="分析")
        assert out["ok"] is True
        traces = db.query(AITrace).filter(AITrace.tenant_id == t.id).all()
        assert len(traces) == 1
        tr = traces[0]
        assert tr.trace_id.startswith("trace_")
        assert tr.request_id.startswith("req_")
        assert tr.provider == "test-provider"
        assert tr.model == "test-model"
        assert tr.execution_mode == "real"   # 成功 = real
        assert tr.latency_ms >= 0

    def test_failure_records_simulated(self, db):
        t = _make_tenant(db)
        svc = FakeAI(fail=True)
        with pytest.raises(RuntimeError):
            aio.observed_generate(db, t.id, svc, "tender_analysis")
        tr = db.query(AITrace).filter(AITrace.tenant_id == t.id).first()
        assert tr is not None
        assert tr.execution_mode == "simulated"  # 失败不伪造 real
        assert "upstream failed" in tr.failure

    def test_no_secret_leak_in_trace(self, db):
        t = _make_tenant(db)
        svc = FakeAI(fail=False)
        aio.observed_generate(db, t.id, svc, "tender_analysis",
                              user_prompt="含敏感 api_key=sk-secret-123 的 prompt")
        tr = db.query(AITrace).filter(AITrace.tenant_id == t.id).first()
        # trace 不记录 api_key / secret / 完整 prompt
        assert "sk-secret" not in (tr.result_summary or "")
        assert "api_key" not in (tr.failure or "")


# =====================================================================
# get_trace tenant scope
# =====================================================================

class TestGetTraceTenantScope:

    def test_get_trace_requires_tenant(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        svc = FakeAI(fail=False)
        aio.observed_generate(db, ta.id, svc, "tender_analysis")
        tr = db.query(AITrace).filter(AITrace.tenant_id == ta.id).first()
        # 正确租户可读
        got = obs.get_trace(db, ta.id, tr.trace_id)
        assert got.trace_id == tr.trace_id
        # 跨租户读取 → 拒绝（ObservabilityError）
        with pytest.raises(obs.ObservabilityError):
            obs.get_trace(db, tb.id, tr.trace_id)
