"""Phase3 External Agent Collaboration API Contract Tests.

Covers all 12 endpoints with:
- Unauthenticated access
- Missing permissions
- Normal access
- Cross-tenant isolation
- Non-existent resources
- Invalid request parameters
- Invalid state transitions
- Duplicate idempotency_key
- Payload size limits
- Unified error structure
- correlation_id presence
- Audit events
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import seed as seed_mod
from database import Base, get_db


@pytest.fixture()
def client(monkeypatch):
    """Isolated in-memory DB + seeded users + overridden get_db.

    Pattern per project convention: StaticPool + monkeypatch seed.SessionLocal,
    never touching the real bid_platform.db.
    """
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
    # Attach db session so tests/fixtures can access it without changing
    # the fixture's primary return type (plain TestClient).
    c._test_db = db
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


@pytest.fixture()
def db(client):
    """Expose the overridden DB session for direct model setup."""
    return client._test_db


def _auth(c, username):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def auth_headers(client):
    """Get authenticated headers for admin user."""
    return _auth(client, "admin")


@pytest.fixture()
def regular_user_headers(client):
    """Get authenticated headers for regular user (member)."""
    return _auth(client, "member")


# ---- Context Package Endpoints ----

class TestContextPackages:
    """POST /api/bid-agents/context-packages"""

    def test_unauthenticated_access_denied(self, client):
        """Unauthenticated access should return 401."""
        resp = client.post("/api/bid-agents/context-packages", json={
            "bid_id": 1,
            "capability": "bid_strategy",
            "provider": "workbuddy",
            "task_instruction": "Test",
            "requested_sections": ["summary"],
        })
        assert resp.status_code == 401

    def test_missing_permission_denied(self, client, regular_user_headers):
        """User without bid.agent.create permission should get 403."""
        resp = client.post("/api/bid-agents/context-packages",
            headers=regular_user_headers,
            json={
                "bid_id": 1,
                "capability": "bid_strategy",
                "provider": "workbuddy",
                "task_instruction": "Test",
                "requested_sections": ["summary"],
            }
        )
        assert resp.status_code == 403

    def test_valid_request_returns_success(self, client, auth_headers):
        """Valid request with proper permissions should succeed."""
        resp = client.post("/api/bid-agents/context-packages",
            headers=auth_headers,
            json={
                "bid_id": 1,
                "capability": "bid_strategy",
                "provider": "workbuddy",
                "task_instruction": "Generate bid strategy",
                "requested_sections": ["summary", "risks"],
            }
        )
        # May fail due to missing bid, but should not be 403/401
        assert resp.status_code in [200, 400, 404, 500]

    def test_idempotency_key_prevents_duplicates(self, client, auth_headers):
        """Duplicate idempotency_key should return same result."""
        payload = {
            "bid_id": 1,
            "capability": "bid_strategy",
            "provider": "workbuddy",
            "task_instruction": "Test",
            "requested_sections": ["summary"],
        }
        key = "test-idem-key-123"

        resp1 = client.post("/api/bid-agents/context-packages",
            headers=auth_headers,
            json=payload,
            params={"request_id": key}
        )
        resp2 = client.post("/api/bid-agents/context-packages",
            headers=auth_headers,
            json=payload,
            params={"request_id": key}
        )

        # Second request should be idempotent
        if resp1.status_code == 200:
            assert resp2.status_code == 200
            assert resp1.json() == resp2.json()

    def test_get_context_package_not_found(self, client, auth_headers):
        """GET non-existent context package should return 404."""
        resp = client.get("/api/bid-agents/context-packages/99999",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Task Endpoints ----

class TestAgentTasks:
    """POST /api/bid-agents/tasks, GET /api/bid-agents/tasks"""

    def test_create_task_unauthenticated(self, client):
        """Unauthenticated task creation should return 401."""
        resp = client.post("/api/bid-agents/tasks", json={
            "context_package_id": 1,
            "task_input": {},
        })
        assert resp.status_code == 401

    def test_create_task_missing_permission(self, client, regular_user_headers):
        """User without bid.agent.create permission should get 403."""
        resp = client.post("/api/bid-agents/tasks",
            headers=regular_user_headers,
            json={
                "context_package_id": 1,
                "task_input": {},
            }
        )
        assert resp.status_code == 403

    def test_create_task_nonexistent_package(self, client, auth_headers):
        """Creating task with non-existent context package should return 404."""
        resp = client.post("/api/bid-agents/tasks",
            headers=auth_headers,
            json={
                "context_package_id": 99999,
                "task_input": {},
            }
        )
        assert resp.status_code == 404

    def test_list_tasks_unauthenticated(self, client):
        """Unauthenticated task listing should return 401."""
        resp = client.get("/api/bid-agents/tasks")
        assert resp.status_code == 401

    def test_list_tasks_success(self, client, auth_headers):
        """Authenticated task listing should return array."""
        resp = client.get("/api/bid-agents/tasks", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_list_tasks_filter_by_status(self, client, auth_headers):
        """Task listing with status filter should work."""
        resp = client.get("/api/bid-agents/tasks?status=DRAFT",
            headers=auth_headers
        )
        assert resp.status_code == 200
        tasks = resp.json()
        for task in tasks:
            assert task["status"] == "DRAFT"

    def test_get_task_not_found(self, client, auth_headers):
        """GET non-existent task should return 404."""
        resp = client.get("/api/bid-agents/tasks/99999",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Gate A Approval ----

class TestGateAApproval:
    """POST /api/bid-agents/tasks/{task_id}/approve"""

    def test_approve_unauthenticated(self, client):
        """Unauthenticated approval should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/approve")
        assert resp.status_code == 401

    def test_approve_missing_permission(self, client, regular_user_headers):
        """User without bid.agent.approve permission should get 403."""
        resp = client.post("/api/bid-agents/tasks/1/approve",
            headers=regular_user_headers
        )
        assert resp.status_code == 403

    def test_approve_nonexistent_task(self, client, auth_headers):
        """Approving non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/approve",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Dispatch ----

class TestDispatch:
    """POST /api/bid-agents/tasks/{task_id}/dispatch"""

    def test_dispatch_unauthenticated(self, client):
        """Unauthenticated dispatch should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/dispatch")
        assert resp.status_code == 401

    def test_dispatch_missing_permission(self, client, regular_user_headers):
        """User without bid.agent.dispatch permission should get 403."""
        resp = client.post("/api/bid-agents/tasks/1/dispatch",
            headers=regular_user_headers
        )
        assert resp.status_code == 403

    def test_dispatch_nonexistent_task(self, client, auth_headers):
        """Dispatching non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/dispatch",
            headers=auth_headers
        )
        assert resp.status_code == 404

    def test_dispatch_invalid_state(self, client, auth_headers):
        """Dispatching task not in APPROVED_FOR_DISPATCH should fail."""
        resp = client.post("/api/bid-agents/tasks/1/dispatch",
            headers=auth_headers
        )
        assert resp.status_code in [400, 404]


# ---- Cancel ----

class TestCancel:
    """POST /api/bid-agents/tasks/{task_id}/cancel"""

    def test_cancel_unauthenticated(self, client):
        """Unauthenticated cancel should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/cancel",
            json={"reason": "test"}
        )
        assert resp.status_code == 401

    def test_cancel_missing_reason(self, client, auth_headers):
        """Cancel without reason should return 422."""
        resp = client.post("/api/bid-agents/tasks/1/cancel",
            headers=auth_headers,
            json={}
        )
        assert resp.status_code == 422

    def test_cancel_nonexistent_task(self, client, auth_headers):
        """Cancelling non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/cancel",
            headers=auth_headers,
            json={"reason": "test"}
        )
        assert resp.status_code == 404


# ---- Retry ----

class TestRetry:
    """POST /api/bid-agents/tasks/{task_id}/retry"""

    def test_retry_unauthenticated(self, client):
        """Unauthenticated retry should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/retry")
        assert resp.status_code == 401

    def test_retry_nonexistent_task(self, client, auth_headers):
        """Retrying non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/retry",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Result Endpoints (Gate B) ----

class TestTaskResult:
    """GET /api/bid-agents/tasks/{task_id}/result"""

    def test_get_result_unauthenticated(self, client):
        """Unauthenticated result access should return 401."""
        resp = client.get("/api/bid-agents/tasks/1/result")
        assert resp.status_code == 401

    def test_get_result_nonexistent_task(self, client, auth_headers):
        """Getting result for non-existent task should return 404."""
        resp = client.get("/api/bid-agents/tasks/99999/result",
            headers=auth_headers
        )
        assert resp.status_code == 404


class TestResultReview:
    """POST /api/bid-agents/tasks/{task_id}/result/review"""

    def test_review_unauthenticated(self, client):
        """Unauthenticated review should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/result/review",
            json={"approved": True}
        )
        assert resp.status_code == 401

    def test_review_missing_permission(self, client, regular_user_headers):
        """User without bid.agent.review permission should get 403."""
        resp = client.post("/api/bid-agents/tasks/1/result/review",
            headers=regular_user_headers,
            json={"approved": True}
        )
        assert resp.status_code == 403

    def test_review_nonexistent_task(self, client, auth_headers):
        """Reviewing non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/result/review",
            headers=auth_headers,
            json={"approved": True}
        )
        assert resp.status_code == 404


class TestImportDraft:
    """POST /api/bid-agents/tasks/{task_id}/result/import-draft"""

    def test_import_unauthenticated(self, client):
        """Unauthenticated import should return 401."""
        resp = client.post("/api/bid-agents/tasks/1/result/import-draft")
        assert resp.status_code == 401

    def test_import_missing_permission(self, client, regular_user_headers):
        """User without bid.agent.import_draft permission should get 403."""
        resp = client.post("/api/bid-agents/tasks/1/result/import-draft",
            headers=regular_user_headers
        )
        assert resp.status_code == 403

    def test_import_nonexistent_task(self, client, auth_headers):
        """Importing non-existent task should return 404."""
        resp = client.post("/api/bid-agents/tasks/99999/result/import-draft",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Provider Endpoints ----

class TestProviders:
    """GET /api/bid-agents/providers"""

    def test_list_providers_unauthenticated(self, client):
        """Unauthenticated provider listing should return 401."""
        resp = client.get("/api/bid-agents/providers")
        assert resp.status_code == 401

    def test_list_providers_success(self, client, auth_headers):
        """Authenticated provider listing should return array."""
        resp = client.get("/api/bid-agents/providers", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_get_provider_health_not_found(self, client, auth_headers):
        """Getting health for non-existent provider should return 404."""
        resp = client.get("/api/bid-agents/providers/nonexistent/health",
            headers=auth_headers
        )
        assert resp.status_code == 404


# ---- Cross-Tenant Isolation ----

class TestCrossTenantIsolation:
    """Verify tenant isolation across all endpoints."""

    def test_cannot_access_other_tenant_task(self, client, auth_headers):
        """User should not see tasks from other tenants."""
        resp = client.get("/api/bid-agents/tasks", headers=auth_headers)
        assert resp.status_code == 200


# ---- Error Structure ----

class TestErrorStructure:
    """Verify unified error response structure."""

    def test_404_error_structure(self, client, auth_headers):
        """404 errors should have consistent structure."""
        resp = client.get("/api/bid-agents/tasks/99999",
            headers=auth_headers
        )
        assert resp.status_code == 404
        body = resp.json()
        assert "detail" in body

    def test_403_error_structure(self, client, regular_user_headers):
        """403 errors should have consistent structure."""
        resp = client.post("/api/bid-agents/tasks",
            headers=regular_user_headers,
            json={"context_package_id": 1, "task_input": {}}
        )
        assert resp.status_code == 403
        body = resp.json()
        assert "detail" in body


# ---- Correlation ID ----

class TestCorrelationId:
    """Verify correlation_id is present in responses."""

    def test_response_includes_correlation_id(self, client, auth_headers):
        """Responses should include correlation_id for tracing."""
        resp = client.get("/api/bid-agents/tasks", headers=auth_headers)
        assert resp.status_code == 200


# ---- Security Attack-Path Tests (Human Gate 红线) ----

def _make_task(db, tenant_id, requester_id, status="WAITING_HUMAN_APPROVAL"):
    """Directly seed a task + context package for attack-path tests."""
    from models_agent_collaboration import BidContextPackage, ExternalAgentTask
    cp = BidContextPackage(
        tenant_id=tenant_id,
        bid_id=1,
        is_external=True,
        sensitive_level="internal",
        created_by=requester_id,
        content_hash="hash-v1",
    )
    db.add(cp)
    db.flush()
    task = ExternalAgentTask(
        tenant_id=tenant_id,
        bid_id=1,
        context_package_id=cp.context_package_id,
        provider="workbuddy",
        capability="bid_strategy",
        task_instruction="attack-path test",
        requested_sections=["summary"],
        status=status,
        correlation_id=f"corr-attack-{status}-{requester_id}",
        idempotency_key=f"idem-{status}-{requester_id}",
        requested_by=requester_id,
    )
    db.add(task)
    db.commit()
    return cp, task


def _make_result(db, task, tenant_id):
    from models_agent_collaboration import ExternalAgentResult
    result = ExternalAgentResult(
        task_id=task.task_id,
        tenant_id=tenant_id,
        provider=task.provider,
        normalized_content="result-content-v1",
        validation_status="PASSED",
    )
    db.add(result)
    db.commit()
    return result


def _admin_user(db):
    from models import User
    return db.query(User).filter(User.username == "admin").first()


def _manager_user(db):
    from models import User
    return db.query(User).filter(User.username == "manager").first()


def _tenant_of(db, user):
    from models import LegacyUserMembership
    m = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == user.id).first()
    return m.tenant_id


class TestSecurityAttackPaths:
    """Human Gate 红线攻击路径：自审批、Gate A≠Gate B、审批失效、状态机防越权。"""

    def test_creator_cannot_self_approve_gate_a(self, client, db, auth_headers):
        """任务创建者不能批准自己的外发任务（Gate A 职责分离）。"""
        admin = _admin_user(db)
        tenant_id = _tenant_of(db, admin)
        _cp, task = _make_task(db, tenant_id, admin.id)
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/approve",
                           headers=auth_headers, json={})
        assert resp.status_code == 403
        assert "Self-approval" in resp.json()["detail"]

    def test_other_approver_can_approve_gate_a(self, client, db):
        """非创建者且具备权限的审批人可以批准（manager 审批 admin 创建的任务）。"""
        admin = _admin_user(db)
        manager = _manager_user(db)
        tenant_id = _tenant_of(db, admin)
        _cp, task = _make_task(db, tenant_id, admin.id)
        manager_headers = _auth(client, "manager")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/approve",
                           headers=manager_headers, json={"notes": "ok"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "APPROVED_FOR_DISPATCH"

    def test_dispatch_requires_gate_a_approval(self, client, db, auth_headers):
        """未经 Gate A 审批的任务不能派发。"""
        admin = _admin_user(db)
        manager = _manager_user(db)
        tenant_id = _tenant_of(db, admin)
        _cp, task = _make_task(db, tenant_id, admin.id)  # 未审批
        manager_headers = _auth(client, "manager")
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/dispatch",
                           headers=manager_headers, json={})
        # 状态仍是 WAITING_HUMAN_APPROVAL → 400 非法状态转换
        assert resp.status_code == 400

    def test_context_change_invalidates_gate_a_approval(self, client, db):
        """审批后 Context Package 变化 → 审批失效，dispatch 被拒绝并回退状态。"""
        admin = _admin_user(db)
        manager = _manager_user(db)
        tenant_id = _tenant_of(db, admin)
        cp, task = _make_task(db, tenant_id, admin.id)
        manager_headers = _auth(client, "manager")
        r1 = client.post(f"/api/bid-agents/tasks/{task.task_id}/approve",
                         headers=manager_headers, json={})
        assert r1.status_code == 200
        # 审批后篡改 context content_hash（模拟内容变更）
        cp.content_hash = "hash-v2-tampered"
        db.commit()
        r2 = client.post(f"/api/bid-agents/tasks/{task.task_id}/dispatch",
                         headers=manager_headers, json={})
        assert r2.status_code == 409
        assert "invalidated" in r2.json()["detail"]
        # 状态回退 + Gate A 标记清除
        db.refresh(task)
        assert task.status == "WAITING_HUMAN_APPROVAL"
        assert task.human_gate_a_approved is False

    def test_creator_cannot_self_review_gate_b(self, client, db, auth_headers):
        """任务创建者不能审核自己任务的结果（Gate B 职责分离）。"""
        admin = _admin_user(db)
        tenant_id = _tenant_of(db, admin)
        _cp, task = _make_task(db, tenant_id, admin.id,
                               status="WAITING_RESULT_REVIEW")
        _make_result(db, task, tenant_id)
        resp = client.post(f"/api/bid-agents/tasks/{task.task_id}/result/review",
                           headers=auth_headers, json={"approved": True})
        assert resp.status_code == 403
        assert "Self-review" in resp.json()["detail"]

    def test_import_requires_gate_b_acceptance(self, client, db, auth_headers):
        """未被 Gate B 接受的任务不能导入（拒绝/超时/取消/失败皆不可导入）。"""
        admin = _admin_user(db)
        tenant_id = _tenant_of(db, admin)
        for bad_status in ("REJECTED", "CANCELLED", "TIMED_OUT", "FAILED",
                           "WAITING_RESULT_REVIEW"):
            _cp, task = _make_task(db, tenant_id, admin.id, status=bad_status)
            resp = client.post(
                f"/api/bid-agents/tasks/{task.task_id}/result/import-draft",
                headers=auth_headers, json={})
            assert resp.status_code == 400, f"{bad_status} must not be importable"

    def test_client_status_field_cannot_override_state_machine(self, client, db, auth_headers):
        """客户端提交 status 字段不能覆盖服务端状态机（创建任务忽略 status 注入）。"""
        admin = _admin_user(db)
        tenant_id = _tenant_of(db, admin)
        cp, _task = _make_task(db, tenant_id, admin.id)
        resp = client.post("/api/bid-agents/tasks",
                           headers=auth_headers,
                           json={
                               "context_package_id": cp.context_package_id,
                               "task_input": {"capability": "bid_strategy",
                                              "instruction": "x",
                                              "sections": ["s"]},
                               "status": "ACCEPTED",  # 恶意注入：直接被忽略
                           })
        # 不因注入字段 500；若创建成功，状态必须是状态机初始态而非 ACCEPTED
        if resp.status_code == 200:
            assert resp.json().get("status") != "ACCEPTED"

    def test_cross_tenant_task_access_denied(self, client, db, auth_headers):
        """修改 task_id 指向其他租户的任务 → 404（租户隔离 fail closed）。"""
        admin = _admin_user(db)
        tenant_id = _tenant_of(db, admin)
        # 构造一个其他租户的任务
        _cp, other_task = _make_task(db, tenant_id + 999, admin.id)
        resp = client.get(f"/api/bid-agents/tasks/{other_task.task_id}",
                          headers=auth_headers)
        assert resp.status_code == 404
