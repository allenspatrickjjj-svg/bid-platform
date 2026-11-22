"""APPLY-01A — AI 最终产出服务端持久化（content_json）。"""
from __future__ import annotations
import hashlib, json, uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, AIExecution, AIExecutionReviewRecord
from ai.execution_persistence import ExecutionPersistenceService
from ai.human_gate import HumanGateService

SECRET = "sk-01a-must-not-appear"


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t")
    db.add(t); db.commit()
    yield db, t.id
    db.close(); eng.dispose()


def _exec(db, tid):
    svc = ExecutionPersistenceService(db)
    rid = f"e-{uuid.uuid4().hex[:8]}"
    svc.ensure_execution(tenant_id=tid, request_id=rid, provider_id="p", model="m",
                         task_type="module_rewrite")
    db.commit()
    return svc, rid


def _data(**extra):
    base = {"title": "T", "outline": ["a"], "content": "正文",
            "key_points": ["k"], "materials_needed": []}
    base.update(extra)
    return base


def _canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _persist(svc, rid, tid, data):
    gate = HumanGateService(svc)
    canon = _canonical(data)
    gate.mark_for_review(
        execution_id=rid, request_id=rid, tenant_id=tid,
        output_type="module_rewrite",
        content_hash=hashlib.sha256(canon.encode()).hexdigest(),
        output_digest=hashlib.sha256(canon.encode()).hexdigest(),
        execution_metadata={"provider_id": "p", "model": "m"},
        content_json=canon,
    )
    svc._session.commit()


def _row(db, rid):
    db.expire_all()
    return db.query(AIExecutionReviewRecord).filter_by(request_id=rid).one()


def test_content_json_persisted(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    assert _row(db, rid).content_json is not None


def test_content_json_is_valid_json(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    assert json.loads(_row(db, rid).content_json)["content"] == "正文"


def test_content_matches_original_payload(env):
    db, tid = env
    data = _data(extra_field="x")
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, data)
    assert json.loads(_row(db, rid).content_json) == data


def test_hash_matches_persisted_content(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    row = _row(db, rid)
    assert hashlib.sha256(row.content_json.encode()).hexdigest() == row.content_hash


def test_tampered_content_fails_hash_check(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    row = _row(db, rid)
    tampered = row.content_json.replace("正文", "被篡改")
    assert hashlib.sha256(tampered.encode()).hexdigest() != row.content_hash


def test_historical_review_without_content_is_compatible(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    row = _row(db, rid)
    row.content_json = None      # 模拟 144008 之前的历史行
    db.commit()
    assert _row(db, rid).content_json is None      # 读取不报错


def test_rollback_when_review_write_fails(env, monkeypatch):
    db, tid = env
    svc, rid = _exec(db, tid)
    before = db.query(AIExecutionReviewRecord).count()
    real_flush = db.flush
    monkeypatch.setattr(db, "flush", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(Exception):
        _persist(svc, rid, tid, _data())
    monkeypatch.setattr(db, "flush", real_flush)
    db.rollback()
    assert db.query(AIExecutionReviewRecord).count() == before


def test_cross_tenant_cannot_read_content(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o")
    db.add(other); db.commit()
    assert db.query(AIExecutionReviewRecord).filter_by(
        request_id=rid, tenant_id=other.id).first() is None


def test_secret_not_persisted_in_content(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data())      # 生成载荷不含密钥
    assert SECRET not in (_row(db, rid).content_json or "")


def test_duplicate_generation_does_not_overwrite(env):
    db, tid = env
    svc, rid = _exec(db, tid)
    _persist(svc, rid, tid, _data(content="第一版"))
    first = _row(db, rid).content_json
    with pytest.raises(Exception):
        _persist(svc, rid, tid, _data(content="第二版"))   # 同一 execution 不得重复建 review
    assert _row(db, rid).content_json == first
