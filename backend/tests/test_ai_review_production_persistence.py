"""C-5.8 — real AI Review persistence and transaction boundary contracts.

All persistence tests use isolated SQLite. Provider tests verify fail-closed
configuration behavior without opening a network connection.
"""
from __future__ import annotations

import logging

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import json

import audit_ops
from auth import hash_password
from ai.audit_service import ExecutionAuditService
from ai.execution_persistence import (
    ExecutionPersistenceService, ExecutionStatus, _event_hash,
)
from ai.human_gate import AIOutputState, HumanGateService, ReviewAction
from ai.errors import HumanGateError
from database import Base, get_db
from models import (
    AIExecution, AIExecutionEvent, AIExecutionReviewRecord,
    AuditLog, LegacyUserMembership, Project, Tenant, User,
)
from routers import ai as ai_router
from routers.ai import get_human_gate_service, rewrite, strategy
from structured_logging import bind_request_context, reset_request_context


@pytest.fixture()
def http_client(db_session):
    import main as app_main

    db, _, _, reviewer = db_session
    reviewer.password_hash = hash_password("123456")
    db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client
    app_main.app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def db_session():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    tenant = Tenant(code="c58-persistence", name="C58 Persistence")
    db.add(tenant)
    db.flush()
    reviewer = User(
        username="c58-reviewer", name="C58 Reviewer", role="manager",
        password_hash="unused",
    )
    db.add(reviewer)
    db.add(LegacyUserMembership(user=reviewer, tenant_id=tenant.id))
    db.commit()
    yield db, Session, tenant.id, reviewer
    db.close()
    tmp_engine.dispose()


def _service(db):
    return HumanGateService(ExecutionPersistenceService(db))


def _review(service, tenant_id, execution_id="exec-c58"):
    return service.mark_for_review(
        execution_id=execution_id, request_id=execution_id,
        tenant_id=tenant_id, output_type="solution", content_hash="digest",
    )


def test_budget_failure_has_exact_audit_stage_and_no_usage_or_review(db_session):
    db, _, tenant_id, _ = db_session
    persistence = ExecutionPersistenceService(db)
    execution_id = "c515-input-budget-failed"
    persistence.ensure_execution(
        tenant_id=tenant_id, request_id=execution_id,
        provider_id="configured-provider", model="configured-model",
        task_type="module_rewrite",
    )
    db.commit()
    persistence.complete_execution(
        execution_id, ExecutionStatus.FAILED, error_code="AI_EXECUTION_FAILED",
        error="AI generation did not complete", execution_metadata={},
        failure_stage="INPUT_BUDGET_EXCEEDED",
    )
    db.commit()
    row = db.query(AIExecution).filter_by(request_id=execution_id).one()
    event = db.query(AIExecutionEvent).filter_by(
        execution_id=execution_id, event_type="EXECUTION_FAILED",
    ).one()
    assert row.status == "FAILED"
    assert row.finish_reason is None
    # 04C：token 三列为 NOT NULL，未产生用量时保持默认 0，不得写 None。
    assert row.total_input_tokens == 0
    assert row.total_output_tokens == 0
    assert row.total_tokens == 0
    assert json.loads(event.details_json)["failure_stage"] == "INPUT_BUDGET_EXCEEDED"
    assert db.query(AIExecutionReviewRecord).count() == 0


def test_failed_execution_retry_clears_previous_terminal_fields(db_session):
    db, _, tenant_id, _ = db_session
    persistence = ExecutionPersistenceService(db)
    execution_id = "exec-c58-retry"
    persistence.ensure_execution(
        tenant_id=tenant_id, request_id=execution_id,
        provider_id="old-provider", model="old-model", task_type="rewrite",
    )
    persistence.complete_execution(
        execution_id, ExecutionStatus.FAILED,
        output_digest="stale-failed-output", error_code="PROVIDER_FAILED",
        error="previous failure", execution_metadata={
            "finish_reason": "length", "input_tokens": 31,
            "output_tokens": 7, "total_tokens": 38,
        },
    )
    db.commit()
    failed = db.query(AIExecution).filter_by(request_id=execution_id).one()
    assert failed.completed_at is not None

    persistence.ensure_execution(
        tenant_id=tenant_id, request_id=execution_id,
        provider_id="new-provider", model="new-model", task_type="strategy",
    )
    db.commit()
    db.expire_all()
    retried = db.query(AIExecution).filter_by(request_id=execution_id).one()
    assert retried.status == ExecutionStatus.CREATED.value
    assert retried.provider_id == "new-provider"
    assert retried.model_id == "new-model"
    assert retried.task_type == "strategy"
    assert retried.error_code is None
    assert retried.error_message is None
    assert retried.completed_at is None
    assert retried.output_digest is None
    assert retried.finish_reason is None
    # 04C：重试重置不得写 None（三列 NOT NULL），与 server_default 一致归零。
    assert retried.total_input_tokens == 0
    assert retried.total_output_tokens == 0
    assert retried.total_tokens == 0


def test_default_factory_recovers_review_across_instances_and_sessions(db_session):
    db, Session, tenant_id, reviewer = db_session
    first = get_human_gate_service(db)
    _review(first, tenant_id)
    assert not hasattr(first, "_reviews")

    # A different request/service instance sees the same durable state.
    second = get_human_gate_service(db)
    approved = second.approve("exec-c58", tenant_id, reviewer, "accepted")
    assert approved.state == AIOutputState.APPROVED
    assert approved.reviewer == reviewer.username
    assert approved.version == 2
    db.close()

    fresh_db = Session()
    try:
        recovered = get_human_gate_service(fresh_db).get_review("exec-c58")
        assert recovered.state == AIOutputState.APPROVED
        assert recovered.reviewer == reviewer.username
        assert fresh_db.query(AuditLog).filter_by(
            tenant_id=tenant_id, entity_type="ai_review", action="approve",
        ).count() == 1
    finally:
        fresh_db.close()


def test_decision_audit_failure_rolls_back_every_domain_and_event_write(
    db_session, monkeypatch,
):
    db, _, tenant_id, reviewer = db_session
    service = _service(db)
    _review(service, tenant_id)
    event_count = db.query(AIExecutionEvent).count()

    def fail_audit(*args, **kwargs):
        raise RuntimeError("injected statutory audit failure")

    monkeypatch.setattr(audit_ops, "audit_write", fail_audit)
    with pytest.raises(RuntimeError, match="statutory audit"):
        service.approve("exec-c58", tenant_id, reviewer, "must rollback")

    assert service.get_review("exec-c58").state == AIOutputState.WAITING_HUMAN
    assert db.query(AIExecution).filter_by(
        request_id="exec-c58",
    ).one().status == "WAITING_HUMAN"
    assert db.query(AIExecutionEvent).count() == event_count
    assert db.query(AuditLog).count() == 0


def test_cross_tenant_decision_is_denied_without_side_effects(db_session):
    db, _, tenant_id, reviewer = db_session
    foreign = Tenant(code="c58-foreign", name="Foreign")
    db.add(foreign)
    db.commit()
    service = _service(db)
    _review(service, foreign.id)
    event_count = db.query(AIExecutionEvent).count()

    with pytest.raises(Exception, match="tenant mismatch"):
        service.approve("exec-c58", tenant_id, reviewer)

    assert service.get_review("exec-c58").state == AIOutputState.WAITING_HUMAN
    assert db.query(AIExecutionEvent).count() == event_count
    assert db.query(AuditLog).count() == 0


def test_execution_failure_after_review_flush_rolls_back_review(db_session, monkeypatch):
    db, _, tenant_id, reviewer = db_session
    service = _service(db)
    _review(service, tenant_id)
    event_count = db.query(AIExecutionEvent).count()

    def fail_execution(*args, **kwargs):
        raise RuntimeError("injected execution failure")

    monkeypatch.setattr(service._persistence, "update_execution_status", fail_execution)
    with pytest.raises(RuntimeError, match="execution failure"):
        service.approve("exec-c58", tenant_id, reviewer)
    assert service.get_review("exec-c58").state == AIOutputState.WAITING_HUMAN
    assert service.get_review("exec-c58").version == 1
    assert db.query(AIExecutionEvent).count() == event_count
    assert db.query(AuditLog).count() == 0


class ControlledProvider:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def is_available(self, capability):
        return True

    def generate_with_fallback(self, capability, **kwargs):
        self.calls.append((capability, kwargs))
        if self.error is not None:
            raise self.error
        return self.result


def _project(db, tenant_id):
    project = Project(name="Production review test", tenant_id=tenant_id)
    db.add(project)
    db.commit()
    db.info["legacy_tenant_id"] = tenant_id
    return project


def _bind_request(request_id="c58-http-request"):
    return bind_request_context(request_id, "c58-trace")


def test_provider_configuration_fails_closed_before_network(db_session, monkeypatch):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)

    def forbidden_network(*args, **kwargs):
        raise AssertionError("network access is forbidden for missing provider config")

    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": False, "api_key": "", "base_url": "",
    })
    monkeypatch.setattr(ai_router, "chat_json", forbidden_network)
    tokens = _bind_request("c58-missing-provider")
    try:
        for endpoint in (rewrite, strategy):
            with pytest.raises(HTTPException) as caught:
                endpoint({"project_id": project.id, "module": "technical"}, db)
            assert caught.value.status_code == 503
            assert caught.value.detail == "AI_PROVIDER_UNAVAILABLE"
    finally:
        reset_request_context(tokens)
    assert db.query(AIExecutionReviewRecord).count() == 0
    assert db.query(AIExecution).count() == 0


def test_rewrite_persists_generated_output_for_real_review(db_session, monkeypatch):
    db, _, tenant_id, reviewer = db_session
    project = _project(db, tenant_id)
    provider = ControlledProvider({
        "title": "Production title", "content": "Production generated content",
        "outline": [], "key_points": [], "materials_needed": [],
    })
    original = provider.generate_with_fallback

    def platform_metadata(capability, **kwargs):
        result = original(capability, **kwargs)
        kwargs["execution_metadata"].update({
            "provider_id": "platform-provider", "model": "platform-model",
            "finish_reason": "stop", "input_tokens": 31,
            "output_tokens": 7, "total_tokens": 38,
        })
        return result

    monkeypatch.setattr(provider, "generate_with_fallback", platform_metadata)
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    tokens = _bind_request()
    try:
        data = rewrite({"project_id": project.id, "module": "technical"}, db)
    finally:
        reset_request_context(tokens)

    assert data["engine"] == "llm"
    assert data["execution_id"] == data["request_id"] == "c58-http-request"
    assert data["review_state"] == "WAITING_HUMAN"
    execution = db.query(AIExecution).filter_by(request_id=data["execution_id"]).one()
    review = get_human_gate_service(db).get_review(data["execution_id"])
    assert execution.status == "WAITING_HUMAN"
    assert execution.provider_id == "platform-provider"
    assert execution.model_id == "platform-model"
    assert execution.finish_reason == "stop"
    assert (execution.total_input_tokens, execution.total_output_tokens,
            execution.total_tokens) == (31, 7, 38)
    assert execution.output_digest == review.content_hash
    assert review.state == AIOutputState.WAITING_HUMAN
    assert get_human_gate_service(db).approve(
        data["execution_id"], tenant_id, reviewer,
    ).reviewer == reviewer.username
    assert provider.calls[0][1]["request_id"] == data["execution_id"]


def test_strategy_success_and_provider_failures_have_exact_review_semantics(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    provider = ControlledProvider({"strategy": "real response", "actions": []})
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    tokens = _bind_request("c58-strategy-success")
    try:
        data = strategy({"project_id": project.id}, db)
        assert data["review_state"] == "WAITING_HUMAN"
        assert get_human_gate_service(db).get_review(data["execution_id"]) is not None
    finally:
        reset_request_context(tokens)

    for request_id, outcome in (
        ("c58-timeout", TimeoutError("provider timeout")),
        ("c558-exception", RuntimeError("provider failure")),
        ("c58-invalid", None),
    ):
        tokens = _bind_request(request_id)
        try:
            provider.error = outcome
            provider.result = {} if outcome is None else None
            with pytest.raises(HTTPException) as caught:
                strategy({"project_id": project.id}, db)
            assert caught.value.status_code == 502
            assert caught.value.detail == "AI_EXECUTION_FAILED"
            execution = db.query(AIExecution).filter_by(request_id=request_id).one()
            assert execution.status == "FAILED"
            assert execution.error_code == "AI_EXECUTION_FAILED"
            assert get_human_gate_service(db).get_review(request_id) is None
        finally:
            reset_request_context(tokens)
    assert db.query(AIExecutionReviewRecord).count() == 1


def test_rewrite_parse_failure_persists_metadata_and_failure_audit_atomically(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    from ai.service import AIServiceError

    def invalid_response(self, capability, **kwargs):
        kwargs["execution_metadata"].update({
            "provider_id": "real-selected-provider", "model": "real-selected-model",
            "finish_reason": "length", "input_tokens": 31,
            "output_tokens": 7, "total_tokens": 38,
        })
        raise AIServiceError(
            "model did not return valid JSON",
            metadata={"failure_stage": "RESPONSE_JSON_PARSE"},
        )

    monkeypatch.setattr(ai_router, "get_service", lambda: ControlledProvider())
    monkeypatch.setattr(
        ControlledProvider, "generate_with_fallback", invalid_response,
    )
    real_complete_execution = ai_router.ExecutionPersistenceService.complete_execution

    def capture_complete_execution(self, execution_id, status, **kwargs):
        metadata = kwargs.get("execution_metadata")
        assert metadata is not None and metadata["provider_id"] == "real-selected-provider"
        return real_complete_execution(self, execution_id, status, **kwargs)
    monkeypatch.setattr(
        ai_router.ExecutionPersistenceService, "complete_execution",
        capture_complete_execution,
    )
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "configured-provider", "model": "configured-model",
    })
    tokens = _bind_request("c512-parse-failed")
    try:
        with pytest.raises(HTTPException) as caught:
            rewrite({"project_id": project.id, "module": "technical"}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 502
    db.expire_all()
    execution = db.query(AIExecution).filter_by(request_id="c512-parse-failed").one()
    assert execution.status == "FAILED"
    assert execution.error_code == "AI_EXECUTION_FAILED"
    assert execution.provider_id == "real-selected-provider"
    assert execution.model_id == "real-selected-model"
    assert execution.finish_reason == "length"
    assert (execution.total_input_tokens, execution.total_output_tokens,
            execution.total_tokens) == (31, 7, 38)
    assert get_human_gate_service(db).get_review(execution.request_id) is None
    failed_event = db.query(AIExecutionEvent).filter_by(
        execution_id=execution.request_id, event_type="EXECUTION_FAILED",
    ).one()
    assert json.loads(failed_event.details_json) == {
        "error_code": "AI_EXECUTION_FAILED",
        "failure_stage": "RESPONSE_JSON_PARSE",
    }
    assert execution.error_message == "AI generation did not complete"


def test_truncated_valid_json_cannot_create_review(db_session, monkeypatch):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    from ai.service import AIServiceError

    def truncated_response(self, capability, **kwargs):
        kwargs["execution_metadata"].update({
            "provider_id": "real-selected-provider", "model": "real-selected-model",
            "finish_reason": "length", "input_tokens": 339,
            "output_tokens": 3000, "total_tokens": 3339,
        })
        raise AIServiceError(
            "model response ended because of the output length limit",
            metadata={"failure_stage": "RESPONSE_TRUNCATED"},
        )

    monkeypatch.setattr(ai_router, "get_service", lambda: ControlledProvider())
    monkeypatch.setattr(
        ControlledProvider, "generate_with_fallback", truncated_response,
    )
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "configured-provider", "model": "configured-model",
    })
    tokens = _bind_request("c514-response-truncated")
    try:
        with pytest.raises(HTTPException) as caught:
            rewrite({"project_id": project.id, "module": "technical"}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 502
    execution = db.query(AIExecution).filter_by(
        request_id="c514-response-truncated",
    ).one()
    assert execution.status == "FAILED"
    assert execution.error_code == "AI_EXECUTION_FAILED"
    assert execution.provider_id == "real-selected-provider"
    assert execution.model_id == "real-selected-model"
    assert execution.finish_reason == "length"
    assert (execution.total_input_tokens, execution.total_output_tokens,
            execution.total_tokens) == (339, 3000, 3339)
    assert db.query(AIExecutionReviewRecord).count() == 0
    assert get_human_gate_service(db).get_review(execution.request_id) is None
    failed_event = db.query(AIExecutionEvent).filter_by(
        execution_id=execution.request_id, event_type="EXECUTION_FAILED",
    ).one()
    assert json.loads(failed_event.details_json) == {
        "error_code": "AI_EXECUTION_FAILED",
        "failure_stage": "RESPONSE_TRUNCATED",
    }


def test_truncated_failure_metadata_and_audit_roll_back_together(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    persistence = ExecutionPersistenceService(db)
    persistence.ensure_execution(
        tenant_id=tenant_id, request_id="c514-audit-failed",
        provider_id="configured-provider", model="configured-model", task_type="rewrite",
    )
    db.commit()

    def fail_audit(*args, **kwargs):
        raise RuntimeError("injected truncation failure audit error")

    monkeypatch.setattr(persistence, "_log_audit_event", fail_audit)
    ai_router._fail_production_execution(
        persistence, "c514-audit-failed", execution_metadata={
            "provider_id": "selected-provider", "model": "selected-model",
            "finish_reason": "length", "input_tokens": 339,
            "output_tokens": 3000, "total_tokens": 3339,
        }, failure_stage="RESPONSE_TRUNCATED",
    )
    db.expire_all()
    execution = db.query(AIExecution).filter_by(request_id="c514-audit-failed").one()
    assert execution.status == "CREATED"
    assert execution.provider_id == "configured-provider"
    assert execution.finish_reason is None
    assert db.query(AIExecutionReviewRecord).count() == 0
    assert db.query(AIExecutionEvent).filter_by(
        execution_id="c514-audit-failed", event_type="EXECUTION_FAILED",
    ).count() == 0


def test_explicit_retry_clears_truncated_failure_and_does_not_auto_call(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    from ai.service import AIServiceError

    provider = ControlledProvider()

    def truncated_response(capability, **kwargs):
        provider.calls.append((capability, kwargs))
        kwargs["execution_metadata"].update({
            "provider_id": "selected-provider", "model": "selected-model",
            "finish_reason": "length", "input_tokens": 339,
            "output_tokens": 3000, "total_tokens": 3339,
        })
        raise AIServiceError(
            "model response ended because of the output length limit",
            metadata={"failure_stage": "RESPONSE_TRUNCATED"},
        )

    monkeypatch.setattr(provider, "generate_with_fallback", truncated_response)
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "configured-provider", "model": "configured-model",
    })
    request_id = "c514-explicit-retry"
    tokens = _bind_request(request_id)
    try:
        with pytest.raises(HTTPException):
            rewrite({"project_id": project.id, "module": "technical"}, db)
        assert len(provider.calls) == 1
        persistence = ExecutionPersistenceService(db)
        persistence.ensure_execution(
            tenant_id=tenant_id, request_id=request_id,
            provider_id="selected-provider", model="selected-model", task_type="rewrite",
        )
        db.commit()
    finally:
        reset_request_context(tokens)
    execution = db.query(AIExecution).filter_by(request_id=request_id).one()
    assert execution.status == "CREATED"
    assert execution.error_code is None
    assert execution.completed_at is None
    assert execution.finish_reason is None
    # 04C：新建执行行的 token 三列为 NOT NULL 默认 0。
    assert execution.total_input_tokens == 0
    assert execution.total_output_tokens == 0
    assert execution.total_tokens == 0
    assert len(provider.calls) == 1
    assert db.query(AIExecutionReviewRecord).count() == 0


def test_provider_refusal_with_valid_json_cannot_create_review(db_session, monkeypatch):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    from ai.service import AIServiceError

    def refused_response(self, capability, **kwargs):
        kwargs["execution_metadata"].update({
            "provider_id": "real-selected-provider", "model": "real-selected-model",
            "finish_reason": "content_filter", "input_tokens": 31,
            "output_tokens": 7, "total_tokens": 38,
        })
        raise AIServiceError(
            "model refused to generate content",
            metadata={"failure_stage": "PROVIDER_REFUSAL"},
        )

    monkeypatch.setattr(ai_router, "get_service", lambda: ControlledProvider())
    monkeypatch.setattr(
        ControlledProvider, "generate_with_fallback", refused_response,
    )
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "configured-provider", "model": "configured-model",
    })
    tokens = _bind_request("c512-provider-refusal")
    try:
        with pytest.raises(HTTPException) as caught:
            rewrite({"project_id": project.id, "module": "technical"}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 502
    execution = db.query(AIExecution).filter_by(request_id="c512-provider-refusal").one()
    assert execution.status == "FAILED"
    assert execution.finish_reason == "content_filter"
    assert get_human_gate_service(db).get_review(execution.request_id) is None
    failed_event = db.query(AIExecutionEvent).filter_by(
        execution_id=execution.request_id, event_type="EXECUTION_FAILED",
    ).one()
    assert json.loads(failed_event.details_json)["failure_stage"] == "PROVIDER_REFUSAL"


def test_failure_audit_only_persists_allowlisted_stage(db_session):
    db, _, tenant_id, _ = db_session
    persistence = ExecutionPersistenceService(db)
    persistence.ensure_execution(
        tenant_id=tenant_id, request_id="c512-safe-stage",
        provider_id="provider", model="model", task_type="rewrite",
    )
    persistence.complete_execution(
        "c512-safe-stage", ExecutionStatus.FAILED,
        error_code="AI_EXECUTION_FAILED",
        failure_stage="raw-provider-content-must-not-be-persisted",
    )
    event = db.query(AIExecutionEvent).filter_by(
        execution_id="c512-safe-stage", event_type="EXECUTION_FAILED",
    ).one()
    assert json.loads(event.details_json) == {
        "error_code": "AI_EXECUTION_FAILED", "failure_stage": "UNKNOWN",
    }
    assert "raw-provider-content" not in event.details_json


def test_failure_metadata_and_audit_roll_back_together(db_session, monkeypatch):
    db, _, tenant_id, _ = db_session
    persistence = ExecutionPersistenceService(db)
    persistence.ensure_execution(
        tenant_id=tenant_id, request_id="c512-audit-failed",
        provider_id="configured-provider", model="configured-model", task_type="rewrite",
    )
    db.commit()

    def fail_audit(*args, **kwargs):
        raise RuntimeError("injected failure audit error")

    monkeypatch.setattr(persistence, "_log_audit_event", fail_audit)
    ai_router._fail_production_execution(
        persistence, "c512-audit-failed", execution_metadata={
            "provider_id": "selected-provider", "model": "selected-model",
            "finish_reason": "length", "input_tokens": 1,
            "output_tokens": 2, "total_tokens": 3,
        },
    )
    db.expire_all()
    execution = db.query(AIExecution).filter_by(request_id="c512-audit-failed").one()
    assert execution.status == "CREATED"
    assert execution.provider_id == "configured-provider"
    assert execution.finish_reason is None
    assert db.query(AIExecutionEvent).filter_by(
        execution_id="c512-audit-failed", event_type="EXECUTION_FAILED",
    ).count() == 0


def test_execution_failure_compensation_error_is_safely_logged_and_rolled_back(
    db_session, monkeypatch, caplog,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    provider = ControlledProvider(error=RuntimeError("provider failed"))
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    persistence = ai_router.ExecutionPersistenceService(db)
    original_production_execution = ai_router._production_execution

    def production_execution(*args):
        original_persistence, gate = original_production_execution(*args)
        monkeypatch.setattr(
            original_persistence, "complete_execution", fail_compensation,
        )
        return original_persistence, gate

    def fail_compensation(*args, **kwargs):
        raise RuntimeError("sensitive-compensation-details-must-not-be-logged")

    monkeypatch.setattr(ai_router, "_production_execution", production_execution)
    original_rollback = db.rollback
    rollbacks = []
    monkeypatch.setattr(db, "rollback", lambda: rollbacks.append(
        original_rollback(),
    ))
    tokens = _bind_request("c59-compensation-failure")
    try:
        with caplog.at_level(logging.ERROR, logger="routers.ai"):
            with pytest.raises(HTTPException) as caught:
                strategy({"project_id": project.id}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 502
    assert caught.value.detail == "AI_EXECUTION_FAILED"
    assert "AI_EXECUTION_COMPENSATION_FAILED" in caplog.text
    assert "execution_id=c59-compensation-failure" in caplog.text
    assert "error_type=RuntimeError" in caplog.text
    assert "sensitive-compensation-details-must-not-be-logged" not in caplog.text
    assert rollbacks and not db.in_transaction()


def test_external_provider_call_does_not_hold_database_transaction(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    provider = ControlledProvider({"strategy": "response"})
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    original = provider.generate_with_fallback

    def assert_released(capability, **kwargs):
        assert not db.in_transaction()
        return original(capability, **kwargs)

    monkeypatch.setattr(provider, "generate_with_fallback", assert_released)
    tokens = _bind_request("c58-short-transaction")
    try:
        strategy({"project_id": project.id}, db)
    finally:
        reset_request_context(tokens)


def test_review_creation_conflict_cannot_overwrite_existing_review(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    existing = _service(db)
    _review(existing, tenant_id, "c58-conflict")
    provider = ControlledProvider({"strategy": "must not replace approved state"})
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    tokens = _bind_request("c58-conflict")
    try:
        with pytest.raises(HTTPException) as caught:
            strategy({"project_id": project.id}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 409
    assert existing.get_review("c58-conflict").version == 1
    assert db.query(AIExecution).filter_by(
        request_id="c58-conflict",
    ).one().status == "WAITING_HUMAN"


def test_request_id_and_execution_event_integrity_are_preserved(db_session):
    db, _, tenant_id, reviewer = db_session
    db.info["request_id"] = "c58-correlation"
    service = get_human_gate_service(db)
    _review(service, tenant_id, "c58-correlation")
    approved = service.approve("c58-correlation", tenant_id, reviewer)
    assert approved.correlation_id == "c58-correlation"
    audit = db.query(AuditLog).filter_by(entity_type="ai_review", action="approve").one()
    assert "request_id=c58-correlation" in audit.detail
    events = service._persistence.get_execution_audit("c58-correlation")
    assert len(events) >= 2
    assert all(item["integrity_hash"] for item in events)
    row = db.query(AIExecutionEvent).filter_by(execution_id="c58-correlation").first()
    expected = json.loads(row.details_json)
    assert row.integrity_hash == _event_hash({
        "event_id": row.event_id, "execution_id": row.execution_id,
        "event_type": row.event_type, "tenant_id": row.tenant_id,
        "timestamp": row.timestamp, "actor": row.actor, "details": expected,
    })
    assert ExecutionAuditService(service._persistence).get_execution_audit(
        "c58-correlation",
    ) == events


def test_ai_review_batch_commits_each_item_and_preserves_partial_success(db_session):
    db, _, tenant_id, reviewer = db_session
    service = _service(db)
    for execution_id in ("c58-batch-a", "c58-batch-b"):
        _review(service, tenant_id, execution_id)
    original = service._persistence.log_human_review

    def fail_second(execution_id, **kwargs):
        if execution_id == "c58-batch-b":
            raise RuntimeError("injected batch item failure")
        return original(execution_id=execution_id, **kwargs)

    service._persistence.log_human_review = fail_second
    result = service.decide_batch(
        ["c58-batch-a", "c58-batch-b"], tenant_id, reviewer,
        ReviewAction.APPROVE, "batch decision",
    )
    assert result["success"] is False
    assert (result["succeeded"], result["failed"]) == (1, 1)
    assert service.get_review("c58-batch-a").state == AIOutputState.APPROVED
    assert service.get_review("c58-batch-b").state == AIOutputState.WAITING_HUMAN
    assert db.query(AuditLog).filter_by(
        entity_type="ai_review", action="approve",
    ).count() == 1


def test_ai_review_batch_rejects_duplicates_before_any_write(db_session):
    db, _, tenant_id, reviewer = db_session
    service = _service(db)
    _review(service, tenant_id, "c58-batch-duplicate")
    with pytest.raises(HumanGateError, match="unique"):
        service.decide_batch(
            ["c58-batch-duplicate", "c58-batch-duplicate"],
            tenant_id, reviewer, ReviewAction.APPROVE,
        )
    assert service.get_review("c58-batch-duplicate").version == 1
    assert db.query(AuditLog).count() == 0


def test_review_persistence_failure_finishes_execution_without_pending_review(
    db_session, monkeypatch,
):
    db, _, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    provider = ControlledProvider({"strategy": "valid response"})
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    tokens = _bind_request("c58-review-write-failure")
    original = ai_router._persist_generated_review

    def fail_review_write(
        persistence, gate, execution_id, output_type, data, metadata, target=None,
    ):
        def fail(*args, **kwargs):
            raise RuntimeError("injected review insert failure")

        monkeypatch.setattr(gate, "mark_for_review", fail)
        return original(
            persistence, gate, execution_id, output_type, data, metadata,
            target=target,
        )

    monkeypatch.setattr(ai_router, "_persist_generated_review", fail_review_write)
    try:
        with pytest.raises(HTTPException) as caught:
            strategy({"project_id": project.id}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 500
    execution = db.query(AIExecution).filter_by(
        request_id="c58-review-write-failure",
    ).one()
    assert execution.status == "FAILED"
    assert execution.error_code == "AI_REVIEW_PERSISTENCE_FAILED"
    assert get_human_gate_service(db).get_review(execution.request_id) is None


def test_execution_changed_during_provider_call_cannot_create_review(
    db_session, monkeypatch,
):
    db, Session, tenant_id, _ = db_session
    project = _project(db, tenant_id)
    provider = ControlledProvider({"strategy": "late response"})
    monkeypatch.setattr(ai_router, "get_service", lambda: provider)
    monkeypatch.setattr(ai_router, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret", "base_url": "controlled",
        "provider": "controlled-provider", "model": "controlled-model",
    })
    original = provider.generate_with_fallback

    def change_execution(capability, **kwargs):
        other = Session()
        try:
            row = other.query(AIExecution).filter_by(
                request_id="c58-changed-during-call",
            ).one()
            row.status = "FAILED"
            other.commit()
        finally:
            other.close()
        return original(capability, **kwargs)

    monkeypatch.setattr(provider, "generate_with_fallback", change_execution)
    tokens = _bind_request("c58-changed-during-call")
    try:
        with pytest.raises(HTTPException) as caught:
            strategy({"project_id": project.id}, db)
    finally:
        reset_request_context(tokens)
    assert caught.value.status_code == 409
    assert caught.value.detail == "AI_EXECUTION_CONFLICT"
    assert db.query(AIExecution).filter_by(
        request_id="c58-changed-during-call",
    ).one().status == "FAILED"
    assert get_human_gate_service(db).get_review("c58-changed-during-call") is None


def test_batch_http_authentication_and_permission_fail_closed(
    db_session, http_client, monkeypatch,
):
    db, _, tenant_id, reviewer = db_session
    reviewer.password_hash = hash_password("123456")
    db.commit()
    service = _service(db)
    _review(service, tenant_id, "c58-batch-http-denied")
    called = []
    monkeypatch.setattr(
        service, "decide_batch", lambda *args, **kwargs: called.append(True),
    )
    monkeypatch.setattr(ai_router, "get_human_gate_service", lambda db: service)
    headers = {"X-Tenant-ID": str(tenant_id)}
    response = http_client.post(
        "/api/ai/reviews/batch/decide", headers=headers,
        json={"execution_ids": ["c58-batch-http-denied"], "action": "approve"},
    )
    assert response.status_code == 401
    token = http_client.post(
        "/api/auth/login",
        json={"username": reviewer.username, "password": "123456"},
    ).json()["token"]
    reviewer.role = "member"
    db.commit()
    response = http_client.post(
        "/api/ai/reviews/batch/decide",
        headers={**headers, "Authorization": f"Bearer {token}"},
        json={"execution_ids": ["c58-batch-http-denied"], "action": "approve"},
    )
    assert response.status_code == 403
    assert called == []
    assert service.get_review("c58-batch-http-denied").version == 1
    assert db.query(AuditLog).count() == 0


def test_batch_http_derives_reviewer_and_returns_item_results(
    db_session, http_client,
):
    db, _, tenant_id, reviewer = db_session
    reviewer.password_hash = hash_password("123456")
    db.commit()
    service = _service(db)
    _review(service, tenant_id, "c58-batch-http-ok")
    token = http_client.post(
        "/api/auth/login",
        json={"username": reviewer.username, "password": "123456"},
    ).json()["token"]
    response = http_client.post(
        "/api/ai/reviews/batch/decide",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_id)},
        json={
            "execution_ids": ["c58-batch-http-ok", "c58-batch-http-missing"],
            "action": "approve", "reviewer": "forged-reviewer", "comments": "ok",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["succeeded"], result["failed"]) == (1, 1)
    assert result["items"][0]["reviewer"] == reviewer.username
    assert "forged-reviewer" not in response.text
    assert service.get_review("c58-batch-http-ok").state == AIOutputState.APPROVED
    assert db.query(AuditLog).filter_by(action="approve").count() == 1


def test_batch_http_foreign_tenant_item_is_isolated(db_session, http_client):
    db, _, tenant_id, reviewer = db_session
    reviewer.password_hash = hash_password("123456")
    foreign = Tenant(code="c58-batch-foreign", name="Batch Foreign")
    db.add(foreign)
    db.commit()
    service = _service(db)
    _review(service, foreign.id, "c58-batch-http-foreign")
    token = http_client.post(
        "/api/auth/login",
        json={"username": reviewer.username, "password": "123456"},
    ).json()["token"]
    response = http_client.post(
        "/api/ai/reviews/batch/decide",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_id)},
        json={"execution_ids": ["c58-batch-http-foreign"], "action": "approve"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["failed"] == 1
    assert service.get_review("c58-batch-http-foreign").state == AIOutputState.WAITING_HUMAN
    assert db.query(AuditLog).count() == 0


def test_batch_http_injected_item_failure_does_not_undo_prior_commit(
    db_session, http_client, monkeypatch,
):
    db, _, tenant_id, reviewer = db_session
    reviewer.password_hash = hash_password("123456")
    db.commit()
    service = _service(db)
    for execution_id in ("c58-batch-http-a", "c58-batch-http-b", "c58-batch-http-c"):
        _review(service, tenant_id, execution_id)
    monkeypatch.setattr(ai_router, "get_human_gate_service", lambda db: service)
    original_event = service._persistence.log_human_review

    def fail_second(execution_id, **kwargs):
        if execution_id == "c58-batch-http-b":
            raise RuntimeError("injected HTTP batch failure")
        return original_event(execution_id=execution_id, **kwargs)

    monkeypatch.setattr(service._persistence, "log_human_review", fail_second)
    token = http_client.post(
        "/api/auth/login",
        json={"username": reviewer.username, "password": "123456"},
    ).json()["token"]
    response = http_client.post(
        "/api/ai/reviews/batch/decide",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_id)},
        json={
            "execution_ids": [
                "c58-batch-http-a", "c58-batch-http-b", "c58-batch-http-c",
            ],
            "action": "approve",
        },
    )
    assert response.status_code == 200, response.text
    assert (response.json()["succeeded"], response.json()["failed"]) == (2, 1)
    assert service.get_review("c58-batch-http-a").state == AIOutputState.APPROVED
    assert service.get_review("c58-batch-http-b").state == AIOutputState.WAITING_HUMAN
    assert service.get_review("c58-batch-http-c").state == AIOutputState.APPROVED
    assert db.query(AuditLog).filter_by(action="approve").count() == 2


def test_session_dependency_closes_request_owned_session(monkeypatch):
    closed = []

    class TrackingSession:
        def close(self):
            closed.append(True)

    monkeypatch.setattr("database.SessionLocal", TrackingSession)
    dependency = get_db()
    session = next(dependency)
    assert isinstance(session, TrackingSession)
    dependency.close()
    assert closed == [True]
