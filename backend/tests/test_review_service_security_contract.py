"""C-5.7 — 直接服务调用的身份、授权、租户与故障一致性契约。

所有数据库均为 pytest 隔离内存 SQLite；不访问开发库，不启动应用 lifespan。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_runtime.batch_gate import BatchHumanGate
from agent_runtime.gate import HumanGate
from agent_runtime.models import AgentDefinition, AgentTask
from ai.execution_persistence import ExecutionPersistenceService
from ai.human_gate import (
    AIExecutionReview,
    AIOutputState,
    HumanGateError,
    HumanGateService,
    ReviewAction,
)
from database import Base
from models import AuditLog, LegacyUserMembership, Tenant, User
import rbac as rbac_service
import tenant as tenant_service
from rbac import PermissionDeniedError


@pytest.fixture()
def review_context():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    db = sessionmaker(bind=tmp_engine)()
    tenants = []
    for suffix in ("own", "foreign"):
        tenant = Tenant(code=f"review-service-{suffix}", name=f"隔离租户{suffix}")
        db.add(tenant)
        db.flush()
        tenants.append(tenant)
    reviewer = User(
        username="trusted-reviewer", name="Trusted Reviewer",
        role="manager", password_hash="unused",
    )
    db.add(reviewer)
    db.add(LegacyUserMembership(user=reviewer, tenant_id=tenants[0].id))
    db.commit()
    yield db, tenants[0].id, tenants[1].id, reviewer
    db.close()
    tmp_engine.dispose()


def _task(db, tenant_id):
    definition = AgentDefinition(
        tenant_id=tenant_id, name=f"review-security-{uuid.uuid4().hex[:10]}"
    )
    db.add(definition)
    task = AgentTask(
        tenant_id=tenant_id, agent=definition, status="WAITING_HUMAN",
        output_summary="AI_GENERATED: 服务安全契约", request_id=str(uuid.uuid4()),
    )
    db.add(task)
    db.commit()
    return task


def _ai_service(db):
    return HumanGateService(ExecutionPersistenceService(db))


def _pending_review(service, tenant_id, execution_id="ai-pending"):
    return service.mark_for_review(
        execution_id=execution_id, request_id=execution_id,
        tenant_id=tenant_id, output_type="solution", content_hash="hash",
    )


def _snapshot(review):
    return (
        review.action, review.state, review.reviewer, review.reviewed_at,
        review.comments, review.applied, review.applied_at,
    )


def test_agent_service_rejects_forged_admin_without_side_effects(review_context):
    db, tenant_id, _, _ = review_context
    task = _task(db, tenant_id)

    with pytest.raises(PermissionDeniedError):
        HumanGate(db).approve(task.id, tenant_id, SimpleNamespace(role="admin"))

    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_agent_service_rejects_user_without_target_membership(review_context):
    db, _, foreign_id, reviewer = review_context
    task = _task(db, foreign_id)

    with pytest.raises(PermissionDeniedError):
        HumanGate(db).approve(task.id, foreign_id, reviewer)

    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_agent_service_rejects_member_without_review_permission(review_context):
    db, tenant_id, _, _ = review_context
    member = User(
        username="member-no-review", name="Member", role="member",
        password_hash="unused",
    )
    db.add(member)
    db.add(LegacyUserMembership(user=member, tenant_id=tenant_id))
    db.commit()
    task = _task(db, tenant_id)

    with pytest.raises(PermissionDeniedError):
        HumanGate(db).reject(task.id, tenant_id, member, "not authorized")

    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_agent_service_hides_cross_tenant_task(review_context):
    db, tenant_id, foreign_id, reviewer = review_context
    task = _task(db, foreign_id)

    with pytest.raises(ValueError, match="Task not found"):
        HumanGate(db).approve(task.id, tenant_id, reviewer)

    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_batch_service_rejects_untrusted_identity_before_prevalidation(review_context, monkeypatch):
    db, tenant_id, _, _ = review_context
    task = _task(db, tenant_id)
    batch = BatchHumanGate(db, tenant_id)
    prevalidated = False

    def forbidden_prevalidate(ids):
        nonlocal prevalidated
        prevalidated = True

    monkeypatch.setattr(batch, "prevalidate", forbidden_prevalidate)
    with pytest.raises(PermissionDeniedError):
        batch.decide([task.id], action="approve", user="forged-admin")

    assert prevalidated is False
    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_batch_service_enforces_tenant_again_during_execution(
    review_context, monkeypatch, action
):
    db, tenant_id, foreign_id, reviewer = review_context
    task = _task(db, foreign_id)
    batch = BatchHumanGate(db, tenant_id)
    monkeypatch.setattr(batch, "prevalidate", lambda ids: None)

    result = batch.decide(
        [task.id], action=action, user=reviewer,
        note="cross tenant" if action == "reject" else None,
    )

    assert result["success"] is False
    assert result["failed"] == 1
    assert result["items"][0]["status"] == "WAITING_HUMAN"
    assert str(task.id) in result["items"][0]["error"]
    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_bound_legacy_admin_without_rbac_permission_is_denied(review_context):
    db, tenant_id, _, reviewer = review_context
    reviewer.role = "admin"
    principal = tenant_service.create_tenant_user(
        db, tenant_id, "bound-no-review", "unused", name="Bound No Review"
    )
    organization = tenant_service.create_organization(
        db, tenant_id, "bound-no-review-org", "Bound No Review"
    )
    role = rbac_service.create_role(
        db, tenant_id, "bound_no_review", "No Review"
    )
    tenant_service.add_membership(
        db, tenant_id, organization.id, principal.id, role_code=role.code
    )
    membership = db.query(LegacyUserMembership).filter_by(
        user_id=reviewer.id, tenant_id=tenant_id
    ).one()
    membership.tenant_user_id = principal.id
    db.commit()
    task = _task(db, tenant_id)

    with pytest.raises(PermissionDeniedError, match="agent.review"):
        HumanGate(db).approve(task.id, tenant_id, reviewer)

    assert db.get(AgentTask, task.id).status == "WAITING_HUMAN"
    assert db.query(AuditLog).count() == 0


def test_ai_service_rejects_untrusted_identity_and_cross_tenant(review_context):
    db, tenant_id, foreign_id, reviewer = review_context
    service = _ai_service(db)
    own_review = _pending_review(service, tenant_id, "own-review")
    foreign_review = _pending_review(service, foreign_id, "foreign-review")

    with pytest.raises(PermissionDeniedError):
        service.approve("own-review", tenant_id, SimpleNamespace(role="admin"))
    with pytest.raises(HumanGateError, match="tenant mismatch"):
        service.reject("foreign-review", tenant_id, reviewer, "cross tenant")

    assert _snapshot(own_review) == (
        ReviewAction.PENDING, AIOutputState.WAITING_HUMAN, None, None, None, False, None,
    )
    assert _snapshot(foreign_review) == _snapshot(own_review)
    assert db.query(AuditLog).count() == 0


def test_ai_service_rejects_member_without_review_permission(review_context):
    db, tenant_id, _, _ = review_context
    member = User(
        username="ai-member-no-review", name="AI Member", role="member",
        password_hash="unused",
    )
    db.add(member)
    db.add(LegacyUserMembership(user=member, tenant_id=tenant_id))
    db.commit()
    service = _ai_service(db)
    review = _pending_review(service, tenant_id)

    with pytest.raises(PermissionDeniedError):
        service.approve("ai-pending", tenant_id, member)

    assert review.action == ReviewAction.PENDING
    assert review.reviewer is None
    assert db.query(AuditLog).count() == 0


@pytest.mark.parametrize(
    "failure_point", ["update_execution_status", "log_human_review", "decision_audit"]
)
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_ai_failure_leaves_memory_review_unchanged(review_context, monkeypatch, failure_point, action):
    db, tenant_id, _, reviewer = review_context
    service = _ai_service(db)
    review = _pending_review(service, tenant_id)
    before = _snapshot(review)

    def fail(*args, **kwargs):
        raise RuntimeError(f"injected {failure_point} failure")

    if failure_point == "update_execution_status":
        monkeypatch.setattr(service._persistence, "update_execution_status", fail)
    elif failure_point == "log_human_review":
        monkeypatch.setattr(service._persistence, "log_human_review", fail)
    else:
        monkeypatch.setattr(service, "_write_decision_audit", lambda *args: fail())

    with pytest.raises(RuntimeError, match=failure_point):
        if action == "approve":
            service.approve("ai-pending", tenant_id, reviewer, "comment")
        else:
            service.reject("ai-pending", tenant_id, reviewer, "comment")

    assert _snapshot(review) == before


def test_ai_apply_audit_failure_leaves_approved_memory_review_unchanged(review_context, monkeypatch):
    db, tenant_id, _, reviewer = review_context
    service = _ai_service(db)
    review = _pending_review(service, tenant_id)
    service.approve("ai-pending", tenant_id, reviewer)
    before = _snapshot(review)
    monkeypatch.setattr(
        service, "_write_decision_audit",
        lambda *args: (_ for _ in ()).throw(RuntimeError("injected apply audit failure")),
    )

    with pytest.raises(RuntimeError, match="apply audit failure"):
        service.mark_applied("ai-pending", tenant_id, reviewer)

    assert _snapshot(review) == before


def test_ai_success_derives_actor_and_writes_real_audit(review_context):
    db, tenant_id, _, reviewer = review_context
    service = _ai_service(db)
    review = _pending_review(service, tenant_id)

    service.approve("ai-pending", tenant_id, reviewer, "accepted")

    persisted = service.get_review("ai-pending")
    assert persisted.reviewer == "trusted-reviewer"
    audit = db.query(AuditLog).filter_by(
        tenant_id=tenant_id, entity_type="ai_review", action="approve"
    ).one()
    assert audit.detail == "execution=ai-pending actor=trusted-reviewer"
