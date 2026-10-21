"""AI 平台配置：自定义 Provider 可新增 + 密钥红线 + 连通性探测诚实性。

回归背景（用户反馈「自定义 API + Key + 模型测试无法连接」）：
1. save_ai_config 只允许 merge 既有 id → 自定义/中转站 Provider **根本加不进去**（422）；
2. 明文密钥写入被 400 拒绝是对的，但缺少可操作的验证手段；
3. 原本的 POST /api/ai/test 测的是 legacy 单一配置，与多 Provider 无关。
本测试锁定：新增放开、红线不放松、探测不假称成功。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from platform_console import (
    PlatformConsoleError,
    SecretWriteRejected,
    probe_provider_connectivity,
    save_ai_config,
)


# ---------------------------------------------------------------------------
# 夹具：隔离的配置目录（复制仓库示例配置）
# ---------------------------------------------------------------------------
@pytest.fixture()
def cfg_dir(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[2] / "packages" / "config"
    for name in ("providers.example.json", "models.example.json",
                 "routing.example.json", "providers.json", "models.json",
                 "routing.json"):
        src = repo / name
        if src.exists():
            (tmp_path / name).write_text(src.read_text(encoding="utf-8"),
                                         encoding="utf-8")
    (tmp_path / "schema").mkdir(exist_ok=True)
    for s in (repo / "schema").glob("*.json"):
        (tmp_path / "schema" / s.name).write_text(s.read_text(encoding="utf-8"),
                                                  encoding="utf-8")
    monkeypatch.setenv("BID_CONFIG_DIR", str(tmp_path))
    return tmp_path


def _custom_provider(pid: str = "my_relay"):
    return {"providers": [{
        "id": pid,
        "display_name": "我的中转站",
        "adapter": "openai_compat",
        "enabled": True,
        "base_url": "https://relay.example.com/v1",
        "api_key_ref": "env:MY_RELAY_API_KEY",
        "capabilities": ["chat"],
    }]}


def test_custom_provider_can_be_added(cfg_dir, monkeypatch):
    """自定义 Provider（中转站/本地服务）必须能新增，而非被 422 拒绝。"""
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    snap = save_ai_config("providers", _custom_provider(), apply_to_runtime=False)
    ids = [p["provider_id"] for p in snap["providers"]]
    assert "my_relay" in ids


def test_plaintext_key_still_rejected(cfg_dir, monkeypatch):
    """红线不放松：明文密钥一律拒绝写入。"""
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    payload = _custom_provider()
    payload["providers"][0]["api_key"] = "sk-PLAINTEXT-1234567890"
    payload["providers"][0].pop("api_key_ref", None)
    with pytest.raises(SecretWriteRejected):
        save_ai_config("providers", payload, apply_to_runtime=False)


def test_probe_unknown_provider_is_honest(cfg_dir, monkeypatch):
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    r = probe_provider_connectivity(provider_id="does_not_exist")
    assert r["ok"] is False
    assert "未找到 Provider" in r["message"]


def test_probe_missing_secret_gives_actionable_guidance(cfg_dir, monkeypatch):
    """未解析到密钥时，必须告诉用户怎么配（而不是笼统「无法连接」）。"""
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    save_ai_config("providers", _custom_provider(), apply_to_runtime=False)
    monkeypatch.delenv("MY_RELAY_API_KEY", raising=False)
    r = probe_provider_connectivity(provider_id="my_relay")
    assert r["ok"] is False
    assert r["secret_source"] == "missing"
    assert "api_key_ref" in r["message"]


def test_probe_unreachable_host_reports_network_error(cfg_dir, monkeypatch):
    """探测不可达地址：ok=False 且说明是网络层失败（绝不假称成功）。"""
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    payload = _custom_provider()
    # 使用一个必然不可达的地址，避免任何真实外部依赖
    payload["providers"][0]["base_url"] = "http://127.0.0.1:1/v1"
    save_ai_config("providers", payload, apply_to_runtime=False)
    monkeypatch.setenv("MY_RELAY_API_KEY", "sk-test-only-not-real")
    r = probe_provider_connectivity(provider_id="my_relay", timeout=3.0)
    assert r["ok"] is False
    assert r["http_status"] is None
    assert "无法连接服务地址" in r["message"]


def test_probe_never_echoes_secret(cfg_dir, monkeypatch):
    """任何情况下探测结果都不得回显密钥。"""
    monkeypatch.setenv("AI_PROVIDERS_FILE", "providers.example.json")
    payload = _custom_provider()
    payload["providers"][0]["base_url"] = "http://127.0.0.1:1/v1"
    save_ai_config("providers", payload, apply_to_runtime=False)
    monkeypatch.setenv("MY_RELAY_API_KEY", "")
    secret = "sk-SHOULD-NEVER-APPEAR-1234567890"
    r = probe_provider_connectivity(provider_id="my_relay", api_key=secret,
                                    timeout=3.0)
    assert secret not in json.dumps(r, ensure_ascii=False)
    assert r["secret_source"] == "provided"
