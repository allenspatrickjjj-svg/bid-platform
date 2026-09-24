"""Phase 33.5 — biddoc/apply 切换（Parser/AI Draft Pipeline）安全矩阵。

强制覆盖（docs/phase-33-structured-tender-analysis-spec.md §5/§9）：

    未切换：legacy 兼容写 score_items（保留兼容读）
    切换后：NEW legacy score_items writes = 0   (LEGACY_SCORE_NEW_WRITES=0)
    切换后：score dual-write = 0               (SCORE_DUAL_WRITE=0)
    切换后：评分项投影 canonical score_items_v2 (单一写侧)
    切换后：解析 → draft/pending-review 分析（AI 不直接 CONFIRMED）
    切换后：确认需人工（draft → 人工 confirm 才 CONFIRMED）
    跨租户 project → 404

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import canonical_cutover as cutover
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    BizScoreItem, LegacyUserMembership, Membership, Organization, Project, Role,
    ScoreCard, ScoreItem, Tender, TenantUser, User,
)
import main as app_main


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _admin(db):
    return db.query(User).filter(User.username == "admin").first()


def _join(db, tenant_id, principal, codes=(), role_code="apply-ops", bind=True):
    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id if (principal is not None and bind) else None
    db.commit()
    if codes:
        org = Organization(tenant_id=tenant_id,
                           code=f"org-{tenant_id}-{principal.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for code in codes:
            rbac_service.assign_permission_to_role(db, role.id, code)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=principal.id, role_code=role_code))
    db.commit()


def _project(db, tenant_id, name="项目X"):
    p = Project(tenant_id=tenant_id, name=name, status="进行中")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _tender(db, tenant_id, title):
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主", status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _payload(project_id, tender_id=None):
    d = {
        "project_id": project_id,
        "score_items": [
            {"category": "技术", "name": "技术方案", "max": 15, "requirement": "架构合理"},
            {"category": "商务", "name": "售后服务", "max": 10, "requirement": "7x24"},
            {"category": "价格", "name": "投标报价", "max": 25, "requirement": "最低价"},
        ],
        "tasks": [{"name": "编制方案", "assignee": "张三", "deadline": "09-12", "status": "未开始"}],
    }
    if tender_id:
        d["tender_id"] = tender_id
    return d


ALL_PERMS = ("analysis.read", "analysis.edit", "analysis.confirm",
             "analysis.link_score", "analysis.link_strategy", "bridge.manage")


class TestBiddocApplyCutover:

    def test_legacy_write_when_not_cutover(self, client):
        """未切换（score_card OFF）：写 legacy score_items（兼容保留）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-apply-off")
        principal = _principal(db, t.id, "principal-off")
        _join(db, t.id, principal, ALL_PERMS)  # require_legacy_tenant 需成员关系
        p = _project(db, t.id)
        pid = p.id  # 端点内部 commit 使 p 过期 → POST 前捕获主键，POST 后只用 pid
        r = c.post("/api/biddoc/apply", json=_payload(pid), headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["score_cutover"] is False
        assert body["created_scores"] == 3
        assert body["created_canonical_scores"] == 0
        # legacy score_items 真实落库
        legacy = db.query(ScoreItem).filter(ScoreItem.project_id == pid).all()
        assert len(legacy) == 3
        # 未写 canonical
        assert db.query(BizScoreItem).filter(BizScoreItem.tenant_id == t.id).count() == 0

    def test_zero_legacy_write_and_no_dual_write_after_cutover(self, client):
        """切换后：legacy score_items 新写=0、dual-write=0、canonical 投影=3。"""
        c, db = client
        auth, t, principal = None, None, None
        auth = _login(c)
        t = _tenant(db, "t-apply-on")
        principal = _principal(db, t.id, "principal-apply")
        _join(db, t.id, principal, ALL_PERMS)
        p = _project(db, t.id)
        tender = _tender(db, t.id, p.name)
        pid = p.id  # 端点内部 commit 使 p 过期 → POST 前捕获主键
        # 打开 score_card 切换
        cutover.set_enabled(db, t.id, "score_card", True, updated_by="test")
        r = c.post("/api/biddoc/apply", json=_payload(pid, tender.id),
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["score_cutover"] is True
        assert body["created_scores"] == 0            # legacy 新写 = 0
        assert body["created_canonical_scores"] == 3  # canonical 投影
        # LEGACY_SCORE_NEW_WRITES = 0
        assert db.query(ScoreItem).filter(ScoreItem.project_id == pid).count() == 0
        # SCORE_DUAL_WRITE = 0：canonical 有 3，legacy 0（任一时刻单写侧）
        canon = db.query(BizScoreItem).filter(BizScoreItem.tenant_id == t.id).all()
        assert len(canon) == 3
        # 任务仍写 legacy
        assert body["created_tasks"] == 1

    def test_draft_analysis_not_confirmed_after_cutover(self, client):
        """切换后解析 → draft/pending-review 分析；AI 不直接 CONFIRMED；人工确认才 CONFIRMED。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-apply-draft")
        principal = _principal(db, t.id, "principal-draft")
        _join(db, t.id, principal, ALL_PERMS)
        p = _project(db, t.id)
        tender = _tender(db, t.id, p.name)
        cutover.set_enabled(db, t.id, "score_card", True, updated_by="test")
        r = c.post("/api/biddoc/apply", json=_payload(p.id, tender.id),
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        vid = r.json()["analysis_version_id"]
        assert vid is not None
        # 草稿为 PENDING_REVIEW，非 CONFIRMED（AI_CONFIRMED_FACT=0）
        detail = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                       headers=_hdr(auth, t.id)).json()
        assert detail["status"] == "PENDING_REVIEW"
        assert detail["confirmed_by"] is None
        assert detail["created_by"]  # 服务端派生
        domains = {it["domain"] for it in detail["items"]}
        assert domains == {"TECHNICAL", "BUSINESS", "PRICE"}
        # 存在未决 item → 直接 confirm 被阻塞（409）；须先人工确认每条 item。
        rc = c.post(f"/api/analysis-versions/{vid}/confirm", json={}, headers=_hdr(auth, t.id))
        assert rc.status_code == 409, rc.text

    def test_cross_tenant_project_denied(self, client):
        """apply 到他租户 project → 404。"""
        c, db = client
        auth = _login(c)
        t1 = _tenant(db, "t-apply-a")
        t2 = _tenant(db, "t-apply-b")
        p2 = _project(db, t2.id, "他租户项目")
        r = c.post("/api/biddoc/apply", json=_payload(p2.id), headers=_hdr(auth, t1.id))
        assert r.status_code == 404, r.text

    def test_cutover_requires_tender_or_same_name(self, client):
        """切换后无 tender_id 且无同名 canonical Tender → 400（不编造 tender 归属）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-apply-notender")
        principal = _principal(db, t.id, "principal-nt")
        _join(db, t.id, principal, ALL_PERMS)
        p = _project(db, t.id, "无对应Tender的项目")
        cutover.set_enabled(db, t.id, "score_card", True, updated_by="test")
        r = c.post("/api/biddoc/apply", json=_payload(p.id), headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
