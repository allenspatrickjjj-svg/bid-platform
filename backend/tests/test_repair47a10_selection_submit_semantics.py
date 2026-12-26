"""REPAIR-47A-10 — 选型 ``submit`` 空版本语义实证。

## 背景（为什么不直接加门禁）

REPAIR-47A-09 给报价域加了"提交评审前必须可算价"的前置门禁，理由是：
``submit_for_review`` 只校验状态，而 ``lock`` 才做 D1/算价校验，于是
「MANUAL 缺单价」的版本进了 PENDING_REVIEW 却**永远锁不住** —— 评审队列里
沉淀死版本，属真实缺陷。

选型域出现**形态相同**的现象：``POST /api/selection-versions/{id}/submit``
对 0 需求 0 候选的空版本返回 200 REVIEWING，而 ``confirm_version`` 第一道
业务校验就是"该版本没有任何选型需求，无法确认"。表面看同样是"进了评审却
永远确认不了"。

## 判定依据（本文件锁死的两条事实）

差别在**可编辑集合**：

- 报价：``quote_items`` 的写入被 DRAFT 门禁锁住 → PENDING_REVIEW 无法再补行 → 死路。
- 选型：``EDITABLE_VERSION_STATUSES = ("DRAFT", "REVIEWING")``
  （``selection_service.py:47``），``add_requirement`` / ``add_candidate`` /
  ``upsert_match`` / ``review_match`` 全部走 ``_require_editable`` →
  **REVIEWING 状态下仍可补齐需求、候选与匹配** → 不是死路，可自愈。

因此**不**给选型 submit 加"必须有需求"的硬门禁：那会禁掉"先提交评审、
再由评审方补需求"的合法协作路径，属于把 U 类业务语义当缺陷改。本文件把
这条语义固化为回归，避免后人照搬报价域的修复而误伤。

保留为 REPORTED 的真实不对称（未改）：``submit`` 与 ``confirm`` 的前置条件
不对齐 —— 空版本可以提交、不能确认。属 UX 提示问题，非状态机不可达。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, TenantUser, User,
)
import main as app_main

ALL_PERMS = ("selection.read", "selection.write", "selection.review",
             "selection.confirm")


@pytest.fixture()
def fresh(monkeypatch):
    """每个用例独立内存库 + 覆盖 get_db + 重定向 seed.SessionLocal。

    ``seed.ensure_default_users()`` 内部自己调 ``SessionLocal()``，不重定向就会
    写进 conftest 指定的另一个临时库，登录必然失败 —— 这一步不能省。
    """
    tmp_engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
    import tenant as tenant_service
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _join(db, tenant_id, principal, codes=ALL_PERMS):
    """复用 phase35 的身份桥范式：LegacyUserMembership.tenant_user_id + 租户自定义角色。"""
    admin = db.query(User).filter(User.username == "admin").first()
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id
    db.commit()
    org = Organization(tenant_id=tenant_id,
                       code=f"org-{tenant_id}-{principal.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    role_code = "selection-ops"
    role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in codes:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-submit")
    p = _principal(db, t.id, "principal-submit")
    _join(db, t.id, p)
    from models import Tender
    tender = Tender(tenant_id=t.id, title="招标-提交语义", tenderer="业主",
                    status="analyzing")
    db.add(tender)
    db.commit()
    db.refresh(tender)
    return auth, t, tender


def _selection(client, auth, tenant, tender):
    r = client.post("/api/selections",
                    json={"tenant_id": tenant.id, "tender_id": tender.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _version(client, auth, tenant, selection_id):
    r = client.post(f"/api/selections/{selection_id}/versions",
                    json={"tenant_id": tenant.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _product(db, tenant_id, name):
    from models import CanonicalProduct
    p = CanonicalProduct(tenant_id=tenant_id, name=name, brand="B", model="M",
                         manufacturer="F", status="active",
                         created_by="seed", created_at="2026-01-01 00:00")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _run_empty_submit_then_confirm(client, db):
    """建立返回给三个用例共用的观测结果，避免重复样板。"""
    auth, tenant, tender = _setup(client, db)
    sel = _selection(client, auth, tenant, tender)
    ver = _version(client, auth, tenant, sel["id"])

    # 1) 空版本提交
    r_submit = client.post(f"/api/selection-versions/{ver['id']}/submit",
                           json={"tenant_id": tenant.id},
                           headers=_hdr(auth, tenant.id))

    # 2) 空版本确认（无候选，先看拒绝形态；缺 candidate_id 会先被参数校验拦，
    #    因此这里给一个不存在的 candidate_id 也要能拿到业务错误）
    r_confirm_empty = client.post(f"/api/selection-versions/{ver['id']}/confirm",
                                  json={"tenant_id": tenant.id, "candidate_id": 999999},
                                  headers=_hdr(auth, tenant.id))
    return auth, tenant, tender, sel, ver, r_submit, r_confirm_empty


def test_fact1_empty_submit_status(fresh):
    """事实一：空版本 submit → 200 且状态 REVIEWING。

    记录现状，**不是**要修的行为。若未来有人给 submit 加"必须有需求"门禁，
    这个用例会红，从而强制重新论证（见模块 docstring 的可编辑集合判据）。
    """
    c, db = fresh
    auth, tenant, tender, sel, ver, r_submit, _ = _run_empty_submit_then_confirm(c, db)
    assert r_submit.status_code == 200, r_submit.text
    assert r_submit.json()["status"] == "REVIEWING"
    # 落库核对，不信 HTTP body
    from models import ProductSelectionVersion
    row = (db.query(ProductSelectionVersion)
           .filter(ProductSelectionVersion.id == ver["id"]).first())
    assert row.status == "REVIEWING"


def test_fact2_confirm_empty_is_business_error(fresh):
    """事实二：空版本确认是业务拒绝（4xx），绝不 500，绝不成功，且不污染状态。"""
    c, db = fresh
    auth, tenant, tender, sel, ver, _, r_confirm = _run_empty_submit_then_confirm(c, db)
    assert r_confirm.status_code != 500, r_confirm.text
    # 无候选 → 候选归属校验先失败（404）；若有候选才走到"没有需求"（409）。
    # 两条都属于业务拒绝，关键是不得 200。
    assert r_confirm.status_code in (404, 409), r_confirm.text
    if r_confirm.status_code == 409:
        assert "需求" in r_confirm.json()["detail"] or \
               "候选" in r_confirm.json()["detail"]
    from models import ProductSelectionVersion
    row = (db.query(ProductSelectionVersion)
           .filter(ProductSelectionVersion.id == ver["id"]).first())
    assert row.status == "REVIEWING"
    assert row.confirmed_by is None


def test_fact3_reviewing_editable_then_confirm_succeeds(fresh):
    """事实三（核心判据）：REVIEWING 内补需求+候选+匹配+复核 → 确认成功。

    此用例通过 = "空版本可提交"不构成不可达状态 → **不得**照搬报价域门禁。
    """
    c, db = fresh
    auth, tenant, tender = _setup(c, db)
    sel = _selection(c, auth, tenant, tender)
    ver = _version(c, auth, tenant, sel["id"])

    # 空版本先提交 → REVIEWING
    r = c.post(f"/api/selection-versions/{ver['id']}/submit",
               json={"tenant_id": tenant.id},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200 and r.json()["status"] == "REVIEWING"

    # REVIEWING 状态下补内容（证明 _require_editable 允许 REVIEWING）
    r_req = c.post(f"/api/selection-versions/{ver['id']}/requirements",
                   json={"tenant_id": tenant.id,
                         "normalized_requirement": "支持 10Gbps 上行",
                         "required_value": "10", "unit": "Gbps",
                         "operator": ">=", "enforcement": "HARD"},
                   headers=_hdr(auth, tenant.id))
    assert r_req.status_code == 200, r_req.text
    req_id = r_req.json()["id"]

    prod = _product(db, tenant.id, "交换机X")
    r_cand = c.post(f"/api/selection-versions/{ver['id']}/candidates",
                    json={"tenant_id": tenant.id,
                          "canonical_product_id": prod.id},
                    headers=_hdr(auth, tenant.id))
    assert r_cand.status_code == 200, r_cand.text
    cand_id = r_cand.json()["id"]

    r_match = c.post(f"/api/selection-versions/{ver['id']}/matches",
                     json={"tenant_id": tenant.id,
                           "requirement_id": req_id,
                           "candidate_id": cand_id,
                           "actual_value": "10", "unit": "Gbps",
                           "comparison_operator": ">=",
                           "evaluation_method": "deterministic"},
                     headers=_hdr(auth, tenant.id))
    assert r_match.status_code == 200, r_match.text
    match_id = r_match.json()["id"]

    r_review = c.post(f"/api/selection-matches/{match_id}/review",
                      json={"tenant_id": tenant.id,
                            "status": "COMPLIANT",
                            "evidence_ref": "datasheet:p1"},
                      headers=_hdr(auth, tenant.id))
    assert r_review.status_code == 200, r_review.text

    # 补齐后确认应当成功
    r_confirm = c.post(f"/api/selection-versions/{ver['id']}/confirm",
                       json={"tenant_id": tenant.id,
                             "candidate_id": cand_id,
                             "rationale": "补齐后确认"},
                       headers=_hdr(auth, tenant.id))
    assert r_confirm.status_code == 200, r_confirm.text

    from models import ProductSelectionVersion, SelectedProductSnapshot
    row = (db.query(ProductSelectionVersion)
           .filter(ProductSelectionVersion.id == ver["id"]).first())
    assert row.status == "CONFIRMED"
    assert row.confirmed_by  # server-derived，非客户端声明
    snap_n = (db.query(SelectedProductSnapshot)
              .filter(SelectedProductSnapshot.selection_version_id == ver["id"])
              .count())
    assert snap_n == 1
