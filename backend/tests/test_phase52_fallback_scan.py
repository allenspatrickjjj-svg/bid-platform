"""Phase 52 — D-01 兜底候选扫描（用户裁定：10 分钟 / 仅标记 / lease 未过期不可接手）。

覆盖：
- `classify` 四类判定（未领取超时 / lease 过期 / lease 有效 → 不候选 / 平台自有或终态 → 不候选）；
- 扫描端点只产出候选 + 写 `fallback_scan` 审计，**不改状态、不执行**；
- 平台接管：lease 过期 → 允许（记 `fallback_takeover`）；lease 有效 → 409。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import platform_fallback as fb
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import (AITaskPackage, AIJob, AuditLog, ExternalDispatch,
                    ExternalExecutionAttempt)
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


class _Row:
    """轻量替身：只带 classify 需要的字段。"""

    def __init__(self, status="READY", kind="external", created_at=None,
                 lease_expires_at=None):
        self.status = status
        self.executor_kind = kind
        self.created_at = created_at
        self.lease_expires_at = lease_expires_at


NOW = datetime(2026, 10, 26, 12, 0, 0)


class TestClassify:

    def test_unclaimed_under_threshold_is_not_candidate(self):
        row = _Row(status="DISPATCHED", created_at=(NOW - timedelta(minutes=9)).isoformat())
        assert fb.classify(row, NOW) is None

    def test_unclaimed_over_threshold_is_candidate(self):
        row = _Row(status="DISPATCHED", created_at=(NOW - timedelta(minutes=11)).isoformat())
        v = fb.classify(row, NOW)
        assert v and v["reason"] == fb.REASON_UNCLAIMED

    def test_active_lease_blocks_takeover_even_if_old(self):
        row = _Row(status="RUNNING", created_at=(NOW - timedelta(hours=5)).isoformat(),
                   lease_expires_at=(NOW + timedelta(minutes=3)).isoformat())
        assert fb.classify(row, NOW) is None, "lease 未过期一律不可接手"

    def test_expired_lease_is_candidate(self):
        row = _Row(status="RUNNING", lease_expires_at=(NOW - timedelta(minutes=1)).isoformat())
        v = fb.classify(row, NOW)
        assert v and v["reason"] == fb.REASON_LEASE_EXPIRED

    def test_platform_owned_and_terminal_states_are_not_candidates(self):
        assert fb.classify(_Row(status="SUBMITTED", kind="platform"), NOW) is None
        assert fb.classify(_Row(status="FAILED"), NOW) is None
        assert fb.classify(_Row(status="CANCELLED"), NOW) is None


def _setup(c, db, monkeypatch, code="p52"):
    tok = bootstrap_platform_admin(c, monkeypatch)
    tid = create_tenant(c, tok, code, f"租户{code}")
    bootstrap_orphan_governor(c, tok, tid, user_id_by_username("admin"))
    pkg = AITaskPackage(tenant_id=tid, task_id=f"task-{code}", agent="bid_analysis",
                        objective="o", input_json=json.dumps(
                            {"task_type": "analysis.suggest", "capability": "strategy_suggest"}))
    db.add(pkg)
    db.commit()
    job = AIJob(tenant_id=tid, job_type="analysis.suggest", capability="strategy_suggest",
                status="pending", input_json="{}", idempotency_key=f"k-{code}")
    db.add(job)
    db.commit()
    dispatch = ExternalDispatch(tenant_id=tid, task_id=pkg.task_id, status="READY",
                                requested_by="admin")
    db.add(dispatch)
    db.commit()
    return tok, tid, job, dispatch


class TestFallbackScan:

    def test_scan_marks_without_executing(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch = _setup(c, db, monkeypatch, "p52a")
        old = (datetime.now() - timedelta(minutes=30)).isoformat()
        attempt = ExternalExecutionAttempt(
            tenant_id=tid, dispatch_id=dispatch.id, attempt_no=1,
            idempotency_key="k1", status="DISPATCHED", created_at=old)
        db.add(attempt)
        db.commit()

        r = c.post("/api/external-dispatch/fallback-scan",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["timeout_minutes"] == 10
        assert body["requires_human_trigger"] is True
        assert body["count"] == 1 and body["candidates"][0]["reason"] == "unclaimed_timeout"

        db.expire_all()
        at = db.query(ExternalExecutionAttempt).filter_by(id=attempt.id).first()
        assert at.status == "DISPATCHED", "扫描不得改变状态"
        assert db.query(AuditLog).filter_by(
            tenant_id=tid, action="fallback_scan").count() == 1

    def test_active_lease_not_listed(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch = _setup(c, db, monkeypatch, "p52b")
        attempt = ExternalExecutionAttempt(
            tenant_id=tid, dispatch_id=dispatch.id, attempt_no=1,
            idempotency_key="k2", status="RUNNING", executor="workbuddy",
            created_at=(datetime.now() - timedelta(hours=2)).isoformat(),
            lease_expires_at=(datetime.now() + timedelta(minutes=5)).isoformat())
        db.add(attempt)
        db.commit()
        r = c.post("/api/external-dispatch/fallback-scan",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0

    def test_non_human_scan_is_forbidden(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch = _setup(c, db, monkeypatch, "p52c")
        from fastapi import HTTPException
        from routers.external_dispatch import fallback_scan
        with pytest.raises(HTTPException) as exc:
            fallback_scan({"tenant_id": tid}, db, None)
        assert exc.value.status_code == 403


class TestTakeoverGuard:

    def _patch_service(self, monkeypatch, tid):
        import platform_executor
        import ai.service as ai_service_mod

        class Fake:
            def is_available(self, cap):
                return True

            def generate(self, cap, **kw):
                return {"summary": "接管执行结果", "advisory": True}

        monkeypatch.setattr(ai_service_mod, "get_service", lambda: Fake(), raising=False)
        return platform_executor

    def test_expired_lease_allows_takeover_and_is_audited(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch = _setup(c, db, monkeypatch, "p52d")
        pkg = db.query(AITaskPackage).filter_by(task_id=dispatch.task_id).first()
        pkg.input_json = json.dumps({"task_type": "analysis.suggest",
                                     "capability": "strategy_suggest", "job_id": job.id})
        db.commit()
        attempt = ExternalExecutionAttempt(
            tenant_id=tid, dispatch_id=dispatch.id, attempt_no=1,
            idempotency_key="k3", status="RUNNING", executor="workbuddy",
            lease_expires_at=(datetime.now() - timedelta(minutes=2)).isoformat())
        db.add(attempt)
        db.commit()
        self._patch_service(monkeypatch, tid)

        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 200, r.text
        db.expire_all()
        at = db.query(ExternalExecutionAttempt).filter_by(id=attempt.id).first()
        assert at.executor_kind == "platform" and at.status == "SUBMITTED"
        actions = [a.action for a in db.query(AuditLog).filter_by(
            tenant_id=tid, entity_type="external_attempt").all()]
        assert "fallback_takeover" in actions
        internal = [a for a in db.query(AuditLog).filter_by(
            tenant_id=tid, entity_type="external_attempt",
            action="execute_internal").all()]
        assert any("takeover=True" in (a.detail or "") for a in internal)

    def test_active_lease_blocks_execute_platform(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch = _setup(c, db, monkeypatch, "p52e")
        attempt = ExternalExecutionAttempt(
            tenant_id=tid, dispatch_id=dispatch.id, attempt_no=1,
            idempotency_key="k4", status="RUNNING", executor="workbuddy",
            lease_expires_at=(datetime.now() + timedelta(minutes=8)).isoformat())
        db.add(attempt)
        db.commit()
        self._patch_service(monkeypatch, tid)
        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 409, r.text
        assert "lease" in r.text
