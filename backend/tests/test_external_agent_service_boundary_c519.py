"""C-5.19 offline External Agent identity/scope/execution/Gate contracts.

No connector, provider, production database or online acceptance is involved.
"""
import json

import pytest
from datetime import datetime
from sqlalchemy.orm import Session
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac
from database import Base
from external_agent_gateway import ExternalAgentGateway, build_authorization_context
from human_principal import make_human_principal, grant_review_permission
from mcp_tools import MCPAuthContext, MCPAuthError, MCPScopeError, MCPTools
from mcp_transport import McpServer, _normalize_identity
from models import (
    AIJob, AITaskPackage, AuditLog, BizProject, ExternalDispatch,
    ExternalExecutionAttempt, LegacyUserMembership, Tenant, TenantUser,
)
from models_agent_collaboration import (
    BidContextPackage, ExternalAgentDraft, ExternalAgentResult, ExternalAgentTask,
)
from tests.test_external_agent_identity_bridge import bind_and_grant
import seed


@pytest.fixture()
def db(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    monkeypatch.setattr(seed, "SessionLocal", Session)
    seed.ensure_default_users()
    rbac.ensure_system_rbac(session)
    yield session
    session.close()
    tmp_engine.dispose()


def _project(db, tenant_id, name="Scoped project"):
    project = BizProject(tenant_id=tenant_id, name=name)
    db.add(project)
    db.commit()
    return project


def _task(db, tenant_id, requester_id, project_id, status="WAITING_HUMAN_APPROVAL"):
    package = BidContextPackage(
        tenant_id=tenant_id, bid_id=project_id, is_external=True,
        created_by=requester_id, content_hash="controlled-context-hash")
    db.add(package)
    db.flush()
    task = ExternalAgentTask(
        tenant_id=tenant_id, bid_id=project_id,
        context_package_id=package.context_package_id,
        provider="workbuddy", capability="bid_strategy",
        task_instruction="controlled instruction", requested_sections=["technical"],
        status=status, correlation_id=f"corr-{task_id_unique()}",
        idempotency_key=f"idem-{task_id_unique()}", requested_by=requester_id)
    db.add(task)
    db.commit()
    return task


def task_id_unique():
    import uuid
    return uuid.uuid4().hex


def _gateway(db, username, tenant_id):
    from models import User
    user = db.query(User).filter_by(username=username).first()
    return ExternalAgentGateway(db, build_authorization_context(db, user, tenant_id))


def _executor(db, tenant, project, package_task, username="executor"):
    make_human_principal(db, tenant, username, grant=False)
    user = db.query(TenantUser).filter_by(
        tenant_id=tenant.id, username=f"{username}#t{tenant.id}").first()
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, user, permission=permission)
    db.commit()
    return MCPAuthContext(tenant_id=tenant.id, user_id=user.id,
                          task_id=package_task.task_id)


def _dispatch(db, admin, approver, tenant_id, project):
    task = _task(db, tenant_id, admin.id, project.id)
    _gateway(db, "manager", tenant_id).approve_task_gate_a(task.task_id)
    result = _gateway(db, "admin", tenant_id).dispatch_task(task.task_id)
    db.refresh(task)
    attempt = db.get(ExternalExecutionAttempt, result["execution"]["attempt_id"])
    package = db.query(__import__("models").AITaskPackage).filter_by(
        task_id=result["execution"]["task_package_id"]).first()
    return task, package, attempt


@pytest.fixture()
def chain(db):
    admin, _, tenant_id = bind_and_grant(db, "admin", [
        "bid.agent.create", "bid.agent.approve", "bid.agent.dispatch",
        "bid.agent.review", "bid.agent.import_draft", "bid.agent.read"])
    bind_and_grant(db, "manager", [
        "bid.agent.create", "bid.agent.approve", "bid.agent.dispatch",
        "bid.agent.review", "bid.agent.import_draft", "bid.agent.read"])
    project = _project(db, tenant_id)
    task, package, attempt = _dispatch(db, admin, None, tenant_id, project)
    tenant = db.get(Tenant, tenant_id)
    auth = _executor(db, tenant, project, package)
    return db, admin, tenant, project, task, package, attempt, auth


def _payload(content="controlled offline draft content"):
    return {"proposed_sections": {"technical": content}, "citations": []}


def test_launcher_requires_user_and_server_task_scope():
    assert _normalize_identity((1, None, "task")) is None
    assert _normalize_identity((1, 2, None)) is None
    assert _normalize_identity({"tenant_id": "bad", "user_id": 2,
                                "task_id": "task"}) is None


def test_client_cannot_override_server_task_scope(chain):
    db, _, tenant, _, _, _, _, auth = chain
    server = McpServer(db, auth_provider=lambda credential: (
        tenant.id, auth.user_id, auth.task_id))
    response = server.handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_products", "_meta": {"credential": {
            "task_id": "forged-other-task"}}, "arguments": {
                "task_id": "forged-other-task"}}})
    assert response["error"]["code"] == -32003


def test_missing_and_forged_identity_fail_closed(chain):
    db, _, tenant, _, _, package, _, auth = chain
    with pytest.raises(MCPAuthError):
        MCPTools(db, MCPAuthContext(tenant_id=tenant.id, task_id=package.task_id))
    forged = db.query(TenantUser).filter_by(id=auth.user_id).first()
    binding = db.query(LegacyUserMembership).filter_by(
        tenant_user_id=forged.id).first()
    binding.tenant_user_id = None
    db.commit()
    with pytest.raises(MCPAuthError):
        MCPTools(db, MCPAuthContext(tenant_id=tenant.id, user_id=forged.id,
                                    task_id=package.task_id))


def test_cross_tenant_cross_project_and_missing_scope_denied(chain):
    db, _, tenant, _, _, package, _, auth = chain
    other = Tenant(code="other-c519", name="Other")
    db.add(other)
    db.commit()
    with pytest.raises(MCPAuthError):
        MCPTools(db, MCPAuthContext(tenant_id=other.id, user_id=auth.user_id,
                                    task_id=package.task_id))
    with pytest.raises(MCPScopeError):
        MCPTools(db, MCPAuthContext(tenant_id=tenant.id, user_id=auth.user_id))
    tools = MCPTools(db, auth)
    with pytest.raises(MCPScopeError):
        tools.get_project_context(_project(db, tenant.id, "Other project").id)


def test_dispatch_creates_unique_scoped_execution_and_rejects_duplicate(chain):
    db, _, tenant, _, task, package, attempt, auth = chain
    assert package.project_id == task.bid_id
    assert attempt.status == "DISPATCHED"
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(claimed["id"])
    assert db.query(ExternalDispatch).filter_by(task_id=package.task_id).count() == 1
    with pytest.raises(HTTPException) as exc:
        tools.claim_dispatch(attempt.dispatch_id)
    assert exc.value.status_code == 409


def test_callback_reaches_gate_b_without_approving_or_importing(chain):
    db, _, _, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(claimed["id"])
    submitted = tools.submit_dispatch_result(attempt.id, _payload())
    assert submitted["status"] == "SUBMITTED"
    db.refresh(task)
    assert task.status == "WAITING_RESULT_REVIEW"
    result = db.query(ExternalAgentResult).filter_by(task_id=task.task_id).one()
    assert result.accepted is None
    assert result.raw_response_ref == f"external-attempt:{attempt.id}"
    assert db.query(ExternalAgentDraft).count() == 0
    assert any(a.action == "external_agent.result_received" for a in db.query(AuditLog))


def test_duplicate_expired_and_cross_task_callbacks_denied(chain):
    db, _, tenant, project, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(claimed["id"])
    tools.submit_dispatch_result(attempt.id, _payload())
    replay = tools.submit_dispatch_result(attempt.id, _payload())
    assert replay["status"] == "SUBMITTED"
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 1
    with pytest.raises(HTTPException) as conflict:
        tools.submit_dispatch_result(attempt.id, _payload("conflicting callback"))
    assert conflict.value.status_code == 409
    other_task = _task(db, tenant.id, task.requested_by, project.id,
                       status="WAITING_RESULT_REVIEW")
    original = db.query(ExternalAgentResult).filter_by(task_id=task.task_id).one()
    original.task_id = other_task.task_id
    original.raw_response_ref = "external-attempt:other-task"
    db.commit()
    with pytest.raises(HTTPException) as cross_task:
        tools.submit_dispatch_result(attempt.id, _payload())
    assert cross_task.value.status_code == 409
    db.rollback()
    other_attempt = ExternalExecutionAttempt(
        tenant_id=tenant.id, dispatch_id=attempt.dispatch_id, attempt_no=2,
        status="CLAIMED", executor="WorkBuddy", idempotency_key="stale-check",
        lease_expires_at="2000-01-01T00:00:00")
    db.add(other_attempt)
    db.commit()
    with pytest.raises(HTTPException) as stale:
        tools.submit_dispatch_result(other_attempt.id, _payload())
    assert stale.value.status_code == 409


def test_expired_callback_cannot_replace_current_result(chain):
    db, _, _, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(claimed["id"])
    db.refresh(attempt)
    attempt.lease_expires_at = "2000-01-01T00:00:00"
    db.commit()
    with pytest.raises(HTTPException) as exc:
        tools.submit_dispatch_result(attempt.id, _payload("stale content"))
    assert exc.value.status_code == 409
    assert exc.value.detail == "CALLBACK_LEASE_EXPIRED"
    db.expire_all()
    readback = sessionmaker(bind=db.get_bind())()
    try:
        assert readback.get(ExternalExecutionAttempt, attempt.id).status == "EXPIRED"
    finally:
        readback.close()
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 0
    assert db.query(ExternalAgentDraft).count() == 0
    assert db.get(ExternalAgentTask, task.task_id).status in ("QUEUED", "RUNNING")
    denial = db.query(AuditLog).filter_by(
        entity_id=attempt.id, action="submit.denied").one()
    assert json.loads(denial.detail)["reason_code"] == "lease_expired"


def test_callback_lease_expiring_at_current_time_is_expired(chain, monkeypatch):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    fixed_now = datetime(2026, 11, 6, 9, 0, 0)
    attempt.lease_expires_at = fixed_now.isoformat()
    db.commit()

    import external_agent_execution_bridge
    class FixedDateTime:
        @staticmethod
        def now():
            return fixed_now
    monkeypatch.setattr(external_agent_execution_bridge, "datetime", FixedDateTime)

    with pytest.raises(HTTPException) as exc:
        tools.submit_dispatch_result(attempt.id, _payload("lease boundary"))
    assert exc.value.detail == "CALLBACK_LEASE_EXPIRED"
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "EXPIRED"
    assert db.query(ExternalAgentResult).count() == 0


def test_expired_callback_replay_does_not_duplicate_denial_audit(chain):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    attempt.lease_expires_at = "2000-01-01T00:00:00"
    db.commit()
    for _ in range(2):
        with pytest.raises(HTTPException) as exc:
            tools.submit_dispatch_result(attempt.id, _payload("expired replay"))
        assert exc.value.detail == "CALLBACK_LEASE_EXPIRED"
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "EXPIRED"
    assert db.query(AuditLog).filter_by(
        entity_id=attempt.id, action="submit.denied").count() == 1
    assert db.query(ExternalAgentResult).count() == 0


@pytest.mark.parametrize("failure_point", ["state_update", "audit_insert", "commit"])
def test_expired_callback_state_and_denial_audit_roll_back_together(
        chain, monkeypatch, failure_point):
    db, _, _, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    attempt.lease_expires_at = "2000-01-01T00:00:00"
    db.commit()
    audit_ids_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = None
    if failure_point == "state_update":
        remove_failure = _sql_failure(
            db, "UPDATE", "external_execution_attempts")
    elif failure_point == "audit_insert":
        remove_failure = _insert_failure_before_audit(db, "audit_logs")
    else:
        def failed_commit():
            db.flush()
            raise RuntimeError("controlled expired callback commit failure")
        monkeypatch.setattr(db, "commit", failed_commit)
    try:
        with pytest.raises(Exception):
            tools.submit_dispatch_result(attempt.id, _payload("not committed"))
    finally:
        if remove_failure is not None:
            remove_failure()
        monkeypatch.undo()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "RUNNING"
    assert db.get(ExternalAgentTask, task.task_id).status in ("QUEUED", "RUNNING")
    assert db.query(ExternalAgentResult).count() == 0
    assert db.query(ExternalAgentDraft).count() == 0
    assert {row.id for row in db.query(AuditLog.id)} == audit_ids_before


def test_gate_a_and_gate_b_fail_closed_and_human_import(chain):
    db, admin, tenant, project, task, _, attempt, auth = chain
    unapproved = _task(db, tenant.id, admin.id, project.id)
    with pytest.raises(HTTPException) as gate_a:
        _gateway(db, "admin", tenant.id).dispatch_task(unapproved.task_id)
    assert gate_a.value.status_code == 400
    with pytest.raises(HTTPException):
        _gateway(db, "manager", tenant.id).import_result_as_draft(task.task_id)
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    reviewed = _gateway(db, "manager", tenant.id).review_task_result(
        task.task_id, approved=False)
    assert reviewed["status"] == "REJECTED"
    with pytest.raises(HTTPException):
        _gateway(db, "manager", tenant.id).import_result_as_draft(task.task_id)
    db.refresh(task)
    task.status = "WAITING_RESULT_REVIEW"
    db.commit()
    _gateway(db, "manager", tenant.id).review_task_result(task.task_id, approved=True)
    imported = _gateway(db, "manager", tenant.id).import_result_as_draft(task.task_id)
    assert db.query(ExternalAgentDraft).count() == 1
    assert imported["draft_id"] > 0


def test_invalid_callback_and_failure_report_do_not_auto_approve(chain):
    db, _, _, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    failed = tools.submit_dispatch_result(attempt.id, {
        "proposed_sections": {}, "citations": []})
    assert failed["status"] == "FAILED"
    db.refresh(task)
    assert task.status == "FAILED"
    assert db.query(ExternalAgentResult).count() == 0
    reported = tools.report_dispatch_failure(attempt.id, "controlled partial failure")
    assert reported["status"] == "FAILED"
    assert task.status != "ACCEPTED"


def test_audit_failure_rolls_back_dispatch_callback_review_and_import(chain):
    db, _, tenant, project, task, _, attempt, auth = chain
    gateway = _gateway(db, "admin", tenant.id)
    failed_task = _task(db, tenant.id, task.requested_by, project.id,
                        status="APPROVED_FOR_DISPATCH")
    failed_task.human_gate_a_approved = True
    failed_task.approved_context_hash = "controlled-context-hash"
    db.commit()
    gateway._write_audit = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("audit"))
    with pytest.raises(HTTPException) as dispatch_failure:
        gateway.dispatch_task(failed_task.task_id)
    assert dispatch_failure.value.status_code == 502
    db.refresh(failed_task)
    assert failed_task.status == "APPROVED_FOR_DISPATCH"
    assert db.query(ExternalDispatch).filter_by(task_id=f"external-agent-task-{failed_task.task_id}-r0").count() == 0

    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    # Audit failure is injected at the real Gateway write boundary.
    from external_agent_gateway import ExternalAgentGateway as Gateway
    original_audit = Gateway._write_audit
    def fail_result_audit(self, **kwargs):
        if kwargs["action"] == "external_agent.result_received":
            raise RuntimeError("controlled audit failure")
        return original_audit(self, **kwargs)
    Gateway._write_audit = fail_result_audit
    try:
        with pytest.raises(RuntimeError):
            tools.submit_dispatch_result(attempt.id, _payload())
    finally:
        Gateway._write_audit = original_audit
    db.rollback()
    db.refresh(task)
    assert task.status in ("QUEUED", "RUNNING")
    assert db.query(ExternalAgentResult).count() == 0

    task.status = "WAITING_RESULT_REVIEW"
    attempt.status = "SUBMITTED"
    result = ExternalAgentResult(
        tenant_id=tenant.id, task_id=task.task_id, provider="workbuddy",
        raw_response_ref=f"external-attempt:{attempt.id}",
        normalized_content="controlled content", validation_status="passed")
    db.add(result)
    db.commit()
    reviewer = _gateway(db, "manager", tenant.id)
    reviewer._write_audit = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("audit"))
    with pytest.raises(RuntimeError):
        reviewer.review_task_result(task.task_id, approved=True)
    db.refresh(task)
    db.refresh(result)
    assert task.status == "WAITING_RESULT_REVIEW"
    assert result.accepted is None

    task.status = "ACCEPTED"
    result.accepted = True
    import hashlib
    result.reviewed_result_hash = hashlib.sha256(b"controlled content").hexdigest()
    db.commit()
    with pytest.raises(RuntimeError):
        reviewer.import_result_as_draft(task.task_id)
    assert db.query(ExternalAgentDraft).count() == 0


def test_callback_rejects_duck_typed_principal_and_requires_bound_rbac_identity(chain):
    from types import SimpleNamespace
    from routers.external_dispatch import submit

    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    forged = SimpleNamespace(id=auth.user_id, tenant_id=tenant.id, status="active")
    with pytest.raises(HTTPException) as identity:
        submit(attempt.id, {"tenant_id": tenant.id, "executor": "WorkBuddy",
                            "result": _payload()}, db,
               authenticated_principal=forged)
    assert identity.value.status_code == 403
    assert db.query(ExternalAgentResult).count() == 0

    binding = db.query(LegacyUserMembership).filter_by(
        tenant_user_id=auth.user_id).one()
    binding.bridge_bound_at = None
    db.commit()
    with pytest.raises(MCPAuthError, match="缺少显式身份桥绑定"):
        tools.submit_dispatch_result(attempt.id, _payload())
    assert db.query(ExternalAgentResult).count() == 0
    db.refresh(task)
    assert task.status in ("QUEUED", "RUNNING")


def _insert_failure_before_audit(db, table_name):
    def fail_audit_write(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("INSERT") and f"INSERT INTO {table_name}" in statement:
            raise RuntimeError(f"controlled {table_name} write failure")
    event.listen(db.get_bind(), "before_cursor_execute", fail_audit_write)
    return lambda: event.remove(db.get_bind(), "before_cursor_execute", fail_audit_write)


def test_mcp_callback_audit_failure_rolls_back_attempt_result_and_audits(chain):
    db, _, tenant, _, task, package, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception):
            tools.submit_dispatch_result(attempt.id, _payload())
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "RUNNING"
    assert db.query(ExternalAgentResult).count() == 0
    assert db.query(AITaskPackage).filter_by(task_id=package.task_id).one().status == "created"
    assert db.query(AuditLog).count() == audits_before
    assert db.get(ExternalAgentTask, task.task_id).status in ("QUEUED", "RUNNING")


def test_generic_submit_job_result_and_audit_share_one_rollback(db):
    import job
    import task_package
    from human_principal import make_human_principal, grant_review_permission
    from routers import external_dispatch as api

    tenant = db.query(Tenant).first()
    make_human_principal(db, tenant, "generic-executor", grant=False)
    principal = db.query(TenantUser).filter_by(
        tenant_id=tenant.id, username=f"generic-executor#t{tenant.id}").one()
    for permission in ("tender.read", "tender.write"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    work = job.create_job(db, tenant.id, "external_task")
    job.transition_job(db, work.id, job.RUNNING)
    assert db.get(AIJob, work.id).status == "running"
    package = task_package.create_task_package(
        db, tenant.id, task_id="generic-submit-transaction",
        input_data={"job_id": work.id})
    created = api.create_dispatch(
        {"tenant_id": tenant.id, "task_id": package.task_id,
         "requested_by": str(principal.id)}, db)
    auth = MCPAuthContext(tenant_id=tenant.id, user_id=principal.id,
                          task_id=package.task_id)
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(created["dispatch"]["id"])
    tools.heartbeat(claimed["id"])
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception):
            tools.submit_dispatch_result(claimed["id"], {"content": "not committed"})
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, claimed["id"]).status == "RUNNING"
    reloaded_job = db.get(AIJob, work.id)
    assert reloaded_job.status == "running"
    assert reloaded_job.result_json is None


def test_transport_exposes_failure_tool_not_online_acceptance(chain):
    db, _, _, _, _, _, _, auth = chain
    server = McpServer(db, auth_provider=lambda credential: (
        auth.tenant_id, auth.user_id, auth.task_id))
    response = server.handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    names = {tool["name"] for tool in response["result"]["tools"]}
    assert "report_dispatch_failure" in names
    assert "submit_dispatch_result" in names


def test_retry_exhausted_state_and_denial_audit_roll_back_together(chain):
    db, _, tenant, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    attempt.status = "FAILED"
    attempt.failure = "original failure"
    for number in (2, 3, 4):
        db.add(ExternalExecutionAttempt(
            tenant_id=tenant.id, dispatch_id=attempt.dispatch_id,
            attempt_no=number, status="FAILED", executor="WorkBuddy",
            idempotency_key=f"retry-exhaustion-{number}"))
    db.commit()
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception, match="审计写入失败"):
            tools.retry_dispatch(attempt.id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "FAILED"
    assert persisted.failure == "original failure"
    assert db.query(ExternalExecutionAttempt).filter_by(
        dispatch_id=attempt.dispatch_id).count() == 4
    assert db.query(AuditLog).count() == audits_before


def test_orchestrator_audit_failure_rolls_back_plan_and_mcp_scope(db):
    import task_package
    from models import Tender
    from models_proposal_generation import ProposalGenerationPlan
    from proposal_generation_orchestrator import (
        MODE_INTERNAL, OrchestratorAuthorizationContext,
        ProposalGenerationOrchestrator)

    admin, principal, tenant_id = bind_and_grant(db, "admin", [
        "bid.proposal_generation.create", "bid.proposal_generation.read",
        "tender.read", "tender.write"])
    tender = Tender(tenant_id=tenant_id, title="Offline orchestrator transaction")
    db.add(tender)
    db.flush()
    context = OrchestratorAuthorizationContext(
        tenant_id=tenant_id, legacy_user_id=admin.id, principal_id=principal.id,
        actor_username=admin.username, legacy_role=admin.role,
        correlation_id="c519-orchestrator")
    orchestrator = ProposalGenerationOrchestrator(db, context)
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception, match="AUDIT_WRITE_FAILED"):
            orchestrator.create_plan(tender.id, generation_strategy=MODE_INTERNAL)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ProposalGenerationPlan).filter_by(bid_id=tender.id).count() == 0
    assert db.query(AuditLog).count() == audits_before

    package = task_package.create_task_package(
        db, tenant_id, task_id="c519-orchestrator-scope",
        allowed_context={"proposal_draft": {"bid_id": tender.id}})
    tools = MCPTools(db, MCPAuthContext(
        tenant_id=tenant_id, user_id=principal.id, task_id=package.task_id))
    scope_before = package.allowed_context
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception, match="AUDIT_WRITE_FAILED"):
            tools.create_proposal_draft_plan(
                bid_id=tender.id, generation_strategy=MODE_INTERNAL)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ProposalGenerationPlan).filter_by(bid_id=tender.id).count() == 0
    assert db.query(AuditLog).count() == audits_before
    assert db.get(AITaskPackage, package.id).allowed_context == scope_before


def _generic_execution(db, code, submit=True):
    """Create a real, server-scoped generic Job execution; no external calls."""
    import job
    import solution
    import task_package
    import tender
    from human_principal import make_human_principal, grant_review_permission
    from routers import external_dispatch as api

    tenant = db.query(Tenant).first()
    _, principal = make_human_principal(db, tenant, code, grant=False)
    for permission in ("tender.read", "tender.write"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    bid = tender.create_tender(db, tenant.id, f"Tender {code}")
    sol = solution.create_solution(db, tenant.id, bid.id, f"Solution {code}")
    chapter = solution.add_chapter(db, tenant.id, sol.id, "Chapter")
    solution.add_section(db, tenant.id, chapter.id, "Section")
    work = job.create_job(db, tenant.id, "external_task",
                          input_data={"solution_id": sol.id})
    job.transition_job(db, work.id, job.RUNNING)
    package = task_package.create_task_package(
        db, tenant.id, task_id=f"package-{code}",
        input_data={"job_id": work.id})
    created = api.create_dispatch(
        {"tenant_id": tenant.id, "task_id": package.task_id,
         "requested_by": str(principal.id)}, db)
    tools = MCPTools(db, MCPAuthContext(
        tenant_id=tenant.id, user_id=principal.id, task_id=package.task_id))
    claimed = tools.claim_dispatch(created["dispatch"]["id"])
    tools.heartbeat(claimed["id"])
    if submit:
        tools.submit_dispatch_result(claimed["id"], {"content": "offline result"})
    return tenant, sol, work, claimed, tools


def _sql_failure(db, statement_type, table_name):
    statement_prefix = f"{statement_type} INTO" if statement_type == "INSERT" else statement_type
    def fail_write(conn, cursor, statement, parameters, context, executemany):
        if (statement.lstrip().upper().startswith(statement_type)
                and f"{statement_prefix} {table_name}" in statement):
            raise RuntimeError(f"controlled {table_name} write failure")
    event.listen(db.get_bind(), "before_cursor_execute", fail_write)
    return lambda: event.remove(db.get_bind(), "before_cursor_execute", fail_write)


@pytest.mark.parametrize("table_name", [
    "external_execution_attempts", "external_agent_results",
])
def test_real_sql_write_failures_do_not_leave_callback_side_effects(
        chain, table_name):
    db, _, _, _, task, package, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    audit_ids_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _sql_failure(db, "UPDATE", table_name) if (
        table_name == "external_execution_attempts") else _insert_failure_before_audit(
            db, table_name)
    try:
        with pytest.raises(Exception):
            tools.submit_dispatch_result(attempt.id, _payload())
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "RUNNING"
    assert db.get(ExternalAgentTask, task.task_id).status in ("QUEUED", "RUNNING")
    assert db.query(ExternalAgentResult).count() == 0
    new_audits = [audit for audit in db.query(AuditLog)
                  if audit.id not in audit_ids_before]
    if table_name == "external_execution_attempts":
        assert [audit.action for audit in new_audits] == ["submit.denied"]
        assert not any(audit.action == "external_agent.result_received"
                       for audit in new_audits)
    else:
        assert len(new_audits) == 1
        assert new_audits[0].action == "submit.denied"
        assert new_audits[0].entity_type == "external_execution_attempt"
        assert new_audits[0].entity_id == attempt.id
    assert db.get(AITaskPackage, package.id).status == "created"


def test_generic_submit_job_update_failure_rolls_back_attempt_and_audit(db):
    tenant, _, work, claimed, tools = _generic_execution(
        db, "generic-job-update", submit=False)
    audits_before = db.query(AuditLog).count()
    remove_failure = _sql_failure(db, "UPDATE", "ai_jobs")
    try:
        with pytest.raises(Exception):
            tools.submit_dispatch_result(claimed["id"], {"content": "must roll back"})
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(AIJob, work.id).status == "running"
    assert db.get(AIJob, work.id).result_json is None
    assert db.get(ExternalExecutionAttempt, claimed["id"]).status == "RUNNING"
    new_audits = db.query(AuditLog).filter(AuditLog.id > audits_before).all()
    assert [(audit.entity_type, audit.entity_id, audit.action)
            for audit in new_audits] == [
        ("external_execution_attempt", claimed["id"], "submit.denied")]


@pytest.mark.parametrize("table_name", ["review_results", "score_simulations"])
def test_process_review_and_simulation_write_failures_roll_back(db, table_name):
    from models import ReviewResult, ScoreSimulation
    tenant, sol, work, claimed, tools = _generic_execution(db, f"process-{table_name}")
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, table_name)
    try:
        with pytest.raises(Exception):
            tools.process_dispatch_submission(claimed["id"])
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ReviewResult).filter_by(source_job_id=work.id).count() == 0
    assert db.query(ScoreSimulation).filter_by(solution_id=sol.id).count() == 0
    new_audits = db.query(AuditLog).filter(AuditLog.id > audits_before).all()
    assert [(audit.entity_type, audit.entity_id, audit.action)
            for audit in new_audits] == [
        ("external_execution_attempt", claimed["id"], "process.denied")]


def test_successful_callback_has_one_outer_physical_commit(chain):
    db, _, _, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    original_commit = Session.commit
    commits = []
    def counted_commit(session):
        commits.append(session)
        return original_commit(session)
    Session.commit = counted_commit
    try:
        tools.submit_dispatch_result(attempt.id, _payload())
    finally:
        Session.commit = original_commit
    assert len(commits) == 1
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 1


def test_gate_b_replay_idempotent_import_and_hash_invalidation(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    reviewer = _gateway(db, "manager", tenant.id)
    result = db.query(ExternalAgentResult).filter_by(task_id=task.task_id).one()
    reviewed = reviewer.approve_result(result.result_id, True)
    assert reviewed["status"] == "ACCEPTED"
    replay = tools.submit_dispatch_result(attempt.id, _payload())
    assert replay["status"] == "SUBMITTED"
    assert replay["collaboration"]["status"] == "ACCEPTED"
    assert replay["collaboration"]["idempotent"] is True
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 1
    first = reviewer.import_result_as_draft(task.task_id)
    second = reviewer.import_result_as_draft(task.task_id)
    assert second["draft_id"] == first["draft_id"]
    assert db.query(ExternalAgentDraft).count() == 1

    result.normalized_content = json.dumps(_payload("tampered after approval"))
    db.commit()
    with pytest.raises(HTTPException) as invalid:
        reviewer.import_result_as_draft(task.task_id)
    assert invalid.value.status_code == 409
    db.expire_all()
    assert db.get(ExternalAgentTask, task.task_id).status == "WAITING_RESULT_REVIEW"
    persisted = db.query(ExternalAgentResult).filter_by(task_id=task.task_id).one()
    assert persisted.accepted is False
    assert persisted.reviewed_result_hash is None


def test_gate_b_and_import_real_audit_failures_roll_back(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    reviewer = _gateway(db, "manager", tenant.id)
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(HTTPException, match="AUDIT_WRITE_FAILED"):
            reviewer.review_task_result(task.task_id, approved=True)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalAgentTask, task.task_id).status == "WAITING_RESULT_REVIEW"
    assert db.query(ExternalAgentResult).one().accepted is None

    reviewer.review_task_result(task.task_id, approved=True)
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(HTTPException, match="AUDIT_WRITE_FAILED"):
            reviewer.import_result_as_draft(task.task_id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ExternalAgentDraft).count() == 0
    assert db.get(ExternalAgentTask, task.task_id).status == "ACCEPTED"
    assert db.query(ExternalAgentResult).one().accepted is True
    assert db.query(AuditLog).count() == audits_before


def test_retry_creates_new_attempt_and_rejects_stale_callback(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    from routers import external_dispatch as api
    tools = MCPTools(db, auth)
    claimed = tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(claimed["id"])
    tools.report_dispatch_failure(attempt.id, "offline failure")
    attempt.updated_at = "2000-01-01T00:00:00"
    db.commit()
    fresh = tools.retry_dispatch(attempt.id)
    assert fresh["id"] != attempt.id
    assert fresh["attempt_no"] == attempt.attempt_no + 1
    with pytest.raises(HTTPException) as stale:
        api.submit(attempt.id, {
            "tenant_id": tenant.id, "executor": "WorkBuddy",
            "result": _payload()}, db,
            authenticated_principal=db.get(TenantUser, auth.user_id))
    assert stale.value.status_code == 409
    assert db.get(ExternalExecutionAttempt, fresh["id"]).status == "READY"
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 0


def test_old_expired_callback_does_not_change_replacement_attempt(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    from routers import external_dispatch as api
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    attempt.status = "EXPIRED"
    attempt.updated_at = "2000-01-01T00:00:00"
    db.commit()
    fresh = tools.retry_dispatch(attempt.id)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(fresh["id"])
    db.refresh(attempt)
    db.refresh(db.get(ExternalExecutionAttempt, fresh["id"]))
    before = (
        (attempt.status, attempt.updated_at),
        (db.get(ExternalExecutionAttempt, fresh["id"]).status,
         db.get(ExternalExecutionAttempt, fresh["id"]).lease_expires_at),
    )
    with pytest.raises(HTTPException) as stale:
        api.submit(attempt.id, {
            "tenant_id": tenant.id, "executor": "WorkBuddy",
            "result": _payload("stale replacement")}, db,
            authenticated_principal=db.get(TenantUser, auth.user_id))
    assert stale.value.status_code == 409
    assert stale.value.detail == "STALE_EXECUTION_CALLBACK"
    db.expire_all()
    after = (
        (db.get(ExternalExecutionAttempt, attempt.id).status,
         db.get(ExternalExecutionAttempt, attempt.id).updated_at),
        (db.get(ExternalExecutionAttempt, fresh["id"]).status,
         db.get(ExternalExecutionAttempt, fresh["id"]).lease_expires_at),
    )
    assert after == before
    assert db.query(ExternalAgentResult).filter_by(task_id=task.task_id).count() == 0


def test_callback_task_scope_isolated_from_other_task(chain):
    db, admin, tenant, project, _, _, attempt, auth = chain
    from external_agent_execution_bridge import dispatch_collaboration_task
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    other_task = _task(db, tenant.id, admin.id, project.id, status="QUEUED")
    other_task.human_gate_a_approved = True
    db.commit()
    other_execution = dispatch_collaboration_task(db, other_task)
    db.commit()
    other_tools = MCPTools(db, MCPAuthContext(
        tenant_id=tenant.id, user_id=auth.user_id,
        task_id=other_execution["task_package_id"]))
    with pytest.raises(MCPScopeError):
        other_tools.submit_dispatch_result(attempt.id, _payload("cross task"))
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "RUNNING"
    assert db.get(ExternalExecutionAttempt, other_execution["attempt_id"]).status == "DISPATCHED"
    assert db.query(ExternalAgentResult).count() == 0


def _accepted_generic_execution(db):
    import result_pipeline
    from human_principal import make_human_principal
    tenant, sol, work, claimed, tools = _generic_execution(db, "knowledge-sql")
    processed = tools.process_dispatch_submission(claimed["id"])
    uid, _ = make_human_principal(db, tenant, "knowledge-human")
    result_pipeline.human_review(
        db, tenant.id, work.id, "accept", principal_user_id=uid)
    return tenant, sol, work, claimed, tools, processed


@pytest.mark.parametrize("table_name", [
    "knowledge_bases", "knowledge_documents", "knowledge_chunks", "audit_logs",
])
def test_knowledge_document_chunk_and_audit_share_one_rollback(db, table_name):
    from models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
    tenant, sol, work, claimed, tools, processed = _accepted_generic_execution(db)
    audits_before = db.query(AuditLog).count()
    remove_failure = _insert_failure_before_audit(db, table_name)
    try:
        with pytest.raises(Exception):
            tools.deposit_dispatch_knowledge(
                claimed["id"], review_id=processed["review_id"],
                simulation_id=processed["simulation_id"])
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(KnowledgeBase).count() == 0
    assert db.query(KnowledgeDocument).count() == 0
    assert db.query(KnowledgeChunk).count() == 0
    new_audits = db.query(AuditLog).filter(AuditLog.id > audits_before).all()
    if table_name == "audit_logs":
        assert not new_audits
    else:
        assert [(audit.entity_type, audit.entity_id, audit.action)
                for audit in new_audits] == [
            ("external_execution_attempt", claimed["id"], "deposit.denied")]


def _gate_a_ready_task(db, tenant_id, requester_id, project_id):
    task = _task(db, tenant_id, requester_id, project_id,
                 status="APPROVED_FOR_DISPATCH")
    task.human_gate_a_approved = True
    task.approved_context_hash = "controlled-context-hash"
    db.commit()
    return task


def _new_audits(db, audit_ids_before):
    return [audit for audit in db.query(AuditLog)
            if audit.id not in audit_ids_before]


def _assert_only_denial(db, audit_ids_before, entity_id, action):
    audits = _new_audits(db, audit_ids_before)
    assert [(audit.entity_type, audit.entity_id, audit.action)
            for audit in audits] == [
        ("external_execution_attempt", entity_id, action)]


@pytest.mark.parametrize("statement_type,table_name", [
    ("INSERT", "ai_task_packages"),
    ("INSERT", "external_dispatches"),
    ("INSERT", "external_execution_attempts"),
    ("UPDATE", "external_agent_tasks"),
    ("INSERT", "audit_logs"),
])
def test_dispatch_each_real_sql_write_failure_is_atomic(
        chain, statement_type, table_name):
    db, admin, tenant, project, _, _, _, _ = chain
    failed_task = _gate_a_ready_task(
        db, tenant.id, admin.id, project.id)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _sql_failure(db, statement_type, table_name)
    try:
        with pytest.raises(HTTPException) as failure:
            _gateway(db, "admin", tenant.id).dispatch_task(failed_task.task_id)
        if table_name in {"external_agent_tasks", "audit_logs"}:
            assert failure.value.status_code == 500
            assert failure.value.detail == "AUDIT_WRITE_FAILED"
        else:
            assert failure.value.status_code == 502
            assert failure.value.detail == "EXTERNAL_DISPATCH_PREPARATION_FAILED"
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalAgentTask, failed_task.task_id).status == "APPROVED_FOR_DISPATCH"
    package_task_id = f"external-agent-task-{failed_task.task_id}-r0"
    assert db.query(AITaskPackage).filter_by(task_id=package_task_id).count() == 0
    assert db.query(ExternalDispatch).filter_by(task_id=package_task_id).count() == 0
    assert {row.id for row in db.query(AuditLog.id)} == audits_before


def test_gate_a_task_update_failure_rolls_back_approval_and_audit(chain):
    db, admin, tenant, project, _, _, _, _ = chain
    task = _task(db, tenant.id, admin.id, project.id)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _sql_failure(db, "UPDATE", "external_agent_tasks")
    try:
        with pytest.raises(HTTPException, match="AUDIT_WRITE_FAILED"):
            _gateway(db, "manager", tenant.id).approve_task_gate_a(task.task_id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    persisted = db.get(ExternalAgentTask, task.task_id)
    assert persisted.status == "WAITING_HUMAN_APPROVAL"
    assert persisted.human_gate_a_approved is False
    assert persisted.approved_context_hash is None
    assert {row.id for row in db.query(AuditLog.id)} == audits_before


@pytest.mark.parametrize("table_name", ["audit_logs", "external_execution_attempts"])
def test_claim_business_and_audit_sql_failures_roll_back(chain, table_name):
    db, _, _, _, _, package, attempt, auth = chain
    tools = MCPTools(db, auth)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    statement_type = "INSERT" if table_name == "audit_logs" else "UPDATE"
    remove_failure = _sql_failure(db, statement_type, table_name)
    try:
        with pytest.raises(Exception):
            tools.claim_dispatch(attempt.dispatch_id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "DISPATCHED"
    assert persisted.executor is None
    assert persisted.lease_expires_at is None
    assert db.get(AITaskPackage, package.id).status == "created"
    if table_name == "audit_logs":
        assert {row.id for row in db.query(AuditLog.id)} == audits_before
    else:
        _assert_only_denial(db, audits_before, attempt.dispatch_id, "claim.denied")


@pytest.mark.parametrize("table_name", ["audit_logs", "external_execution_attempts"])
def test_heartbeat_business_and_audit_sql_failures_roll_back(chain, table_name):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    lease_before = attempt.lease_expires_at
    statement_type = "INSERT" if table_name == "audit_logs" else "UPDATE"
    remove_failure = _sql_failure(db, statement_type, table_name)
    try:
        with pytest.raises(Exception):
            tools.heartbeat(attempt.id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "CLAIMED"
    assert persisted.heartbeat_at is None
    assert persisted.lease_expires_at == lease_before
    if table_name == "audit_logs":
        assert {row.id for row in db.query(AuditLog.id)} == audits_before
    else:
        _assert_only_denial(db, audits_before, attempt.id, "heartbeat.denied")


@pytest.mark.parametrize("table_name", ["audit_logs", "external_execution_attempts"])
def test_report_failure_business_and_audit_sql_failures_roll_back(chain, table_name):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    statement_type = "INSERT" if table_name == "audit_logs" else "UPDATE"
    remove_failure = _sql_failure(db, statement_type, table_name)
    try:
        with pytest.raises(Exception):
            tools.report_dispatch_failure(attempt.id, "controlled failure")
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "CLAIMED"
    assert persisted.failure is None
    if table_name == "audit_logs":
        assert {row.id for row in db.query(AuditLog.id)} == audits_before
    else:
        _assert_only_denial(db, audits_before, attempt.id, "fail.denied")


@pytest.mark.parametrize("table_name", ["external_execution_attempts", "audit_logs"])
def test_retry_new_attempt_and_audit_sql_failures_roll_back(chain, table_name):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.report_dispatch_failure(attempt.id, "retry fixture failure")
    attempt.updated_at = "2000-01-01T00:00:00"
    db.commit()
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _insert_failure_before_audit(db, table_name)
    try:
        with pytest.raises(Exception):
            tools.retry_dispatch(attempt.id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ExternalExecutionAttempt).filter_by(
        dispatch_id=attempt.dispatch_id).count() == 1
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "FAILED"
    if table_name == "audit_logs":
        assert {row.id for row in db.query(AuditLog.id)} == audits_before
    else:
        _assert_only_denial(db, audits_before, attempt.id, "retry.denied")


@pytest.mark.parametrize("table_name", ["external_agent_drafts", "audit_logs"])
def test_import_draft_insert_and_audit_sql_failures_roll_back(chain, table_name):
    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    reviewer = _gateway(db, "manager", tenant.id)
    reviewer.review_task_result(task.task_id, approved=True)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _insert_failure_before_audit(db, table_name)
    try:
        if table_name == "audit_logs":
            with pytest.raises(HTTPException, match="AUDIT_WRITE_FAILED"):
                reviewer.import_result_as_draft(task.task_id)
        else:
            with pytest.raises(RuntimeError, match="external_agent_drafts"):
                reviewer.import_result_as_draft(task.task_id)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(ExternalAgentDraft).count() == 0
    assert db.get(ExternalAgentTask, task.task_id).status == "ACCEPTED"
    assert db.query(ExternalAgentResult).one().accepted is True
    assert {row.id for row in db.query(AuditLog.id)} == audits_before


def test_gate_b_result_update_failure_rolls_back_review_and_task(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _sql_failure(db, "UPDATE", "external_agent_results")
    try:
        with pytest.raises(HTTPException, match="AUDIT_WRITE_FAILED"):
            _gateway(db, "manager", tenant.id).review_task_result(
                task.task_id, approved=True)
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    result = db.query(ExternalAgentResult).one()
    assert result.accepted is None
    assert result.reviewed_by is None
    assert result.reviewed_at is None
    assert result.reviewed_result_hash is None
    assert db.get(ExternalAgentTask, task.task_id).status == "WAITING_RESULT_REVIEW"
    assert {row.id for row in db.query(AuditLog.id)} == audits_before


def test_knowledge_base_insert_failure_rolls_back_and_preserves_denial(db):
    from models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
    tenant, _, _, claimed, tools, processed = _accepted_generic_execution(db)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _insert_failure_before_audit(db, "knowledge_bases")
    try:
        with pytest.raises(Exception):
            tools.deposit_dispatch_knowledge(
                claimed["id"], review_id=processed["review_id"],
                simulation_id=processed["simulation_id"])
    finally:
        remove_failure()
        db.rollback()
    db.expire_all()
    assert db.query(KnowledgeBase).count() == 0
    assert db.query(KnowledgeDocument).count() == 0
    assert db.query(KnowledgeChunk).count() == 0
    _assert_only_denial(db, audits_before, claimed["id"], "deposit.denied")


def test_denial_audit_failure_preserves_original_exception_and_business_state(chain):
    db, _, _, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    fail_result_insert = _insert_failure_before_audit(db, "external_agent_results")
    fail_audit_insert = _insert_failure_before_audit(db, "audit_logs")
    try:
        with pytest.raises(Exception, match="审计写入失败") as failure:
            tools.submit_dispatch_result(attempt.id, _payload())
        assert isinstance(failure.value.__cause__, RuntimeError)
        assert "external_agent_results write failure" in str(failure.value.__cause__)
        assert isinstance(failure.value.__context__, RuntimeError)
        assert "audit_logs write failure" in str(failure.value.__context__)
    finally:
        fail_audit_insert()
        fail_result_insert()
        db.rollback()
    db.expire_all()
    assert db.get(ExternalExecutionAttempt, attempt.id).status == "RUNNING"
    assert db.query(ExternalAgentResult).count() == 0
    assert {row.id for row in db.query(AuditLog.id)} == audits_before


def test_expired_lease_and_retry_exhaustion_survive_denial_audit(chain):
    db, _, tenant, _, _, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    attempt.lease_expires_at = "2000-01-01T00:00:00"
    db.commit()
    with pytest.raises(HTTPException, match="lease 已过期"):
        tools.heartbeat(attempt.id)
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "EXPIRED"
    lease_audits = db.query(AuditLog).filter_by(
        entity_type="external_execution_attempt", entity_id=attempt.id,
        action="heartbeat.denied").all()
    assert len(lease_audits) == 1
    assert "lease_expired" in lease_audits[0].detail

    for number in (2, 3, 4):
        db.add(ExternalExecutionAttempt(
            tenant_id=tenant.id, dispatch_id=attempt.dispatch_id,
            attempt_no=number, status="FAILED", executor="WorkBuddy",
            idempotency_key=f"retry-exhaustion-survival-{number}"))
    db.commit()
    with pytest.raises(HTTPException, match="retry 已耗尽"):
        tools.retry_dispatch(attempt.id)
    db.expire_all()
    persisted = db.get(ExternalExecutionAttempt, attempt.id)
    assert persisted.status == "FAILED"
    assert persisted.failure == "retry_exhausted: max_retry=3"
    retry_audits = db.query(AuditLog).filter_by(
        entity_type="external_execution_attempt", entity_id=attempt.id,
        action="retry.denied").all()
    assert len(retry_audits) == 1
    assert "retry_exhausted" in retry_audits[0].detail
    assert db.query(ExternalExecutionAttempt).filter_by(
        dispatch_id=attempt.dispatch_id).count() == 4


@pytest.mark.parametrize("failure_point", ["insert", "commit"])
def test_human_accept_final_sql_failure_rolls_back_job_and_version(
        db, failure_point):
    from models import ResultReview, SolutionContent, SolutionVersion
    import result_pipeline
    from human_principal import make_human_principal
    tenant, sol, work, claimed, tools = _generic_execution(
        db, f"human-accept-{failure_point}", submit=True)
    tools.process_dispatch_submission(claimed["id"])
    principal_id, _ = make_human_principal(
        db, tenant, f"final-{failure_point}-reviewer")
    remove_failure = lambda: None
    original_commit = Session.commit
    commits = 0
    def fail_outer_commit(session):
        nonlocal commits
        commits += 1
        raise RuntimeError("controlled human accept commit failure")
    if failure_point == "insert":
        remove_failure = _insert_failure_before_audit(db, "solution_contents")
    else:
        Session.commit = fail_outer_commit
    try:
        with pytest.raises(Exception):
            result_pipeline.human_review(
                db, tenant.id, work.id, "accept", principal_user_id=principal_id)
    finally:
        remove_failure()
        Session.commit = original_commit
    db.expire_all()
    assert db.get(AIJob, work.id).status == "awaiting_review"
    assert db.query(ResultReview).filter_by(job_id=work.id).count() == 0
    assert db.query(SolutionContent).filter_by(
        section_id=sol.chapters[0].sections[0].id).count() == 0
    assert db.query(SolutionVersion).filter_by(solution_id=sol.id).count() == 0
    if failure_point == "commit":
        assert commits == 1


def test_human_accept_has_one_outer_physical_commit(db):
    from human_principal import make_human_principal
    import result_pipeline
    tenant, _, work, claimed, tools = _generic_execution(db, "human-accept-once")
    tools.process_dispatch_submission(claimed["id"])
    principal_id, _ = make_human_principal(db, tenant, "human-accept-once-reviewer")
    original_commit = Session.commit
    commits = []
    def counted_commit(session):
        commits.append(session)
        return original_commit(session)
    Session.commit = counted_commit
    try:
        result_pipeline.human_review(
            db, tenant.id, work.id, "accept", principal_user_id=principal_id)
    finally:
        Session.commit = original_commit
    assert len(commits) == 1


def test_import_draft_flush_failure_restores_session_without_test_rollback(chain):
    db, _, tenant, _, task, _, attempt, auth = chain
    tools = MCPTools(db, auth)
    tools.claim_dispatch(attempt.dispatch_id)
    tools.heartbeat(attempt.id)
    tools.submit_dispatch_result(attempt.id, _payload())
    reviewer = _gateway(db, "manager", tenant.id)
    reviewer.review_task_result(task.task_id, approved=True)
    audits_before = {row.id for row in db.query(AuditLog.id)}
    remove_failure = _insert_failure_before_audit(db, "external_agent_drafts")
    try:
        with pytest.raises(RuntimeError, match="external_agent_drafts"):
            reviewer.import_result_as_draft(task.task_id)
    finally:
        remove_failure()
    # Deliberately no test-side rollback: the service must restore its own Session.
    db.expire_all()
    assert db.query(ExternalAgentDraft).count() == 0
    assert db.get(ExternalAgentTask, task.task_id).status == "ACCEPTED"
    assert {row.id for row in db.query(AuditLog.id)} == audits_before
    assert reviewer.import_result_as_draft(task.task_id)["draft_id"] > 0
    import flywheel
    from models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
    from rag import RagError
    tenant, _, _, claimed, tools, processed = _accepted_generic_execution(db)
    class InvalidEmbedding:
        def embed(self, pieces):
            return []
    original_add_document = flywheel.rag_service.add_document
    def invalid_embedding(*args, **kwargs):
        kwargs["embedding_provider"] = InvalidEmbedding()
        return original_add_document(*args, **kwargs)
    flywheel.rag_service.add_document = invalid_embedding
    try:
        with pytest.raises(RagError, match="向量数量"):
            tools.deposit_dispatch_knowledge(
                claimed["id"], review_id=processed["review_id"],
                simulation_id=processed["simulation_id"])
    finally:
        flywheel.rag_service.add_document = original_add_document
        db.rollback()
    db.expire_all()
    assert db.query(KnowledgeBase).count() == 0
    assert db.query(KnowledgeDocument).count() == 0
    assert db.query(KnowledgeChunk).count() == 0
