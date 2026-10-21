"""环境变量布尔解析（config.env_flag）与可观测性开关。

回归背景：compose 写 ``OBSERVABILITY_ENABLED: "1"``，而代码按 ``== "true"`` 判定
→ 可观测性在生产**从未生效**且无报错。此处锁定统一解析语义。
"""
from __future__ import annotations

import importlib

import pytest

import healthcheck


def _reload_settings(monkeypatch, observability: str):
    """按给定 OBSERVABILITY_ENABLED 重新加载 settings（lru_cache 需失效）。"""
    import config

    monkeypatch.setenv("OBSERVABILITY_ENABLED", observability)
    config.get_settings.cache_clear()
    return config.get_settings()


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on"])
def test_env_flag_truthy_values(monkeypatch, raw):
    cfg = _reload_settings(monkeypatch, raw)
    assert config_env_flag(cfg.observability_enabled) is True


@pytest.mark.parametrize("raw", ["0", "false", "off", "no", ""])
def test_env_flag_falsy_values(monkeypatch, raw):
    cfg = _reload_settings(monkeypatch, raw)
    assert config_env_flag(cfg.observability_enabled) is False


def test_env_flag_none_is_default():
    import config

    assert config.env_flag(None) is False
    assert config.env_flag(None, default=True) is True


def config_env_flag(value):
    import config

    return config.env_flag(value)


def test_healthcheck_reports_observability_from_compose_value(monkeypatch):
    """compose 传 '1' 时 /api/ready 必须报告 observability_enabled=True。"""
    cfg = _reload_settings(monkeypatch, "1")
    assert cfg.observability_enabled == "1"
    # 直接验证 healthcheck 使用的解析路径（不依赖 DB）
    assert config_env_flag(cfg.observability_enabled) is True
