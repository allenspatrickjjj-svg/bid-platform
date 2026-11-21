"""04C — Service 契约回归：execution_metadata 兼容与回填。"""
from __future__ import annotations
import uuid

import pytest

import llm
from ai import service as svc_mod
from ai.service import AIService


def _svc():
    return svc_mod.get_service()


def test_legacy_call_without_metadata_still_works(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: False)
    meta = {}
    out = s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u",
                                   max_tokens=10, legacy_chat_json=lambda *a, **k: {"content": "x"},
                                   request_id="r1")
    assert out == {"content": "x"}      # 旧调用（不传 metadata）行为不变


def test_metadata_filled_with_provider_and_model(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: False)
    meta = {}
    s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u", max_tokens=10,
                             legacy_chat_json=lambda *a, **k: {"content": "x"},
                             request_id="r2", execution_metadata=meta)
    assert meta.get("provider_id")
    assert meta.get("model")


def test_platform_result_metadata_used(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: True)
    monkeypatch.setattr(s, "generate", lambda *a, **k: {"content": "x", "provider_id": "p1",
                                                        "model": "m1", "finish_reason": "stop"})
    meta = {}
    s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u",
                             request_id="r3", execution_metadata=meta)
    assert meta["provider_id"] == "p1" and meta["model"] == "m1"
    assert meta["finish_reason"] == "stop"


def test_no_token_guessing(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: False)
    meta = {}
    s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u", max_tokens=10,
                             legacy_chat_json=lambda *a, **k: {"content": "x"},
                             request_id="r4", execution_metadata=meta)
    assert "input_tokens" not in meta and "output_tokens" not in meta


def test_failure_does_not_pollute_metadata(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: False)

    def boom(*a, **k):
        raise RuntimeError("provider down")
    meta = {}
    with pytest.raises(Exception):
        s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u",
                                 max_tokens=10, legacy_chat_json=boom,
                                 request_id="r5", execution_metadata=meta)
    assert "input_tokens" not in meta


def test_error_message_does_not_leak_secret(monkeypatch):
    s = _svc()
    monkeypatch.setattr(s, "is_available", lambda cap: False)

    def leaky(*a, **k):
        raise RuntimeError("Authorization: Bearer sk-04c-secret-value")
    with pytest.raises(Exception) as ei:
        s.generate_with_fallback("module_rewrite", system_prompt="s", user_prompt="u",
                                 max_tokens=10, legacy_chat_json=leaky, request_id="r6")
    assert "sk-04c-secret-value" not in str(ei.value)
