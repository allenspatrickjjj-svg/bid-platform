"""AI_PROVIDER_AUTHORING_01 — 地址校验与密钥掩码。"""
from __future__ import annotations

import ai_authoring as svc


def test_metadata_ip_blocked(monkeypatch):
    ok, why = svc.validate_base_url("http://169.254.169.254/latest")
    assert not ok and "元数据" in why


def test_https_public_allowed(monkeypatch):
    # 不依赖真实 DNS：直接让解析返回公网地址
    monkeypatch.setattr(svc.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    ok, why = svc.validate_base_url("https://api.example.com/v1")
    assert ok, why


def test_http_private_blocked_by_default(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_PROVIDER", raising=False)
    ok, why = svc.validate_base_url("http://127.0.0.1:8000")
    assert not ok and ("http" in why or "内网" in why)


def test_private_allowed_in_isolated_mode(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_PROVIDER", "1")
    monkeypatch.setattr(svc.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 0))])
    ok, why = svc.validate_base_url("http://127.0.0.1:56195")
    assert ok, why


def test_bad_scheme_rejected():
    ok, _ = svc.validate_base_url("file:///etc/passwd")
    assert not ok


def test_key_roundtrip_and_mask(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret")
    enc = svc.encrypt_key("sk-abcdef123456")
    assert enc != "sk-abcdef123456"
    assert svc.decrypt_key(enc) == "sk-abcdef123456"
    masked = svc.mask_key(enc)
    assert "abcdef" not in masked
    assert masked.endswith("3456")


def test_mask_empty_key():
    assert svc.mask_key("") == "（未配置）"
