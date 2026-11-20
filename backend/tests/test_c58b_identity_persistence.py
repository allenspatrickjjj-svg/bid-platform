"""BP-PRODUCT-RECOVERY-03B — 身份不可伪造 + 审批落库 + 事件持久化。"""
from __future__ import annotations
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
import seed as seed_mod
import tenant as ts
import rbac as rbac_service
from models import (User, LegacyUserMembership, AIExecutionReviewRecord,
                    AIExecution, AIExecutionEvent)
from ai.execution_persistence import ExecutionPersistenceService, _event_hash
from ai.human_gate import HumanGateService, ReviewAction
from rbac import PermissionDeniedError


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    seed_mod.SessionLocal = S
    db = S()
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    yield db, S
    db.close(); eng.dispose()


def _mk_user(db, tenant, name, *, with_review=True):
    """legacy 用户 + 真实 RBAC 绑定（TenantUser/组织/角色），与既有夹具一致。"""
    u = User(username=name, name=name, role="member", password_hash="x")
    db.add(u); db.flush()
    lm = LegacyUserMembership(user_id=u.id, tenant_id=tenant.id, role_code="member")
    db.add(lm); db.commit()
    tu = ts.create_tenant_user(db, tenant.id, f"tu_{name}", "pw", name=name)
    org = ts.create_organization(db, tenant.id, f"org_{name}", "d")
    role = rbac_service.create_role(db, tenant.id, f"role_{name}", "r")
    if with_review:
        rbac_service.assign_permission_to_role(db, role.id, "agent.review")
    ts.add_membership(db, tenant.id, org.id, tu.id, role_code=f"role_{name}")
    lm.tenant_user_id = tu.id
    db.commit()
    return u


def _mk_review(db, tenant, execution_id="exec-1", state="WAITING_HUMAN"):
    ex = AIExecution(tenant_id=tenant.id, request_id=execution_id,
                     status="WAITING_HUMAN", model_id="m-test", provider_id="p-test", task_type="review",
                     started_at="2026-11-19T10:00:00",
                     created_at="2026-11-19T10:00:00")
    db.add(ex); db.flush()
    row = AIExecutionReviewRecord(
        tenant_id=tenant.id, execution_id=ex.id, request_id=execution_id,
        output_type="solution", content_hash="h", state=state, version=1,
        created_at="2026-11-19T10:00:00", updated_at="2026-11-19T10:00:00")
    db.add(row); db.commit()
    return row


def _svc(db):
    return HumanGateService(ExecutionPersistenceService(db))


# 1. 旧 actor 参数不可接受
def test_actor_kwarg_not_accepted(env):
    db, _ = env
    with pytest.raises(TypeError):
        _svc(db).approve("exec-1", 1, user=None, actor="admin")


# 2. reviewer 由服务端用户派生
def test_reviewer_derived_from_user(env):
    db, _ = env
    t = ts.create_tenant(db, "t1", "T1"); db.commit()
    u = _mk_user(db, t, "alice")
    _mk_review(db, t)
    svc = _svc(db)
    svc.approve("exec-1", t.id, u)
    row = db.query(AIExecutionReviewRecord).filter_by(request_id="exec-1").one()
    assert row.reviewer in (u.username, u.name, str(u.id)) and row.reviewer != "admin"


# 3. 伪造 reviewer 字段无入口
def test_forged_reviewer_field_rejected(env):
    db, _ = env
    with pytest.raises(TypeError):
        _svc(db).approve("exec-1", 1, user=None, reviewer="admin")


# 4. 跨租户审批拒绝
def test_cross_tenant_denied(env):
    db, _ = env
    ta = ts.create_tenant(db, "ta", "TA"); tb = ts.create_tenant(db, "tb", "TB"); db.commit()
    ua = _mk_user(db, ta, "ua")
    _mk_review(db, tb, execution_id="exec-b")
    with pytest.raises(Exception):
        _svc(db).approve("exec-b", tb.id, ua)
    db.rollback()
    row = db.query(AIExecutionReviewRecord).filter_by(request_id="exec-b").one()
    assert row.state == "WAITING_HUMAN" and row.reviewer is None


# 5. 未认证
def test_unauthenticated_denied(env):
    db, _ = env
    t = ts.create_tenant(db, "t5", "T5"); db.commit()
    _mk_review(db, t)
    with pytest.raises(Exception):
        _svc(db).approve("exec-1", t.id, None)


# 6. 无审批权限（member 角色，且无 TenantUser 绑定）
def test_without_review_permission_denied(env):
    db, _ = env
    t = ts.create_tenant(db, "t6", "T6"); db.commit()
    u = _mk_user(db, t, "bob", with_review=False)
    _mk_review(db, t)
    with pytest.raises(Exception):
        _svc(db).approve("exec-1", t.id, u)


# 7. 内部调用传伪造 User 对象（id 不存在）
def test_forged_user_object_denied(env):
    db, _ = env
    t = ts.create_tenant(db, "t7", "T7"); db.commit()
    _mk_review(db, t)
    fake = User(username="ghost", name="ghost", role="admin", password_hash="x")
    fake.id = 999999
    with pytest.raises(Exception):
        _svc(db).approve("exec-1", t.id, fake)


# 8/9. approve 落库 + 事件
def test_approve_persistence_and_event(env):
    db, _ = env
    t = ts.create_tenant(db, "t8", "T8"); db.commit()
    u = _mk_user(db, t, "carol")
    _mk_review(db, t)
    before = db.query(AIExecutionEvent).count()
    _svc(db).approve("exec-1", t.id, u)
    row = db.query(AIExecutionReviewRecord).filter_by(request_id="exec-1").one()
    assert row.state == "APPROVED" and row.reviewed_at and row.version == 2
    evs = db.query(AIExecutionEvent).all()
    assert len(evs) >= before + 1
    assert all(e.tenant_id == t.id for e in evs)


def test_reject_persistence_and_event(env):
    db, _ = env
    t = ts.create_tenant(db, "t9", "T9"); db.commit()
    u = _mk_user(db, t, "dave")
    _mk_review(db, t)
    before = db.query(AIExecutionEvent).count()
    _svc(db).reject("exec-1", t.id, u, comments="no")
    row = db.query(AIExecutionReviewRecord).filter_by(request_id="exec-1").one()
    assert row.state == "REJECTED" and row.reviewer
    assert db.query(AIExecutionEvent).count() >= before + 1


# 10. 重复审批
def test_duplicate_approve_rejected(env):
    db, _ = env
    t = ts.create_tenant(db, "t10", "T10"); db.commit()
    u = _mk_user(db, t, "erin")
    _mk_review(db, t)
    svc = _svc(db)
    svc.approve("exec-1", t.id, u)
    n = db.query(AIExecutionEvent).count()
    with pytest.raises(Exception):
        svc.approve("exec-1", t.id, u)
    assert db.query(AIExecutionEvent).count() == n


# 11. hash 契约
def test_event_hash_deterministic_and_sensitive():
    a = {"event_id": "e1", "tenant_id": 1, "execution_id": "x", "event_type": "T",
         "timestamp": "2026-11-19T10:00:00", "actor": "alice", "details": "{}"}
    b = dict(a)
    assert _event_hash(a) == _event_hash(b)
    b["tenant_id"] = 2
    c = dict(a); c["actor"] = "bob"
    assert _event_hash(a) != _event_hash(b)
    assert _event_hash(a) != _event_hash(c)
    # canonicalization：键顺序不影响结果
    assert _event_hash(dict(reversed(list(a.items())))) == _event_hash(a)
