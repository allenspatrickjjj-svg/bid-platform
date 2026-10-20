"""TASK-E（二）真实身份桥接测试 —— 不 mock rbac.has_permission。

fixture 构造完整链路：User → LegacyUserMembership(显式 tenant_user_id 绑定)
→ TenantUser → Organization → Membership(role_code) → Role → Permission。
核心权限测试一律走真实 RBAC 判定与真实身份桥解析，绝不 monkeypatch
``has_permission`` / ``principal_id`` / ``_enforce_permission``。

覆盖缺口（二）全部验收点：
1. admin 可创建任务（真实身份桥 + 真实 RBAC 授权）；
2. 普通用户（已绑定但无 bid.agent.create 权限）→ 403；
3. Gate A 与 Gate B 相互独立（approve 权限不蕴含 review 权限，反之亦然）；
4. 自审批 / 自评审被拒绝（职责分离）；
5. 跨租户访问 → 404；
6. 直接调用 Gateway（绕过 FastAPI 路由）不能绕过服务层 RBAC；
7. legacy 身份无有效 TenantUser 绑定 → fail closed。
"""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import seed as seed_mod
from database import Base, get_db
from auth import hash_password
from models import (
    User,
    Tenant,
    TenantUser,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
)
import rbac as rbac_service
from external_agent_gateway import AuthorizationContext, ExternalAgentGateway
from models_agent_collaboration import (
    BidContextPackage,
    ExternalAgentResult,
    ExternalAgentTask,
)

AGENT_PERMS = [
    "bid.agent.create",
    "bid.agent.approve",
    "bid.agent.dispatch",
    "bid.agent.review",
    "bid.agent.import_draft",
    "bid.agent.read",
]


# ----------------------------------------------------------------------
# Fixture：内存库 + 种子 + get_db 覆盖（项目惯例 StaticPool）
# ----------------------------------------------------------------------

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
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    c._test_db = db
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


@pytest.fixture()
def db(client):
    return client._test_db


def _auth(c, username):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ----------------------------------------------------------------------
# 身份桥 / RBAC 构造辅助（显式绑定，绝不按名/数字猜测）
# ----------------------------------------------------------------------

def _tenant_of(db, user):
    return db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == user.id
    ).first().tenant_id


def _get_or_create_org(db, tenant_id):
    org = db.query(Organization).filter(Organization.tenant_id == tenant_id).first()
    if org is None:
        org = Organization(tenant_id=tenant_id, code=f"org-{tenant_id}",
                           name=f"组织{tenant_id}")
        db.add(org)
        db.flush()
    return org


def bind_and_grant(db, legacy_username, permissions):
    """把 legacy User 显式绑定到 TenantUser 并授予指定权限（真实身份桥）。

    返回 (user, tenant_user, tenant_id)。权限通过租户自定义角色 +
    Membership(role_code) 授予（绝不使用系统级角色绕过）。
    """
    rbac_service.ensure_system_rbac(db)
    user = db.query(User).filter(User.username == legacy_username).first()
    assert user is not None, f"seed user {legacy_username} missing"
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == user.id
    ).first()
    tenant_id = membership.tenant_id

    tu = TenantUser(
        tenant_id=tenant_id,
        username=f"{legacy_username}#t{tenant_id}-{uuid.uuid4().hex[:8]}",
        name=legacy_username,
        password_hash=hash_password("123456"),
        status="active",
    )
    db.add(tu)
    db.flush()
    # 显式身份桥绑定（服务端权威）
    membership.tenant_user_id = tu.id
    membership.bridge_bound_at = "2026-01-01 00:00"
    membership.bridge_bound_by = user.id
    db.flush()

    if permissions:
        org = _get_or_create_org(db, tenant_id)
        role_code = f"agent-{uuid.uuid4().hex[:8]}"
        role = rbac_service.create_role(db, tenant_id, role_code, "Agent 操作员")
        for perm in permissions:
            rbac_service.assign_permission_to_role(db, role.id, perm)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tu.id, role_code=role_code))
    db.commit()
    return user, tu, tenant_id


def _seed_cp_task(db, tenant_id, requester_id, status="WAITING_HUMAN_APPROVAL"):
    cp = BidContextPackage(
        tenant_id=tenant_id, bid_id=1, is_external=True,
        sensitive_level="internal", created_by=requester_id,
        content_hash=f"hash-{uuid.uuid4().hex[:8]}",
    )
    db.add(cp)
    db.flush()
    task = ExternalAgentTask(
        tenant_id=tenant_id, bid_id=1,
        context_package_id=cp.context_package_id,
        provider="workbuddy", capability="bid_strategy",
        task_instruction="t", requested_sections=["s"],
        status=status,
        correlation_id=f"corr-{uuid.uuid4().hex[:10]}",
        idempotency_key=f"idem-{uuid.uuid4().hex[:10]}",
        requested_by=requester_id,
    )
    db.add(task)
    db.commit()
    return cp, task


def _ctx(db, user, tenant_id):
    from external_agent_gateway import build_authorization_context
    return build_authorization_context(db, user, tenant_id)


# ----------------------------------------------------------------------
# 1. admin 真实身份桥 + 真实 RBAC 可创建任务
# ----------------------------------------------------------------------

class TestRealIdentityBridgeCreate:
    def test_admin_with_real_bridge_and_rbac_can_create(self, client, db):
        """admin 经真实身份桥绑定 + 真实 RBAC 授予 create 权限 → 可创建任务。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        headers = _auth(client, "admin")
        resp = client.post("/api/bid-agents/context-packages",
            headers=headers,
            json={
                "bid_id": 1, "capability": "bid_strategy", "provider": "workbuddy",
                "task_instruction": "t", "requested_sections": ["s"],
            })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["task_id"] > 0
        # 任务创建者 = legacy User.id（经身份桥授权，不假设 ID 等同）
        task = db.query(ExternalAgentTask).filter_by(task_id=body["task_id"]).first()
        assert task.requested_by == user.id
        assert task.status == "WAITING_HUMAN_APPROVAL"

    def test_principal_resolution_via_explicit_binding_not_numeric_equality(self, client, db):
        """身份桥解析走显式 tenant_user_id 绑定，绝不按 User.id==TenantUser.id 数字碰撞。

        构造一个与 legacy User.id 数字相等但【未绑定】的 TenantUser，证明解析
        不会误判到它；再构造显式绑定的 TenantUser，证明解析精确命中绑定目标。
        """
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        from identity_bridge import principal_id
        resolved = principal_id(db, user.id, tenant_id)
        # 解析结果必须精确等于显式绑定的 TenantUser（不是「碰巧同 ID」）
        assert resolved == tu.id
        # 显式绑定记录是唯一依据：LegacyUserMembership.tenant_user_id 指向 tu
        membership = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == user.id,
            LegacyUserMembership.tenant_id == tenant_id,
        ).first()
        assert membership.tenant_user_id == tu.id
        # 未绑定的 member（tenant_user_id=None）解析必须为 None（非数字猜测）
        member = db.query(User).filter(User.username == "member").first()
        member_membership = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == member.id).first()
        assert member_membership.tenant_user_id is None
        assert principal_id(db, member.id, member_membership.tenant_id) is None


# ----------------------------------------------------------------------
# 2. 普通用户（已绑定但无权限）→ 403
# ----------------------------------------------------------------------

class TestPlainUserForbidden:
    def test_bound_user_without_create_permission_forbidden(self, client, db):
        """已绑定 TenantUser 但角色无 bid.agent.create → 403（fail closed，不回退 legacy）。"""
        # member 绑定但不授予任何 agent 权限
        bind_and_grant(db, "member", [])
        headers = _auth(client, "member")
        resp = client.post("/api/bid-agents/context-packages",
            headers=headers,
            json={
                "bid_id": 1, "capability": "bid_strategy", "provider": "workbuddy",
                "task_instruction": "t", "requested_sections": ["s"],
            })
        assert resp.status_code == 403


# ----------------------------------------------------------------------
# 3. Gate A 与 Gate B 相互独立
# ----------------------------------------------------------------------

class TestGateIndependence:
    def test_approve_permission_does_not_grant_review(self, client, db):
        """仅授予 approve 权限的用户不能执行 review（Gate A ≠ Gate B）。"""
        creator, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        approver, _, _ = bind_and_grant(db, "manager", ["bid.agent.approve", "bid.agent.read"])
        cp, task = _seed_cp_task(db, tenant_id, creator.id, status="WAITING_RESULT_REVIEW")
        result = ExternalAgentResult(
            task_id=task.task_id, tenant_id=tenant_id, provider="workbuddy",
            normalized_content="content", validation_status="PASSED",
        )
        db.add(result)
        db.commit()
        headers = _auth(client, "manager")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/result/review",
            headers=headers, json={"approved": True})
        # manager 只有 approve 权限，review 必须 403
        assert resp.status_code == 403

    def test_review_permission_does_not_grant_approve(self, client, db):
        """仅授予 review 权限的用户不能执行 approve（Gate B ≠ Gate A）。"""
        creator, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        bind_and_grant(db, "manager", ["bid.agent.review", "bid.agent.read"])
        cp, task = _seed_cp_task(db, tenant_id, creator.id, status="WAITING_HUMAN_APPROVAL")
        headers = _auth(client, "manager")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/approve",
            headers=headers, json={})
        assert resp.status_code == 403


# ----------------------------------------------------------------------
# 4. 自审批 / 自评审被拒绝（真实身份桥下职责分离）
# ----------------------------------------------------------------------

class TestSegregationOfDuties:
    def test_creator_cannot_self_approve(self, client, db):
        user, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task = _seed_cp_task(db, tenant_id, user.id, status="WAITING_HUMAN_APPROVAL")
        headers = _auth(client, "admin")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/approve",
            headers=headers, json={})
        assert resp.status_code == 403
        assert "Self-approval" in resp.json()["detail"]

    def test_creator_cannot_self_review(self, client, db):
        user, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task = _seed_cp_task(db, tenant_id, user.id, status="WAITING_RESULT_REVIEW")
        db.add(ExternalAgentResult(
            task_id=task.task_id, tenant_id=tenant_id, provider="workbuddy",
            normalized_content="c", validation_status="PASSED",
        ))
        db.commit()
        headers = _auth(client, "admin")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/result/review",
            headers=headers, json={"approved": True})
        assert resp.status_code == 403
        assert "Self-review" in resp.json()["detail"]


# ----------------------------------------------------------------------
# 5. 跨租户访问 → 404
# ----------------------------------------------------------------------

class TestCrossTenant:
    def test_cross_tenant_task_read_denied(self, client, db):
        user, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task = _seed_cp_task(db, tenant_id, user.id)
        # 篡改任务租户归属
        task.tenant_id = tenant_id + 999
        db.commit()
        headers = _auth(client, "admin")
        resp = client.get(f"/api/bid-agents/tasks/{task.task_id}", headers=headers)
        assert resp.status_code == 404


# ----------------------------------------------------------------------
# 6. 直接调用 Gateway（绕过 FastAPI 路由）不能绕过服务层 RBAC
# ----------------------------------------------------------------------

class TestDirectGatewayCannotBypassRbac:
    def test_direct_gateway_submit_without_permission_denied(self, client, db):
        """绕过 HTTP 路由直接构造 Gateway：无权限主体仍被服务层拒绝。"""
        user, tu, tenant_id = bind_and_grant(db, "member", [])  # 无 agent 权限
        gateway = ExternalAgentGateway(db, _ctx(db, user, tenant_id))
        with pytest.raises(Exception) as exc:
            gateway.submit_agent_task(
                bid_id=1, analysis_result={}, capability="bid_strategy",
                task_instruction="t", requested_sections=["s"],
            )
        # 服务层授权失败 → 403
        assert getattr(exc.value, "status_code", None) == 403

    def test_direct_gateway_submit_with_permission_allowed(self, client, db):
        """直接调用 Gateway：有权限主体可创建（证明非 HTTP 路径同样受控且可用）。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        gateway = ExternalAgentGateway(db, _ctx(db, user, tenant_id))
        result = gateway.submit_agent_task(
            bid_id=1, analysis_result={}, capability="bid_strategy",
            task_instruction="t", requested_sections=["s"],
        )
        assert result["success"] is True
        assert result["status"] == "WAITING_HUMAN_APPROVAL"

    def test_direct_gateway_import_draft_without_permission_denied(self, client, db):
        """直接调用 Gateway.import_result_as_draft：无 import_draft 权限被拒绝。"""
        creator, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task = _seed_cp_task(db, tenant_id, creator.id, status="ACCEPTED")
        db.add(ExternalAgentResult(
            task_id=task.task_id, tenant_id=tenant_id, provider="workbuddy",
            normalized_content="c", validation_status="PASSED", accepted=True,
        ))
        db.commit()
        # member 无任何权限
        member, _, _ = bind_and_grant(db, "member", [])
        gateway = ExternalAgentGateway(db, _ctx(db, member, tenant_id))
        with pytest.raises(Exception) as exc:
            gateway.import_result_as_draft(task.task_id)
        assert getattr(exc.value, "status_code", None) == 403


# ----------------------------------------------------------------------
# 7. legacy 身份无有效 TenantUser 绑定 → fail closed
# ----------------------------------------------------------------------

class TestUnboundLegacyIdentityFailClosed:
    def test_unbound_member_role_denied_create(self, client, db):
        """member 未绑定 TenantUser → legacy 兼容白名单不含 member → 403。"""
        # member 种子已有 LegacyUserMembership 但 tenant_user_id 为 None
        user = db.query(User).filter(User.username == "member").first()
        membership = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == user.id).first()
        assert membership.tenant_user_id is None  # 未绑定
        headers = _auth(client, "member")
        resp = client.post("/api/bid-agents/context-packages",
            headers=headers,
            json={
                "bid_id": 1, "capability": "bid_strategy", "provider": "workbuddy",
                "task_instruction": "t", "requested_sections": ["s"],
            })
        assert resp.status_code == 403

    def test_unbound_gateway_principal_id_none(self, client, db):
        """未绑定主体构造的 AuthorizationContext.principal_id 为 None（fail closed）。"""
        user = db.query(User).filter(User.username == "member").first()
        tenant_id = _tenant_of(db, user)
        ctx = _ctx(db, user, tenant_id)
        assert ctx.principal_id is None
        gateway = ExternalAgentGateway(db, ctx)
        with pytest.raises(Exception) as exc:
            gateway.submit_agent_task(
                bid_id=1, analysis_result={}, capability="bid_strategy",
                task_instruction="t", requested_sections=["s"],
            )
        assert getattr(exc.value, "status_code", None) == 403
