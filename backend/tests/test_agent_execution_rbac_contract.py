"""C-5.7 — Agent 执行 Human Gate（单条 / 批量 approve / reject）RBAC 契约测试。

锁定「agent.review 权限点为 Human Gate 强制判定、AI 不得自行通过」这一
安全不变量的可执行证据。覆盖三态：

- 401 未登录（单条 approve / reject + 批量 approve / reject）。
- 403 无权限：
  * legacy 纯会话 member（未绑定 TenantUser）→ 角色白名单回退拒绝；
  * 已绑定 TenantUser 但角色缺 agent.review → fail closed（不回退 legacy）。
- 200 有权：
  * legacy 纯会话 manager / admin（角色白名单回退放行）；
  * 已绑定 TenantUser 且角色含 agent.review（真实 RBAC 放行）。

复用 governance_helpers 驱动真实治理 API（bootstrap / 建租户 / 登录），
绝不触碰真实 bid_platform.db（隔离 StaticPool :memory:）。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from agent_runtime.models import AgentDefinition, AgentTask
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from models import LegacyUserMembership, User


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    # 必须播种系统权限点（含 agent.review），RBAC 绑定路径才能解析权限。
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)

    def _db():
        return db

    c._test_db = db
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _make_task(db, tenant_id: int) -> int:
    adef = AgentDefinition(
        tenant_id=tenant_id,
        name=f"c57_analysis_{uuid.uuid4().hex[:10]}",
    )
    db.add(adef)
    db.commit()
    task = AgentTask(
        tenant_id=tenant_id,
        agent_id=adef.id,
        status="WAITING_HUMAN",
        output_summary="AI_GENERATED: RBAC 契约测试",
        request_id=str(uuid.uuid4()),
    )
    db.add(task)
    db.commit()
    return task.id


def _ctx(client, db, monkeypatch, code: str, *, approver_role: str = "manager",
         bind_rbac: bool = False, with_review: bool = False):
    """建租户 + legacy 审批者；可选绑定 TenantUser（含/不含 agent.review）。

    返回 (tenant_id, headers)。每个 legacy 审批者仅隶属单一租户，使
    require_legacy_tenant 无需 X-Tenant-ID 即可唯一推导租户。
    """
    tok = bootstrap_platform_admin(client, monkeypatch)
    tid = create_tenant(client, tok, code, f"租户{code}")

    username = f"appr_{code}"
    approver = User(
        username=username,
        name=username,
        role=approver_role,
        title="C-5.7 审批者",
        password_hash=hash_password("123456"),
    )
    db.add(approver)
    db.add(LegacyUserMembership(user=approver, tenant_id=tid, role_code="member"))
    db.commit()

    if bind_rbac:
        # 构造真实 RBAC 主体：TenantUser + 组织成员（role_code 映射到自定义角色）
        # + 自定义角色（按需授予 agent.review）。legacy 审批者 role 保持 member，
        # 以隔离「纯 RBAC 分支」不被 legacy 白名单放行干扰。
        tu = tenant_service.create_tenant_user(
            db, tid, f"tu_{code}", "123456", name="TU")
        org = tenant_service.create_organization(db, tid, f"org_{code}", "部门")
        role = rbac_service.create_role(db, tid, f"reviewer_{code}", "审批角色")
        if with_review:
            rbac_service.assign_permission_to_role(db, role.id, "agent.review")
        tenant_service.add_membership(
            db, tid, org.id, tu.id, role_code=f"reviewer_{code}")
        # 身份桥绑定：legacy User 的 membership.tenant_user_id → TenantUser.id
        lm = (db.query(LegacyUserMembership)
              .filter_by(user_id=approver.id, tenant_id=tid).first())
        lm.tenant_user_id = tu.id
        db.commit()

    actor_tok = login(client, username)
    return tid, auth(actor_tok)


# =====================================================================
# 401 — 未登录
# =====================================================================
class TestUnauthenticated:
    def test_single_approve_401(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, _ = _ctx(c, db, monkeypatch, "u1")
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/approve")
        assert r.status_code == 401, r.text

    def test_single_reject_401(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, _ = _ctx(c, db, monkeypatch, "u2")
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/reject?reason=x")
        assert r.status_code == 401, r.text

    def test_batch_approve_401(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, _ = _ctx(c, db, monkeypatch, "u3")
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": ids, "notes": "x"})
        assert r.status_code == 401, r.text

    def test_batch_reject_401(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, _ = _ctx(c, db, monkeypatch, "u4")
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": ids, "reason": "x"})
        assert r.status_code == 401, r.text


# =====================================================================
# 403 — 无权限
# =====================================================================
class TestForbidden:
    def test_member_legacy_403(self, client, monkeypatch):
        """纯 legacy member（未绑定 TenantUser）→ 角色白名单回退拒绝。"""
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "f1", approver_role="member")
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/approve", headers=hdrs)
        assert r.status_code == 403, r.text

    def test_member_legacy_batch_403(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "f2", approver_role="member")
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": ids, "notes": "x"}, headers=hdrs)
        assert r.status_code == 403, r.text

    def test_rbac_bound_without_review_403(self, client, monkeypatch):
        """已绑定 TenantUser 但角色缺 agent.review → fail closed（不回退 legacy）。"""
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "f3", approver_role="member",
                         bind_rbac=True, with_review=False)
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/approve", headers=hdrs)
        assert r.status_code == 403, r.text

    def test_rbac_bound_without_review_batch_403(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "f4", approver_role="member",
                         bind_rbac=True, with_review=False)
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": ids, "reason": "x"}, headers=hdrs)
        assert r.status_code == 403, r.text

    def test_unauthorized_nonexistent_execution_403_not_404(self, client, monkeypatch):
        """fail closed：无权限时即使执行不存在也返 403，不泄露「执行是否存在」。

        权限判定必须前置于存在性查询（与批处理端点语义一致）——否则未授权用户
        可用 404/403 之差探测同租户内执行 id 的存在性。
        """
        c, db = client, client._test_db
        _, hdrs = _ctx(c, db, monkeypatch, "f5", approver_role="member")
        r = c.post("/api/agent/executions/999999/approve", headers=hdrs)
        assert r.status_code == 403, r.text


# =====================================================================
# 200 — 有权
# =====================================================================
class TestAllowed:
    def test_manager_legacy_200(self, client, monkeypatch):
        """纯 legacy manager（未绑定 TenantUser）→ 角色白名单回退放行。"""
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "a1", approver_role="manager")
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/approve", headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "APPROVED"

    def test_admin_legacy_200(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "a2", approver_role="admin")
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/reject?reason=不符合",
                   headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "REJECTED"

    def test_manager_legacy_batch_200(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "a3", approver_role="manager")
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": ids, "notes": "x"}, headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["approved"] == 2

    def test_rbac_bound_with_review_200(self, client, monkeypatch):
        """已绑定 TenantUser 且角色含 agent.review → 真实 RBAC 放行。"""
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "a4", approver_role="member",
                         bind_rbac=True, with_review=True)
        task_id = _make_task(db, tid)
        r = c.post(f"/api/agent/executions/{task_id}/approve", headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "APPROVED"

    def test_rbac_bound_with_review_batch_200(self, client, monkeypatch):
        c, db = client, client._test_db
        tid, hdrs = _ctx(c, db, monkeypatch, "a5", approver_role="member",
                         bind_rbac=True, with_review=True)
        ids = [_make_task(db, tid) for _ in range(2)]
        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": ids, "reason": "x"}, headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["rejected"] == 2

    def test_authorized_nonexistent_execution_404(self, client, monkeypatch):
        """有权限时不存在仍返 404（存在性语义仅在授权通过后才可见）。"""
        c, db = client, client._test_db
        _, hdrs = _ctx(c, db, monkeypatch, "a6", approver_role="manager")
        r = c.post("/api/agent/executions/999999/approve", headers=hdrs)
        assert r.status_code == 404, r.text
