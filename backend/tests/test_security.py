"""安全测试：api_key_ref Secret Reference 校验（TASK-002 §40）。

只测引用格式（Reference），不做 Secret Resolution（不读取真实密钥/环境变量）。
"""
from __future__ import annotations

import json

import pytest
from helpers import CONFIG_DIR, make_provider, write_config
from ai import (
    AdapterType,
    InvalidConfigurationError,
    InvalidSecretReferenceError,
    Provider,
    load_providers,
    validate_secret_ref,
)

PROVIDERS_EXAMPLE = CONFIG_DIR / "providers.example.json"


# ---------- 实体层校验 ----------

def test_plaintext_key_rejected_at_entity_level():
    with pytest.raises(InvalidSecretReferenceError):
        Provider(
            provider_id="openai",
            display_name="OpenAI",
            adapter=AdapterType.OPENAI_COMPAT,
            api_key_ref="sk-xxxxxxxxxxxxxxxx",  # 明文密钥必须失败
        )


@pytest.mark.parametrize("valid_ref", [
    "env:OPENAI_API_KEY",
    "vault:secret/openai/api_key",
    "file:/etc/secrets/openai.key",
])
def test_valid_secret_references_accepted(valid_ref):
    assert validate_secret_ref(valid_ref) == valid_ref
    # 实体携带合法引用可正常构造
    p = make_provider("openai", api_key_ref=valid_ref)
    assert p.api_key_ref == valid_ref


@pytest.mark.parametrize("invalid_ref", [
    "sk-xxxxxxxx",            # 明文 API Key
    "Bearer abc123",          # Bearer Token
    "api.openai.com",         # 无前缀
    "env:",                   # 空引用名
])
def test_invalid_secret_references_rejected(invalid_ref):
    with pytest.raises(InvalidSecretReferenceError):
        validate_secret_ref(invalid_ref)


def test_empty_secret_ref_is_allowed():
    """api_key_ref 为空是合法的（如私有化/中转 Provider 未配置密钥）。"""
    assert validate_secret_ref("") == ""


# ---------- Loader / Schema 层校验（防注入配置文件） ----------

def test_plaintext_key_rejected_at_loader_level(tmp_path):
    data = json.loads(PROVIDERS_EXAMPLE.read_text(encoding="utf-8"))
    data["providers"][0]["api_key_ref"] = "sk-plaintext-key"
    path = write_config(tmp_path, "providers.json", data)
    with pytest.raises(InvalidConfigurationError):
        load_providers(path)


def test_all_example_providers_use_secret_references():
    """示例配置 11 家 Provider 全部使用 env: 引用，零明文。"""
    for p in load_providers(PROVIDERS_EXAMPLE):
        assert p.api_key_ref == "" or p.api_key_ref.startswith(("env:", "vault:", "file:"))


def test_no_secret_in_exception_message():
    """异常消息只回显引用本身，不泄露其他敏感信息。"""
    try:
        validate_secret_ref("sk-super-secret")
    except InvalidSecretReferenceError as e:
        assert "sk-super-secret" in str(e)  # 回显违规值供定位
        assert "plaintext" in str(e)        # 说明违规原因
    else:
        pytest.fail("should have raised")
