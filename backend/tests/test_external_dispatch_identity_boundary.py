"""External Dispatch 控制面 / 执行器数据面身份边界测试。

执行器操作仅允许经 MCP 内部复用；必须携带真实绑定的 TenantUser 和服务端
Task Scope。人类 HTTP 会话不能驱动执行器生命周期，客户端字段不能提升身份。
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
import tenant as tenant_svc
import tender as tender_svc
import solution as solution_svc
import job as job_svc
import task_package as tp_svc
from models import TenantUser
from database import Base, get_db
from governance_helpers import auth, login
from human_principal import make_human_principal, grant_review_permission


def _grant_dispatch_permission(db, tenant_id, tenant_user):
    """BP-SEC-POLICY-03：为人类发起者授予 bid.agent.dispatch。

    复用既有 RBAC 关系（role → permission），不直接改表、不改注册表：
    先确保 harness 建好 Role/Membership，再把该权限点挂到同一角色上。
    """
    import rbac as _rbac
    from models import Membership, Role

    grant_review_permission(db, tenant_id, tenant_user)   # 确保 Role/Membership 存在
    m = db.query(Membership).filter_by(tenant_id=tenant_id, user_id=tenant_user.id).first()
    assert m is not None, "principal 缺少 Membership"
    role = db.query(Role).filter_by(tenant_id=tenant_id, code=m.role_code).first()
    assert role is not None, "principal 缺少 Role"
    _rbac.assign_permission_to_role(db, role.id, "bid.agent.dispatch")
    db.commit()
from mcp_tools import MCPTools, MCPAuthContext, WORKBUDDY_EXECUTOR
from routers import external_dispatch as api


@pytest.fixture()
def client(monkeypatch):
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
    c = TestClient(app_main.app)
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _db():
    return app_main.app.dependency_overrides[get_db]()


def _setup_dispatch(db):
    """建租户 + 任务包 + 一条 DISPATCHED attempt（人类控制面发起）。"""
    ten = tenant_svc.create_tenant(db, "boundary", "Boundary")
    bid = tender_svc.create_tender(db, ten.id, "Boundary tender")
    sol = solution_svc.create_solution(db, ten.id, bid.id, "Boundary solution")
    work = job_svc.create_job(db, ten.id, "external_task", input_data={"solution_id": sol.id})
    pkg = tp_svc.create_task_package(
        db, ten.id, task_id="task_boundary",
        input_data={"job_id": work.id, "solution_id": sol.id})
    created = api.create_dispatch(
        {"tenant_id": ten.id, "task_id": pkg.task_id, "requested_by": "human"}, db)
    dispatch_id = created["dispatch"]["id"]
    attempt_id = created["attempt"]["id"]
    return ten, pkg, dispatch_id, attempt_id


def _human_token(client, db, ten, username="exec_tester"):
    """已认证 + 已绑定 + 已授权的人类主体（属 ten 租户）。"""
    make_human_principal(db, ten, username)
    return login(client, username)


# =====================================================================
# A. 人类 HTTP 会话 → 执行器数据面 = DENY（公开 bypass 关闭）
# =====================================================================
class TestHumanExecutorDenied:
    def test_human_claim_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.post(f"/api/external-dispatch/{dispatch_id}/claim",
                        json={"tenant_id": ten.id, "executor": "WorkBuddy"},
                        headers=auth(tok))
        assert r.status_code == 403, r.text

    def test_human_heartbeat_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, attempt_id = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.post(f"/api/external-dispatch/attempts/{attempt_id}/heartbeat",
                        json={"tenant_id": ten.id, "executor": "WorkBuddy"},
                        headers=auth(tok))
        assert r.status_code == 403, r.text

    def test_human_submit_result_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, attempt_id = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.post(f"/api/external-dispatch/attempts/{attempt_id}/submit",
                        json={"tenant_id": ten.id, "executor": "WorkBuddy",
                              "result": {"content": "forged"}},
                        headers=auth(tok))
        assert r.status_code == 403, r.text

    def test_human_process_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, attempt_id = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.post(f"/api/external-dispatch/attempts/{attempt_id}/process",
                        json={"tenant_id": ten.id}, headers=auth(tok))
        assert r.status_code == 403, r.text

    def test_human_retry_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, attempt_id = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.post(f"/api/external-dispatch/attempts/{attempt_id}/retry",
                        json={"tenant_id": ten.id}, headers=auth(tok))
        assert r.status_code == 403, r.text

    def test_forged_executor_name_still_denied(self, client):
        """伪造 executor 字段（任意名字）对人类会话同样无效——守卫在身份平面。"""
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        for forged in ("WorkBuddy", "admin", "system", ten.id and "any"):
            r = client.post(f"/api/external-dispatch/{dispatch_id}/claim",
                            json={"tenant_id": ten.id, "executor": forged},
                            headers=auth(tok))
            assert r.status_code == 403, (forged, r.text)


# =====================================================================
# B. 未认证 / 越界 = DENY
# =====================================================================
class TestUnauthenticatedAndOutOfScope:
    def test_unauthenticated_executor_denied(self, client):
        db = _db(); ten, pkg, dispatch_id, attempt_id = _setup_dispatch(db)
        # 无 token → PROTECTED 路由层 401
        r = client.post(f"/api/external-dispatch/{dispatch_id}/claim",
                        json={"tenant_id": ten.id, "executor": "WorkBuddy"})
        assert r.status_code == 401, r.text

    def test_unauthenticated_control_plane_denied(self, client):
        r = client.get("/api/external-dispatch?tenant_id=1")
        assert r.status_code == 401, r.text

    def test_wrong_tenant_control_plane_denied(self, client):
        """人类请求一个自己不所属租户的 dispatch 列表 → fail closed。"""
        db = _db()
        ten_a = tenant_svc.create_tenant(db, "ta", "A")
        ten_b = tenant_svc.create_tenant(db, "tb", "B")
        # 用户只属于 ten_a
        make_human_principal(db, ten_a, "only_a")
        tok = login(client, "only_a")
        r = client.get(f"/api/external-dispatch?tenant_id={ten_b.id}",
                       headers=auth(tok))
        assert r.status_code in (403, 404), r.text


# =====================================================================
# C. 人类控制面 = PASS（已认证 + 租户成员关系）
# =====================================================================
class TestHumanControlPlanePass:
    def test_human_list_pass(self, client):
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tok = _human_token(client, db, ten)
        r = client.get(f"/api/external-dispatch?tenant_id={ten.id}",
                       headers=auth(tok))
        assert r.status_code == 200, r.text
        assert any(d["id"] == dispatch_id for d in r.json())

    def test_human_create_dispatch_pass(self, client):
        db = _db(); ten = tenant_svc.create_tenant(db, "ctrl", "Ctrl")
        bid = tender_svc.create_tender(db, ten.id, "T")
        sol = solution_svc.create_solution(db, ten.id, bid.id, "S")
        work = job_svc.create_job(db, ten.id, "external_task", input_data={"solution_id": sol.id})
        pkg = tp_svc.create_task_package(db, ten.id, task_id="task_ctrl",
                                         input_data={"job_id": work.id})
        # BP-SEC-POLICY-03：派发端点按 gateway 既有约定要求 bid.agent.dispatch，
        # 为人类发起者补该权限；本用例的业务断言（200 + DISPATCHED）保持不变。
        _, _creator = make_human_principal(db, ten, "creator")
        _grant_dispatch_permission(db, ten.id, _creator)
        tok = login(client, "creator")
        r = client.post("/api/external-dispatch",
                        json={"tenant_id": ten.id, "task_id": pkg.task_id,
                              "requested_by": "creator"},
                        headers=auth(tok))
        assert r.status_code == 200, r.text
        assert r.json()["attempt"]["status"] == "DISPATCHED"


# =====================================================================
# D. MCP 内部复用：真实 principal + Task Scope → 执行器数据面 = PASS
# =====================================================================
class TestMcpInternalReusePass:
    def _tools(self, db, tenant, package):
        _, principal = make_human_principal(
            db, tenant, f"mcp-executor-{tenant.id}", grant=False)
        for permission in ("tender.read", "tender.write", "project.read"):
            grant_review_permission(db, tenant.id, principal, permission=permission)
        db.commit()
        return MCPTools(db, MCPAuthContext(
            tenant_id=tenant.id, user_id=principal.id, task_id=package.task_id))

    def test_mcp_executor_full_lifecycle_pass(self, client):
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tools = self._tools(db, ten, pkg)
        claimed = tools.claim_dispatch(dispatch_id)
        assert claimed["status"] == "CLAIMED"
        assert claimed["executor"] == WORKBUDDY_EXECUTOR  # 身份由 MCP 固定，非请求字段
        hb = tools.heartbeat(claimed["id"])
        assert hb["status"] == "RUNNING"
        sub = tools.submit_dispatch_result(claimed["id"], {"content": "rec"})
        assert sub["status"] == "SUBMITTED"
        assert sub["external_result_is_final"] is False

    def test_mcp_executor_identity_is_server_fixed(self, client):
        """执行器身份恒定 = WORKBUDDY_EXECUTOR，与任何请求字段无关。"""
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tools = self._tools(db, ten, pkg)
        claimed = tools.claim_dispatch(dispatch_id)
        assert claimed["executor"] == WORKBUDDY_EXECUTOR

    def test_mcp_wrong_tenant_scope_denied(self, client):
        """MCP executor 用错误 tenant scope claim → fail closed。"""
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        other = tenant_svc.create_tenant(db, "other", "Other")
        other_package = tp_svc.create_task_package(
            db, other.id, task_id="task_other_boundary")
        tools = self._tools(db, other, other_package)
        from mcp_tools import MCPError
        with pytest.raises(Exception):  # 404/scope 错误（attempt 不属于 other）
            tools.claim_dispatch(dispatch_id)

    def test_duplicate_submit_contract(self, client):
        """重复 submit 幂等（同 digest）；冲突内容 409 —— 契约保持。"""
        db = _db(); ten, pkg, dispatch_id, _ = _setup_dispatch(db)
        tools = self._tools(db, ten, pkg)
        claimed = tools.claim_dispatch(dispatch_id)
        tools.heartbeat(claimed["id"])
        first = tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        second = tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        assert first["submission_digest"] == second["submission_digest"]
        from fastapi import HTTPException
        with pytest.raises(HTTPException):
            tools.submit_dispatch_result(claimed["id"], {"content": "different"})
