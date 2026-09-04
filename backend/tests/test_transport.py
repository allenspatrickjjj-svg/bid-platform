"""TASK-005 Layer 3 测试 — HttpTransport 边界（httpx.MockTransport，零真实网络）。"""
from __future__ import annotations

from contextlib import contextmanager

import httpx
import pytest

from ai.adapters.transport import HttpxTransport, TransportResponse
from ai.errors import AIRequestTimeoutError, TransportError


@contextmanager
def _mocked_client(handler):
    """临时把 httpx.Client 替换为使用 MockTransport 的构造（零真实网络）。"""
    original_client = httpx.Client

    def patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    httpx.Client = patched_client
    try:
        yield HttpxTransport()
    finally:
        httpx.Client = original_client


class TestHttpxTransport:

    def test_request_success_and_json_body(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True, "echo": "x"})

        with _mocked_client(handler) as transport:
            resp = transport.post(
                url="https://fake.example/v1/chat/completions",
                headers={"Content-Type": "application/json"},
                json_payload={"model": "m", "messages": []},
                timeout_seconds=5.0,
            )
        assert isinstance(resp, TransportResponse)
        assert resp.status_code == 200
        assert resp.json_body == {"ok": True, "echo": "x"}
        assert resp.text

    def test_headers_and_json_payload_delivered(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["auth"] = request.headers.get("Authorization")
            captured["content_type"] = request.headers.get("Content-Type")
            captured["payload"] = request.read()
            return httpx.Response(200, json={})

        with _mocked_client(handler) as transport:
            transport.post(
                url="https://fake.example/v1/chat/completions",
                headers={"Authorization": "Bearer sk-fake",
                         "Content-Type": "application/json"},
                json_payload={"model": "m", "temperature": 0.2},
                timeout_seconds=5.0,
            )
        assert captured["auth"] == "Bearer sk-fake"
        assert captured["content_type"] == "application/json"
        assert b'"model"' in captured["payload"]
        assert b'"temperature"' in captured["payload"]

    def test_timeout_propagation_to_client(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={})

        original_client = httpx.Client

        def patched_client(*args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            kwargs["transport"] = httpx.MockTransport(handler)
            return original_client(*args, **kwargs)

        httpx.Client = patched_client
        try:
            HttpxTransport().post(
                url="https://fake.example/v1/x",
                headers={}, json_payload={}, timeout_seconds=12.5,
            )
        finally:
            httpx.Client = original_client
        assert captured["timeout"] == 12.5

    def test_http_error_status_returned_not_raised(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"error": {"type": "rate_limited"}})

        with _mocked_client(handler) as transport:
            resp = transport.post(
                url="https://fake.example/v1/chat/completions",
                headers={}, json_payload={}, timeout_seconds=5.0,
            )
        assert resp.status_code == 429
        assert resp.json_body["error"]["type"] == "rate_limited"

    def test_timeout_exception_mapped(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("connection timed out to https://secret-url")

        with _mocked_client(handler) as transport:
            with pytest.raises(AIRequestTimeoutError) as excinfo:
                transport.post(
                    url="https://fake.example/v1/x",
                    headers={}, json_payload={}, timeout_seconds=1.0,
                )
        assert "timed out" in str(excinfo.value)
        # httpx 异常原文（含 URL）不得外泄
        assert "secret-url" not in str(excinfo.value)

    def test_network_error_mapped_without_details(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("cannot connect to https://secret-url with key")

        with _mocked_client(handler) as transport:
            with pytest.raises(TransportError) as excinfo:
                transport.post(
                    url="https://fake.example/v1/x",
                    headers={}, json_payload={}, timeout_seconds=1.0,
                )
        assert "ConnectError" in str(excinfo.value)
        assert "secret-url" not in str(excinfo.value)

    def test_non_json_body_yields_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json at all")

        with _mocked_client(handler) as transport:
            resp = transport.post(
                url="https://fake.example/v1/x",
                headers={}, json_payload={}, timeout_seconds=5.0,
            )
        assert resp.json_body is None
        assert resp.text == "not json at all"
