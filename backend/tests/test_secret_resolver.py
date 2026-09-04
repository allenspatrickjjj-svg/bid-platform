"""TASK-005 Layer 2 测试 — SecretResolver（env 唯一实现，无网络无文件读取）。"""
from __future__ import annotations

import pytest

from ai.adapters.secrets import EnvSecretResolver
from ai.errors import SecretResolutionError


class TestEnvSecretResolver:

    def test_env_secret_resolve(self, monkeypatch):
        monkeypatch.setenv("TASK5_TEST_KEY", "sk-test-value-123")
        resolver = EnvSecretResolver()
        assert resolver.resolve("env:TASK5_TEST_KEY") == "sk-test-value-123"

    def test_missing_env_raises(self, monkeypatch):
        monkeypatch.delenv("TASK5_MISSING_KEY", raising=False)
        resolver = EnvSecretResolver()
        with pytest.raises(SecretResolutionError) as excinfo:
            resolver.resolve("env:TASK5_MISSING_KEY")
        err = excinfo.value
        assert err.error_code == "AI_SECRET_RESOLUTION_FAILED"
        assert "TASK5_MISSING_KEY" in str(err)

    def test_unsupported_vault_backend(self):
        resolver = EnvSecretResolver()
        with pytest.raises(SecretResolutionError) as excinfo:
            resolver.resolve("vault:secret/openai/key")
        assert "not implemented" in str(excinfo.value)

    def test_unsupported_file_backend(self):
        resolver = EnvSecretResolver()
        with pytest.raises(SecretResolutionError) as excinfo:
            resolver.resolve("file:/etc/keys/openai.key")
        assert "not implemented" in str(excinfo.value)

    def test_invalid_reference_format(self):
        resolver = EnvSecretResolver()
        # 明文 key（无前缀）必须被拒绝
        with pytest.raises(SecretResolutionError):
            resolver.resolve("sk-plaintext-key")
        # 空引用
        with pytest.raises(SecretResolutionError):
            resolver.resolve("")
        # 前缀后为空
        with pytest.raises(SecretResolutionError):
            resolver.resolve("env:")

    def test_secret_value_never_in_error_message(self, monkeypatch):
        monkeypatch.setenv("TASK5_HIDDEN_KEY", "sk-super-secret-value")
        resolver = EnvSecretResolver()
        with pytest.raises(SecretResolutionError) as excinfo:
            resolver.resolve("env:TASK5_OTHER_MISSING")
        assert "sk-super-secret-value" not in str(excinfo.value)
        assert "sk-super-secret-value" not in str(excinfo.value.metadata)
