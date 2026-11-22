"""APPLY-01B — Review Apply 框架（身份/状态机/并发/事务）。"""
from __future__ import annotations
import json, uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, User, LegacyUserMembership, AIExecutionReviewRecord, AIExecutionEvent, AuditLog
from auth import hash_password
from ai.execution_persistence import ExecutionPersistenceService
from ai.human_gate import HumanGateService
import ai.apply_service as apply_service


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t")
    db.add(t); db.flush()
    u = User(username="rev", name="rev", role="manager", password_hash=hash_password("x"))
    db.add(u); db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    yield db, t.id, u
    db.close(); eng.dispose()


def _approved(db, tid, state="APPROVED", payload=None, output_type="module_rewrite"):
    svc = ExecutionPersistenceService(db)
    rid = f"e-{uuid.uuid4().hex[:8]}"
    svc.ensure_execution(tenant_id=tid, request_id=rid, provider_id="p", model="m",
                         task_type=output_type)
    db.commit()
    HumanGateService(svc).mark_for_review(
        execution_id=rid, request_id=rid, tenant_id=tid, output_type=output_type,
        content_hash="h" * 64, output_digest="h" * 64,
        execution_metadata={"provider_id": "p", "model": "m"},
        content_json=json.dumps(payload or {"content": "x"}),
    )
    db.commit()
    row = db.query(AIExecutionReviewRecord).filter_by(request_id=rid).one()
    row.state = state
    db.commit()
    return svc, rid


def _snapshot(db, rid):
    db.expire_all()
    r = db.query(AIExecutionReviewRecord).filter_by(request_id=rid).one()
    return {"state": r.state, "version": r.version, "applied_at": r.applied_at,
            "events": db.query(AIExecutionEvent).filter_by(execution_id=rid).count(),
            "audit": db.query(AuditLog).filter_by(entity_type="ai_review").count()}


@pytest.fixture()
def handler():
    calls = {"n": 0}

    @apply_service.register_handler("module_rewrite")
    def _h(db, review, payload, context):
        calls["n"] += 1
        return {"wrote": True, "payload": payload}

    yield calls
    apply_service.APPLY_HANDLERS.pop("module_rewrite", None)


def test_apply_after_approval(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid)
    res = apply_service.apply_review(svc, tid, u, rid)
    assert res["review_state"] == "APPLIED"
    assert _snapshot(db, rid)["state"] == "APPLIED"
    assert handler["n"] == 1


def test_apply_waiting_human_rejected(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid, state="WAITING_HUMAN")
    before = _snapshot(db, rid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "INVALID_STATE"
    assert _snapshot(db, rid) == before


def test_apply_rejected_state(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid, state="REJECTED")
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "INVALID_STATE"


def test_duplicate_apply(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid)
    apply_service.apply_review(svc, tid, u, rid)
    before = _snapshot(db, rid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "ALREADY_APPLIED"
    assert _snapshot(db, rid) == before
    assert handler["n"] == 1


def test_unauthenticated_user_rejected(env, handler):
    db, tid, _ = env
    svc, rid = _approved(db, tid)
    with pytest.raises(Exception):
        apply_service.apply_review(svc, tid, None, rid)


def test_user_without_permission_rejected(env, handler):
    db, tid, _ = env
    db2 = db
    m = User(username="m", name="m", role="member", password_hash=hash_password("x"))
    db2.add(m); db2.flush()
    db2.add(LegacyUserMembership(user_id=m.id, tenant_id=tid, role_code="member")); db2.commit()
    svc, rid = _approved(db, tid)
    with pytest.raises(Exception):
        apply_service.apply_review(svc, tid, m, rid)


def test_cross_tenant_rejected(env, handler):
    db, tid, u = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o")
    db.add(other); db.commit()
    svc, rid = _approved(db, tid)
    before = _snapshot(db, rid)
    with pytest.raises(Exception):
        apply_service.apply_review(svc, other.id, u, rid)
    assert _snapshot(db, rid) == before


def test_forged_user_object_rejected(env, handler):
    db, tid, _ = env
    fake = User(username="ghost", name="ghost", role="admin", password_hash="x")
    fake.id = 999999
    svc, rid = _approved(db, tid)
    with pytest.raises(Exception):
        apply_service.apply_review(svc, tid, fake, rid)


def test_version_conflict(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid, expected_version=99)
    assert ei.value.code == "VERSION_CONFLICT"


def test_missing_handler_reports_not_supported(env):
    db, tid, u = env
    svc, rid = _approved(db, tid, output_type="strategy_suggest")
    before = _snapshot(db, rid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "APPLY_NOT_SUPPORTED"
    assert _snapshot(db, rid) == before      # 不得假装成功


def test_handler_failure_rolls_back(env):
    db, tid, u = env

    @apply_service.register_handler("module_rewrite")
    def _boom(db_, review, payload, context):
        raise RuntimeError("business write failed")

    svc, rid = _approved(db, tid)
    before = _snapshot(db, rid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "APPLY_FAILED"
    assert _snapshot(db, rid) == before
    apply_service.APPLY_HANDLERS.pop("module_rewrite", None)


def test_event_and_audit_written_once(env, handler):
    db, tid, u = env
    svc, rid = _approved(db, tid)
    before = _snapshot(db, rid)
    apply_service.apply_review(svc, tid, u, rid)
    after = _snapshot(db, rid)
    # apply 产生两类事件：HUMAN_APPLIED + EXECUTION_COMPLETED
    db.expire_all()
    types = [e.event_type for e in
             db.query(AIExecutionEvent).filter_by(execution_id=rid).all()]
    assert types.count("HUMAN_APPLIED") == 1
    assert types.count("EXECUTION_COMPLETED") == 1
    assert after["events"] == before["events"] + 2
    assert after["audit"] == before["audit"] + 1
    assert after["applied_at"] is not None
