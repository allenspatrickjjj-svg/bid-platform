"""TASK-026 — Observability / Audit / Cost 测试：AI Trace / Audit Log / 隔离 / 边界。

覆盖：
- trace_ai_call 记录 AI 调用（request_id/trace_id/agent/provider/model/token/cost/latency/failure/result_summary）。
- Provider/Model 通过可注入 resolver 解析（不硬编码）。
- Audit Log 记录人工操作（谁修改 / 谁最终确认）。
- 跨租户拒绝。
- 边界：不实现 TASK-027 Production（Docker/PostgreSQL/Redis/Worker）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import observability as obs
from observability import ObservabilityError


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


# =====================================================================
# AI Trace
# =====================================================================

class TestAITrace:

    def test_trace_records_call(self, db):
        t = _make_tenant(db)
        tr = obs.trace_ai_call(db, t.id, capability="tender_analysis",
                               agent="tender-agent", project_id=None,
                               token_usage=150, cost=0.003, latency_ms=120,
                               result_summary="完成分析")
        assert tr.tenant_id == t.id
        assert tr.request_id.startswith("req_")
        assert tr.trace_id.startswith("trace_")
        assert tr.agent == "tender-agent"
        assert tr.token_usage == 150
        assert tr.latency_ms == 120

    def test_provider_model_via_injectable_resolver(self, db):
        """Provider/Model 通过可注入 resolver 解析，不硬编码。"""
        t = _make_tenant(db)
        tr = obs.trace_ai_call(
            db, t.id, capability="x",
            provider_resolver=lambda: "provider-cfg",
            model_resolver=lambda: "model-cfg")
        assert tr.provider == "provider-cfg"
        assert tr.model == "model-cfg"

    def test_default_provider_simulated_not_hardcoded(self, db):
        t = _make_tenant(db)
        tr = obs.trace_ai_call(db, t.id, capability="x")
        assert tr.provider == "simulated"
        assert tr.model == "simulated"

    def test_failure_sanitized_and_truncated(self, db):
        t = _make_tenant(db)
        tr = obs.trace_ai_call(db, t.id, capability="x", failure="E" * 500)
        assert len(tr.failure) <= 300

    def test_trace_tenant_scoped(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        obs.trace_ai_call(db, ta.id, capability="x")
        obs.trace_ai_call(db, tb.id, capability="x")
        assert len(obs.list_traces(db, ta.id)) == 1
        assert len(obs.list_traces(db, tb.id)) == 1

    def test_get_trace_not_found(self, db):
        t = _make_tenant(db)
        with pytest.raises(ObservabilityError):
            obs.get_trace(db, t.id, "nope")


# =====================================================================
# Audit Log（谁修改 / 谁最终确认）
# =====================================================================

class TestAuditLog:

    def test_record_audit(self, db):
        t = _make_tenant(db)
        a = obs.record_audit(db, t.id, user_id=5, project_id=None,
                             entity_type="result_review", entity_id=3,
                             action="accept", detail="人工确认 AI 结果")
        assert a.tenant_id == t.id
        assert a.action == "accept"
        assert a.entity_id == 3

    def test_audit_traceability(self, db):
        """可追溯：谁 → 项目 → 实体 → 操作（修改/确认）。"""
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "项目A")
        obs.record_audit(db, t.id, user_id=1, project_id=p.id,
                         entity_type="solution", entity_id=10, action="modify")
        obs.record_audit(db, t.id, user_id=2, project_id=p.id,
                         entity_type="result_review", entity_id=3, action="accept")
        audits = obs.list_audits(db, t.id, entity_type="result_review")
        assert len(audits) == 1 and audits[0].action == "accept"
        # 按实体追溯
        rev_audits = obs.list_audits(db, t.id, entity_type="solution", entity_id=10)
        assert len(rev_audits) == 1 and rev_audits[0].action == "modify"


# =====================================================================
# 边界：不实现 TASK-027 Production
# =====================================================================

class TestBoundary:

    def test_no_production_infrastructure(self):
        """【边界】不实现 TASK-027 Production（Docker/PostgreSQL/Redis/Worker）。"""
        assert not hasattr(obs, "postgres")
        assert not hasattr(obs, "redis")
        assert not hasattr(obs, "worker")
        assert not hasattr(obs, "docker")
