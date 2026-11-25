"""BS-01 — 产品寻源：供应商、关联、参数偏差、人工修订。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, User, Project, Product, ProductSpec
from routers.sourcing import (candidates, create_supplier, link_supplier,
                              list_suppliers, product_suppliers, update_spec)


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash="x"); db.add(u); db.flush()
    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d"); db.add(p); db.flush()
    prod = Product(tenant_id=t.id, project_id=p.id, name="交换机", brand="H3C",
                   model="S5130", sourcing_status="待寻源")
    db.add(prod); db.flush()
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="端口数", requirement_value=">=48",
                       our_value="48", match_status="满足"))
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="交换容量", requirement_value=">=598Gbps",
                       our_value="432Gbps", match_status="偏差"))
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="未知项", requirement_value="x", our_value="",
                       match_status="奇怪取值"))
    db.commit()
    yield db, t, u, p, prod
    db.close(); eng.dispose()


def test_create_and_list_supplier(env):
    db, t, u, p, prod = env
    out = create_supplier({"name": "北京某代理商"}, tenant_id=t.id, user=u, db=db)
    assert out["status"] == "ACTIVE"
    names = [s["name"] for s in list_suppliers(tenant_id=t.id, user=u, db=db)["suppliers"]]
    assert "北京某代理商" in names


def test_duplicate_supplier_conflict(env):
    db, t, u, p, prod = env
    create_supplier({"name": "重复"}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        create_supplier({"name": "重复"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_empty_supplier_name_rejected(env):
    db, t, u, p, prod = env
    with pytest.raises(HTTPException) as ei:
        create_supplier({"name": "  "}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 400


def test_link_supplier_idempotent(env):
    db, t, u, p, prod = env
    sid = create_supplier({"name": "S1"}, tenant_id=t.id, user=u, db=db)["id"]
    first = link_supplier(prod.id, {"supplier_id": sid, "unit_price": 12000},
                          tenant_id=t.id, user=u, db=db)
    again = link_supplier(prod.id, {"supplier_id": sid, "unit_price": 99},
                          tenant_id=t.id, user=u, db=db)
    assert first["idempotent"] is False and again["idempotent"] is True
    rows = product_suppliers(prod.id, tenant_id=t.id, user=u, db=db)["suppliers"]
    assert len(rows) == 1 and rows[0]["unit_price"] == 12000


def test_link_supplier_cross_tenant_rejected(env):
    db, t, u, p, prod = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        link_supplier(prod.id, {"supplier_id": 1}, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_candidates_counts_and_deviations(env):
    db, t, u, p, prod = env
    res = candidates(p.id, tenant_id=t.id, user=u, db=db)
    row = res["candidates"][0]
    assert row["spec_count"] == 3
    assert row["match_counts"].get("满足") == 1
    assert row["match_counts"].get("偏差") == 1
    # 无法识别的取值必须落回「待确认」，不能被当成满足
    assert row["match_counts"].get("待确认") == 1
    assert {d["spec_name"] for d in row["deviations"]} == {"交换容量", "未知项"}


def test_candidates_cross_tenant_rejected(env):
    db, t, u, p, prod = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        candidates(p.id, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_update_spec_values(env):
    db, t, u, p, prod = env
    spec = db.query(ProductSpec).filter_by(spec_name="交换容量").one()
    out = update_spec(spec.id, {"our_value": "600Gbps", "match_status": "满足"},
                      tenant_id=t.id, user=u, db=db)
    assert out["our_value"] == "600Gbps" and out["match_status"] == "满足"


def test_update_spec_rejects_unknown_status(env):
    db, t, u, p, prod = env
    spec = db.query(ProductSpec).first()
    with pytest.raises(HTTPException) as ei:
        update_spec(spec.id, {"match_status": "大概满足"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 400


def test_update_spec_cross_tenant_rejected(env):
    db, t, u, p, prod = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    spec = db.query(ProductSpec).first()
    with pytest.raises(HTTPException) as ei:
        update_spec(spec.id, {"our_value": "x"}, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404
