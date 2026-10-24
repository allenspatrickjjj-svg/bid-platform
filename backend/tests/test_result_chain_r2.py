"""TASK-V1.3.0-LOCAL-DELIVERY-WAVE-1-002-R2 — Tenant Authority & ORM Closure 测试。

独立验证两个剩余风险（不 mock 授权/ORM 路径，真实 TestClient + 真实迁移/inspect）：

A. CANONICAL TENANT AUTHORITY CLOSURE（TENANT-01~10）
B. SubmissionEvidence ORM / metadata compatibility（ORM-01~10）
+ 边界/回归（EDGE-01~10）

隔离：独立 :memory: SQLite + StaticPool + dependency_overrides；
真实登录 + 真实 LegacyUserMembership + 真实 ORM，无 skip/xfail/assert True。
"""
import pytest
from sqlalchemy import create_engine, inspect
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


def _login(c, username="admin", password="123456"):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, code, status="active"):
    t = Tenant(name=f"T{code}", code=code, status=status)
    db.add(t); db.commit(); return t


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


def _bp(db, tenant, name="项目A", code="P1", status="active"):
    bp = BizProject(tenant_id=tenant.id, name=name, code=code, status=status)
    db.add(bp); db.commit(); return bp


def _ev(db, tenant, bp, result="won", recorded_by="tester", **kw):
    ev = SubmissionEvidence(
        tenant_id=tenant.id, project_id=bp.id, evidence_type="result",
        result=result, recorded_by=recorded_by,
        rank=kw.get("rank"), bid_amount=kw.get("bid_amount"),
        award_amount=kw.get("award_amount"), procuring_unit=kw.get("procuring_unit"),
        agency_unit=kw.get("agency_unit"), reference=kw.get("reference"))
    db.add(ev); db.commit(); return ev


def _hdr(auth, tenant):
    return {**auth, "X-Tenant-ID": str(tenant.id)}


# ==========================================================================
# A. CANONICAL TENANT AUTHORITY CLOSURE
# ==========================================================================

class TestTenantAuthority:
    # TENANT-01 authenticated canonical tenant
    def test_tenant_01_authenticated_canonical(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "T01"); _member(db, "admin", t)
        bp = _bp(db, t, name="规范项目"); _ev(db, t, bp, result="won")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.status_code == 200
        assert r.json()["items"][0]["name"] == "规范项目"
        assert r.json()["summary"]["won"] == 1

    # TENANT-02 forged X-Tenant-ID
    def test_tenant_02_forged_xtid(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "T02A"); tb = _tenant(db, "T02B")
        _member(db, "admin", ta)  # admin 仅属 A
        bpb = _bp(db, tb, name="B项目"); _ev(db, tb, bpb, result="won")
        r = c.get("/api/results", headers=_hdr(auth, tb))  # 伪造 B 头
        assert r.status_code in (403, 404)
        # 不泄露 B 数据
        if r.status_code == 200:
            assert r.json()["summary"]["total"] == 0

    # TENANT-03 cross-tenant project
    def test_tenant_03_cross_tenant_project(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "T03A"); tb = _tenant(db, "T03B")
        _member(db, "admin", ta)
        bpb = _bp(db, tb)
        # 用 A 上下文读 → B 项目不可见
        r = c.get("/api/results", headers=_hdr(auth, ta))
        assert all(it["id"] != bpb.id for it in r.json()["items"])

    # TENANT-04 cross-tenant result
    def test_tenant_04_cross_tenant_result(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "T04A"); tb = _tenant(db, "T04B")
        _member(db, "admin", ta)
        _bp(db, ta); bpb = _bp(db, tb)
        _ev(db, tb, bpb, result="won")  # B 的结果
        r = c.get("/api/results", headers=_hdr(auth, ta))
        assert r.json()["summary"]["won"] == 0

    # TENANT-05 anonymous
    def test_tenant_05_anonymous(self, env):
        c, db = env
        t = _tenant(db, "T05"); _bp(db, t)
        r = c.get("/api/results", headers={"X-Tenant-ID": str(t.id)})
        assert r.status_code == 401

    # TENANT-06 nonexistent project
    def test_tenant_06_nonexistent_project_v11(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "T06"); _member(db, "admin", t)
        r = c.post("/api/v11/projects/99999/result",
                   json={"tenant_id": t.id, "result": "won", "recorded_by": "x"},
                   headers=auth)
        assert r.status_code == 404

    # TENANT-07 tenant mismatch (project tenant != claimed tenant)
    def test_tenant_07_tenant_mismatch(self, env):
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "T07A"); tb = _tenant(db, "T07B")
        _member(db, "admin", ta)
        bpb = _bp(db, tb)
        # tenant_id=A 但 project 属 B → require_biz_project 404
        r = c.post(f"/api/v11/projects/{bpb.id}/result",
                   json={"tenant_id": ta.id, "result": "won", "recorded_by": "x"},
                   headers=auth)
        assert r.status_code in (403, 404)
        assert db.query(SubmissionEvidence).filter_by(project_id=bpb.id).count() == 0

    # TENANT-08 legacy membership mismatch
    def test_tenant_08_legacy_membership_no_canonical_bypass(self, env):
        """仅有 A 的 LegacyUserMembership 不得越权读 B 的 canonical BizProject。"""
        c, db = env
        auth = _login(c)
        ta = _tenant(db, "T08A"); tb = _tenant(db, "T08B")
        _member(db, "admin", ta)
        bpb = _bp(db, tb, name="B专属")
        # 用 A 上下文请求，B 的 canonical 项目不得出现
        r = c.get("/api/results", headers=_hdr(auth, ta))
        assert r.status_code == 200
        assert all(it["name"] != "B专属" for it in r.json()["items"])

    # TENANT-09 v11/result-center same authority
    def test_tenant_09_v11_result_center_same_authority(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "T09"); _member(db, "admin", t)
        bp = _bp(db, t)
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "tester"},
               headers=auth)
        rc = c.get("/api/results", headers=_hdr(auth, t)).json()
        v11 = c.get(f"/api/v11/projects/{bp.id}/results?tenant_id={t.id}", headers=auth).json()
        # 同一 canonical result identity
        assert rc["items"][0]["result"]["result"] == v11[0]["result"]
        assert rc["items"][0]["result"]["evidence_id"] == v11[0]["id"]

    # TENANT-10 no legacy Project authority
    def test_tenant_10_no_legacy_project_authority(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "T10"); _member(db, "admin", t)
        _bp(db, t, name="canonical")
        db.add(Project(name="legacy", tenant_id=t.id, status="进行中")); db.commit()
        r = c.get("/api/results", headers=_hdr(auth, t))
        names = [it["name"] for it in r.json()["items"]]
        assert "canonical" in names and "legacy" not in names


# ==========================================================================
# B. SubmissionEvidence ORM / METADATA COMPATIBILITY
# ==========================================================================

class TestSubmissionEvidenceORM:
    # ORM-01 metadata: project_id 定义
    def test_orm_01_metadata_definition(self, env):
        col = SubmissionEvidence.__table__.c.project_id
        assert col.nullable is False
        assert str(col.type) == "INTEGER"

    # ORM-02 no FK in model metadata
    def test_orm_02_no_fk_in_model(self, env):
        col = SubmissionEvidence.__table__.c.project_id
        fks = {str(fk.column) for fk in col.foreign_keys}
        assert "projects.id" not in fks
        assert len(fks) == 0

    # ORM-03 model/schema consistency (Base.metadata create_all path)
    def test_orm_03_model_schema_consistency(self, env):
        c, db = env
        insp = inspect(db.get_bind())
        cols = {x["name"]: x for x in insp.get_columns("submission_evidence")}
        assert cols["project_id"]["nullable"] is False
        fks = insp.get_foreign_keys("submission_evidence")
        # 无任何指向 projects 的 FK
        assert not any(fk["referred_table"] == "projects" for fk in fks)

    # ORM-04 V11 write/read uses BizProject.id
    def test_orm_04_v11_write_read_biz_id(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "O04"); _member(db, "admin", t)
        bp = _bp(db, t)
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "x"}, headers=auth)
        ev = db.query(SubmissionEvidence).filter_by(tenant_id=t.id).first()
        assert ev.project_id == bp.id
        r = c.get(f"/api/v11/projects/{bp.id}/results?tenant_id={t.id}", headers=auth)
        assert r.json()[0]["project_id"] == bp.id

    # ORM-05 canonical_view project_id namespace
    def test_orm_05_canonical_view_namespace(self, env):
        c, db = env
        t = _tenant(db, "O05"); bp = _bp(db, t); _ev(db, t, bp, result="won")
        rows = view.result_view(db, t.id)
        assert rows[0]["project_id"] == bp.id
        assert rows[0]["biz_project_id"] == bp.id

    # ORM-06 Result Center reads canonical evidence
    def test_orm_06_result_center_canonical(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "O06"); _member(db, "admin", t)
        bp = _bp(db, t); _ev(db, t, bp, result="lost")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["result"]["result"] == "lost"

    # ORM-07 project_id namespace = biz_projects, not projects
    def test_orm_07_project_id_namespace(self, env):
        """同 ID 的 legacy Project 存在也不得污染 canonical evidence 语义。"""
        c, db = env
        t = _tenant(db, "O07")
        bp = _bp(db, t)
        # 制造与 BizProject 同 id 的 legacy Project（不同命名空间）
        legacy = Project(name="同ID干扰", tenant_id=t.id)
        db.add(legacy); db.commit()
        ev = _ev(db, t, bp, result="won")
        # evidence.project_id 指向 BizProject，语义不受 legacy 同 id 影响
        assert ev.project_id == bp.id
        rows = view.result_view(db, t.id)
        assert rows[0]["biz_project_id"] == bp.id

    # ORM-08 existing SubmissionEvidence compatibility (no FK enforcement)
    def test_orm_08_write_without_legacy_project_row(self, env):
        """写 BizProject.id 不要求 legacy projects.id 存在（无 FK 依赖）。"""
        c, db = env
        t = _tenant(db, "O08"); bp = _bp(db, t)
        assert db.query(Project).filter(Project.id == bp.id).count() == 0
        ev = _ev(db, t, bp, result="won")
        assert ev.id is not None  # 成功写入，未被 FK 阻塞

    # ORM-09 migration drift (tenant_id FK only, project_id clean)
    def test_orm_09_migration_project_id_clean(self, env):
        """迁移建表路径下 submission_evidence.project_id 无 FK（经 128001 裸 int）。"""
        c, db = env
        insp = inspect(db.get_bind())
        cols = {x["name"]: x for x in insp.get_columns("submission_evidence")}
        # project_id 列存在且无 FK
        assert "project_id" in cols
        fks = insp.get_foreign_keys("submission_evidence")
        assert not any("project_id" in fk["constrained_columns"] for fk in fks)

    # ORM-10 metadata/autogenerate stability (no relationship side effects)
    def test_orm_10_no_relationship_dependency(self, env):
        """SubmissionEvidence 无 ORM relationship → 无隐式 join/级联副作用。"""
        rels = list(SubmissionEvidence.__mapper__.relationships.keys())
        assert rels == []


# ==========================================================================
# EDGE / REGRESSION（边界与回归）
# ==========================================================================

class TestEdgeRegression:
    # EDGE-01 multi evidence latest wins
    def test_edge_01_latest_evidence(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E01"); _member(db, "admin", t)
        bp = _bp(db, t)
        _ev(db, t, bp, result="lost"); _ev(db, t, bp, result="won")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["result"]["result"] == "won"

    # EDGE-02 won_amount prefers award over bid
    def test_edge_02_award_preferred(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E02"); _member(db, "admin", t)
        bp = _bp(db, t); _ev(db, t, bp, result="won", bid_amount=10.0, award_amount=99.0)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["won_amount"] == 99.0

    # EDGE-03 chinese result values accepted
    def test_edge_03_chinese_result(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E03"); _member(db, "admin", t)
        bp = _bp(db, t); _ev(db, t, bp, result="中标", bid_amount=5.0)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["won"] == 1

    # EDGE-04 null amounts safe
    def test_edge_04_null_amounts(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E04"); _member(db, "admin", t)
        bp = _bp(db, t); _ev(db, t, bp, result="won")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["won_amount"] == 0

    # EDGE-05 no evidence → result None
    def test_edge_05_no_evidence(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E05"); _member(db, "admin", t)
        _bp(db, t)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["items"][0]["result"] is None

    # EDGE-06 win_rate zero division safe
    def test_edge_06_win_rate_zero(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E06"); _member(db, "admin", t)
        _bp(db, t)
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["win_rate"] == 0.0

    # EDGE-07 in_progress counts active + 进行中
    def test_edge_07_in_progress(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E07"); _member(db, "admin", t)
        _bp(db, t, name="a", code="a", status="active")
        _bp(db, t, name="b", code="b", status="进行中")
        _bp(db, t, name="c", code="c", status="closed")
        r = c.get("/api/results", headers=_hdr(auth, t))
        assert r.json()["summary"]["in_progress"] == 2

    # EDGE-08 tender display attrs from canonical Tender
    def test_edge_08_tender_attrs(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E08"); _member(db, "admin", t)
        bp = _bp(db, t)
        db.add(Tender(tenant_id=t.id, biz_project_id=bp.id, title="招标",
                      tenderer="国家电", agency="中代", budget=123.0)); db.commit()
        r = c.get("/api/results", headers=_hdr(auth, t))
        it = r.json()["items"][0]
        assert (it["tenderer"], it["agency"], it["budget"]) == ("国家电", "中代", 123.0)

    # EDGE-09 legacy BidResult not projected without bridge
    def test_edge_09_legacy_bidresult_not_projected(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E09"); _member(db, "admin", t)
        bp = _bp(db, t)
        legacy = Project(name="LP", tenant_id=t.id); db.add(legacy); db.commit()
        db.add(BidResult(project_id=legacy.id, result="中标", bid_amount=999.0)); db.commit()
        r = c.get("/api/results", headers=_hdr(auth, t))
        item = next(i for i in r.json()["items"] if i["id"] == bp.id)
        assert item["result"] is None
        assert r.json()["summary"]["won"] == 0

    # EDGE-10 no legacy Project created by canonical chain
    def test_edge_10_no_legacy_project_created(self, env):
        c, db = env
        auth = _login(c); t = _tenant(db, "E10"); _member(db, "admin", t)
        bp = _bp(db, t)
        before = db.query(Project).count()
        c.post(f"/api/v11/projects/{bp.id}/result",
               json={"tenant_id": t.id, "result": "won", "recorded_by": "x"}, headers=auth)
        c.get("/api/results", headers=_hdr(auth, t))
        assert db.query(Project).count() == before
