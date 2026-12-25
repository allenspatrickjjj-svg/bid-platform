"""统一项目上下文（UNIFIED_PROJECT_PLATFORM_01）回归。

覆盖：
1. 合法成员读取本项目 → 200，字段与计数正确；
2. 跨租户项目 → 404（不泄露存在性）；
3. 未认证 → 401；
4. 已桥接但缺 project.read → 403；
5. 未绑定身份主体的 legacy admin → 200（与制品下载同规则回退）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    AnalysisItem,
    BizProject,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    Solution,
    TenantUser,
    Tender,
    TenderAnalysis,
    TenderAnalysisVersion,
    User,
)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _login(client, username, password="123456"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _project(db, tenant_id, code, name):
    p = BizProject(tenant_id=tenant_id, code=code, name=name, status="active",
                   created_at="2026-12-02 00:00")
    db.add(p); db.commit(); db.refresh(p)
    return p


def _setup(env):
    client, db = env
    from tenant import create_tenant

    t1 = create_tenant(db, "up-t1", "UP T1")
    t2 = create_tenant(db, "up-t2", "UP T2")
    p1 = _project(db, t1.id, "UP-P1", "统一平台项目一")
    p2 = _project(db, t2.id, "UP-P2", "他租户项目")

    # 项目内业务数据（用于计数断言）
    db.add(Tender(tenant_id=t1.id, biz_project_id=p1.id, code="T1", title="招标一", status="analyzing"))
    db.add(Tender(tenant_id=t1.id, biz_project_id=p1.id, code="T2", title="招标二", status="analyzing"))
    db.commit()

    admin = db.query(User).filter_by(username="admin").first()
    # 未绑定主体（走 legacy 回退）
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t1.id, role_code="member"))
    db.commit()

    # 已桥接 + 有 project.read
    reader = TenantUser(tenant_id=t1.id, username="reader", name="reader",
                        password_hash=hash_password("pw"), status="active")
    db.add(reader); db.commit(); db.refresh(reader)
    ru = User(username="reader", name="reader", role="member",
              password_hash=hash_password("pw"), created_at="2026-12-02 00:00")
    db.add(ru); db.commit(); db.refresh(ru)
    db.add(LegacyUserMembership(user_id=ru.id, tenant_id=t1.id,
                                tenant_user_id=reader.id, role_code="member"))
    org = Organization(tenant_id=t1.id, code="org-r", name="org")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=t1.id, code="proj-reader", name="proj-reader", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    rbac_service.assign_permission_to_role(db, role.id, "project.read")
    db.add(Membership(tenant_id=t1.id, organization_id=org.id, user_id=reader.id,
                      role_code=role.code))
    db.commit()

    # 已桥接但无任何权限
    noperm = TenantUser(tenant_id=t1.id, username="noperm", name="noperm",
                        password_hash=hash_password("pw"), status="active")
    db.add(noperm); db.commit(); db.refresh(noperm)
    nu = User(username="noperm", name="noperm", role="member",
              password_hash=hash_password("pw"), created_at="2026-12-02 00:00")
    db.add(nu); db.commit(); db.refresh(nu)
    db.add(LegacyUserMembership(user_id=nu.id, tenant_id=t1.id,
                                tenant_user_id=noperm.id, role_code="member"))
    db.commit()

    return client, db, t1, t2, p1, p2


def test_member_reads_own_project_context(env):
    client, db, t1, t2, p1, p2 = _setup(env)
    token = _login(client, "reader", "pw")
    r = client.get(f"/api/projects/{p1.id}/context",
                   headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tenant_id"] == t1.id
    assert body["project"]["project_id"] == p1.id
    assert body["project"]["project_name"] == "统一平台项目一"
    assert body["project"]["project_status"] == "active"
    assert body["modules"]["tenders"] == 2
    assert body["context"]["selected_project_context"] == {"tenant_id": t1.id, "project_id": p1.id}


def test_cross_tenant_project_is_404(env):
    client, db, t1, t2, p1, p2 = _setup(env)
    token = _login(client, "reader", "pw")
    r = client.get(f"/api/projects/{p2.id}/context",
                   headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)})
    assert r.status_code == 404
    # 与其他租户不存在同形，不泄露
    r2 = client.get("/api/projects/999999/context",
                    headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)})
    assert r2.status_code == 404
    assert r.json()["detail"] == r2.json()["detail"]


def test_unauthenticated_is_401(env):
    client, db, t1, t2, p1, p2 = _setup(env)
    r = client.get(f"/api/projects/{p1.id}/context", headers={"X-Tenant-ID": str(t1.id)})
    assert r.status_code == 401


def test_bridged_without_permission_is_403(env):
    client, db, t1, t2, p1, p2 = _setup(env)
    token = _login(client, "noperm", "pw")
    r = client.get(f"/api/projects/{p1.id}/context",
                   headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)})
    assert r.status_code == 403


def test_unbridged_admin_falls_back(env):
    client, db, t1, t2, p1, p2 = _setup(env)
    token = _login(client, "admin")
    r = client.get(f"/api/projects/{p1.id}/context",
                   headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)})
    assert r.status_code == 200, r.text


def t1_tender_id(db, tenant_id, project):
    from models import Tender as T
    row = db.query(T).filter(T.tenant_id == tenant_id, T.biz_project_id == project.id).first()
    if row is None:
        row = T(tenant_id=tenant_id, biz_project_id=project.id, code="TH", title="招标", status="analyzing")
        db.add(row); db.commit(); db.refresh(row)
    return row.id


def _card_for(db, tenant_id, project, name):
    """给指定项目建一张评分卡（经 tender 归属项目）。"""
    from models import ScoreCard
    t = Tender(tenant_id=tenant_id, biz_project_id=project.id, code=f"T-{name}",
               title=f"招标-{name}", status="analyzing")
    db.add(t); db.commit(); db.refresh(t)
    c = ScoreCard(tenant_id=tenant_id, tender_id=t.id, name=name,
                  total_score=100.0, status="active")
    db.add(c); db.commit(); db.refresh(c)
    return c


def test_project_score_cards_are_isolated(env):
    """项目 A 只能看到 A 的评分要求；项目 B 同理（服务端 JOIN 过滤，非前端筛选）。"""
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-PX", "同租户另一项目")   # 同租户、不同项目
    _card_for(db, t1.id, p1, "A-card")
    _card_for(db, t1.id, p_other, "B-card")

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    a = client.get(f"/api/projects/{p1.id}/score-cards", headers=h)
    assert a.status_code == 200, a.text
    names_a = [i["name"] for i in a.json()["items"]]
    assert "A-card" in names_a and "B-card" not in names_a, (names_a, a.text[:300])
    assert all(i["tender_id"] for i in a.json()["items"])

    b = client.get(f"/api/projects/{p_other.id}/score-cards", headers=h)
    assert b.status_code == 200
    names_b = [i["name"] for i in b.json()["items"]]
    assert "B-card" in names_b and "A-card" not in names_b, (names_b, b.text[:300])


def test_project_score_cards_cross_tenant_404(env):
    """跨租户项目 → 404（与不存在同形）。"""
    client, db, t1, t2, p1, p2 = _setup(env)
    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}
    r = client.get(f"/api/projects/{p2.id}/score-cards", headers=h)
    assert r.status_code == 404
    r2 = client.get("/api/projects/999999/score-cards", headers=h)
    assert r2.status_code == 404
    assert r.json()["detail"] == r2.json()["detail"]


def test_project_audits_are_isolated_and_paginated(env):
    """项目审计只返回本项目记录；跨租户 404；分页与空结果正确。"""
    from models import AuditLog
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-A2", "同租户另一项目")
    for i in range(3):
        db.add(AuditLog(tenant_id=t1.id, project_id=p1.id, entity_type="solution",
                        entity_id=i, action="create", detail=f"a{i}", created_at="2026-12-02 10:00"))
    db.add(AuditLog(tenant_id=t1.id, project_id=p_other.id, entity_type="solution",
                    entity_id=99, action="create", detail="other", created_at="2026-12-02 10:00"))
    db.commit()

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    r = client.get(f"/api/projects/{p1.id}/audits", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3
    assert all(i["detail"] != "other" for i in body["items"])

    page = client.get(f"/api/projects/{p1.id}/audits?limit=2&offset=2", headers=h).json()
    assert len(page["items"]) == 1 and page["total"] == 3

    filtered = client.get(f"/api/projects/{p1.id}/audits?action=delete", headers=h).json()
    assert filtered["total"] == 0 and filtered["items"] == []

    assert client.get(f"/api/projects/{p2.id}/audits", headers=h).status_code == 404
    assert client.get("/api/projects/999999/audits", headers=h).status_code == 404


def test_project_assemblies_are_project_scoped(env):
    """组装单按项目过滤：同租户不同项目互不可见；跨租户 404；分页正确。"""
    from models import BidAssembly
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-AS2", "同租户另一项目")

    # p1 已有 2 个 tender；p_other 建 1 个 tender + 1 个组装单
    db.add(BidAssembly(tenant_id=t1.id, tender_id=t1_tender_id(db, t1.id, p1), name="A-包",
                       created_by="admin", created_at="2026-12-02 10:00"))
    from models import Tender as T
    t_other = T(tenant_id=t1.id, biz_project_id=p_other.id, code="TO", title="他项目招标", status="analyzing")
    db.add(t_other); db.commit(); db.refresh(t_other)
    db.add(BidAssembly(tenant_id=t1.id, tender_id=t_other.id, name="B-包",
                       created_by="admin", created_at="2026-12-02 10:00"))
    db.commit()

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    r = client.get(f"/api/projects/{p1.id}/assemblies", headers=h)
    assert r.status_code == 200, r.text
    names = [i["name"] for i in r.json()["items"]]
    assert "A-包" in names and "B-包" not in names

    assert client.get(f"/api/projects/{p2.id}/assemblies", headers=h).status_code == 404
    assert client.get("/api/projects/999999/assemblies", headers=h).status_code == 404

    page = client.get(f"/api/projects/{p1.id}/assemblies?limit=1&offset=0", headers=h).json()
    assert len(page["items"]) == 1 and page["total"] >= 1


def test_project_artifacts_project_scoped(env):
    """成果制品按项目过滤（三层 JOIN），跨租户/不存在项目 404。"""
    from models import BidArtifact, BidAssembly, BidAssemblyVersion
    client, db, t1, t2, p1, p2 = _setup(env)
    tid = t1_tender_id(db, t1.id, p1)
    asm = BidAssembly(tenant_id=t1.id, tender_id=tid, name="包A", created_by="admin",
                      created_at="2026-12-02 10:00")
    db.add(asm); db.commit(); db.refresh(asm)
    ver = BidAssemblyVersion(tenant_id=t1.id, bid_assembly_id=asm.id, version_no=1,
                             status="FROZEN", created_by="admin", created_at="2026-12-02 10:00")
    db.add(ver); db.commit(); db.refresh(ver)
    db.add(BidArtifact(tenant_id=t1.id, assembly_version_id=ver.id, artifact_type="FORMAL_DOCX",
                       file_name="a.docx", storage_key="a/v1/a.docx", media_type="application/msword",
                       size_bytes=10, sha256="x" * 64, created_by="admin", created_at="2026-12-02 10:00"))
    db.commit()

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}
    r = client.get(f"/api/projects/{p1.id}/artifacts", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["file_name"] == "a.docx"

    assert client.get(f"/api/projects/{p2.id}/artifacts", headers=h).status_code == 404
    assert client.get("/api/projects/999999/artifacts", headers=h).status_code == 404


def test_task_coverage_aggregates_from_snapshot(env):
    """覆盖分析：维度来自快照 dimensions_json；score>0 视为覆盖；无快照返回 has_snapshot=false。"""
    import json
    from models import QualitySnapshot, WorkbenchTask
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-CV", "同租户另一项目")
    t = WorkbenchTask(tenant_id=t1.id, biz_project_id=p1.id, score_item_id=None, status="pending_review", title="覆盖测试任务")
    db.add(t); db.commit(); db.refresh(t)

    dims = [
        {"name": "评分要求覆盖", "score": 0.0, "max": 25, "kind": "内容缺失"},
        {"name": "技术参数响应完整性", "score": 12, "max": 12, "kind": ""},
        {"name": "商务服务承诺完整性", "score": 3.3, "max": 10, "kind": "内容缺失"},
        {"name": "章节结构合理性", "score": 4.7, "max": 10, "kind": ""},
    ]
    db.add(QualitySnapshot(tenant_id=t1.id, project_id=p1.id, task_id=t.id, task_version=1,
                           score=20.0, grade="不合格", rules_version="q2.1",
                           dimensions_json=json.dumps(dims, ensure_ascii=False),
                           created_at="2026-12-02 10:00"))
    db.commit()

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    r = client.get(f"/api/projects/{p1.id}/tasks/{t.id}/coverage", headers=h)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["has_snapshot"] is True
    assert b["dimension_total"] == 4
    assert b["covered_count"] == 3 and b["uncovered_count"] == 1
    assert b["score_rate_pct"] == round((0 + 12 + 3.3 + 4.7) / (25 + 12 + 10 + 10) * 100, 1)
    assert b["pending_review"] is True

    # 任务不属于该项目 → 404
    assert client.get(f"/api/projects/{p_other.id}/tasks/{t.id}/coverage", headers=h).status_code == 404
    # 跨租户 → 404
    assert client.get(f"/api/projects/{p2.id}/tasks/{t.id}/coverage", headers=h).status_code == 404
    # 不存在的任务 → 404
    assert client.get(f"/api/projects/{p1.id}/tasks/999999/coverage", headers=h).status_code == 404

    # 无快照 → 200 + has_snapshot=false（不把"没评过"当 0%）
    t2k = WorkbenchTask(tenant_id=t1.id, biz_project_id=p1.id, status="draft", title="无快照任务")
    db.add(t2k); db.commit(); db.refresh(t2k)
    r2 = client.get(f"/api/projects/{p1.id}/tasks/{t2k.id}/coverage", headers=h)
    assert r2.status_code == 200 and r2.json()["has_snapshot"] is False
    assert r2.json()["score_rate_pct"] is None


def test_project_solution_detail_is_project_scoped(env):
    """方案详情必须与列表同一过滤口径：同租户换 project_id 不能读到别的项目的方案。

    既有 ``GET /api/solutions/{id}`` 只校验租户，属租户内可见；
    项目级详情端点必须 404，避免「列表看不到、详情能拿到」的口径分裂。
    """
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-PS", "同租户另一项目")
    db.add(Tender(tenant_id=t1.id, biz_project_id=p_other.id,
                  code="T-PS", title="另一项目招标", status="analyzing"))
    db.commit()

    t_a = db.query(Tender).filter(Tender.biz_project_id == p1.id).first()
    t_b = db.query(Tender).filter(Tender.biz_project_id == p_other.id).first()
    assert t_a is not None and t_b is not None

    s_a = Solution(tenant_id=t1.id, tender_id=t_a.id, name="A 方案")
    s_b = Solution(tenant_id=t1.id, tender_id=t_b.id, name="B 方案")
    db.add_all([s_a, s_b]); db.commit(); db.refresh(s_a); db.refresh(s_b)

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    # 列表：各看各的
    la = client.get(f"/api/projects/{p1.id}/solutions", headers=h)
    assert la.status_code == 200, la.text
    assert [i["id"] for i in la.json()["items"]] == [s_a.id]

    # 详情：本项目 → 200
    own = client.get(f"/api/projects/{p1.id}/solutions/{s_a.id}", headers=h)
    assert own.status_code == 200, own.text
    assert own.json()["item"]["id"] == s_a.id
    assert own.json()["item"]["tender_id"] == t_a.id

    # 详情：同租户另一项目 → 404（不是 403，不泄露存在性）
    assert client.get(f"/api/projects/{p_other.id}/solutions/{s_a.id}",
                      headers=h).status_code == 404
    # 详情：本项目 id + 别项目的方案 id → 404
    assert client.get(f"/api/projects/{p1.id}/solutions/{s_b.id}",
                      headers=h).status_code == 404
    # 详情：不存在的方案 → 404
    assert client.get(f"/api/projects/{p1.id}/solutions/999999",
                      headers=h).status_code == 404
    # 详情：跨租户项目 → 404
    assert client.get(f"/api/projects/{p2.id}/solutions/{s_a.id}",
                      headers=h).status_code == 404


def _analysis_item_for(db, tenant_id, tender_id, requirement, domain="TECHNICAL",
                       analysis=None):
    """按真实链路造一条分析条目：tender → analysis → version → item。

    注意 ``tender_analyses`` 对 (tenant_id, tender_id) 唯一，同一个招标只能有
    一个分析聚合；追加条目必须新开版本，不能重复建聚合。
    """
    if analysis is None:
        analysis = (db.query(TenderAnalysis)
                    .filter(TenderAnalysis.tenant_id == tenant_id,
                            TenderAnalysis.tender_id == tender_id).first())
    if analysis is None:
        analysis = TenderAnalysis(tenant_id=tenant_id, tender_id=tender_id,
                                  created_at="2026-12-03 10:00")
        db.add(analysis); db.commit(); db.refresh(analysis)
    version_no = (db.query(TenderAnalysisVersion)
                  .filter(TenderAnalysisVersion.tender_analysis_id == analysis.id)
                  .count()) + 1
    ver = TenderAnalysisVersion(tenant_id=tenant_id, tender_analysis_id=analysis.id,
                                version_no=version_no, status="DRAFT",
                                created_by="test", created_at="2026-12-03 10:00")
    db.add(ver); db.commit(); db.refresh(ver)
    item = AnalysisItem(tenant_id=tenant_id, analysis_version_id=ver.id,
                        domain=domain, requirement=requirement, mandatory=True,
                        status="PENDING_REVIEW", extraction_source="HUMAN")
    db.add(item); db.commit(); db.refresh(item)
    return item


def test_project_analysis_items_are_isolated(env):
    """技术分析条目按项目隔离（三跳 JOIN），domain 过滤不得漏到别的项目。"""
    client, db, t1, t2, p1, p2 = _setup(env)
    p_other = _project(db, t1.id, "UP-PA", "同租户分析项目")
    db.add(Tender(tenant_id=t1.id, biz_project_id=p_other.id,
                  code="T-PA", title="分析项目招标", status="analyzing"))
    db.commit()

    t_a = db.query(Tender).filter(Tender.biz_project_id == p1.id).first()
    t_b = db.query(Tender).filter(Tender.biz_project_id == p_other.id).first()
    it_a = _analysis_item_for(db, t1.id, t_a.id, "A 项目技术要求")
    it_b = _analysis_item_for(db, t1.id, t_b.id, "B 项目技术要求")
    # 同项目但不同 domain：验证过滤条件真实生效
    it_biz = _analysis_item_for(db, t1.id, t_a.id, "A 项目商务要求", domain="BUSINESS")

    token = _login(client, "reader", "pw")
    h = {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(t1.id)}

    a = client.get(f"/api/projects/{p1.id}/analysis-items?domain=TECHNICAL", headers=h)
    assert a.status_code == 200, a.text
    req_a = [i["requirement"] for i in a.json()["items"]]
    assert req_a == ["A 项目技术要求"], req_a
    assert it_b.requirement not in req_a and it_biz.requirement not in req_a

    b = client.get(f"/api/projects/{p_other.id}/analysis-items?domain=TECHNICAL", headers=h)
    assert b.status_code == 200, b.text
    assert [i["requirement"] for i in b.json()["items"]] == ["B 项目技术要求"]

    # 不带 domain 时本项目全部 domain 可见，但仍不跨项目
    all_a = client.get(f"/api/projects/{p1.id}/analysis-items", headers=h)
    assert {i["requirement"] for i in all_a.json()["items"]} == {"A 项目技术要求", "A 项目商务要求"}

    assert client.get(f"/api/projects/{p2.id}/analysis-items", headers=h).status_code == 404
    assert client.get("/api/projects/999999/analysis-items", headers=h).status_code == 404
