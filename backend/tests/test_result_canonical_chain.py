"""TASK-V1.3.0-LOCAL-DELIVERY-WAVE-1-002 — Canonical Project Result Chain 测试矩阵。

锁死 Result Center / V11 Result 的 canonical authority chain（不 mock 授权路径）：

权威收敛断言：
- 项目唯一权威 = BizProject；结果唯一事实源 = SubmissionEvidence（V11 写入）；
- Result Center（/api/results）消费 canonical BizProject + SubmissionEvidence，
  不再因 legacy projects 为空而返回空（N-BID-RESULT-EMPTY 收口）；
- 跨租户 / 不存在 / 匿名 / 未授权 一律 fail-closed；
- legacy Project 不得重新成为业务权威；无第二写权威。

测试隔离：独立 :memory: SQLite + StaticPool + dependency_overrides；
真实登录 + 真实 LegacyUserMembership + 真实 RBAC + 真实 ORM，无 skip/xfail/assert True。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import seed as seed_mod
import main as app_main
import canonical_view as view
from models import (
    Tenant, BizProject, Tender, SubmissionEvidence, BidResult, Project,
    LegacyUserMembership, User,
)


@pytest.fixture()
def env(monkeypatch):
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
    import rbac as _rbac
    _rbac.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


# --------------------------------------------------------------------------
# 装置
# --------------------------------------------------------------------------

def _login(c, username="admin", password="123456"):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, code, status="active"):
    t = Tenant(name=f"租户{code}", code=code, status=status)
    db.add(t)
    db.commit()
    return t


def _member(db, username, tenant, role_code="member"):
    """把既有登录用户挂到租户，并建立「真主体 + 真权限」链（Phase 40 起）。

    v11 决策/提交/结果三个关键动作已改为服务端身份 + RBAC 断言，
    因此测试必须构造：TenantUser（主体）→ Role+权限 → Membership →
    LegacyUserMembership(tenant_user_id 桥)。仅挂 LegacyMembership 会 403。
    """
    import rbac as rbac_service
    from models import Membership, Organization, Role, TenantUser
    from auth import hash_password

    u = db.query(User).filter(User.username == username).first()
    tu = TenantUser(tenant_id=tenant.id, username=f"{tenant.code}#{username}",
                    name=username, password_hash=hash_password("pw"),
                    status="active")
    db.add(tu)
    db.commit()
    db.refresh(tu)

    role = Role(tenant_id=tenant.id, code=f"{tenant.code}-{role_code}",
                name=f"{tenant.code} {role_code}", is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for perm in ("bid.decision", "bid.submit", "bid.result", "project.read"):
        rbac_service.assign_permission_to_role(db, role.id, perm)

    org = Organization(tenant_id=tenant.id, code=f"{tenant.code}-org",
                       name=f"{tenant.code} org")
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=tenant.id,
                                tenant_user_id=tu.id, role_code=role_code))
    db.commit()
    return u


def _biz_project(db, tenant, name="项目A", code="P1", status="active"):
    bp = BizProject(tenant_id=tenant.id, name=name, code=code, status=status)
    db.add(bp)
    db.commit()
    return bp


def _tender(db, tenant, bp, tenderer="招标单位X", agency="代理Y", budget=100.0):
    t = Tender(tenant_id=tenant.id, biz_project_id=bp.id, title="招标A",
               tenderer=tenderer, agency=agency, budget=budget)
    db.add(t)
    db.commit()
    return t


def _evidence(db, tenant, bp, result="won", recorded_by="tester", **kw):
    ev = SubmissionEvidence(
        tenant_id=tenant.id, project_id=bp.id, evidence_type="result",
        result=result, recorded_by=recorded_by,
        rank=kw.get("rank"), bid_amount=kw.get("bid_amount"),
        award_amount=kw.get("award_amount"),
        procuring_unit=kw.get("procuring_unit"),
        agency_unit=kw.get("agency_unit"),
        reference=kw.get("reference"))
    db.add(ev)
    db.commit()
    return ev


def _hdr(auth, tenant):
    return {**auth, "X-Tenant-ID": str(tenant.id)}


# --------------------------------------------------------------------------
# A. canonical BizProject result happy path（Result Center 消费 canonical）
# --------------------------------------------------------------------------

class TestCanonicalResultHappyPath:
    def test_results_lists_biz_project(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A1")
        _member(db, "admin", t)
        bp = _biz_project(db, t, name="中标项目")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code == 200, r.text
        names = [it["name"] for it in r.json()["items"]]
        assert "中标项目" in names

    def test_results_reads_canonical_evidence(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A2")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        _evidence(db, t, bp, result="won", bid_amount=500.0)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code == 200, r.text
        item = next(i for i in r.json()["items"] if i["id"] == bp.id)
        assert item["result"] is not None
        assert item["result"]["result"] == "won"

    def test_results_empty_when_no_evidence(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A3")
        _member(db, "admin", t)
        _biz_project(db, t)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code == 200
        assert r.json()["items"][0]["result"] is None

    def test_results_summary_counts(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A4")
        _member(db, "admin", t)
        bp1 = _biz_project(db, t, name="P1", code="P1")
        bp2 = _biz_project(db, t, name="P2", code="P2")
        _evidence(db, t, bp1, result="won", bid_amount=100.0)
        _evidence(db, t, bp2, result="lost")
        r = c.get("/api/results", headers=_hdr(auth, t))
        s = r.json()["summary"]
        assert s["total"] == 2
        assert s["won"] == 1
        assert s["lost"] == 1
        assert s["won_amount"] == 100.0
        assert s["win_rate"] == 50.0

    def test_results_won_amount_prefers_award(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A5")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        _evidence(db, t, bp, result="won", bid_amount=100.0, award_amount=120.0)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["won_amount"] == 120.0

    def test_results_tenderer_from_canonical_tender(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A6")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        _tender(db, t, bp, tenderer="国家电力", agency="中代理", budget=888.0)
        r = c.get("/api/results", headers=_hdr(auth, t))
        item = r.json()["items"][0]
        assert item["tenderer"] == "国家电力"
        assert item["agency"] == "中代理"
        assert item["budget"] == 888.0

    def test_results_purchase_unit_mapped(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A7")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        _evidence(db, t, bp, result="won", procuring_unit="采购中心")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["result"]["purchase_unit"] == "采购中心"

    def test_results_latest_evidence_per_project(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A8")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        _evidence(db, t, bp, result="lost")
        _evidence(db, t, bp, result="won")  # 后写为最新
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["result"]["result"] == "won"

    def test_results_in_progress_count(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A9")
        _member(db, "admin", t)
        _biz_project(db, t, name="active", code="a", status="active")
        _biz_project(db, t, name="closed", code="c", status="closed")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["in_progress"] == 1

    def test_results_biz_project_id_exposed(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "A10")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["biz_project_id"] == bp.id


# --------------------------------------------------------------------------
# B. 关键收口：Result Center 不再因 legacy projects 为空而返回空
# --------------------------------------------------------------------------

class TestNoMoreLegacyEmpty:
    def test_results_nonempty_despite_empty_legacy_projects(self, env):
        """N-BID-RESULT-EMPTY 收口：legacy projects 为空但 BizProject 有数据 → 结果中心非空。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "B1")
        _member(db, "admin", t)
        bp = _biz_project(db, t, name="canonical项目")
        _evidence(db, t, bp, result="won")
        # 断言该租户下确无 legacy Project 行
        assert db.query(Project).filter(Project.tenant_id == t.id).count() == 0
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code == 200
        assert r.json()["summary"]["total"] == 1
        assert r.json()["summary"]["won"] == 1

    def test_results_ignores_legacy_project_rows(self, env):
        """legacy Project 行不再成为结果中心权威来源（不重复计数）。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "B2")
        _member(db, "admin", t)
        bp = _biz_project(db, t, name="canonical")
        # 同时存在一行 legacy Project（权威收敛后不应计入结果中心 items）
        legacy = Project(name="legacy项目", tenant_id=t.id, status="进行中")
        db.add(legacy)
        db.commit()
        r = c.get("/api/results", headers=_hdr(auth, t))
        names = [it["name"] for it in r.json()["items"]]
        assert "canonical" in names
        assert "legacy项目" not in names
        assert r.json()["summary"]["total"] == 1

    def test_results_ignores_legacy_bid_result(self, env):
        """legacy BidResult 不经显式桥不得投影为 canonical 结果。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "B3")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        legacy = Project(name="LP", tenant_id=t.id)
        db.add(legacy)
        db.commit()
        db.add(BidResult(project_id=legacy.id, result="中标", bid_amount=999.0))
        db.commit()
        r = c.get("/api/results", headers=_hdr(auth, t))
        # BizProject 无 canonical evidence → result None， legacy BidResult 不得漏入
        item = next(i for i in r.json()["items"] if i["id"] == bp.id)
        assert item["result"] is None
        assert r.json()["summary"]["won"] == 0


# --------------------------------------------------------------------------
# C. V11 result canonical write/read
# --------------------------------------------------------------------------

class TestV11CanonicalWriteRead:
    def _setup(self, env, code):
        c, db = env
        auth = _login(c)
        t = _tenant(db, code)
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        return c, db, auth, t, bp

    def test_v11_write_then_results_read(self, env):
        c, db, auth, t, bp = self._setup(env, "C1")
        # V11 canonical 写
        w = c.post(f"/api/v11/projects/{bp.id}/result",
                   json={"tenant_id": t.id, "result": "won", "recorded_by": "tester",
                         "bid_amount": 200.0}, headers=auth)
        assert w.status_code == 200, w.text
        # Result Center canonical 读
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["won"] == 1

    def test_v11_result_persists_biz_project_id(self, env):
        c, db, auth, t, bp = self._setup(env, "C2")
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "tester"},
               headers=auth)
        ev = db.query(SubmissionEvidence).filter_by(tenant_id=t.id).first()
        assert ev.project_id == bp.id

    def test_v11_result_read_back(self, env):
        c, db, auth, t, bp = self._setup(env, "C3")
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "lost", "recorded_by": "tester"},
               headers=auth)
        r = c.get(f"/api/v11/projects/{bp.id}/results?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200
        assert r.json()[0]["result"] == "lost"

    def test_v11_duplicate_result_appends_evidence(self, env):
        c, db, auth, t, bp = self._setup(env, "C4")
        for _ in range(2):
            c.post(f"/api/v11/projects/{bp.id}/result",
                   json={"tenant_id": t.id, "result": "won", "recorded_by": "tester"},
                   headers=auth)
        n = db.query(SubmissionEvidence).filter_by(tenant_id=t.id, project_id=bp.id).count()
        assert n == 2  # 既有契约：每次 result 追加一条 evidence

    def test_v11_result_invalid_value_400(self, env):
        c, db, auth, t, bp = self._setup(env, "C5")
        r = c.post(f"/api/v11/projects/{bp.id}/result",
                   json={"tenant_id": t.id, "result": "maybe", "recorded_by": "tester"},
                   headers=auth)
        assert r.status_code == 400


# --------------------------------------------------------------------------
# D. tenant isolation / fail-closed
# --------------------------------------------------------------------------

class TestTenantIsolation:
    def test_results_cross_tenant_not_visible(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "DA")
        tb = _tenant(db, "DB")
        _member(db, "admin", ta)
        bpb = _biz_project(db, tb, name="租户B项目")
        _evidence(db, tb, bpb, result="won")
        # admin 仅属租户 A，请求 A → 看不到 B 的项目/结果
        r = c.get("/api/results", headers=_hdr(auth, ta))
        assert r.status_code == 200
        assert r.json()["summary"]["total"] == 0
        assert r.json()["summary"]["won"] == 0

    def test_results_cross_tenant_header_denied(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "DA2")
        tb = _tenant(db, "DB2")
        _member(db, "admin", ta)
        _biz_project(db, tb)
        # 用 B 的 X-Tenant-ID 头但 admin 不属于 B → 404（不泄露存在性）
        r = c.get("/api/results", headers=_hdr(auth, tb))
        assert r.status_code in (403, 404)

    def test_results_evidence_tenant_filtered(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "DA3")
        tb = _tenant(db, "DB3")
        _member(db, "admin", ta)
        bpa = _biz_project(db, ta, name="A项目")
        bpb = _biz_project(db, tb, name="B项目")
        _evidence(db, ta, bpa, result="won")
        _evidence(db, tb, bpb, result="won")
        r = c.get("/api/results", headers=_hdr(auth, ta))
        assert r.json()["summary"]["won"] == 1
        assert r.json()["items"][0]["name"] == "A项目"

    def test_v11_cross_tenant_project_denied(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "DA4")
        tb = _tenant(db, "DB4")
        _member(db, "admin", ta)
        bpb = _biz_project(db, tb)
        # 用租户 B 的 project_id 但 tenant_id=A → require_biz_project 跨租户 404
        r = c.post(f"/api/v11/projects/{bpb.id}/result",
                   json={"tenant_id": ta.id, "result": "won", "recorded_by": "x"},
                   headers=auth)
        assert r.status_code in (403, 404)
        assert db.query(SubmissionEvidence).filter_by(project_id=bpb.id).count() == 0

    def test_v11_nonexistent_project_404(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "DA5")
        _member(db, "admin", t)
        r = c.post("/api/v11/projects/99999/result",
                   json={"tenant_id": t.id, "result": "won", "recorded_by": "x"},
                   headers=auth)
        assert r.status_code == 404

    def test_results_anonymous_401(self, env):
        c, db = env
        t = _tenant(db, "DA6")
        _biz_project(db, t)
        r = c.get("/api/results", headers={"X-Tenant-ID": str(t.id)})
        assert r.status_code == 401

    def test_results_no_membership_denied(self, env):
        c, db = env
        auth = _login(c)
        t = _tenant(db, "DA7")
        _biz_project(db, t)  # admin 无该租户成员关系
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code in (403, 404)


# --------------------------------------------------------------------------
# E. forged actor / forged tenant
# --------------------------------------------------------------------------

class TestForgedActorTenant:
    def test_forged_tenant_header_ignored(self, env):
        """伪造 X-Tenant-ID 为他人租户 → fail closed，不得越权读取。"""
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "EA")
        tb = _tenant(db, "EB")
        _member(db, "admin", ta)
        bpb = _biz_project(db, tb, name="他人项目")
        _evidence(db, tb, bpb, result="won")
        r = c.get("/api/results", headers=_hdr(auth, tb))
        assert r.status_code in (403, 404)

    def test_v11_recorded_by_client_not_auth(self, env):
        """recorded_by 来自请求体但授权判定依赖服务端 principal，不依赖该字段。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "EA2")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        # recorded_by 伪造他人 → 授权仍按服务端会话，不应因此获得额外权限
        r = c.post(f"/api/v11/projects/{bp.id}/result",
                   json={"tenant_id": t.id, "result": "won", "recorded_by": "FORGED_ADMIN"},
                   headers=auth)
        assert r.status_code == 200  # 已授权用户可写，recorded_by 仅记录非授权依据
        # 跨租户伪造则不通过（见 D 组）

    def test_forged_tenant_body_v11_denied(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "EA3")
        tb = _tenant(db, "EB3")
        _member(db, "admin", ta)
        bpb = _biz_project(db, tb)
        # body tenant_id=B 但 project 属 B 而用户不属 B
        r = c.post(f"/api/v11/projects/{bpb.id}/result",
                   json={"tenant_id": tb.id, "result": "won", "recorded_by": "x"},
                   headers=auth)
        assert r.status_code in (403, 404)


# --------------------------------------------------------------------------
# F. canonical/legacy authority consistency + 无第二权威
# --------------------------------------------------------------------------

class TestAuthorityConsistency:
    def test_result_view_marks_biz_project_id(self, env):
        c, db = env
        t = _tenant(db, "FA")
        bp = _biz_project(db, t)
        ev = _evidence(db, t, bp, result="won")
        rows = view.result_view(db, t.id)
        assert rows[0]["biz_project_id"] == bp.id
        assert rows[0]["project_id"] == bp.id

    def test_result_view_tenant_scoped(self, env):
        c, db = env
        ta = _tenant(db, "FA2")
        tb = _tenant(db, "FB2")
        bpa = _biz_project(db, ta)
        bpb = _biz_project(db, tb)
        _evidence(db, ta, bpa, result="won")
        _evidence(db, tb, bpb, result="lost")
        rows = view.result_view(db, ta.id)
        assert len(rows) == 1
        assert rows[0]["result"] == "won"

    def test_evidence_fk_not_legacy_projects(self, env):
        """模型声明：SubmissionEvidence.project_id 不得再声明指向 legacy projects.id 的 FK。"""
        col = SubmissionEvidence.__table__.c.project_id
        fks = {str(fk.column) for fk in col.foreign_keys}
        assert "projects.id" not in fks

    def test_evidence_write_biz_id_no_legacy_project_required(self, env):
        """向 SubmissionEvidence 写 BizProject.id 不要求 legacy Project 行存在。"""
        c, db = env
        t = _tenant(db, "FA4")
        bp = _biz_project(db, t)
        assert db.query(Project).filter(Project.id == bp.id).count() == 0
        ev = _evidence(db, t, bp, result="won")
        assert ev.project_id == bp.id  # 成功写入，无 FK 阻塞

    def test_legacy_project_not_resurrected_as_authority(self, env):
        """canonical 结果链不创建任何 legacy Project 行（无第二写权威）。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "FA5")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        before = db.query(Project).count()
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "tester"},
               headers=auth)
        c.get("/api/results", headers=_hdr(auth, t))
        assert db.query(Project).count() == before  # 未新增 legacy Project

    def test_results_and_v11_consistent(self, env):
        """Result Center 与 V11 results 读取同一 canonical 事实源，结果一致。"""
        c, db = env
        auth = _login(c)
        t = _tenant(db, "FA6")
        _member(db, "admin", t)
        bp = _biz_project(db, t)
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "tester"},
               headers=auth)
        rc = c.get("/api/results", headers=_hdr(auth, t)).json()
        v11 = c.get(f"/api/v11/projects/{bp.id}/results?tenant_id={t.id}",
                    headers=auth).json()
        assert rc["items"][0]["result"]["result"] == v11[0]["result"] == "won"
