"""C-5.7 — Human Gate 状态与审计的事务原子性契约。

全部用例使用 pytest 隔离的内存 SQLite 或临时文件 SQLite，绝不访问开发库。
SQLite 不能证明 PostgreSQL FOR UPDATE 行锁；并发用例只验证本数据库上两个独立
Session 竞争时仅产生一个终态转换，PG 行锁仍需独立集成证据。
"""
from __future__ import annotations

import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from agent_runtime.batch_gate import BatchHumanGate
from agent_runtime.gate import HumanGate
from agent_runtime.models import AgentDefinition, AgentTask
from audit_ops import audit_write
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from legacy_tenant_access import LegacyTenantDenied, bind_tenant
from models import AuditLog, LegacyUserMembership, Tenant, User


@pytest.fixture()
def db_session():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    factory = sessionmaker(bind=tmp_engine)
    db = factory()
    tenant = Tenant(code=f"atomic-{uuid.uuid4().hex[:8]}", name="原子性隔离租户")
    db.add(tenant)
    db.commit()
    # 预建真实审批人：manager 角色走 legacy 回退，满足 agent.review
    _pre = User(username=f"authenticated-reviewer-{tenant.id}",
                name="authenticated-reviewer", role="manager",
                title="原子性契约", password_hash=hash_password("123456"))
    db.add(_pre); db.flush()
    db.add(LegacyUserMembership(user=_pre, tenant_id=tenant.id, role_code="member"))
    db.commit()
    _ACTORS[tenant.id] = _pre.id
    yield db, tenant.id
    db.close()
    tmp_engine.dispose()


def _make_task(db, tenant_id: int) -> int:
    definition = AgentDefinition(
        tenant_id=tenant_id, name=f"atomic_{uuid.uuid4().hex[:10]}"
    )
    db.add(definition)
    task = AgentTask(
        tenant_id=tenant_id,
        agent=definition,
        status="WAITING_HUMAN",
        output_summary="AI_GENERATED: 原子性契约",
        request_id=str(uuid.uuid4()),
    )
    db.add(task)
    db.commit()
    return task.id


_ACTORS = {}


def _actor_user(db, tenant_id: int):
    """真实 manager 用户（legacy 回退可过 agent.review），替代旧 actor 字符串。"""
    return db.get(User, _ACTORS[tenant_id])


def test_atomic_update_exception_cannot_bypass_tenant_guard(db_session):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    foreign_tenant = Tenant(code="atomic_update_foreign", name="条件更新隔离")
    db.add(foreign_tenant)
    db.commit()
    bind_tenant(db, tenant_id)

    statements = [
        update(AgentTask).where(AgentTask.id == task_id).values(status="APPROVED"),
        update(AgentTask).where(
            AgentTask.id == task_id, AgentTask.tenant_id == foreign_tenant.id
        ).values(status="APPROVED"),
        update(AgentTask).where(
            AgentTask.id == task_id, AgentTask.tenant_id == tenant_id
        ).values(tenant_id=foreign_tenant.id),
        update(AgentTask).where(
            AgentTask.id == task_id,
            AgentTask.tenant_id == tenant_id,
            AgentTask.status == "WAITING_HUMAN",
        ).values(status="APPROVED"),
        update(AgentTask).where(
            AgentTask.tenant_id == tenant_id,
            AgentTask.status == "WAITING_HUMAN",
        ).values(status="APPROVED", output_summary="bulk"),
        update(AgentTask).where(
            AgentTask.id == task_id,
            AgentTask.tenant_id == tenant_id,
        ).values(status="APPROVED", output_summary="missing state guard"),
    ]
    for statement in statements:
        with pytest.raises(LegacyTenantDenied):
            db.execute(statement)
        db.rollback()
    assert _snapshot(db, task_id)[0] == "WAITING_HUMAN"


def _write_audit(db, tenant_id: int, task_id: int, action: str) -> None:
    audit_write(
        db,
        tenant_id,
        entity_type="agent_task",
        action=action,
        entity_id=task_id,
        detail="by=authenticated-reviewer",
        commit=False,
    )


def _snapshot(db, task_id: int):
    db.expire_all()
    task = db.get(AgentTask, task_id)
    audits = db.query(AuditLog).filter_by(
        entity_type="agent_task", entity_id=task_id
    ).all()
    return task.status, task.output_summary, len(audits)


@pytest.mark.parametrize(
    ("action", "expected"),
    [("approve", "APPROVED"), ("reject", "REJECTED")],
)
def test_decision_and_audit_commit_together(db_session, action, expected):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    gate = HumanGate(db)
    callback = lambda: _write_audit(db, tenant_id, task_id, action)

    if action == "approve":
        result = gate.approve(task_id, tenant_id, _actor_user(db, tenant_id))
    else:
        result = gate.reject(task_id, tenant_id, _actor_user(db, tenant_id), "不符合要求")

    assert result.status == expected
    status, summary, audit_count = _snapshot(db, task_id)
    assert status == expected
    assert f"{expected}:" in summary
    assert "authenticated-reviewer" in summary
    assert audit_count == 1


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_audit_failure_rolls_back_entire_decision(db_session, action, monkeypatch):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    before = _snapshot(db, task_id)

    import audit_ops
    original_audit = audit_ops.audit_write
    calls = {"n": 0}

    def failing_audit(*args, **kwargs):
        calls["n"] += 1
        original_audit(*args, **kwargs)
        raise RuntimeError("injected audit storage failure")

    monkeypatch.setattr(audit_ops, "audit_write", failing_audit)
    assert calls["n"] == 0
    with pytest.raises(RuntimeError, match="injected audit storage failure"):
        if action == "approve":
            HumanGate(db).approve(task_id, tenant_id, _actor_user(db, tenant_id))
        else:
            HumanGate(db).reject(task_id, tenant_id, _actor_user(db, tenant_id), "reason")

    assert calls["n"] == 1, "审计注入点未被触发（假迁移）"
    assert _snapshot(db, task_id) == before


def test_state_flush_failure_does_not_call_audit(db_session, monkeypatch):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    before = _snapshot(db, task_id)
    audit_calls = 0

    def failed_flush():
        raise RuntimeError("injected state flush failure")

    def audit():
        nonlocal audit_calls
        audit_calls += 1

    monkeypatch.setattr(db, "flush", failed_flush)
    with pytest.raises(RuntimeError, match="injected state flush failure"):
        HumanGate(db).approve(task_id, tenant_id, _actor_user(db, tenant_id))

    monkeypatch.undo()
    assert audit_calls == 0
    assert _snapshot(db, task_id) == before


@pytest.mark.parametrize("fail_at", ["audit_flush", "commit"])
def test_flush_or_commit_failure_leaves_no_partial_state(
    db_session, monkeypatch, fail_at
):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    before = _snapshot(db, task_id)
    real_flush = db.flush

    if fail_at == "audit_flush":
        def failed_flush():
            flushing_audit = bool(db.new)
            real_flush()
            if flushing_audit:
                raise RuntimeError("injected audit flush failure")
        monkeypatch.setattr(db, "flush", failed_flush)
        expected = "injected audit flush failure"
    else:
        def failed_commit():
            real_flush()
            raise RuntimeError("injected commit failure")
        monkeypatch.setattr(db, "commit", failed_commit)
        expected = "injected commit failure"

    with pytest.raises(RuntimeError, match=expected):
        HumanGate(db).approve(task_id, tenant_id, _actor_user(db, tenant_id),
        )

    monkeypatch.undo()
    assert _snapshot(db, task_id) == before


def test_repeat_decision_conflicts_without_duplicate_audit(db_session):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    gate = HumanGate(db)
    gate.approve(task_id, tenant_id, _actor_user(db, tenant_id),
    )
    before = _snapshot(db, task_id)

    with pytest.raises(ValueError, match="status is APPROVED"):
        gate.reject(task_id, tenant_id, _actor_user(db, tenant_id), "repeat",
        )

    assert _snapshot(db, task_id) == before


def test_concurrent_decisions_have_one_success_and_one_audit(tmp_path, monkeypatch):
    """两个独立连接同时读到待审态后竞争写库，只允许一个决策落库。"""
    db_path = tmp_path / "approval-race.db"
    tmp_engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 1},
    )
    Base.metadata.create_all(bind=tmp_engine)
    factory = sessionmaker(bind=tmp_engine)
    setup = factory()
    tenant = Tenant(code="atomic_race", name="并发隔离租户")
    setup.add(tenant)
    setup.commit()
    tenant_id = tenant.id
    task_id = _make_task(setup, tenant_id)
    # 独立 DB：本用例自建审批人（manager → legacy 回退满足 agent.review）
    race_user = User(username=f"race-reviewer-{tenant_id}", name="race-reviewer",
                     role="manager", title="并发契约", password_hash=hash_password("123456"))
    setup.add(race_user); setup.flush()
    setup.add(LegacyUserMembership(user=race_user, tenant_id=tenant_id, role_code="member"))
    setup.commit()
    race_uid = race_user.id
    setup.close()

    barrier = threading.Barrier(3)
    original_pending = HumanGate._pending_task
    outcomes = []
    lock = threading.Lock()

    def synchronized_pending(self, task_id, tenant_id, verb):
        task = original_pending(self, task_id, tenant_id, verb)
        barrier.wait(timeout=10)
        return task

    def decide(action):
        session = factory()
        try:
            callback = lambda: _write_audit(session, tenant_id, task_id, action)
            gate = HumanGate(session)
            gate._pending_task = synchronized_pending.__get__(gate, HumanGate)
            if action == "approve":
                gate.approve(task_id, tenant_id, session.get(User, race_uid))
            else:
                gate.reject(task_id, tenant_id, session.get(User, race_uid), "race")
            result = "success"
        except Exception as exc:  # 竞争失败是测试要观测的结果，不得吞掉其他错误。
            session.rollback()
            result = f"{type(exc).__name__}: {exc}"
        finally:
            session.close()
        with lock:
            outcomes.append(result)

    monkeypatch.setattr(HumanGate, "_pending_task", synchronized_pending)
    threads = [threading.Thread(target=decide, args=(action,))
               for action in ("approve", "reject")]
    for thread in threads:
        thread.start()
    barrier.wait(timeout=10)
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()

    assert sum(item == "success" for item in outcomes) == 1, outcomes
    assert len(outcomes) == 2
    verification = factory()
    try:
        assert verification.get(AgentTask, task_id).status in ("APPROVED", "REJECTED")
        assert verification.query(AuditLog).filter_by(
            entity_type="agent_task", entity_id=task_id
        ).count() == 1
    finally:
        verification.close()
        tmp_engine.dispose()


def test_batch_audit_failure_rolls_back_failed_item_only(db_session, monkeypatch):
    db, tenant_id = db_session
    ids = [_make_task(db, tenant_id) for _ in range(2)]
    import audit_ops
    original_audit = audit_ops.audit_write

    def flaky_audit(*args, **kwargs):
        original_audit(*args, **kwargs)
        entity_id = kwargs.get("entity_id")
        if entity_id == ids[0]:
            raise RuntimeError("injected batch audit failure")

    monkeypatch.setattr(audit_ops, "audit_write", flaky_audit)
    result = BatchHumanGate(db, tenant_id).decide(
        ids, action="approve", user=_actor_user(db, tenant_id)
    )

    assert result["success"] is False
    assert result["partial"] is True
    assert result["approved"] == 1
    assert result["failed"] == 1
    assert result["items"] == [
        {"execution_id": ids[0], "ok": False, "status": "WAITING_HUMAN",
         "error": "injected batch audit failure"},
        {"execution_id": ids[1], "ok": True, "status": "APPROVED", "error": None},
    ]
    assert _snapshot(db, ids[0])[0:3:2] == ("WAITING_HUMAN", 0)
    assert _snapshot(db, ids[1])[0:3:2] == ("APPROVED", 1)


def test_batch_repeat_decision_conflict_reports_real_status(db_session):
    db, tenant_id = db_session
    task_id = _make_task(db, tenant_id)
    gate = HumanGate(db)
    gate.approve(task_id, tenant_id, _actor_user(db, tenant_id),
    )
    before = _snapshot(db, task_id)

    # 绕过预校验以模拟预校验后另一操作者已完成审批的竞态。
    batch = BatchHumanGate(db, tenant_id)
    batch.prevalidate = lambda ids: None
    result = batch.decide([task_id], action="reject", user=_actor_user(db, tenant_id), note="race")

    assert result["success"] is False
    assert result["failed"] == 1
    assert result["items"][0]["ok"] is False
    assert result["items"][0]["status"] == "APPROVED"
    assert "status is APPROVED" in result["items"][0]["error"]
    assert _snapshot(db, task_id) == before


@pytest.fixture()
def http_client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    factory = sessionmaker(bind=tmp_engine)
    db = factory()
    monkeypatch.setattr(seed_mod, "SessionLocal", factory)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _http_context(client, db, monkeypatch, code, role="manager", token=None):
    if token is None:
        token = bootstrap_platform_admin(client, monkeypatch)
    tenant_id = create_tenant(client, token, code, f"租户{code}")
    user = User(
        username=f"actor_{code}", name=f"actor_{code}", role=role,
        title="原子性契约", password_hash=hash_password("123456"),
    )
    db.add(user)
    db.add(LegacyUserMembership(
        user=user, tenant_id=tenant_id, role_code="member"
    ))
    db.commit()
    return tenant_id, auth(login(client, user.username))


def test_http_audit_failure_returns_500_and_rolls_back(http_client, monkeypatch):
    client, db = http_client
    tenant_id, headers = _http_context(client, db, monkeypatch, "atomic_http")
    task_id = _make_task(db, tenant_id)
    before = _snapshot(db, task_id)

    def failed_audit(*args, **kwargs):
        assert kwargs["commit"] is False
        raise RuntimeError("injected HTTP audit failure")

    monkeypatch.setattr("audit_ops.audit_write", failed_audit)
    with pytest.raises(RuntimeError, match="injected HTTP audit failure"):
        client.post(
            f"/api/agent/executions/{task_id}/approve", headers=headers
        )
    assert _snapshot(db, task_id) == before


def test_http_identity_rbac_and_cross_tenant_guards(http_client, monkeypatch):
    client, db = http_client
    tenant_id, headers = _http_context(client, db, monkeypatch, "atomic_guard")
    task_id = _make_task(db, tenant_id)
    response = client.post(
        f"/api/agent/executions/{task_id}/approve", headers=headers
    )
    assert response.status_code == 200, response.text
    row = db.query(AuditLog).filter_by(
        entity_type="agent_task", entity_id=task_id
    ).one()
    assert row.detail == "by=actor_atomic_guard"
    assert "approved by actor_atomic_guard" in db.get(AgentTask, task_id).output_summary

    denied_id = _make_task(db, tenant_id)
    calls = 0
    original_decide = BatchHumanGate.decide

    def forbidden_decide(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_decide(*args, **kwargs)

    monkeypatch.setattr(BatchHumanGate, "decide", forbidden_decide)
    denied_tenant = Tenant(code="atomic_denied", name="无权限租户")
    db.add(denied_tenant)
    db.commit()
    denied_user = User(
        username="actor_atomic_denied", name="actor_atomic_denied", role="member",
        title="原子性契约", password_hash=hash_password("123456"),
    )
    db.add(denied_user)
    db.add(LegacyUserMembership(
        user=denied_user, tenant_id=denied_tenant.id, role_code="member"
    ))
    db.commit()
    denied_headers = auth(login(client, denied_user.username))
    denied = client.post(
        f"/api/agent/executions/{denied_id}/approve", headers=denied_headers
    )
    assert denied.status_code == 403
    assert calls == 0
    assert _snapshot(db, denied_id)[0:3:2] == ("WAITING_HUMAN", 0)

    foreign_tenant = Tenant(code="atomic_foreign", name="其他租户")
    db.add(foreign_tenant)
    db.commit()
    foreign_id = _make_task(db, foreign_tenant.id)
    foreign = client.post(
        f"/api/agent/executions/{foreign_id}/approve", headers=headers
    )
    assert foreign.status_code == 404
    assert _snapshot(db, foreign_id)[0:3:2] == ("WAITING_HUMAN", 0)
