"""BID-INTEL-01 — 招标文件结构化提取与人工确认。"""
from __future__ import annotations
import json, uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, User, Project, BidDocument, ScoreItem
from auth import hash_password
import bid_intel
from routers.bid_intel import extract, confirm, get_result

SAMPLE = """XX 医院设备采购招标文件
投标截止时间：2026-12-01 09:30
资格要求：投标人应具备医疗器械经营许可证
技术要求：设备需支持 3.0T 磁场强度
商务要求：付款方式为验收后 30 日内支付
交付要求：合同签订后 60 日内交付
评分标准
技术 | 设备性能 | 30 分
技术 | 服务方案 | 20 分
商务 | 类似业绩 | 15 分
出现下列情形之一的，作废标处理
"""


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x")); db.add(u); db.flush()
    p = Project(tenant_id=t.id, name="招标项目", tenderer="采购人", description="d")
    db.add(p); db.flush()
    doc = BidDocument(tenant_id=t.id, project_id=p.id, filename="tender.txt",
                      file_type="txt", status="已解析", content=SAMPLE)
    db.add(doc); db.commit()
    yield db, t, u, p, doc
    db.close(); eng.dispose()


def test_extract_finds_deadline_and_requirements(env):
    db, t, u, p, doc = env
    res = extract(doc.id, tenant_id=t.id, user=u, db=db)
    fields = {f["field"] for f in res["fields"]}
    assert "deadline" in fields and "qualification" in fields
    assert res["fields"][0]["source"] == "rule"


def test_extract_finds_scoring_rows(env):
    db, t, u, p, doc = env
    res = extract(doc.id, tenant_id=t.id, user=u, db=db)
    assert len(res["scoring"]) == 3
    assert {s["max_score"] for s in res["scoring"]} == {30.0, 20.0, 15.0}
    assert all(s["quote"] for s in res["scoring"])       # 原文可追溯


def test_extract_finds_disqualify_clause(env):
    db, t, u, p, doc = env
    res = extract(doc.id, tenant_id=t.id, user=u, db=db)
    assert res["disqualify"] and "废标" in res["disqualify"][0]["value"]


def test_extract_does_not_write_score_items(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    assert db.query(ScoreItem).filter_by(project_id=p.id).count() == 0


def test_extract_empty_text_reports_no_text(env):
    db, t, u, p, doc = env
    doc.content = ""; db.commit()
    res = extract(doc.id, tenant_id=t.id, user=u, db=db)
    assert res["status"] == "no_text"
    assert "OCR" in res["stats"]["note"]


def test_confirm_creates_from_server_catalog(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    out = confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    assert len(out["created"]) == 1
    row = db.query(ScoreItem).filter_by(id=out["created"][0]["id"]).one()
    assert row.name == "设备性能" and row.max_score == 30.0   # 服务端值，非客户端


def test_client_forged_content_is_ignored(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    confirm(doc.id, {"items": [{"id": "s0", "name": "伪造名称", "max_score": 999}]},
            tenant_id=t.id, user=u, db=db)
    row = db.query(ScoreItem).filter_by(project_id=p.id).one()
    assert row.name == "设备性能" and row.max_score == 30.0
    assert db.query(ScoreItem).filter_by(name="伪造名称").count() == 0


def test_unknown_item_id_rejected(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        confirm(doc.id, {"item_ids": ["s99"]}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 400


def test_repeat_confirm_is_idempotent(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    out = confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    assert out["created"] == [] and out["skipped"]
    assert db.query(ScoreItem).filter_by(project_id=p.id).count() == 1


def test_same_name_different_score_conflicts(env):
    db, t, u, p, doc = env
    db.add(ScoreItem(tenant_id=t.id, project_id=p.id, category="技术", name="设备性能",
                     max_score=99, target_score=0, current_score=0, version=2))
    db.commit()
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    body = ei.value.detail
    assert body["conflicts"] and body["conflicts"][0]["name"] == "设备性能"
    assert db.query(ScoreItem).filter_by(name="设备性能").one().max_score == 99  # 未覆盖


def test_cannot_confirm_before_extract(env):
    db, t, u, p, doc = env
    with pytest.raises(HTTPException) as ei:
        confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_no_text_document_cannot_confirm(env):
    db, t, u, p, doc = env
    doc.content = ""; db.commit()
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        confirm(doc.id, {"item_ids": ["s0"]}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_cross_tenant_document_not_found(env):
    db, t, u, p, doc = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        extract(doc.id, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_confirm_marks_audit_and_keeps_quotes(env):
    db, t, u, p, doc = env
    extract(doc.id, tenant_id=t.id, user=u, db=db)
    confirm(doc.id, {"item_ids": ["s1"]}, tenant_id=t.id, user=u, db=db)
    res = get_result(doc.id, tenant_id=t.id, user=u, db=db)["intel"]
    assert res["confirmed"] is True
    assert res["confirmed_by"] == f"user:{u.id}"
    assert res["scoring"] and res["scoring"][0]["quote"]
