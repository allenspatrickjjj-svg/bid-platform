"""V1.0-49 / Phase 11.1 — JSON logging and HTTP trace propagation."""
from __future__ import annotations

import asyncio
import json
import logging

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from database import get_db
import main as app_main
from structured_logging import (
    JSONLogFormatter,
    RequestContextFilter,
    bind_request_context,
    configure_structured_logging,
    current_request_id,
    current_trace_id,
    normalize_id,
    reset_request_context,
)
from ai.service import AIService


def test_json_formatter_emits_safe_structured_fields():
    record = logging.LogRecord(
        "ai.gateway", logging.INFO, __file__, 1,
        "request completed", (), None)
    record.event = "ai.completed"
    record.status_code = 200
    record.duration_ms = 12.5
    record.authorization = "Bearer must-not-appear"
    payload = json.loads(JSONLogFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["logger"] == "ai.gateway"
    assert payload["event"] == "ai.completed"
    assert payload["status_code"] == 200
    assert payload["duration_ms"] == 12.5
    assert "authorization" not in payload
    assert "must-not-appear" not in json.dumps(payload)


def test_json_formatter_emits_provisioning_operational_fields():
    """2026-11-02 补：启动期补授的具名运维字段必须真实落盘。

    此前 main.py 的 biz_admin provisioned 日志带了 role_id/tenant_id/granted/
    rejected，但因不在 SAFE_EXTRA_FIELDS 白名单内被**静默丢弃**——导致「配置错
    权限码被拒」无任何告警（静默失效）。本测试锁住该字段现已可观测。
    """
    record = logging.LogRecord(
        "app", logging.INFO, __file__, 1, "biz_admin provisioned", (), None)
    record.event = "startup.biz_admin_provisioned"
    record.role_id = 3
    record.tenant_id = 3
    record.count = 0
    record.outcome = "provisioned"
    # 非标量会被格式化器字符串化，故调用方传拼接字符串（见 main.py）
    record.rejected = "mcp.typo"
    payload = json.loads(JSONLogFormatter().format(record))
    assert payload["role_id"] == 3
    assert payload["tenant_id"] == 3
    assert payload["count"] == 0
    assert payload["outcome"] == "provisioned"
    assert payload["rejected"] == "mcp.typo"


def test_json_formatter_still_drops_arbitrary_extras():
    """红线守卫：白名单只增补具名字段，绝不能退化为「序列化任意 extra」。"""
    record = logging.LogRecord(
        "app", logging.INFO, __file__, 1, "biz_admin provisioned", (), None)
    record.event = "startup.biz_admin_provisioned"
    record.granted = ["project.read", "quote.write"]   # 明细仍不得外泄
    record.extra_requested = ["mcp.manage"]
    record.password = "hunter2"                        # 敏感键名一律不得外泄
    payload = json.loads(JSONLogFormatter().format(record))
    assert payload["event"] == "startup.biz_admin_provisioned"
    for forbidden in ("granted", "extra_requested", "password"):
        assert forbidden not in payload
    assert "hunter2" not in json.dumps(payload)


def test_context_filter_injects_request_and_trace_ids():
    tokens = bind_request_context("req-1", "trace-1")
    try:
        record = logging.LogRecord("service", logging.INFO, __file__, 1, "ok", (), None)
        assert RequestContextFilter().filter(record)
        payload = json.loads(JSONLogFormatter().format(record))
        assert payload["request_id"] == "req-1"
        assert payload["trace_id"] == "trace-1"
    finally:
        reset_request_context(tokens)


def test_message_redacts_common_secret_shapes():
    record = logging.LogRecord(
        "service", logging.ERROR, __file__, 1,
        "Authorization Bearer abc.def password=hunter2 api_key=sk-testsecret123", (), None)
    rendered = JSONLogFormatter().format(record)
    assert "abc.def" not in rendered
    assert "hunter2" not in rendered
    assert "sk-testsecret123" not in rendered
    assert "REDACTED" in rendered


def test_formatter_is_strict_json_and_redacts_cookie_and_credential():
    record = logging.LogRecord(
        "service", logging.INFO, __file__, 1,
        "cookie=session-value credential=credential-value", (), None)
    record.duration_ms = float("nan")
    rendered = JSONLogFormatter().format(record)
    payload = json.loads(rendered, parse_constant=lambda value: pytest.fail(value))
    assert payload["duration_ms"] == "non_finite"
    assert "session-value" not in rendered
    assert "credential-value" not in rendered
    assert payload["timestamp"].endswith("+00:00")


def test_id_normalization_accepts_safe_and_rejects_injection():
    assert normalize_id("client.req-1", "req") == "client.req-1"
    generated = normalize_id("bad\nforged-log", "req")
    assert generated.startswith("req_") and "\n" not in generated
    assert len(generated) == 36


def test_configuration_is_idempotent():
    root = logging.getLogger()
    previous_level = root.level
    before = [h for h in root.handlers if getattr(h, "_bid_structured", False)]
    configure_structured_logging("INFO")
    configure_structured_logging("DEBUG")
    after = [h for h in root.handlers if getattr(h, "_bid_structured", False)]
    assert len(after) == 1
    assert root.level == logging.DEBUG
    assert logging.getLogger("uvicorn.access").disabled is True
    if not before:
        root.removeHandler(after[0])
    root.setLevel(previous_level)


def test_invalid_log_level_falls_back_to_info():
    root = logging.getLogger()
    previous_level = root.level
    configure_structured_logging("not-a-level")
    assert root.level == logging.INFO
    root.setLevel(previous_level)


def test_configuration_removes_only_alembic_generic_console_handler():
    root = logging.getLogger()
    generic = logging.StreamHandler()
    generic.name = "console"
    generic.setFormatter(logging.Formatter(
        "%(levelname)-5.5s [%(name)s] %(message)s"))
    unrelated = logging.StreamHandler()
    root.addHandler(generic)
    root.addHandler(unrelated)
    try:
        configure_structured_logging("INFO")
        assert generic not in root.handlers
        assert unrelated in root.handlers
    finally:
        if generic in root.handlers:
            root.removeHandler(generic)
        root.removeHandler(unrelated)


def test_ai_service_inherits_http_trace_context_when_ids_are_omitted():
    captured = {}
    tokens = bind_request_context("http-request-1", "http-trace-1")
    try:
        service = object.__new__(AIService)
        service.is_available = lambda _capability: True
        service.generate = lambda _capability, **kwargs: captured.update(kwargs) or {}
        assert service.generate_with_fallback("available") == {}
        assert captured["request_id"] == "http-request-1"
        assert captured["trace_id"] == "http-trace-1"
    finally:
        reset_request_context(tokens)


def test_http_middleware_echoes_safe_ids_and_replaces_invalid_ids():
    app_main.app.dependency_overrides[get_db] = lambda: None
    try:
        client = TestClient(app_main.app)
        response = client.get("/api/auth/me", headers={
            "X-Request-ID": "client-request-7",
            "X-Trace-ID": "client-trace-7",
        })
        assert response.status_code == 401
        assert response.headers["X-Request-ID"] == "client-request-7"
        assert response.headers["X-Trace-ID"] == "client-trace-7"

        replaced = client.get("/api/auth/me", headers={
            "X-Request-ID": "bad id with spaces",
            "X-Trace-ID": "bad/id",
        })
        assert replaced.headers["X-Request-ID"].startswith("req_")
        assert replaced.headers["X-Trace-ID"].startswith("trace_")
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)


def test_http_middleware_generates_unique_ids_and_does_not_leak_context():
    app_main.app.dependency_overrides[get_db] = lambda: None
    try:
        client = TestClient(app_main.app)
        first = client.get("/api/auth/me")
        second = client.get("/api/auth/me")
        assert first.headers["X-Request-ID"].startswith("req_")
        assert first.headers["X-Trace-ID"].startswith("trace_")
        assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
        assert first.headers["X-Trace-ID"] != second.headers["X-Trace-ID"]
        assert current_request_id() == ""
        assert current_trace_id() == ""
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)


def test_http_middleware_resets_context_when_downstream_raises():
    request = Request({
        "type": "http", "method": "GET", "path": "/boom",
        "headers": [], "query_string": b"", "scheme": "http",
        "server": ("testserver", 80), "client": ("127.0.0.1", 1234),
    })

    async def fail(_request):
        raise RuntimeError("expected test failure")

    with pytest.raises(RuntimeError, match="expected test failure"):
        asyncio.run(app_main.request_trace_context(request, fail))
    assert current_request_id() == ""
    assert current_trace_id() == ""


def test_http_log_carries_context_without_query_or_cookie(caplog):
    app_main.app.dependency_overrides[get_db] = lambda: None
    try:
        client = TestClient(app_main.app)
        with caplog.at_level(logging.INFO, logger="app"):
            response = client.get(
                "/api/auth/me?token=must-not-enter-log",
                headers={
                    "X-Request-ID": "logged-request-1",
                    "X-Trace-ID": "logged-trace-1",
                    "Cookie": "session=must-not-enter-log",
                },
            )
        assert response.status_code == 401
        record = next(r for r in caplog.records
                      if getattr(r, "event", None) == "http.request")
        assert record.request_id == "logged-request-1"
        assert record.trace_id == "logged-trace-1"
        assert record.path == "/api/auth/me"
        app_messages = " ".join(
            r.getMessage() for r in caplog.records if r.name == "app")
        assert "must-not-enter-log" not in app_messages
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)


def test_cors_allows_and_exposes_trace_headers():
    client = TestClient(app_main.app)
    response = client.options("/api/health", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-request-id,x-trace-id",
    })
    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-request-id" in allowed and "x-trace-id" in allowed

    actual = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    exposed = actual.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed and "x-trace-id" in exposed
