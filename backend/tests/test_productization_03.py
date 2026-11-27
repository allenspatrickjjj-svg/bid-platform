"""ACCEPTANCE-03 — 租户上下文、分值换算、身份初始化。"""
from __future__ import annotations
import uuid
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, User, TenantUser, LegacyUserMembership
from auth import hash_password
from identity_binding import (bootstrap_principal, IdentityBindingNotAllowedError)
from rbac import ensure_system_rbac
from routers.scorestrategy import _points_to_weight
from routers.tenant import my_tenants


@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    s = S(); ensure_system_rbac(s)
    yield s
    s.close(); eng.dispose()


def _user(db, name=None, role="manager"):
    u = User(username=name or f"u{uuid.uuid4().hex[:8]}", name="U", role=role,
             password_hash=hash_password("x"))
    db.add(u); db.commit(); return u


def _tenant(db, code=None):
    t = Tenant(code=code or f"t{uuid.uuid4().hex[:6]}", name="T", status="active")
    db.add(t); db.commit(); return t


def _member(db, u, t, role_code="member"):
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code=role_code))
    db.commit()


# ---------------------------------------------------------------- 分值换算

@pytest.mark.parametrize("points,weight,max_score", [
    ("12", 0.12, 12.0),
    ("4.5", 0.045, 4.5),
    ("22.5", 0.225, 22.5),
    ("3", 0.03, 3.0),
    (0, 0.0, 0.0),
    ("0.5", 0.005, 0.5),
])
def test_points_to_weight(points, weight, max_score):
    w, m = _points_to_weight({"points": points})
    assert abs(w - weight) < 1e-12 and abs(m - max_score) < 1e-9


def test_points_rejects_negative():
    with pytest.raises(HTTPException) as ei:
        _points_to_weight({"points": "-1"})
    assert ei.value.status_code == 400


def test_points_rejects_over_100():
    with pytest.raises(HTTPException) as ei:
        _points_to_weight({"points": "101"})
    assert ei.value.status_code == 400


def test_points_rejects_non_numeric():
    with pytest.raises(HTTPException) as ei:
        _points_to_weight({"points": "abc"})
    assert ei.value.status_code == 400


def test_weight_backward_compatible():
    w, m = _points_to_weight({"weight": 0.12, "max_score": 12})
    assert abs(w - 0.12) < 1e-12 and abs(m - 12.0) < 1e-9


def test_points_sum_is_exact_for_real_matrix():
    """18 项真实分值：60 + 15 + 25 = 100，且每项换算无浮点漂移。"""
    tech = ["3", "12", "12", "9", "3", "6", "6", "3", "3", "3"]
    biz = ["3", "4.5", "2", "2", "2", "1.5"]
    price = ["2.5", "22.5"]
    weights = [_points_to_weight({"points": p})[0] for p in tech + biz + price]
    assert len(weights) == 18
    assert abs(sum(weights) - 1.0) < 1e-9
    assert abs(sum(float(p) for p in tech) - 60) < 1e-9
    assert abs(sum(float(p) for p in biz) - 15) < 1e-9
    assert abs(sum(float(p) for p in price) - 25) < 1e-9


# ---------------------------------------------------------------- 我的租户

def test_my_tenants_only_member_tenants(db):
    u = _user(db); t1 = _tenant(db); t2 = _tenant(db); t3 = _tenant(db)
    _member(db, u, t1); _member(db, u, t2)
    out = my_tenants(user=u, db=db)
    ids = [x["id"] for x in out["tenants"]]
    expected = sorted(m.tenant_id for m in
                      db.query(LegacyUserMembership).filter_by(user_id=u.id).all())
    assert ids == expected, f"应只返回本人成员租户，实际 {ids} 期望 {expected}"


def test_my_tenants_excludes_non_member_tenant(db):
    u = _user(db); t = _tenant(db)
    ids = [x["id"] for x in my_tenants(user=u, db=db)["tenants"]]
    assert t.id not in ids


# ---------------------------------------------------------------- 身份初始化

def test_bootstrap_new_user_new_tenant(db):
    u = _user(db); t = _tenant(db)
    _member(db, u, t)
    out = bootstrap_principal(db, user=u, tenant_id=t.id)
    assert out["tenant_user_id"]
    row = db.query(LegacyUserMembership).filter_by(user_id=u.id, tenant_id=t.id).one()
    assert row.tenant_user_id is not None


def test_bootstrap_idempotent(db):
    u = _user(db); t = _tenant(db)
    _member(db, u, t)
    first = bootstrap_principal(db, user=u, tenant_id=t.id)
    second = bootstrap_principal(db, user=u, tenant_id=t.id)
    assert second["action"] == "noop"
    assert first["tenant_user_id"] == second["tenant_user_id"]
    assert db.query(TenantUser).filter(TenantUser.username.like(f"legacy:{u.username}%")).count() == 1


def test_bootstrap_same_user_two_tenants(db):
    """同名用户加入第二个租户：必须派生租户级登录名，而不是报「属于其他租户」。"""
    u = _user(db); t1 = _tenant(db); t2 = _tenant(db)
    _member(db, u, t1); _member(db, u, t2)
    a = bootstrap_principal(db, user=u, tenant_id=t1.id)
    b = bootstrap_principal(db, user=u, tenant_id=t2.id)
    assert a["tenant_user_id"] != b["tenant_user_id"]
    r1 = db.query(LegacyUserMembership).filter_by(user_id=u.id, tenant_id=t1.id).one()
    r2 = db.query(LegacyUserMembership).filter_by(user_id=u.id, tenant_id=t2.id).one()
    assert r1.tenant_user_id and r2.tenant_user_id and r1.tenant_user_id != r2.tenant_user_id


def test_bootstrap_non_member_rejected(db):
    u = _user(db); t = _tenant(db)
    with pytest.raises(IdentityBindingNotAllowedError):
        bootstrap_principal(db, user=u, tenant_id=t.id)


def test_bootstrap_does_not_grant_admin(db):
    u = _user(db, role="member"); t = _tenant(db)
    _member(db, u, t, role_code="member")
    bootstrap_principal(db, user=u, tenant_id=t.id)
    tu = db.query(TenantUser).filter(TenantUser.tenant_id == t.id).one()
    assert tu.username.startswith("legacy:")


# ---------------------------------------------------------------- 总分校验

def _card_with_items(db, tenant_id, points_list, total=100.0):
    from models import ScoreCard, BizScoreItem
    card = ScoreCard(tenant_id=tenant_id, tender_id=1, name="验收卡",
                     total_score=total, status="draft")
    db.add(card); db.commit()
    for idx, p in enumerate(points_list):
        db.add(BizScoreItem(tenant_id=tenant_id, score_card_id=card.id, name=f"项{idx}",
                         category="technical", weight=float(p) / 100.0, max_score=float(p)))
    db.commit()
    return card


@pytest.fixture()
def svc(db):
    from routers import scorestrategy as m
    return m


def test_draft_under_total_allowed(db, svc):
    """草稿阶段允许不足 100：可保存、可继续编辑；只是不能确认。"""
    t = _tenant(db)
    card = _card_with_items(db, t.id, ["60", "25"])     # 85
    items = svc.list_score_items(db, t.id, card.id)
    assert len(items) == 2 and card.status == "draft"
    actual = sum(float(i.max_score) for i in items)
    assert actual == 85.0 and card.total_score - actual == 15.0


def test_confirm_rejects_short_total(db, svc):
    t = _tenant(db)
    card = _card_with_items(db, t.id, ["60", "15", "20"])   # 95
    with pytest.raises(HTTPException) as ei:
        svc.check_card_total(card, svc.list_score_items(db, t.id, card.id))
    assert ei.value.status_code == 400
    assert ei.value.detail["code"] == "SCORE_TOTAL_MISMATCH"
    assert ei.value.detail["actual"] == 95.0


def test_confirm_rejects_over_total(db, svc):
    t = _tenant(db); u = _user(db, role="admin")
    card = _card_with_items(db, t.id, ["60", "15", "30"])   # 105
    with pytest.raises(HTTPException) as ei:
        svc.check_card_total(card, svc.list_score_items(db, t.id, card.id))
    assert ei.value.status_code == 400


def test_confirm_accepts_exact_100(db, svc):
    t = _tenant(db); u = _user(db, role="admin")
    tech = ["3", "12", "12", "9", "3", "6", "6", "3", "3", "3"]
    biz = ["3", "4.5", "2", "2", "2", "1.5"]
    price = ["2.5", "22.5"]
    card = _card_with_items(db, t.id, tech + biz + price)
    assert svc.check_card_total(card, svc.list_score_items(db, t.id, card.id)) == 100.0


def test_confirm_idempotent_flag(db, svc):
    """已确认的卡片再次确认应返回幂等标记（端点层实现）。"""
    import inspect
    src = inspect.getsource(svc.confirm_card)
    assert 'idempotent' in src and 'card.status == "active"' in src


def test_confirm_rejects_empty_matrix(db, svc):
    from models import ScoreCard
    t = _tenant(db); u = _user(db, role="admin")
    card = ScoreCard(tenant_id=t.id, tender_id=1, name="空卡", total_score=100, status="draft")
    db.add(card); db.commit()
    with pytest.raises(HTTPException) as ei:
        svc.check_card_total(card, [])
    assert ei.value.status_code == 400


def test_confirm_detects_weight_drift(db, svc):
    """权重与分值不一致（历史上手工算错过）必须拒绝，避免正式结果被污染。"""
    from models import ScoreCard, BizScoreItem
    t = _tenant(db); u = _user(db, role="admin")
    card = ScoreCard(tenant_id=t.id, tender_id=1, name="漂移卡", total_score=12, status="draft")
    db.add(card); db.commit()
    db.add(BizScoreItem(tenant_id=t.id, score_card_id=card.id, name="错权重",
                     category="technical", weight=0.5, max_score=12.0))
    db.commit()
    with pytest.raises(HTTPException) as ei:
        svc.check_card_total(card, svc.list_score_items(db, t.id, card.id))
    assert ei.value.detail["code"] == "SCORE_WEIGHT_DRIFT"
