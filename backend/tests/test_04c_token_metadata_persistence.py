"""04C — Token 元数据持久化回归。

锁死：缺失/None 不得写入 NULL（列 NOT NULL），0 与正整数必须原样保存。
"""
from __future__ import annotations
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import AIExecution, Tenant
from ai.execution_persistence import (ExecutionPersistenceService, ExecutionStatus)
from ai.human_gate import HumanGateService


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


def _mk_exec(db, tid):
    svc = ExecutionPersistenceService(db)
    rid = f"e-{uuid.uuid4().hex[:8]}"
    svc.ensure_execution(tenant_id=tid, request_id=rid, provider_id="p", model="m",
                         task_type="module_rewrite")
    db.commit()
    return svc, rid


def _row(db, rid):
    db.expire_all()
    return db.query(AIExecution).filter_by(request_id=rid).one()


def _review(svc, rid, tid, meta):
    gate = HumanGateService(svc)
    gate.mark_for_review(execution_id=rid, request_id=rid, tenant_id=tid,
                         output_type="module_rewrite", content_hash="h" * 64,
                         output_digest="h" * 64, execution_metadata=meta)
    svc._session.commit()


def test_missing_tokens_persist_zero_not_null(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m"})
    r = _row(db, rid)
    assert r.total_input_tokens is not None
    assert r.total_output_tokens is not None
    assert r.total_tokens is not None
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (0, 0, 0)


def test_explicit_none_tokens_persist_zero(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": None, "output_tokens": None, "total_tokens": None})
    r = _row(db, rid)
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (0, 0, 0)


def test_zero_tokens_are_recorded_as_zero(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
    r = _row(db, rid)
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (0, 0, 0)


def test_positive_tokens_recorded(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": 123, "output_tokens": 456, "total_tokens": 579})
    r = _row(db, rid)
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (123, 456, 579)


def test_missing_tokens_do_not_overwrite_existing_values(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": 100, "output_tokens": 200, "total_tokens": 300})
    svc.complete_execution(rid, ExecutionStatus.WAITING_HUMAN,
                           execution_metadata={"provider_id": "p", "model": "m"})
    db.commit()
    r = _row(db, rid)
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (100, 200, 300)


def test_explicit_none_does_not_overwrite_existing_values(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": 100, "output_tokens": 200, "total_tokens": 300})
    svc.complete_execution(rid, ExecutionStatus.WAITING_HUMAN,
                           execution_metadata={"provider_id": "p", "model": "m",
                                               "input_tokens": None, "output_tokens": None,
                                               "total_tokens": None})
    db.commit()
    r = _row(db, rid)
    assert (r.total_input_tokens, r.total_output_tokens, r.total_tokens) == (100, 200, 300)


def test_retry_reset_uses_zero_not_null(env):
    db, tid = env
    svc, rid = _mk_exec(db, tid)
    _review(svc, rid, tid, {"provider_id": "p", "model": "m",
                            "input_tokens": 50, "output_tokens": 60, "total_tokens": 110})
    svc.complete_execution(rid, ExecutionStatus.FAILED, error_code="X", error="boom")
    db.commit()
    # 重试重置路径：ensure_execution 对已存在行重置计数
    svc.ensure_execution(tenant_id=tid, request_id=rid, provider_id="p", model="m",
                         task_type="module_rewrite")
    db.commit()
    r = _row(db, rid)
    assert r.total_input_tokens is not None
    assert r.total_output_tokens is not None
    assert r.total_tokens is not None
