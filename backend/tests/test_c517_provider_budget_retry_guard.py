"""C-5.17: one budget policy and no automatic second Provider request.

Every Provider boundary is replaced with a counting in-memory transport. No
configuration is written and no network connection is permitted.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import llm
from ai.adapters.transport import TransportResponse
from ai.entities import Model
from ai.errors import TransportError
from ai.execution_persistence import ExecutionPersistenceService
from ai.service import AIServiceUnavailableError
from database import Base
from helpers import FakeHttpTransport, openai_body
from models import AIExecution, AIExecutionEvent, AIExecutionReviewRecord, Project, Tenant
from routers import ai as ai_router
from structured_logging import bind_request_context, reset_request_context
from test_ai_service import ServiceFixture


class LegacyTransport:
    """Controlled replacement for the Legacy httpx.Client transport."""

    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = response or httpx.Response(
            200,
            json=openai_body(content='{"ok": true}'),
            request=httpx.Request("POST", "https://legacy.invalid/chat/completions"),
        )
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def post(self, url, *, headers, json):
        self.calls.append({"url": url, "headers": headers, "json": json})
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture()
def legacy_transport(monkeypatch):
    transport = LegacyTransport()
    monkeypatch.setattr(llm, "load_config", lambda: {
        "enabled": True, "api_key": "controlled-not-a-secret",
        "base_url": "https://legacy.invalid/v1", "model": "legacy-unknown",
        "provider": "legacy", "timeout": 1,
    })
    monkeypatch.setattr(llm.httpx, "Client", lambda **kwargs: transport)
    return transport


@pytest.mark.parametrize("max_tokens", [None, 0, 3001])
def test_legacy_direct_and_manual_share_bounded_output_policy(
    legacy_transport, max_tokens,
):
    kwargs = {} if max_tokens is None else {"max_tokens": max_tokens}
    if max_tokens is None:
        assert llm.chat_json("system", "user", **kwargs) == {"ok": True}
        assert legacy_transport.calls[0]["json"]["max_tokens"] == 3000
    else:
        with pytest.raises(llm.LLMError) as caught:
            llm.chat_json("system", "user", **kwargs)
        assert "OUTPUT_BUDGET_EXCEEDED" in str(caught.value)
        assert legacy_transport.calls == []

    # The administrator connectivity check uses the same bounded policy.
    assert llm.test_connection()["ok"] is True
    assert legacy_transport.calls[-1]["json"]["max_tokens"] == 16
    assert len(legacy_transport.calls) == (2 if max_tokens is None else 1)


def test_legacy_rejects_excess_input_before_transport(legacy_transport):
    with pytest.raises(llm.LLMError) as caught:
        llm.chat_json("system", "u" * 40000, max_tokens=3000)
    assert "INPUT_BUDGET_EXCEEDED" in str(caught.value)
    assert legacy_transport.calls == []


def test_legacy_unknown_model_does_not_invent_or_expand_capability(legacy_transport):
    assert llm.chat_json("system", "user", max_tokens=3000) == {"ok": True}
    assert len(legacy_transport.calls) == 1
    assert legacy_transport.calls[0]["json"]["max_tokens"] == 3000


def test_legacy_declared_model_can_only_clamp_output_down(legacy_transport, monkeypatch):
    monkeypatch.setattr(llm, "_legacy_model_limits", lambda model_name: Model(
        model_id="declared-model", provider_id="legacy",
        display_name="Declared model", max_output=64, context_window=128,
    ))
    assert llm.chat_json("system", "user", max_tokens=3000) == {"ok": True}
    assert legacy_transport.calls[0]["json"]["max_tokens"] == 64
    with pytest.raises(llm.LLMError) as caught:
        llm.chat_json("system", "u" * 400, max_tokens=3000)
    assert "CONTEXT_BUDGET_EXCEEDED" in str(caught.value)
    assert len(legacy_transport.calls) == 1


@pytest.mark.parametrize("finish_reason", ["length", "content_filter"])
def test_legacy_rejects_incomplete_or_refused_response_without_retry(
    legacy_transport, finish_reason,
):
    legacy_transport.response = httpx.Response(
        200, json=openai_body(content='{"ok": true}', finish_reason=finish_reason),
        request=httpx.Request("POST", "https://legacy.invalid/chat/completions"),
    )
    with pytest.raises(llm.LLMError) as caught:
        llm.chat_json("system", "user", max_tokens=3000)
    expected = "RESPONSE_TRUNCATED" if finish_reason == "length" else "PROVIDER_REFUSAL"
    assert expected in str(caught.value)
    assert len(legacy_transport.calls) == 1


@pytest.mark.parametrize(("failure", "expected_stage"), [
    ("http", "PROVIDER_EXECUTION"),
    ("transport", "PROVIDER_EXECUTION"),
    ("json", "RESPONSE_JSON_PARSE"),
    ("length", "RESPONSE_TRUNCATED"),
    ("refusal", "PROVIDER_REFUSAL"),
])
def test_platform_attempt_failure_never_calls_legacy(
    monkeypatch, failure, expected_stage,
):
    monkeypatch.setenv("TEST_AI_API_KEY", "controlled-not-a-secret")
    if failure == "http":
        transport = FakeHttpTransport(response=TransportResponse(
            status_code=500, text="controlled error", json_body={"error": {}},
        ))
    elif failure == "transport":
        transport = FakeHttpTransport(fail_with=TransportError("controlled transport error"))
    else:
        content, reason = {
            "json": ("not-json", "stop"),
            "length": ('{"content": "incomplete"}', "length"),
            "refusal": ('{"content": "refused"}', "content_filter"),
        }[failure]
        body = openai_body(content=content, finish_reason=reason)
        transport = FakeHttpTransport(response=TransportResponse(
            status_code=200, text=json.dumps(body), json_body=body,
        ))
    fixture = ServiceFixture(transport=transport)
    legacy_calls = []

    def forbidden_legacy(*args):
        legacy_calls.append(args)
        return {"content": "must-not-succeed"}

    with pytest.raises(AIServiceUnavailableError) as caught:
        fixture.service.generate_with_fallback(
            "module_rewrite", system_prompt="system", user_prompt="user",
            max_tokens=3000, legacy_chat_json=forbidden_legacy,
        )
    assert caught.value.metadata["failure_stage"] == expected_stage
    assert len(fixture.transport.calls) == 1
    assert legacy_calls == []


def test_pre_request_unavailability_retains_single_legacy_attempt(monkeypatch):
    monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
    fixture = ServiceFixture()
    legacy_calls = []

    def legacy(*args):
        legacy_calls.append(args)
        return {"content": "allowed-before-platform-request"}

    assert fixture.service.generate_with_fallback(
        "module_rewrite", system_prompt="system", user_prompt="user",
        max_tokens=3000, legacy_chat_json=legacy,
    ) == {"content": "allowed-before-platform-request"}
    assert fixture.transport.calls == []
    assert len(legacy_calls) == 1


def test_legacy_type_error_never_retries_legacy_callback(monkeypatch):
    monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
    fixture = ServiceFixture()
    legacy_calls = []

    def legacy(system, user, max_tokens, temperature, **kwargs):
        legacy_calls.append((system, user, max_tokens, temperature, kwargs))
        raise TypeError("controlled error after callback entry")

    with pytest.raises(AIServiceUnavailableError):
        fixture.service.generate_with_fallback(
            "module_rewrite", system_prompt="system", user_prompt="user",
            max_tokens=3000, legacy_chat_json=legacy,
        )
    assert fixture.transport.calls == []
    assert len(legacy_calls) == 1

def test_legacy_budget_metadata_remains_separate_from_real_usage(
    legacy_transport, monkeypatch,
):
    monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
    fixture = ServiceFixture()
    metadata = {}

    def legacy(system, user, max_tokens, temperature, **kwargs):
        return llm.chat_json(system, user, max_tokens, temperature, **kwargs)

    assert fixture.service.generate_with_fallback(
        "module_rewrite", system_prompt="system", user_prompt="user",
        max_tokens=3000, legacy_chat_json=legacy, execution_metadata=metadata,
    ) == {"ok": True}
    assert metadata["finish_reason"] == "stop"
    assert (metadata["input_tokens"], metadata["output_tokens"],
            metadata["total_tokens"]) == (10, 20, 30)
    assert "estimated_input_tokens" not in metadata
    assert len(legacy_transport.calls) == 1


def test_schema_failure_has_exact_stage_audit_and_no_review_or_second_call(
    monkeypatch,
):
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    db = sessionmaker(bind=tmp_engine)()
    try:
        tenant = Tenant(code="c517-schema", name="C517 Schema")
        db.add(tenant)
        db.flush()
        project = Project(name="C517 schema", tenant_id=tenant.id)
        db.add(project)
        db.commit()
        db.info["legacy_tenant_id"] = tenant.id
        monkeypatch.setenv("TEST_AI_API_KEY", "controlled-not-a-secret")
        body = openai_body(content='{"title": "missing-content"}')
        fixture = ServiceFixture(transport=FakeHttpTransport(
            response=TransportResponse(200, json.dumps(body), body),
        ))
        monkeypatch.setattr(ai_router, "get_service", lambda: fixture.service)
        monkeypatch.setattr(ai_router, "load_config", lambda: {
            "enabled": True, "api_key": "controlled-not-a-secret",
            "base_url": "controlled", "provider": "legacy", "model": "legacy-unknown",
        })
        legacy_calls = []
        monkeypatch.setattr(ai_router, "chat_json", lambda *args: legacy_calls.append(args))
        tokens = bind_request_context("c517-schema-failed", "c517-schema-trace")
        try:
            with pytest.raises(HTTPException) as caught:
                ai_router.rewrite({"project_id": project.id, "module": "technical"}, db)
        finally:
            reset_request_context(tokens)
        assert caught.value.status_code == 502
        assert caught.value.detail == "AI_EXECUTION_FAILED"
        assert len(fixture.transport.calls) == 1
        assert legacy_calls == []
        execution = db.query(AIExecution).filter_by(request_id="c517-schema-failed").one()
        assert execution.status == "FAILED"
        assert execution.error_code == "AI_EXECUTION_FAILED"
        event = db.query(AIExecutionEvent).filter_by(
            execution_id=execution.request_id, event_type="EXECUTION_FAILED",
        ).one()
        assert json.loads(event.details_json)["failure_stage"] == "RESPONSE_SCHEMA_VALIDATION"
        assert db.query(AIExecutionReviewRecord).count() == 0
        # Explicit reset is allowed; this alone must not call either Provider path.
        ExecutionPersistenceService(db).ensure_execution(
            tenant_id=tenant.id, request_id=execution.request_id,
            provider_id="legacy", model="legacy-unknown", task_type="module_rewrite",
        )
        db.commit()
        assert len(fixture.transport.calls) == 1
        assert legacy_calls == []
    finally:
        db.close()
        tmp_engine.dispose()
