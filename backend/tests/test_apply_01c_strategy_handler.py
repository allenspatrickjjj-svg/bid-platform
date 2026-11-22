"""APPLY-01C — strategy_suggest Handler：目标绑定、版本、事务。"""
from __future__ import annotations
import json, uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, LegacyUserMembership, Project, ScoreItem,
                    AIExecutionReviewRecord, AIExecutionEvent, AuditLog)
from auth import hash_password
from ai.execution_persistence import ExecutionPersistenceService
from ai.human_gate import HumanGateService
import ai.apply_service as apply_service
import ai.handlers.strategy_handler  # noqa: F401  注册 strategy_suggest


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
    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d")
    db.add(p); db.flush()
    item = ScoreItem(tenant_id=t.id, project_id=p.id, category="技术", name="方案",
                     requirement="r", max_score=10, target_score=8, current_score=5,
                     strategy=None, version=0)
    db.add(item); db.commit()
    yield db, t.id, u, p.id, item.id
    db.close(); eng.dispose()


def _envelope(item_id, project_id, version, strategy="新策略"):
    return {"_target": {"type": "score_item", "id": item_id,
                        "project_id": project_id, "version": version},
            "result": {"strategy": strategy, "actions": [], "evidence": [], "risk": ""}}


def _review(db, tid, payload):
    svc = ExecutionPersistenceService(db)
    rid = f"e-{uuid.uuid4().hex[:8]}"
    svc.ensure_execution(tenant_id=tid, request_id=rid, provider_id="p", model="m",
                         task_type="strategy_suggest")
    db.commit()
    canon = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    import hashlib
    HumanGateService(svc).mark_for_review(
        execution_id=rid, request_id=rid, tenant_id=tid, output_type="strategy_suggest",
        content_hash=hashlib.sha256(canon.encode()).hexdigest(),
        output_digest=hashlib.sha256(canon.encode()).hexdigest(),
        execution_metadata={"provider_id": "p", "model": "m"},
        content_json=canon)
    db.commit()
    row = db.query(AIExecutionReviewRecord).filter_by(request_id=rid).one()
    row.state = "APPROVED"; db.commit()
    return svc, rid


def _item(db, item_id):
    db.expire_all()
    return db.query(ScoreItem).filter_by(id=item_id).one()


def test_handler_registered():
    assert "strategy_suggest" in apply_service.registered_types()


def test_normal_write_and_version_bump(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    apply_service.apply_review(svc, tid, u, rid)
    row = _item(db, iid)
    assert row.strategy == "新策略"
    assert row.version == 1


def test_missing_envelope_not_supported(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, {"result": {"strategy": "x"}})   # 历史格式
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "APPLY_NOT_SUPPORTED"
    assert _item(db, iid).strategy is None


def test_cross_project_target_rejected(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid + 999, 0))
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "TARGET_PROJECT_MISMATCH"
    assert _item(db, iid).strategy is None


def test_cross_tenant_target_rejected(env):
    db, tid, u, pid, iid = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    with pytest.raises(Exception):
        apply_service.apply_review(svc, other.id, u, rid)
    assert _item(db, iid).strategy is None


def test_invalid_strategy_rejected(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0, strategy="   "))
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "INVALID_CONTENT"
    assert _item(db, iid).strategy is None


def test_version_conflict(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    row = _item(db, iid); row.version = 3; db.commit()      # 生成后被人改过
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "VERSION_CONFLICT"
    assert _item(db, iid).strategy is None


def test_duplicate_apply(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    apply_service.apply_review(svc, tid, u, rid)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "ALREADY_APPLIED"
    assert _item(db, iid).version == 1


def test_handler_exception_rolls_back(env, monkeypatch):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    import ai.handlers.strategy_handler as h
    def boom(db_, review, payload, context):
        raise RuntimeError("write failed")
    monkeypatch.setitem(apply_service.APPLY_HANDLERS, "strategy_suggest", boom)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "APPLY_FAILED"
    row = _item(db, iid)
    assert row.strategy is None and row.version == 0


def test_event_and_audit_once(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    before_audit = db.query(AuditLog).filter_by(entity_type="ai_review", action="apply").count()
    apply_service.apply_review(svc, tid, u, rid)
    db.expire_all()
    types = [e.event_type for e in db.query(AIExecutionEvent).filter_by(execution_id=rid).all()]
    assert types.count("HUMAN_APPLIED") == 1
    assert db.query(AuditLog).filter_by(entity_type="ai_review", action="apply").count() == before_audit + 1


def test_second_review_same_item_conflicts(env):
    db, tid, u, pid, iid = env
    svc1, rid1 = _review(db, tid, _envelope(iid, pid, 0))
    svc2, rid2 = _review(db, tid, _envelope(iid, pid, 0))   # 同一版本的两个 review
    apply_service.apply_review(svc1, tid, u, rid1)
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc2, tid, u, rid2)
    assert ei.value.code == "VERSION_CONFLICT"
    assert _item(db, iid).strategy == "新策略"      # 未被第二个静默覆盖


def test_target_row_deleted(env):
    db, tid, u, pid, iid = env
    svc, rid = _review(db, tid, _envelope(iid, pid, 0))
    db.query(ScoreItem).filter_by(id=iid).delete(); db.commit()
    with pytest.raises(apply_service.ApplyError) as ei:
        apply_service.apply_review(svc, tid, u, rid)
    assert ei.value.code == "TARGET_NOT_FOUND"
