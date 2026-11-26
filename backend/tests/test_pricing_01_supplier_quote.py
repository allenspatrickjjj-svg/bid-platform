"""PR-01 — 供应商报价、比较与成本口径。"""
from __future__ import annotations
import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization, Project,
                    Product, ProductSpec, Supplier, ProductSupplier, Quote,
                    QuoteVersion, QuoteItem, LegacyUserMembership)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
import quote_service as svc
from routers.pricing import compare_quotes


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S(); ensure_system_rbac(db)
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x")); db.add(u); db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member")); db.commit()
    bootstrap_principal(db, user=u, tenant_id=t.id)
    pr = db.query(TenantUser).filter_by(username=f"legacy:{u.username}").one()
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O")
    db.add(org); db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R"); db.commit()
    for perm in ("quote.read", "quote.write"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id,
                      role_code=role.code)); db.commit()

    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d"); db.add(p); db.flush()
    prod = Product(tenant_id=t.id, project_id=p.id, name="交换机", brand="H3C",
                   model="S5130"); db.add(prod); db.flush()
    sup1 = Supplier(tenant_id=t.id, name="A代理", status="ACTIVE", created_by="t",
                    created_at="now"); db.add(sup1); db.flush()
    sup2 = Supplier(tenant_id=t.id, name="B代理", status="ACTIVE", created_by="t",
                    created_at="now"); db.add(sup2); db.flush()
    for s in (sup1, sup2):
        db.add(ProductSupplier(tenant_id=t.id, product_id=prod.id, supplier_id=s.id,
                               created_at="now"))
    q = Quote(tenant_id=t.id, tender_id=1, currency="CNY", created_by="t", created_at="now")
    db.add(q); db.flush()
    ver = QuoteVersion(tenant_id=t.id, quote_id=q.id, version_no=1, status="DRAFT",
                       currency="CNY", tax_mode="EXCLUSIVE", default_tax_rate=0,
                       ceiling_source="NONE", created_by="t", created_at="now")
    db.add(ver); db.commit()
    yield db, t, u, pr, prod, sup1, sup2, ver
    db.close(); eng.dispose()


def _add(db, t, ver, **kw):
    data = {"name": "交换机", "quantity": 1, "unit_cost": "100", "unit": "台"}
    data.update(kw)
    return svc.add_item(db, t.id, ver, data, created_by="user:1")


def test_supplier_stored_and_exposed(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id,
              lead_time_days=7, quote_valid_until="2026-12-31")
    d = svc.item_dict(it)
    assert d["supplier_id"] == s1.id and d["lead_time_days"] == 7


def test_supplier_must_be_linked_to_product(env):
    db, t, u, pr, prod, s1, s2, ver = env
    lone = Supplier(tenant_id=t.id, name="无关供应商", status="ACTIVE", created_by="t",
                    created_at="now"); db.add(lone); db.commit()
    with pytest.raises(svc.QuoteValidationError):
        _add(db, t, ver, product_id=prod.id, supplier_id=lone.id)


def test_cross_tenant_supplier_rejected(env):
    db, t, u, pr, prod, s1, s2, ver = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.flush()
    alien = Supplier(tenant_id=other.id, name="外部", status="ACTIVE", created_by="t",
                     created_at="now"); db.add(alien); db.commit()
    with pytest.raises(svc.QuoteValidationError):
        _add(db, t, ver, product_id=prod.id, supplier_id=alien.id)


def test_inactive_supplier_rejected(env):
    db, t, u, pr, prod, s1, s2, ver = env
    s1.status = "INACTIVE"; db.commit()
    with pytest.raises(svc.QuoteValidationError):
        _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)


def test_negative_lead_time_rejected(env):
    db, t, u, pr, prod, s1, s2, ver = env
    with pytest.raises(svc.QuoteValidationError):
        _add(db, t, ver, supplier_id=s1.id, lead_time_days=-1)


def test_two_suppliers_kept_separately(env):
    db, t, u, pr, prod, s1, s2, ver = env
    _add(db, t, ver, product_id=prod.id, supplier_id=s1.id, unit_cost="100")
    _add(db, t, ver, product_id=prod.id, supplier_id=s2.id, unit_cost="95")
    items = db.query(QuoteItem).filter_by(quote_version_id=ver.id).all()
    assert len(items) == 2 and {i.supplier_id for i in items} == {s1.id, s2.id}


def test_comparison_marks_lowest_and_keeps_both(env):
    db, t, u, pr, prod, s1, s2, ver = env
    _add(db, t, ver, product_id=prod.id, supplier_id=s1.id, unit_cost="100", quantity=3)
    _add(db, t, ver, product_id=prod.id, supplier_id=s2.id, unit_cost="95", quantity=3)
    out = compare_quotes(ver.id, session_tenant=t.id, user=u, db=db)
    g = out["groups"][0]
    assert g["supplier_count"] == 2
    lowest = [o for o in g["offers"] if o["lowest"]]
    assert len(lowest) == 1 and lowest[0]["supplier_id"] == s2.id
    assert str(lowest[0]["subtotal"]) == "285.00"


def test_subtotal_decimal_exact(env):
    db, t, u, pr, prod, s1, s2, ver = env
    _add(db, t, ver, product_id=prod.id, supplier_id=s1.id, quantity="3", unit_cost="0.1")
    out = compare_quotes(ver.id, session_tenant=t.id, user=u, db=db)
    assert str(out["groups"][0]["offers"][0]["subtotal"]) == "0.30"


def test_comparison_flags_deviation_and_missing_validity(env):
    db, t, u, pr, prod, s1, s2, ver = env
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="交换容量", requirement_value=">=598",
                       our_value="432", match_status="偏差"))
    db.commit()
    _add(db, t, ver, product_id=prod.id, supplier_id=s1.id, unit_cost="100")
    out = compare_quotes(ver.id, session_tenant=t.id, user=u, db=db)
    risks = out["groups"][0]["offers"][0]["risks"]
    assert any("技术负偏差" in r for r in risks)
    assert any("缺少报价有效期" in r for r in risks)


def test_comparison_cross_tenant_rejected(env):
    db, t, u, pr, prod, s1, s2, ver = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        compare_quotes(ver.id, session_tenant=other.id, user=u, db=db)
    assert ei.value.status_code in (403, 404)


# ---------------------------------------------------------------- 选定供应商

def test_choose_requires_item_in_version(env):
    db, t, u, pr, prod, s1, s2, ver = env
    other = QuoteVersion(tenant_id=t.id, quote_id=ver.quote_id, version_no=2,
                         status="DRAFT", currency="CNY", tax_mode="EXCLUSIVE",
                         default_tax_rate=0, ceiling_source="NONE",
                         created_by="t", created_at="now")
    db.add(other); db.commit()
    it = _add(db, t, other, product_id=prod.id, supplier_id=s1.id)
    with pytest.raises(HTTPException) as ei:
        from routers.pricing import choose_offer
        choose_offer(ver.id, {"item_id": it.id, "reason": "测试"}, session_tenant=t.id,
                     user=u, db=db)
    assert ei.value.status_code == 404


def test_choose_persists_supplier_and_reason(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id, unit_cost="100")
    from routers.pricing import choose_offer
    out = choose_offer(ver.id, {"item_id": it.id, "reason": "交期 7 天，价格可接受"},
                       session_tenant=t.id, user=u, db=db)
    assert out["chosen_item_id"] == it.id
    db.refresh(ver)
    assert ver.chosen_item_id == it.id
    assert "交期" in ver.chosen_reason
    assert ver.chosen_by  # 服务端身份，不取请求体


def test_choose_requires_reason(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)
    from routers.pricing import choose_offer
    with pytest.raises(HTTPException) as ei:
        choose_offer(ver.id, {"item_id": it.id, "reason": "  "}, session_tenant=t.id,
                     user=u, db=db)
    assert ei.value.status_code == 400


def test_choose_rejected_when_locked(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)
    ver.status = "LOCKED"; db.commit()
    from routers.pricing import choose_offer
    with pytest.raises(HTTPException) as ei:
        choose_offer(ver.id, {"item_id": it.id, "reason": "改选"}, session_tenant=t.id,
                     user=u, db=db)
    assert ei.value.status_code == 409


# ------------------------------------------------ 状态机与选定完整性（PR-03）

def test_lock_rejected_from_draft(env):
    """真实规则：只有 PENDING_REVIEW 可锁定，DRAFT 一律拒绝。"""
    db, t, u, pr, prod, s1, s2, ver = env
    assert ver.status == "DRAFT"
    with pytest.raises(svc.QuoteLifecycleError):
        svc.lock_version(db, t.id, ver.id, locked_by="user:1")


def test_delete_chosen_item_rejected(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)
    ver.chosen_item_id = it.id; db.commit()
    with pytest.raises(svc.QuoteValidationError):
        svc.delete_item(db, t.id, it.id)
    assert db.query(QuoteItem).filter_by(id=it.id).count() == 1


def test_choose_rejects_item_from_other_version(env):
    db, t, u, pr, prod, s1, s2, ver = env
    other = QuoteVersion(tenant_id=t.id, quote_id=ver.quote_id, version_no=9,
                         status="DRAFT", currency="CNY", tax_mode="EXCLUSIVE",
                         default_tax_rate=0, ceiling_source="NONE",
                         created_by="t", created_at="now")
    db.add(other); db.commit()
    it = _add(db, t, other, product_id=prod.id, supplier_id=s1.id)
    from routers.pricing import choose_offer
    with pytest.raises(HTTPException) as ei:
        choose_offer(ver.id, {"item_id": it.id, "reason": "x"}, session_tenant=t.id,
                     user=u, db=db)
    assert ei.value.status_code == 404


def test_choose_idempotent_update_allowed(env):
    """重复选定同一 item：覆盖为最新理由（幂等，不产生第二条记录）。"""
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)
    from routers.pricing import choose_offer
    choose_offer(ver.id, {"item_id": it.id, "reason": "第一次"}, session_tenant=t.id,
                 user=u, db=db)
    choose_offer(ver.id, {"item_id": it.id, "reason": "第二次"}, session_tenant=t.id,
                 user=u, db=db)
    db.refresh(ver)
    assert ver.chosen_item_id == it.id and ver.chosen_reason == "第二次"


def test_choose_blocked_after_lock(env):
    db, t, u, pr, prod, s1, s2, ver = env
    it = _add(db, t, ver, product_id=prod.id, supplier_id=s1.id)
    ver.status = "LOCKED"; db.commit()
    from routers.pricing import choose_offer
    with pytest.raises(HTTPException) as ei:
        choose_offer(ver.id, {"item_id": it.id, "reason": "改"}, session_tenant=t.id,
                     user=u, db=db)
    assert ei.value.status_code == 409
