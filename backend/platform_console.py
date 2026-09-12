"""Phase 13.3 — AI 平台配置台（只读快照）。

把 AI 分层装配的真实现状（Provider Registry / Model Registry / Routing /
Adapter 运行时）汇总成可展示的结构，供管理台如实呈现"当前平台到底装了什么"。

【安全红线】
- **密钥永不外泄**：只回报 ``api_key_ref`` 原文（形如 ``env:STARSEA_API_KEY``）
  与「该环境变量当前是否有值」的布尔状态，**绝不读取、绝不返回密钥值**；
- 路由配置递归过滤键名含 key / secret / token / password / credential 的项再返回；
- 本模块只读：不写配置、不改注册表、不发外部请求。
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

from ai.config_loader import effective_config_dir, load_all
from config import get_settings

# 敏感键名（递归过滤 routing 时使用）
SENSITIVE_KEY_PATTERN = re.compile(
    r"(api[_-]?key|secret|token|password|credential|authorization)", re.IGNORECASE)

SENSITIVE_PLACEHOLDER = "***redacted***"


class PlatformConsoleError(Exception):
    """管理台快照构建失败（如配置目录缺失 / 配置非法）。"""


def _secret_status(api_key_ref: str) -> dict[str, Any]:
    """解析密钥引用状态；**只回报引用名与是否已配置，不接触密钥值**。"""
    ref = (api_key_ref or "").strip()
    if not ref:
        return {"secret_ref": "", "secret_backend": "none", "secret_configured": False}
    if ref.startswith("env:"):
        name = ref[4:].strip()
        configured = bool(os.environ.get(name, "").strip())
        return {"secret_ref": ref, "secret_backend": "env",
                "secret_name": name, "secret_configured": configured}
    backend = ref.split(":", 1)[0] if ":" in ref else "unknown"
    # 非 env 后端（vault / file / ...）本进程无法判定，如实置 None 而非猜测
    return {"secret_ref": ref, "secret_backend": backend, "secret_configured": None}


def _sanitize(value: Any) -> Any:
    """递归过滤敏感键（纵深防御：路由配置理论上不含密钥，但绝不依赖假设）。"""
    if isinstance(value, dict):
        return {
            key: (SENSITIVE_PLACEHOLDER if SENSITIVE_KEY_PATTERN.search(str(key))
                  else _sanitize(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def ai_platform_snapshot(config_dir: Optional[str] = None) -> dict:
    """汇总 AI 平台装配现状（只读；密钥仅回报引用与配置状态）。"""
    settings = get_settings()
    resolved_dir = Path(config_dir) if config_dir else effective_config_dir()
    files = {
        "providers": settings.ai_providers_file,
        "models": settings.ai_models_file,
        "routing": settings.ai_routing_file,
    }

    try:
        providers, models, routing = load_all(
            config_dir=resolved_dir,
            providers_file=files["providers"],
            models_file=files["models"],
            routing_file=files["routing"],
        )
    except Exception as exc:  # 配置缺失/非法属部署问题，如实上报而非静默兜底
        raise PlatformConsoleError(f"AI 配置装配失败: {exc}") from exc

    provider_rows = []
    adapters: dict[str, int] = {}
    for provider in providers.list():
        adapter = getattr(provider.adapter, "value", str(provider.adapter))
        adapters[adapter] = adapters.get(adapter, 0) + 1
        provider_rows.append({
            "provider_id": provider.provider_id,
            "display_name": provider.display_name,
            "adapter": adapter,
            "base_url": provider.base_url,
            "enabled": bool(provider.enabled),
            "capabilities": list(provider.capabilities or ()),
            "model_count": len(models.find_by_provider(provider.provider_id)),
            **_secret_status(provider.api_key_ref),
        })

    model_rows = [{
        "model_id": model.model_id,
        "provider_id": model.provider_id,
        "display_name": model.display_name,
        "enabled": bool(model.enabled),
        "capabilities": list(model.capabilities or ()),
        "context_window": model.context_window,
        "max_output": model.max_output,
        "cost_tier": model.cost_tier,
        "quality_tier": model.quality_tier,
        "latency_tier": model.latency_tier,
        "input_cost": model.input_cost,
        "output_cost": model.output_cost,
        "tags": list(model.tags or ()),
    } for model in models.list()]

    enabled_providers = [row for row in provider_rows if row["enabled"]]
    enabled_models = [row for row in model_rows if row["enabled"]]
    unresolved_secrets = [
        row["provider_id"] for row in enabled_providers
        if row["secret_configured"] is False
    ]

    return {
        "config": {
            "config_dir": str(resolved_dir),
            "files": files,
            "env": settings.env,
        },
        "summary": {
            "providers_total": len(provider_rows),
            "providers_enabled": len(enabled_providers),
            "models_total": len(model_rows),
            "models_enabled": len(enabled_models),
            "adapters": dict(sorted(adapters.items())),
            "unresolved_secret_providers": unresolved_secrets,
        },
        "providers": provider_rows,
        "models": model_rows,
        "routing": _sanitize(routing),
        "notes": [
            "密钥永不外泄：仅回报 api_key_ref 与是否已配置，不读取密钥值。",
            "本页只读：不修改配置、不改注册表、不发外部请求。",
        ],
    }
