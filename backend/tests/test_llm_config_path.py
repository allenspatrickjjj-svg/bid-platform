"""V1.0-38 — llm_config.json 落盘路径解析与容器化提示。

背景（生产实测暴露的真实缺陷）：
用户在「AI 引擎设置」里填 WorkBuddyManager 本地 API（127.0.0.1:7864）
始终调不通。根因有两条：
1) 生产后端跑在 Docker 容器内，127.0.0.1 指向容器自身而非宿主机，
   必须用 host.docker.internal 访问宿主机服务；
2) 配置写入容器内 /app/llm_config.json，不在 /data 持久卷上，
   容器重建即丢失（用户"保存成功"后重启又回到未配置）。

本文件钉死修复行为：
- resolve_config_path 三级优先级（env > /data 持久卷 > backend 目录）；
- is_containerized 仅在配置落到 /data 时为真；
- 回环地址提示仅在容器化 + 回环 Base URL 时给出（不臆造提示）；
- 保存/读取往返：写到哪里、从哪里读；兼容 backend 目录旧文件。
"""
from __future__ import annotations

import json
import os

import pytest

import llm


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    """隔离 Settings 的 LLM_* 覆盖，确保测试只受被显子控制。"""
    class _FakeSettings:
        llm_base_url = ""
        llm_api_key = ""
        llm_model = ""
        llm_enabled = ""

    monkeypatch.setattr(llm, "get_settings", lambda: _FakeSettings())
    yield


def test_env_llm_config_path_wins(monkeypatch, tmp_path):
    """环境变量 LLM_CONFIG_PATH 优先级最高。"""
    target = str(tmp_path / "custom" / "llm_config.json")
    monkeypatch.setenv("LLM_CONFIG_PATH", target)
    assert llm.resolve_config_path() == target


def test_data_volume_preferred_when_writable(monkeypatch, tmp_path):
    """/data 存在且可写（容器持久卷）时，配置落到 /data/llm_config.json。"""
    monkeypatch.delenv("LLM_CONFIG_PATH", raising=False)
    real_isdir, real_access = os.path.isdir, os.access
    monkeypatch.setattr(os.path, "isdir", lambda p: True if p == "/data" else real_isdir(p))
    monkeypatch.setattr(os, "access", lambda p, m: True if p == "/data" else real_access(p, m))
    assert llm.resolve_config_path() == "/data/llm_config.json"
    assert llm.is_containerized() is True


def test_fallback_to_backend_dir_without_volume(monkeypatch):
    """无 env、无 /data（本地开发）时回退 backend 目录（与历史一致）。"""
    monkeypatch.delenv("LLM_CONFIG_PATH", raising=False)
    real_isdir = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: False if p == "/data" else real_isdir(p))
    assert llm.resolve_config_path() == llm._LEGACY_CONFIG_PATH
    assert llm.is_containerized() is False


def test_loopback_hint_only_when_containerized():
    """提示只在「容器化 + 回环地址」同时成立时给出，不臆造。"""
    monkeypatch_path = "/data/llm_config.json"
    original = llm.is_containerized
    llm.is_containerized = lambda: True
    try:
        assert "host.docker.internal" in llm._loopback_hint("http://127.0.0.1:7864/v1")
        assert "host.docker.internal" in llm._loopback_hint("http://localhost:7864/v1")
        assert llm._loopback_hint("https://api.deepseek.com/v1") == ""
        assert llm._loopback_hint("http://host.docker.internal:7864/v1") == ""
    finally:
        llm.is_containerized = original
    assert llm._loopback_hint("http://127.0.0.1:7864/v1") == ""


def test_public_config_exposes_container_flags(monkeypatch, tmp_path):
    """public_config 暴露 containerized 与 local_address_hint（前端提示依据）。"""
    monkeypatch.delenv("LLM_CONFIG_PATH", raising=False)
    real_isdir = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: False if p == "/data" else real_isdir(p))
    monkeypatch.setattr(llm, "_LEGACY_CONFIG_PATH", str(tmp_path / "none.json"))
    pub = llm.public_config()
    assert pub["containerized"] is False
    assert pub["local_address_hint"] == ""
    assert set(pub) >= {"provider", "base_url", "model", "enabled", "api_key_masked",
                        "configured", "presets", "containerized", "local_address_hint"}


def test_save_load_roundtrip_to_env_path(monkeypatch, tmp_path):
    """保存写到解析路径，load_config 从同一路径读回。"""
    target = tmp_path / "cfg" / "llm_config.json"
    monkeypatch.setenv("LLM_CONFIG_PATH", str(target))
    monkeypatch.setattr(llm, "_LEGACY_CONFIG_PATH", str(tmp_path / "legacy-none.json"))
    llm.save_config({"base_url": "http://host.docker.internal:7864/v1",
                     "api_key": "wbk_test_key_123456", "model": "cn:auto", "enabled": True})
    assert target.is_file()
    cfg = llm.load_config()
    assert cfg["base_url"] == "http://host.docker.internal:7864/v1"
    assert cfg["api_key"] == "wbk_test_key_123456"
    assert cfg["model"] == "cn:auto"
    assert cfg["enabled"] is True


def test_legacy_backend_file_still_read(monkeypatch, tmp_path):
    """兼容：解析路径不存在时仍读 backend 目录旧文件（容器内历史配置不丢）。"""
    legacy = tmp_path / "legacy" / "llm_config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"base_url": "http://127.0.0.1:1/v1", "model": "m1"}),
                      encoding="utf-8")
    monkeypatch.setenv("LLM_CONFIG_PATH", str(tmp_path / "new-none.json"))
    monkeypatch.setattr(llm, "_LEGACY_CONFIG_PATH", str(legacy))
    cfg = llm.load_config()
    assert cfg["base_url"] == "http://127.0.0.1:1/v1"
    assert cfg["model"] == "m1"


def test_save_creates_parent_dirs(monkeypatch, tmp_path):
    """解析路径的父目录不存在时自动创建（部署层可指向任意持久位置）。"""
    target = tmp_path / "deep" / "nested" / "llm_config.json"
    monkeypatch.setenv("LLM_CONFIG_PATH", str(target))
    monkeypatch.setattr(llm, "_LEGACY_CONFIG_PATH", str(tmp_path / "legacy-none.json"))
    llm.save_config({"model": "m"})
    assert target.is_file()


def test_resolved_path_overrides_legacy_when_both_exist(monkeypatch, tmp_path):
    """两份文件并存时，解析路径（新 canonical 位置）的值覆盖 backend 旧文件。"""
    legacy = tmp_path / "legacy" / "llm_config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"model": "old-model", "provider": "deepseek"}),
                      encoding="utf-8")
    fresh = tmp_path / "fresh" / "llm_config.json"
    fresh.parent.mkdir(parents=True)
    fresh.write_text(json.dumps({"model": "new-model"}), encoding="utf-8")
    monkeypatch.setenv("LLM_CONFIG_PATH", str(fresh))
    monkeypatch.setattr(llm, "_LEGACY_CONFIG_PATH", str(legacy))
    cfg = llm.load_config()
    assert cfg["model"] == "new-model"
    assert cfg["provider"] == "deepseek"  # 旧文件里独有的键仍被继承
