"""REPAIR-47A-33 — crud / proposal_generation 审计事务原子化回归。

修复目标：业务写入与审计记录必须在**同一事务**提交；审计写入失败时业务数据必须回滚，
不得出现「业务已提交、审计报错」的半成功状态（REPAIR-47A-31 F-3/F-4，C 类 10 处）。
"""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main as app_main
import observability
import rbac as rbac_service
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    AuditLog, BidResult, BidTask, LegacyUserMembership, Membership, Organization,
    Product, Project, Role, ScoreItem, TenantUser, User,
)

PWD = "123456"


def _boom(*args, **kwargs):
    raise RuntimeError("audit write failed (injected)")


def _actor(engine):
    """建 admin legacy 用户 + tenant/principal/RBAC；返回 (tenant_id, headers)。"""
    S = sessionmaker(bind=engine, expire_on_commit=False)
    db = S()
    rbac_service.ensure_system_rbac(db)
    admin = User(username="admin", name="admin", role="admin",
                 password_hash=hash_password(PWD))
    db.add(admin)
    db.commit()
    tenant = tenant_service.create_tenant(db, "r33", "R33")
    tu = TenantUser(tenant_id=tenant.id, username="r33#u", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu)
    db.commit()
    role = Role(tenant_id=tenant.id, code="r33-role", name="r33", is_system=False)
    db.add(role)
    db.commit()
    for perm in ("project.read", "sourcing.write"):
        rbac_service.assign_permission_to_role(db, role.id, perm)
    org = Organization(tenant_id=tenant.id, code="r33-org", name="r33")
    db.add(org)
    db.commit()
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=tenant.id,
                                tenant_user_id=tu.id, role_code="member"))
    db.commit()
    tid = tenant.id
    db.close()

    # 登录拿 token（TestClient 的临时实例仅用于登录）
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.post("/api/auth/login", json={"username": "admin", "password": PWD})
    assert r.status_code == 200, r.text
    return tid, {"Authorization": f"Bearer {r.json()['token']}",
                 "X-Tenant-ID": str(tid)}


def _mk_project(engine, tenant_id, name="P"):
    S = sessionmaker(bind=engine, expire_on_commit=False)
    s = S()
    p = Project(tenant_id=tenant_id, name=name, status="进行中")
    s.add(p)
    s.commit()
    pid = p.id
    s.close()
    return pid


def _exists(engine, model, **kw):
    S = sessionmaker(bind=engine, expire_on_commit=False)
    s = S()
    try:
        q = s.query(model)
        for k, v in kw.items():
            q = q.filter(getattr(model, k) == v)
        return q.count()
    finally:
        s.close()


def _audit_logs(engine, tenant_id, action=None, entity_type=None):
    S = sessionmaker(bind=engine, expire_on_commit=False)
    s = S()
    try:
        q = s.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
        if action:
            q = q.filter(AuditLog.action == action)
        if entity_type:
            q = q.filter(AuditLog.entity_type == entity_type)
        return q.count()
    finally:
        s.close()


import pytest  # noqa: E402


@pytest.fixture()
def env(monkeypatch, tmp_path):
    path = tmp_path / "r47a33.db"
    tmp_engine = create_engine("sqlite:///" + str(path), connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine, expire_on_commit=False)

    def _get_db():
        s = S()
        try:
            yield s
        finally:
            s.close()

    app_main.app.dependency_overrides[get_db] = _get_db
    try:
        yield tmp_engine
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        tmp_engine.dispose()


def test_crud_create_update_delete_commit_with_audit(env):
    tid, headers = _actor(env)
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.post("/api/crud/project", headers=headers, json={"name": "原子项目"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert _exists(env, Project, id=pid) == 1
    assert _audit_logs(env, tid, "create", "legacy_project") == 1

    r = c.patch(f"/api/crud/project/{pid}", headers=headers, json={"name": "改名"})
    assert r.status_code == 200, r.text
    S = sessionmaker(bind=env)
    s = S()
    assert s.query(Project).filter(Project.id == pid).first().name == "改名"
    s.close()
    assert _audit_logs(env, tid, "update", "legacy_project") == 1

    r = c.delete(f"/api/crud/project/{pid}", headers=headers)
    assert r.status_code == 200, r.text
    assert _exists(env, Project, id=pid) == 0
    assert _audit_logs(env, tid, "delete", "legacy_project") == 1


def test_crud_create_rolls_back_when_audit_fails(env, monkeypatch):
    tid, headers = _actor(env)
    monkeypatch.setattr(observability, "record_audit", _boom)
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.post("/api/crud/project", headers=headers, json={"name": "应回滚"})
    assert r.status_code == 500, r.text
    assert _exists(env, Project, name="应回滚") == 0
    assert _audit_logs(env, tid, "create") == 0


def test_crud_delete_rolls_back_when_audit_fails(env, monkeypatch):
    tid, headers = _actor(env)
    pid = _mk_project(env, tid, "保留项目")
    monkeypatch.setattr(observability, "record_audit", _boom)
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.delete(f"/api/crud/project/{pid}", headers=headers)
    assert r.status_code == 500, r.text
    assert _exists(env, Project, id=pid) == 1
    assert _audit_logs(env, tid, "delete") == 0


def test_import_products_atomic_and_rolls_back_on_audit_failure(env, monkeypatch):
    tid, headers = _actor(env)
    pid = _mk_project(env, tid, "导入项目")
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.post(f"/api/projects/{pid}/products/import", headers=headers,
               json={"csv": "产品名称,数量\n交换机,2\n", "mode": "append"})
    assert r.status_code == 200, r.text
    assert _exists(env, Product, name="交换机") == 1
    assert _audit_logs(env, tid, "import", "legacy_product") == 1

    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c.post(f"/api/projects/{pid}/products/import", headers=headers,
               json={"csv": "产品名称,数量\n应回滚产品,1\n", "mode": "append"})
    assert r.status_code == 500, r.text
    assert _exists(env, Product, name="应回滚产品") == 0
    assert _audit_logs(env, tid, "import", "legacy_product") == 1


def test_batch_tasks_atomic_and_rolls_back_on_audit_failure(env, monkeypatch):
    tid, headers = _actor(env)
    pid = _mk_project(env, tid, "任务项目")
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.post(f"/api/projects/{pid}/tasks/batch", headers=headers,
               json={"names": ["T1", "T2"]})
    assert r.status_code == 200, r.text
    assert _exists(env, BidTask, name="T1") == 1
    assert _audit_logs(env, tid, "batch_create", "legacy_task") == 1

    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c.post(f"/api/projects/{pid}/tasks/batch", headers=headers,
               json={"names": ["应回滚任务"]})
    assert r.status_code == 500, r.text
    assert _exists(env, BidTask, name="应回滚任务") == 0
    assert _audit_logs(env, tid, "batch_create", "legacy_task") == 1


def test_upsert_result_atomic_and_rolls_back_on_audit_failure(env, monkeypatch):
    tid, headers = _actor(env)
    pid = _mk_project(env, tid, "结果项目")
    c = TestClient(app_main.app, raise_server_exceptions=False)
    r = c.put(f"/api/projects/{pid}/result", headers=headers, json={"result": "中标"})
    assert r.status_code == 200, r.text
    assert _exists(env, BidResult, project_id=pid) == 1
    assert _audit_logs(env, tid, "upsert", "legacy_bid_result") == 1

    pid2 = _mk_project(env, tid, "结果回滚项目")
    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c.put(f"/api/projects/{pid2}/result", headers=headers, json={"result": "未中标"})
    assert r.status_code == 500, r.text
    assert _exists(env, BidResult, project_id=pid2) == 0
    assert _audit_logs(env, tid, "upsert", "legacy_bid_result") == 1


def test_biddoc_apply_atomic_and_rolls_back_on_audit_failure(env, monkeypatch):
    tid, headers = _actor(env)
    pid = _mk_project(env, tid, "解析项目")
    c = TestClient(app_main.app, raise_server_exceptions=False)
    payload = {"project_id": pid, "score_items": [{"name": "技术方案", "max": 10}],
               "tasks": [{"name": "编制技术方案"}]}
    r = c.post("/api/biddoc/apply", headers=headers, json=payload)
    assert r.status_code == 200, r.text
    assert _exists(env, ScoreItem, name="技术方案") == 1
    assert _exists(env, BidTask, name="编制技术方案") == 1
    assert _audit_logs(env, tid, "apply", "legacy_biddoc") == 1

    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c.post("/api/biddoc/apply", headers=headers,
               json={"project_id": pid, "score_items": [{"name": "应回滚评分项", "max": 5}],
                     "tasks": [{"name": "应回滚任务2"}]})
    assert r.status_code == 500, r.text
    assert _exists(env, ScoreItem, name="应回滚评分项") == 0
    assert _exists(env, BidTask, name="应回滚任务2") == 0
    assert _audit_logs(env, tid, "apply", "legacy_biddoc") == 1


# ----------------------------------------------------------------------
# proposal_generation 大纲路由（F-4）：审计与业务同事务
# ----------------------------------------------------------------------
from tests.test_external_agent_identity_bridge import (  # noqa: E402,F401
    _auth, bind_and_grant, client, db,
)
from tests.test_proposal_generation_api import (  # noqa: E402
    PG_PERMS, _mk_tender_solution, _mk_plan_via_api,
)


def _outline_count(db, plan_id):
    from models_proposal_generation import ProposalOutline
    return db.query(ProposalOutline).filter(
        ProposalOutline.plan_id == plan_id).count()


def test_generate_outlines_audit_failure_rolls_back(client, db, monkeypatch):
    _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
    tender, sol = _mk_tender_solution(db, tid)
    headers = _auth(client, "admin")
    plan = _mk_plan_via_api(client, headers, tender, sol)
    pid = plan["plan_id"]
    c2 = TestClient(app_main.app, raise_server_exceptions=False)
    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c2.post(f"/api/proposal-generation/plans/{pid}/outlines/generate",
                headers=headers, json={})
    assert r.status_code == 500, r.text
    # 生产 get_db 在请求结束会 close/rollback；此处共享测试会话手工模拟
    db.rollback()
    db.expire_all()
    assert _outline_count(db, pid) == 0
    assert _audit_logs(db.get_bind(), tid, "generate_outlines", "proposal_outline") == 0


def test_save_outline_audit_failure_rolls_back(client, db, monkeypatch):
    from models_proposal_generation import OUTLINE_DRAFT, ProposalOutline
    _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
    tender, sol = _mk_tender_solution(db, tid)
    headers = _auth(client, "admin")
    plan = _mk_plan_via_api(client, headers, tender, sol)
    pid = plan["plan_id"]
    r = client.post(f"/api/proposal-generation/plans/{pid}/outlines/generate",
                    headers=headers, json={})
    assert r.status_code == 200, r.text
    row = (db.query(ProposalOutline)
           .filter(ProposalOutline.plan_id == pid).first())
    assert row is not None
    sec = row.section_type
    old_outline = row.outline or ""

    c2 = TestClient(app_main.app, raise_server_exceptions=False)
    orig_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _boom)
    r = c2.put(f"/api/proposal-generation/plans/{pid}/outlines/{sec}",
               headers=headers,
               json={"thinking": "应回滚思路", "outline": "应回滚大纲", "confirm": True})
    assert r.status_code == 500, r.text
    db.rollback()
    db.expire_all()
    after = (db.query(ProposalOutline)
             .filter(ProposalOutline.plan_id == pid,
                     ProposalOutline.section_type == sec).first())
    assert (after.outline or "") == old_outline
    assert after.status == OUTLINE_DRAFT
    assert after.thinking != "应回滚思路"
    assert _audit_logs(db.get_bind(), tid, "outline_confirm", "proposal_outline") == 0

    # 恢复审计后可正常保存并同事务提交
    monkeypatch.setattr(observability, "record_audit", orig_audit)
    r = c2.put(f"/api/proposal-generation/plans/{pid}/outlines/{sec}",
               headers=headers,
               json={"thinking": "确认思路", "outline": "确认大纲", "confirm": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    ok_row = (db.query(ProposalOutline)
              .filter(ProposalOutline.plan_id == pid,
                      ProposalOutline.section_type == sec).first())
    assert ok_row.outline == "确认大纲"
    assert ok_row.status != OUTLINE_DRAFT
    assert _audit_logs(db.get_bind(), tid, "outline_confirm", "proposal_outline") == 1
