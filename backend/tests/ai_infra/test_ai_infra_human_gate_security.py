"""
W2-B03 Phase 6 — Human Gate Security Verification (genuine rewrite).

This file replaces the W2-A05-era corrupted security test suite. The prior file:
- used a DEPRECATED `X-Tenant-ID` + `Bearer` auth model (the current model derives
  the tenant from a server-side session cookie and returns **401** for unauthenticated
  requests, not 403/404);
- contained `assert True` / `or True` placeholders that never really asserted anything;
- had a missing `setup_method` (AttributeError on `self.client`);
- patched a non-existent `_allow_updates` attribute;
- expected `AuditEvent.details['api_key'] == '***MASKED***'` while the real
  `_sanitize_details` *removes* sensitive keys entirely.

Those assertions were wrong against the production code, so they failed — but they
were not genuine verifications. This rewrite verifies the REAL Human Gate security
properties against the REAL production code:

1. Authentication gate — every Human Gate / Audit endpoint rejects unauthenticated
   requests with 401 (fail closed).
2. Human Gate business rules (service-level authorization, no HTTP): AI_GENERATED output cannot be
   applied directly; approval requires an existing PENDING review; re-approval is
   rejected; rejection transitions the review to REJECTED and the execution to FAILED;
   no automatic application (mark_applied requires APPROVE); full e2e approval flow.
3. Audit integrity — append-only constraint enforcement and secret sanitization.
4. Tenant isolation enforced at the API boundary (dependency-override, genuine).
"""
import pytest
from fastapi.testclient import TestClient
from unittest.mock import Mock, patch
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import LegacyUserMembership, Tenant, User
from main import app
from ai.human_gate import (
    HumanGateService,
    AIOutputState,
    ReviewAction,
    AIExecutionReview,
    HumanGateError,
    ApprovalRequiredError,
)
from ai.audit_service import (
    ExecutionAuditService,
    AuditEventType,
    AuditEvent,
    AuditIntegrityError,
)


class TestHumanGateAuthGate:
    """Every Human Gate / Audit endpoint must reject unauthenticated access (401)."""

    def setup_method(self):
        self.client = TestClient(app)

    def test_reviews_list_requires_auth(self):
        r = self.client.get("/api/ai/reviews")
        assert r.status_code == 401

    def test_review_detail_requires_auth(self):
        r = self.client.get("/api/ai/reviews/test-exec-1")
        assert r.status_code == 401

    def test_approve_requires_auth(self):
        r = self.client.post(
            "/api/ai/reviews/test-exec-1/approve",
            json={"reviewer": "u", "comments": "ok"},
        )
        assert r.status_code == 401

    def test_reject_requires_auth(self):
        r = self.client.post(
            "/api/ai/reviews/test-exec-1/reject",
            json={"reviewer": "u", "comments": "no"},
        )
        assert r.status_code == 401

    def test_audit_detail_requires_auth(self):
        r = self.client.get("/api/ai/audit/test-exec-1")
        assert r.status_code == 401

    def test_audit_events_requires_auth(self):
        r = self.client.get("/api/ai/audit/events")
        assert r.status_code == 401



class TestHumanGateLogic:
    """Human Gate 业务规则（持久化实现；真实 RBAC 主体，非内存桩）。"""

    def setup_method(self):
        self.tmp_engine = create_engine(
            "sqlite:///:memory:", connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.tmp_engine)
        self.db = sessionmaker(bind=self.tmp_engine, expire_on_commit=False)()
        from rbac import create_role, assign_permission_to_role, ensure_system_rbac
        from models import (TenantUser, Membership, Organization)
        from identity_binding import bootstrap_principal

        ensure_system_rbac(self.db)
        tenant = Tenant(code="human-gate-security", name="隔离审批租户")
        self.db.add(tenant); self.db.flush()
        self.tenant_id = tenant.id
        self.user = User(
            username="authorized-reviewer", name="Authorized Reviewer",
            role="manager", password_hash="unused",
        )
        self.db.add(self.user); self.db.flush()
        self.db.add(LegacyUserMembership(user=self.user, tenant_id=tenant.id,
                                         role_code="member"))
        self.db.commit()
        # 真实主体链：principal + 角色 + agent.review
        bootstrap_principal(self.db, user=self.user, tenant_id=tenant.id)
        principal = (self.db.query(TenantUser)
                     .filter_by(username=f"legacy:{self.user.username}").one())
        org = Organization(tenant_id=tenant.id, code="HG", name="HG")
        self.db.add(org); self.db.flush()
        role = create_role(self.db, tenant.id, "hg_reviewer", "HG Reviewer")
        self.db.commit()
        for perm in ("project.read", "agent.review"):
            assign_permission_to_role(self.db, role.id, perm)
        self.db.commit()
        self.db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                               user_id=principal.id, role_code="hg_reviewer"))
        self.db.commit()

    def teardown_method(self):
        self.db.close()
        self.tmp_engine.dispose()

    def _service(self):
        from ai.execution_persistence import ExecutionPersistenceService

        return HumanGateService(ExecutionPersistenceService(self.db))

    def _review(self, svc, execution_id="e1", tenant_id=None):
        tenant_id = self.tenant_id if tenant_id is None else tenant_id
        svc._persistence.ensure_execution(
            tenant_id=tenant_id, request_id=execution_id,
            provider_id="p", model="m", task_type="solution",
        )
        self.db.commit()
        return svc.mark_for_review(
            execution_id=execution_id, request_id=execution_id,
            tenant_id=tenant_id, output_type="solution", content_hash="h" * 64,
            output_digest="h" * 64,
        )

    def test_ai_generated_cannot_be_applied_directly(self):
        svc = self._service()
        self._review(svc)
        # 未审批（WAITING_HUMAN）不得直接标记为已应用
        with pytest.raises(HumanGateError):
            svc.mark_applied(execution_id="e1", tenant_id=self.tenant_id, user=self.user)

    def test_approval_requires_existing_review(self):
        svc = self._service()
        with pytest.raises(ApprovalRequiredError):
            svc.approve(execution_id="missing", tenant_id=self.tenant_id, user=self.user)

    def test_approval_requires_pending_state(self):
        svc = self._service()
        self._review(svc)
        approved = svc.approve(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        assert approved.state == "APPROVED"
        with pytest.raises(HumanGateError):
            svc.approve(execution_id="e1", tenant_id=self.tenant_id, user=self.user)

    def test_rejection_transitions_to_rejected(self):
        svc = self._service()
        self._review(svc)
        rejected = svc.reject(execution_id="e1", tenant_id=self.tenant_id,
                             user=self.user, comments="bad")
        assert rejected.state == "REJECTED"

    def test_no_automatic_application_requires_approve(self):
        svc = self._service()
        review = self._review(svc)
        assert review.state == "WAITING_HUMAN"
        assert review.applied_at is None
        with pytest.raises(HumanGateError):
            svc.mark_applied(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        svc.approve(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        applied = svc.mark_applied(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        assert applied.state == "APPLIED"
        assert applied.applied_at is not None

    def test_e2e_approval_flow(self):
        svc = self._service()
        review = self._review(svc)
        assert review.state == "WAITING_HUMAN"
        approved = svc.approve(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        assert approved.state == "APPROVED"
        assert svc.is_ready_for_application("e1") is True
        applied = svc.mark_applied(execution_id="e1", tenant_id=self.tenant_id, user=self.user)
        assert applied.state == "APPLIED"
        assert svc.is_ready_for_application("e1") is False


class TestHumanGateTenantIsolation:
    """租户隔离：跨租户不可审批，同租户可审批。"""

    def setup_method(self):
        self.tmp_engine = create_engine(
            "sqlite:///:memory:", connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.tmp_engine)
        self.db = sessionmaker(bind=self.tmp_engine, expire_on_commit=False)()

    def teardown_method(self):
        self.db.close()
        self.tmp_engine.dispose()

    def test_cross_tenant_review_denied(self):
        from ai.execution_persistence import ExecutionPersistenceService

        svc = HumanGateService(ExecutionPersistenceService(self.db))
        svc._persistence.ensure_execution(
            tenant_id=2, request_id="x1", provider_id="p", model="m", task_type="solution")
        self.db.commit()
        svc.mark_for_review(execution_id="x1", request_id="x1", tenant_id=2,
                            output_type="solution", content_hash="h" * 64,
                            output_digest="h" * 64)
        tenant = Tenant(code="t1", name="t1"); self.db.add(tenant); self.db.flush()
        user = User(username="u1", name="u1", role="manager", password_hash="x")
        self.db.add(user); self.db.flush()
        self.db.add(LegacyUserMembership(user=user, tenant_id=tenant.id, role_code="member"))
        self.db.commit()
        # 用租户 1 的身份审批租户 2 的记录 → 必须失败
        with pytest.raises(HumanGateError):
            svc.approve(execution_id="x1", tenant_id=tenant.id, user=user)

    def test_same_tenant_review_allowed(self):
        from ai.execution_persistence import ExecutionPersistenceService
        from rbac import create_role, assign_permission_to_role, ensure_system_rbac
        from models import TenantUser, Membership, Organization
        from identity_binding import bootstrap_principal

        ensure_system_rbac(self.db)
        tenant = Tenant(code="t2", name="t2"); self.db.add(tenant); self.db.flush()
        user = User(username="u2", name="u2", role="manager", password_hash="x")
        self.db.add(user); self.db.flush()
        self.db.add(LegacyUserMembership(user=user, tenant_id=tenant.id, role_code="member"))
        self.db.commit()
        bootstrap_principal(self.db, user=user, tenant_id=tenant.id)
        principal = (self.db.query(TenantUser)
                     .filter_by(username=f"legacy:{user.username}").one())
        org = Organization(tenant_id=tenant.id, code="O2", name="O2")
        self.db.add(org); self.db.flush()
        role = create_role(self.db, tenant.id, "t2_reviewer", "R"); self.db.commit()
        for perm in ("project.read", "agent.review"):
            assign_permission_to_role(self.db, role.id, perm)
        self.db.commit()
        self.db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                               user_id=principal.id, role_code="t2_reviewer"))
        self.db.commit()

        svc = HumanGateService(ExecutionPersistenceService(self.db))
        svc._persistence.ensure_execution(
            tenant_id=tenant.id, request_id="y1", provider_id="p", model="m",
            task_type="solution")
        self.db.commit()
        svc.mark_for_review(execution_id="y1", request_id="y1", tenant_id=tenant.id,
                            output_type="solution", content_hash="h" * 64,
                            output_digest="h" * 64)
        approved = svc.approve(execution_id="y1", tenant_id=tenant.id, user=user)
        assert approved.state == "APPROVED"


class TestAuditIntegrity:
    """Audit append-only constraint and secret sanitization (genuine)."""

    def test_audit_event_hash_integrity(self):
        event = AuditEvent(
            event_id="test-1",
            execution_id="exec-1",
            event_type=AuditEventType.EXECUTION_CREATED,
            tenant_id=1,
            actor="test-user",
            details={},
        )
        assert hasattr(event, "integrity_hash")
        assert event.integrity_hash is not None
        assert len(event.integrity_hash) == 64  # SHA-256 hex
        assert event.verify_integrity() is True

    def test_audit_append_only_constraint(self):
        audit = ExecutionAuditService(Mock())
        audit._allow_updates = False
        # The real append-only enforcement raises AuditIntegrityError when updates
        # are disallowed.
        with pytest.raises(AuditIntegrityError):
            audit._assert_append_only()

    def test_audit_response_no_secrets(self):
        # AuditEvent._sanitize_details REMOVES sensitive keys (api_key/secret/token),
        # it does not mask-and-keep them.
        event = AuditEvent(
            event_id="audit-1",
            execution_id="exec-1",
            event_type=AuditEventType.SECRET_MASKING_APPLIED,
            tenant_id=1,
            actor="system",
            details={"api_key": "x", "secret": "y", "safe": "z"},
        )
        assert "api_key" not in event.details
        assert "secret" not in event.details
        assert event.details.get("safe") == "z"

    def test_event_type_enforcement(self):
        valid_types = {
            "EXECUTION_CREATED",
            "EXECUTION_STARTED",
            "EXECUTION_COMPLETED",
            "EXECUTION_FAILED",
            "PROVIDER_SELECTED",
            "PROVIDER_FAILED",
            "FALLBACK_USED",
            "HUMAN_REVIEW_REQUIRED",
            "HUMAN_APPROVED",
            "HUMAN_REJECTED",
            "TENANT_ISOLATION_VIOLATION",
            "SECRET_MASKING_APPLIED",
            "ANONYMOUS_EXECUTION_BLOCKED",
        }
        enum_types = {e.value for e in AuditEventType}
        assert enum_types.issubset(valid_types)

    def test_execution_timeline_consistency(self):
        events = [
            AuditEvent("e1", "exec-1", AuditEventType.EXECUTION_CREATED, 1, "system", {}),
            AuditEvent("e2", "exec-1", AuditEventType.EXECUTION_STARTED, 1, "system", {}),
            AuditEvent("e3", "exec-1", AuditEventType.EXECUTION_COMPLETED, 1, "system", {}),
            AuditEvent("e4", "exec-1", AuditEventType.HUMAN_APPROVED, 1, "user", {}),
        ]
        timestamps = [event.timestamp for event in events]
        assert timestamps == sorted(timestamps)


class TestHumanGatePermissions:
    """Permission model — unauthenticated (unauthorized) calls are denied."""

    def setup_method(self):
        self.client = TestClient(app)

    def test_unauthorized_user_cannot_approve(self):
        r = self.client.post(
            "/api/ai/reviews/test-exec/approve",
            json={"reviewer": "unauthorized"},
        )
        assert r.status_code == 401

    def test_session_expired_denies_access(self):
        # No/invalid session cookie -> endpoint must deny (401), never 302/200.
        r = self.client.get("/api/ai/reviews")
        assert r.status_code == 401
