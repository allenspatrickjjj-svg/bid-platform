"""DL-01 — 投标成果交付包：冻结、导出、摘要与最小披露。"""
from __future__ import annotations
import hashlib
import io
import json
import uuid
import zipfile

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization, BizProject,
                    Project, ClarificationLetter, ClarificationItem,
                    ProductSelection, ProductSelectionVersion, SelectionCandidate,
                    Quote, QuoteVersion, QuoteItem, CanonicalProduct, LegacyUserMembership)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
import quote_service as qsvc
from routers.delivery import (create_package, get_package, upsert_item,
                              freeze_package, export_zip, list_packages)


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
    for perm in ("project.read", "project.write"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id,
                      role_code=role.code)); db.commit()

    biz = BizProject(tenant_id=t.id, name="交付项目", code=f"DL{uuid.uuid4().hex[:4]}")
    db.add(biz); db.flush()
    letter = ClarificationLetter(tenant_id=t.id, project_id=biz.id, title="澄清",
                                 status="DRAFT", version=0, created_by="t")
    db.add(letter); db.flush()
    db.add(ClarificationItem(tenant_id=t.id, letter_id=letter.id, item_order=1,
                             title="参数不明确", question="请明确交换容量",
                             question_type="ambiguity", source_quote="技术参数",
                             source_locator="line:1"))
    sel = ProductSelection(tenant_id=t.id, tender_id=1, name="选型", created_by="t",
                           created_at="now")
    db.add(sel); db.flush()
    selver = ProductSelectionVersion(tenant_id=t.id, product_selection_id=sel.id,
                                     version_no=1, status="DRAFT", created_by="t",
                                     created_at="now")
    db.add(selver); db.flush()
    canon = CanonicalProduct(tenant_id=t.id, name="交换机", brand="H3C", model="S5130",
                             status="active", created_by="t", created_at="now")
    db.add(canon); db.flush()
    db.add(SelectionCandidate(tenant_id=t.id, canonical_product_id=canon.id,
                              selection_version_id=selver.id,
                              source="sourcing", product_name="交换机", brand="H3C",
                              model="S5130", created_by="t"))
    q = Quote(tenant_id=t.id, tender_id=1, currency="CNY", created_by="t", created_at="now")
    db.add(q); db.flush()
    qv = QuoteVersion(tenant_id=t.id, quote_id=q.id, version_no=1, status="DRAFT",
                      currency="CNY", tax_mode="EXCLUSIVE", default_tax_rate=0,
                      ceiling_source="NONE", created_by="t", created_at="now")
    db.add(qv); db.flush()
    db.add(QuoteItem(tenant_id=t.id, quote_version_id=qv.id, line_no=1, name="交换机",
                     unit="台", quantity=2, unit_cost=100, unit_bid_price=150,
                     discount_rate=0, discount_amount=0, cost_basis_source="MANUAL", created_by="t",
                     pricing_mode="MANUAL"))
    db.commit()
    yield db, t, u, biz, letter, selver, qv
    db.close(); eng.dispose()


def _lock_with_snapshot(db, t, qv, *, tamper: bool = False):
    """LOCKED + 正式快照（可复算）。tamper=True 时篡改 payload 制造摘要不一致。"""
    from models import SubmissionSnapshot
    from quote_service import _canonical_json
    # 直接落一条"结构合法"的快照（digest 按同一 canonical 算法计算），
    # 避免依赖算价链路的漂移校验 —— 本文件只验证 delivery 的校验行为。
    qv.status = "LOCKED"
    db.commit()
    payload = {"quote_version_id": qv.id, "total": "300.00", "currency": "CNY"}
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    snap = SubmissionSnapshot(tenant_id=t.id, snapshot_no=1,
                              payload_json=json.dumps(payload, ensure_ascii=False),
                              digest=digest, quote_version_id=qv.id,
                              submitted_by="t", submitted_at="now")
    db.add(snap); db.commit()
    out = {"snapshot_id": snap.id, "digest": digest}
    if tamper:
        payload = json.loads(snap.payload_json)
        payload["total"] = "999999.00"
        snap.payload_json = json.dumps(payload, ensure_ascii=False)
        db.commit()
    return snap, out


def _mk(db, t, u, biz, title="成果包"):
    return create_package({"project_id": biz.id, "title": title},
                          tenant_id=t.id, user=u, db=db)


def test_create_package_draft(env):
    db, t, u, biz, *_ = env
    out = _mk(db, t, u, biz)
    assert out["status"] == "DRAFT" and out["version_no"] == 1


def test_freeze_without_items_rejected(env):
    db, t, u, biz, *_ = env
    pkg = _mk(db, t, u, biz)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_unconfirmed_clarification_rejected(env):
    db, t, u, biz, letter, selver, qv = env
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "clarification", "source_type": "clarification",
                            "source_id": letter.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert "澄清函" in str(ei.value.detail)


def test_unconfirmed_selection_rejected(env):
    db, t, u, biz, letter, selver, qv = env
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "selection", "source_type": "selection",
                            "source_id": selver.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_unlocked_quote_rejected(env):
    db, t, u, biz, letter, selver, qv = env
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert "锁定" in str(ei.value.detail)


def test_freeze_success_and_idempotent(env):
    db, t, u, biz, letter, selver, qv = env
    letter.status = "CONFIRMED"; selver.status = "CONFIRMED"; db.commit()
    _lock_with_snapshot(db, t, qv)
    pkg = _mk(db, t, u, biz)
    for key, stype, sid in (("clarification", "clarification", letter.id),
                            ("selection", "selection", selver.id),
                            ("quote", "quote", qv.id)):
        upsert_item(pkg["id"], {"section_key": key, "source_type": stype,
                                "source_id": sid}, tenant_id=t.id, user=u, db=db)
    out = freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert out["status"] == "FROZEN" and out["items"] == 3
    again = freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert again["idempotent"] is True


def test_frozen_rejects_item_change(env):
    db, t, u, biz, letter, selver, qv = env
    letter.status = "CONFIRMED"; db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "clarification", "source_type": "clarification",
                            "source_id": letter.id}, tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                                "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_export_requires_frozen(env):
    db, t, u, biz, *_ = env
    pkg = _mk(db, t, u, biz)
    with pytest.raises(HTTPException) as ei:
        export_zip(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_export_zip_manifest_and_sha(env):
    db, t, u, biz, letter, selver, qv = env
    letter.status = "CONFIRMED"; db.commit()
    _lock_with_snapshot(db, t, qv)
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "clarification", "source_type": "clarification",
                            "source_id": letter.id}, tenant_id=t.id, user=u, db=db)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    resp = export_zip(pkg["id"], tenant_id=t.id, user=u, db=db)
    zf = zipfile.ZipFile(io.BytesIO(resp.body))
    names = zf.namelist()
    assert "manifest.json" in names and len(names) >= 3
    manifest = json.loads(zf.read("manifest.json"))
    for f in manifest["files"]:
        assert hashlib.sha256(zf.read(f["file"])).hexdigest() == f["sha256"]
    # 最小披露：对外成果里不得出现内部成本
    # DOCX 本身是 zip，需解出 word/document.xml 才能看正文
    inner = zipfile.ZipFile(io.BytesIO(zf.read([n for n in names if "quote" in n][0])))
    quote_text = inner.read("word/document.xml").decode("utf-8")
    assert "150" in quote_text              # 投标单价必须出现
    assert "100" not in quote_text          # unit_cost=100 必须被排除（最小披露）


def test_frozen_content_not_affected_by_source_change(env):
    """冻结后修改业务源，导出内容必须不变（真正的不可变快照）。"""
    db, t, u, biz, letter, selver, qv = env
    letter.status = "CONFIRMED"; db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "clarification", "source_type": "clarification",
                            "source_id": letter.id}, tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    before = export_zip(pkg["id"], tenant_id=t.id, user=u, db=db).body

    letter.title = "被篡改的标题"; db.commit()

    after = export_zip(pkg["id"], tenant_id=t.id, user=u, db=db).body
    zb = zipfile.ZipFile(io.BytesIO(before)); za = zipfile.ZipFile(io.BytesIO(after))
    mb = json.loads(zb.read("manifest.json")); ma = json.loads(za.read("manifest.json"))
    assert [f["sha256"] for f in mb["files"]] == [f["sha256"] for f in ma["files"]]


def test_cross_tenant_package_not_found(env):
    db, t, u, biz, *_ = env
    pkg = _mk(db, t, u, biz)
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        get_package(pkg["id"], tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_excluded_item_requires_reason(env):
    db, t, u, biz, *_ = env
    pkg = _mk(db, t, u, biz)
    with pytest.raises(HTTPException) as ei:
        upsert_item(pkg["id"], {"section_key": "proposal", "source_type": "manual",
                                "included": False}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 400


# ---------------------------------------------------------------- 方案与偏差

def _add_proposal(db, t, biz):
    from models import BidAssembly, BidAssemblyVersion, BidManifestItem
    asm = BidAssembly(tenant_id=t.id, tender_id=1, name="技术方案",
                      created_by="t", created_at="now")
    db.add(asm); db.flush()
    ver = BidAssemblyVersion(tenant_id=t.id, bid_assembly_id=asm.id, version_no=1,
                             status="FROZEN", created_by="t", created_at="now")
    db.add(ver); db.flush()
    db.add(BidManifestItem(tenant_id=t.id, assembly_version_id=ver.id,
                           item_key="tech", title="总体技术方案", category="tech",
                           sequence_no=1, required=True,
                           manual_content="采用三层架构，核心交换机双机热备。",
                           created_at="now"))
    db.commit()
    return ver


def test_proposal_draft_rejected(env):
    db, t, u, biz, letter, selver, qv = env
    from models import BidAssembly, BidAssemblyVersion
    asm = BidAssembly(tenant_id=t.id, tender_id=1, name="方案",
                      created_by="t", created_at="now")
    db.add(asm); db.flush()
    ver = BidAssemblyVersion(tenant_id=t.id, bid_assembly_id=asm.id, version_no=1,
                             status="DRAFT", created_by="t", created_at="now")
    db.add(ver); db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "proposal", "source_type": "proposal",
                            "source_id": ver.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert "技术方案" in str(ei.value.detail)


def test_proposal_frozen_content(env):
    db, t, u, biz, letter, selver, qv = env
    ver = _add_proposal(db, t, biz)
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "proposal", "source_type": "proposal",
                            "source_id": ver.id}, tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    detail = get_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    item = next(i for i in detail["items"] if i["section_key"] == "proposal")
    assert "三层架构" in item["content"]
    assert item["content_digest"]


def test_deviation_requires_project_mapping(env):
    db, t, u, biz, letter, selver, qv = env
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "deviation", "source_type": "deviation"},
                tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert "映射" in str(ei.value.detail)


def test_deviation_rendered_from_mapped_project(env):
    db, t, u, biz, letter, selver, qv = env
    from models import CanonicalEntityLink, Product, ProductSpec
    legacy = Project(tenant_id=t.id, name="L", tenderer="x", description="d")
    db.add(legacy); db.flush()
    db.add(CanonicalEntityLink(tenant_id=t.id, legacy_type="project", legacy_id=legacy.id,
                               canonical_type="biz_project", canonical_id=biz.id,
                               link_source="manual", evidence="t", created_by="t",
                               created_at="now"))
    prod = Product(tenant_id=t.id, project_id=legacy.id, name="交换机", brand="H3C")
    db.add(prod); db.flush()
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="交换容量", requirement_value=">=598",
                       our_value="432", match_status="偏差"))
    db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "deviation", "source_type": "deviation"},
                tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    detail = get_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    item = next(i for i in detail["items"] if i["section_key"] == "deviation")
    assert "交换容量" in item["content"] and "偏差" in item["content"]


# ---------------------------------------------------------------- 快照可信性

def test_freeze_rejects_missing_snapshot(env):
    db, t, u, biz, letter, selver, qv = env
    qv.status = "LOCKED"; db.commit()      # 已锁定但没有正式快照
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert "快照" in str(ei.value.detail)


def test_freeze_rejects_tampered_snapshot(env):
    db, t, u, biz, letter, selver, qv = env
    _lock_with_snapshot(db, t, qv, tamper=True)
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert ei.value.detail["code"] == "QUOTE_SNAPSHOT_UNTRUSTED"


def test_freeze_accepts_verified_snapshot(env):
    db, t, u, biz, letter, selver, qv = env
    _lock_with_snapshot(db, t, qv)
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    out = freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert out["status"] == "FROZEN"
    detail = get_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    quote_item = next(i for i in detail["items"] if i["section_key"] == "quote")
    assert "snap" in (quote_item["source_label"] or "")


def test_freeze_rejects_cross_tenant_snapshot(env):
    db, t, u, biz, letter, selver, qv = env
    qv.status = "LOCKED"; db.commit()
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    # 其他租户的快照挂到本版本 → 校验按 (tenant, snapshot) 取不到，必须拒绝
    from models import SubmissionSnapshot
    db.add(SubmissionSnapshot(tenant_id=other.id, snapshot_no=1, payload_json="{}",
                              digest="deadbeef", quote_version_id=qv.id,
                              submitted_by="t", submitted_at="now"))
    db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "quote", "source_type": "quote",
                            "source_id": qv.id}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_export_is_byte_deterministic(env):
    """同一冻结版本两次导出必须字节一致（DOCX 内嵌时间会破坏可复现性）。"""
    import time
    db, t, u, biz, letter, selver, qv = env
    letter.status = "CONFIRMED"; db.commit()
    pkg = _mk(db, t, u, biz)
    upsert_item(pkg["id"], {"section_key": "clarification", "source_type": "clarification",
                            "source_id": letter.id}, tenant_id=t.id, user=u, db=db)
    freeze_package(pkg["id"], tenant_id=t.id, user=u, db=db)
    first = export_zip(pkg["id"], tenant_id=t.id, user=u, db=db).body
    time.sleep(1.2)                      # 跨过秒边界，暴露时间戳漂移
    second = export_zip(pkg["id"], tenant_id=t.id, user=u, db=db).body

    def docs(blob):
        zf = zipfile.ZipFile(io.BytesIO(blob))
        return {n: hashlib.sha256(zf.read(n)).hexdigest()
                for n in zf.namelist() if n.endswith(".docx")}

    # 正文文件必须逐字节一致（manifest 含导出时间，允许不同）
    assert docs(first) == docs(second)
