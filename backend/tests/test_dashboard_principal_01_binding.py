"""DASHBOARD-PRINCIPAL-01 — legacy 用户的 principal 引导绑定。"""
from __future__ import annotations
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, LegacyUserMembership, IdentityBindingEvent)
from auth import hash_password
from identity_binding import (bootstrap_principal, IdentityBindingNotAllowedError,
                              IdentityBindingConflictError)
from identity_bridge import resolve_principal


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t")
    db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="member",
             password_hash=hash_password("x"))
    db.add(u); db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    yield db, t.id, u
    db.close(); eng.dispose()


def test_bootstrap_binds_membership(env):
    db, tid, u = env
    res = bootstrap_principal(db, user=u, tenant_id=tid)
    assert res["action"] == "bind"
    m = db.query(LegacyUserMembership).filter_by(user_id=u.id, tenant_id=tid).one()
    assert m.tenant_user_id == res["tenant_user_id"]
    assert m.bridge_bound_at is not None


def test_resolve_principal_none_before_binding(env):
    db, tid, u = env
    assert resolve_principal(db, u.id, tid) is None


def test_resolve_principal_ok_after_binding(env):
    db, tid, u = env
    bootstrap_principal(db, user=u, tenant_id=tid)
    p = resolve_principal(db, u.id, tid)
    assert p is not None and p.tenant_id == tid


def test_idempotent_no_duplicate_event(env):
    db, tid, u = env
    first = bootstrap_principal(db, user=u, tenant_id=tid)
    before = db.query(IdentityBindingEvent).count()
    second = bootstrap_principal(db, user=u, tenant_id=tid)
    assert second["action"] == "noop"
    assert second["tenant_user_id"] == first["tenant_user_id"]
    assert db.query(IdentityBindingEvent).count() == before


def test_audit_event_written_once(env):
    db, tid, u = env
    bootstrap_principal(db, user=u, tenant_id=tid)
    ev = db.query(IdentityBindingEvent).filter_by(user_id=u.id).all()
    assert len(ev) == 1
    assert ev[0].reason == "bootstrap:seed"
    assert ev[0].tenant_id == tid


def test_non_member_rejected(env):
    db, tid, _ = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.flush()
    stranger = User(username=f"s-{uuid.uuid4().hex[:6]}", name="S", role="member",
                    password_hash=hash_password("x"))
    db.add(stranger); db.commit()
    with pytest.raises(IdentityBindingNotAllowedError):
        bootstrap_principal(db, user=stranger, tenant_id=other.id)


def test_cross_tenant_not_allowed(env):
    db, tid, u = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(IdentityBindingNotAllowedError):
        bootstrap_principal(db, user=u, tenant_id=other.id)


def test_existing_binding_not_overwritten(env):
    db, tid, u = env
    first = bootstrap_principal(db, user=u, tenant_id=tid)
    m = db.query(LegacyUserMembership).filter_by(user_id=u.id, tenant_id=tid).one()
    m.tenant_user_id = 99999      # 模拟已被人工改为别的绑定
    db.commit()
    res = bootstrap_principal(db, user=u, tenant_id=tid)
    assert res["action"] == "noop"
    assert res["tenant_user_id"] == 99999
    assert first["tenant_user_id"] != 99999


def test_two_users_never_share_a_principal(env):
    db, tid, u = env
    a = bootstrap_principal(db, user=u, tenant_id=tid)
    u2 = User(username=f"v-{uuid.uuid4().hex[:6]}", name="V", role="member",
              password_hash=hash_password("x"))
    db.add(u2); db.flush()
    db.add(LegacyUserMembership(user_id=u2.id, tenant_id=tid, role_code="member"))
    db.commit()
    b = bootstrap_principal(db, user=u2, tenant_id=tid)
    assert a["tenant_user_id"] != b["tenant_user_id"]     # 绝不共用 principal


def test_principal_is_tenant_scoped(env):
    db, tid, u = env
    bootstrap_principal(db, user=u, tenant_id=tid)
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    assert resolve_principal(db, u.id, other.id) is None   # 跨租户不解析


def test_seed_twice_creates_no_duplicates(monkeypatch):
    """seed 重复执行不得产生重复 TenantUser 或重复绑定事件。"""
    import seed as seed_mod
    from sqlalchemy import create_engine as _ce
    from sqlalchemy.orm import sessionmaker as _sm
    from sqlalchemy.pool import StaticPool as _sp

    eng = _ce("sqlite:///:memory:", connect_args={"check_same_thread": False},
              poolclass=_sp)
    Base.metadata.create_all(bind=eng)
    S = _sm(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(seed_mod, "SessionLocal", S)

    seed_mod.ensure_default_users()
    db1 = S()
    tu1 = db1.query(TenantUser).count()
    ev1 = db1.query(IdentityBindingEvent).count()
    db1.close()

    seed_mod.ensure_default_users()
    db2 = S()
    assert db2.query(TenantUser).count() == tu1
    assert db2.query(IdentityBindingEvent).count() == ev1
    db2.close()
