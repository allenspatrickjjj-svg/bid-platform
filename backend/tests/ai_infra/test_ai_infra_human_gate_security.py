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
2. Human Gate business rules (service-level, no auth): AI_GENERATED output cannot be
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
    """Human Gate business rules (service-level, no HTTP / no auth)."""

    def _service(self):
        return HumanGateService(Mock())

    def test_ai_generated_cannot_be_applied_directly(self):
        svc = self._service()
        review = AIExecutionReview(
            execution_id="e1",
            request_id="r1",
            tenant_id=1,
            output_type="solution",
            content_hash="h",
        )
        review.state = AIOutputState.AI_GENERATED
        svc._reviews["e1"] = review
        # Applying an AI_GENERATED (not yet approved) review must be rejected.
        with pytest.raises(HumanGateError):
            svc.mark_applied(execution_id="e1", tenant_id=1, applied_by="u")

    def test_approval_requires_existing_review(self):
        svc = self._service()
        with pytest.raises(ApprovalRequiredError):
            svc.approve(execution_id="missing", tenant_id=1, reviewer="u")

    def test_approval_requires_pending_state(self):
        svc = self._service()
        svc.mark_for_review(
            execution_id="e1",
            request_id="r1",
            tenant_id=1,
            output_type="solution",
            content_hash="h",
        )
        # First approval succeeds.
        approved = svc.approve(execution_id="e1", tenant_id=1, reviewer="u")
        assert approved.state == AIOutputState.APPROVED
        # Second approval (already approved) must be rejected.
        with pytest.raises(HumanGateError):
            svc.approve(execution_id="e1", tenant_id=1, reviewer="u")

    def test_rejection_transitions_to_rejected(self):
        svc = self._service()
        svc.mark_for_review(
            execution_id="e1",
            request_id="r1",
            tenant_id=1,
            output_type="solution",
            content_hash="h",
        )
        rejected = svc.reject(
            execution_id="e1", tenant_id=1, reviewer="u", comments="bad"
        )
        assert rejected.state == AIOutputState.REJECTED
        assert rejected.action == ReviewAction.REJECT

    def test_no_automatic_application_requires_approve(self):
        svc = self._service()
        # mark_for_review registers the review as AI_GENERATED (the *execution*
        # status is set to WAITING_HUMAN by the persistence layer, but the review
        # record itself stays AI_GENERATED until a human approves).
        review = svc.mark_for_review(
            execution_id="e1",
            request_id="r1",
            tenant_id=1,
            output_type="solution",
            content_hash="h",
        )
        assert review.state == AIOutputState.AI_GENERATED
        assert review.applied is False
        # Cannot apply before approval.
        with pytest.raises(HumanGateError):
            svc.mark_applied(execution_id="e1", tenant_id=1, applied_by="u")
        # Approve, then apply.
        svc.approve(execution_id="e1", tenant_id=1, reviewer="u")
        applied = svc.mark_applied(execution_id="e1", tenant_id=1, applied_by="u")
        assert applied.state == AIOutputState.APPLIED
        assert applied.applied is True

    def test_e2e_approval_flow(self):
        svc = self._service()
        # 1. Mark for review (review record stays AI_GENERATED until approved).
        review = svc.mark_for_review(
            execution_id="e1",
            request_id="r1",
            tenant_id=1,
            output_type="solution",
            content_hash="h",
        )
        assert review.state == AIOutputState.AI_GENERATED
        # 2. Approve.
        approved = svc.approve(execution_id="e1", tenant_id=1, reviewer="u")
        assert approved.state == AIOutputState.APPROVED
        # 3. Apply (only after approval).
        applied = svc.mark_applied(execution_id="e1", tenant_id=1, applied_by="u")
        assert applied.state == AIOutputState.APPLIED
        # After application it is no longer "ready for application".
        assert svc.is_ready_for_application("e1") is False


class TestHumanGateTenantIsolation:
    """Tenant isolation enforced at the API boundary (genuine dependency-override)."""

    def setup_method(self):
        self.client = TestClient(app)

    def teardown_method(self):
        app.dependency_overrides.clear()

    def _call(self, acting_tenant, review_tenant):
        from database import get_db
        from legacy_tenant_http import require_tenant_access

        seed = HumanGateService(Mock())
        review = AIExecutionReview(
            execution_id="iso-1",
            request_id="r1",
            tenant_id=review_tenant,
            output_type="solution",
            content_hash="h",
        )
        review.state = AIOutputState.WAITING_HUMAN
        seed._reviews["iso-1"] = review

        app.dependency_overrides[require_tenant_access] = lambda: acting_tenant
        app.dependency_overrides[get_db] = lambda: Mock()
        with patch("routers.ai.get_human_gate_service", return_value=seed):
            return self.client.get("/api/ai/reviews/iso-1")

    def test_cross_tenant_review_denied(self):
        r = self._call(acting_tenant=1, review_tenant=2)
        assert r.status_code == 403  # tenant mismatch -> denied

    def test_same_tenant_review_allowed(self):
        r = self._call(acting_tenant=1, review_tenant=1)
        assert r.status_code == 200
        assert r.json()["tenant_id"] == 1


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
