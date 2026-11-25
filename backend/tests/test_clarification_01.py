"""BC-01 — 澄清问询函：识别、编辑、确认、导出。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization,
                    Project, BidDocument)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac, revoke_permission_from_role
import clarification as rules
from routers.clarification import (create_letter, get_letter, save_draft,
                                   confirm, export_docx, list_letters)

SAMPLE = """XX医院设备采购招标文件
技术参数要求未明确，投标人自行判断
交付边界与前述章节要求不一致
付款方式按合同约定
验收标准另见附件
"""


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    ensure_system_rbac(db)
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x")); db.add(u); db.flush()
    from models import LegacyUserMembership
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member")); db.commit()
    bootstrap_principal(db, user=u, tenant_id=t.id)
    pr = db.query(TenantUser).filter_by(username=f"legacy:{u.username}").one()
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O")
    db.add(org); db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R"); db.commit()
    for perm in ("project.read", "agent.review"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id,
                      role_code=role.code)); db.commit()
    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d"); db.add(p); db.flush()
    doc = BidDocument(tenant_id=t.id, project_id=p.id, filename="t.txt",
                      file_type="txt", status="已解析", content=SAMPLE)
    db.add(doc); db.commit()
    yield db, t, u, p, doc, role
    db.close(); eng.dispose()


def test_detect_returns_items_with_quotes():
    items = rules.detect(SAMPLE)
    assert len(items) >= 3
    assert all(i["source_quote"] and i["source_locator"].startswith("line:") for i in items)
    assert {i["question_type"] for i in items} >= {"ambiguity", "conflict"}


def test_detect_empty_text_returns_nothing():
    assert rules.detect("") == []


def test_create_letter_persists_items(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    assert out["status"] == "DRAFT" and out["version"] == 0
    assert len(out["items"]) >= 3
    assert out["items"][0]["source_quote"]


def test_cross_tenant_letter_not_visible(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        get_letter(out["id"], tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_cross_tenant_document_rejected(env):
    db, t, u, p, doc, _ = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        create_letter({"document_id": doc.id}, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_save_edits_and_bumps_version(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    items = out["items"][:2]
    items[0]["question"] = "人工改写过的问题"
    res = save_draft(out["id"], {"items": items, "expected_version": 0},
                     tenant_id=t.id, user=u, db=db)
    assert res["version"] == 1
    assert len(res["items"]) == 2
    assert res["items"][0]["question"] == "人工改写过的问题"


def test_save_stale_version_conflict(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    save_draft(out["id"], {"items": out["items"], "expected_version": 0},
               tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        save_draft(out["id"], {"items": out["items"], "expected_version": 0},
                   tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_export_requires_confirmed(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        export_docx(out["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_confirm_sets_actor_and_is_idempotent(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    res = confirm(out["id"], tenant_id=t.id, user=u, db=db)
    assert res["status"] == "CONFIRMED"
    assert res["confirmed_by"] == f"user:{u.id}"
    again = confirm(out["id"], tenant_id=t.id, user=u, db=db)
    assert again["status"] == "CONFIRMED"
    assert again["version"] == res["version"]      # 幂等，不再递增


def test_confirm_requires_review_permission(env):
    db, t, u, p, doc, role = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    revoke_permission_from_role(db, role.id, "agent.review"); db.commit()
    with pytest.raises(HTTPException) as ei:
        confirm(out["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 403


def test_confirmed_letter_cannot_be_edited(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    confirm(out["id"], tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        save_draft(out["id"], {"items": out["items"]}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_export_docx_bytes(env):
    db, t, u, p, doc, _ = env
    out = create_letter({"document_id": doc.id}, tenant_id=t.id, user=u, db=db)
    confirm(out["id"], tenant_id=t.id, user=u, db=db)
    resp = export_docx(out["id"], tenant_id=t.id, user=u, db=db)
    assert resp.body[:2] == b"PK"          # docx = zip
    assert len(resp.body) > 2000
