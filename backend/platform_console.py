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

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from ai.config_loader import (
    effective_config_dir,
    load_all,
    load_models,
    load_providers,
    load_routing,
)
from config import get_settings

# 敏感键名（递归过滤 routing / 写入扫描时使用）。
# 注意：(?!_ref) 负向预查确保 **api_key_ref（密钥引用字段，允许）** 不被误判为敏感键。
SENSITIVE_KEY_PATTERN = re.compile(
    r"api[_-]?key(?!_ref)|secret|token|password|credential|authorization",
    re.IGNORECASE)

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


# =====================================================================
# 写入收口（Phase 13.3 收口）—— 仅 admin 经 REST 调用，密钥永不入库
# =====================================================================

#: 可写回的配置文件种类（与 settings.ai_<kind>_file 一一对应）
SAVEABLE_KINDS = ("providers", "models", "routing")


class SecretWriteRejected(PlatformConsoleError):
    """尝试把疑似明文密钥写入配置文件（违反「密钥永不入库」红线）。"""


# 明文密钥值启发式：高熵长串 / 已知前缀，作为纵深防御（键名已由
# SENSITIVE_KEY_PATTERN 拦截，这里再兜一层疑似值的写入）。
_LITERAL_SECRET_VALUE = re.compile(
    r"^(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{20,}"
    r"|ghp_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{20,}"
    r"|[A-Za-z0-9+/=_-]{48,})$"
)


def _scan_for_secrets(obj: Any, path: str = "$") -> None:
    """递归扫描写入负载，拒绝任何疑似密钥的键或值（密钥永不入库）。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if SENSITIVE_KEY_PATTERN.search(str(key)):
                raise SecretWriteRejected(
                    f"拒绝写入疑似密钥字段 '{key}'（密钥永不入库，只接受 "
                    f"api_key_ref='env:VAR_NAME' 引用）"
                )
            _scan_for_secrets(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            _scan_for_secrets(value, f"{path}[{idx}]")
    elif isinstance(obj, str):
        if _LITERAL_SECRET_VALUE.match(obj):
            raise SecretWriteRejected(
                f"拒绝写入疑似明文密钥值（位置 {path}）；请改用 "
                f"api_key_ref='env:VAR_NAME' 引用"
            )


def _resolve_save_target(kind: str, config_dir: Path) -> Path:
    """把 kind 解析为受控配置文件路径；路径逃逸一律拒绝。"""
    settings = get_settings()
    filename = getattr(settings, f"ai_{kind}_file")
    target = (config_dir / filename).resolve()
    # 防范 ../ 逃逸：目标文件父目录必须等于配置目录
    if target.parent != config_dir.resolve():
        raise PlatformConsoleError(f"配置路径逃逸被拒绝: {filename}")
    return target


def _validate_payload(kind: str, candidate: Path) -> None:
    """用与运行时完全一致的装配逻辑校验候选文件（Schema + 实体规则）。"""
    try:
        if kind == "providers":
            load_providers(candidate)
        elif kind == "models":
            load_models(candidate)
        else:
            load_routing(candidate)
    except Exception as exc:  # 配置非法属部署问题，如实上报而非落盘
        raise PlatformConsoleError(f"配置校验失败: {exc}") from exc


def save_ai_config(
    kind: str,
    payload: Any,
    *,
    config_dir: Optional[str] = None,
    apply_to_runtime: bool = True,
) -> dict:
    """把 AI 平台配置写回磁盘（merge-by-id + atomic + Schema 校验 + 密钥红线 + 热重载）。

    写入语义为**合并**而非整文件覆盖，避免 UI 因只下发「可见字段」而误删
    metadata / auth / limits 等未展示字段：

    - ``providers`` / ``models``：``payload`` 形如
      ``{"providers": [{"id": "<id>", "enabled": true, "api_key_ref": "env:X"}]}``，
      按 ``id`` 合并进既有文件，未提供的字段原样保留；
    - ``routing``：``payload`` 为顶层键的部分字典，合并进既有 routing。

    其他安全约束：
    - 写入前递归扫描负载，拒绝任何疑似明文密钥（键名 + 值），
      **只允许** ``api_key_ref`` 这类引用字符串；
    - 落盘前用与运行时一致的 ``load_*`` 做 Schema + 实体校验，非法一律拒绝；
    - 原子写：写临时文件 → 校验 → ``os.replace``；
    - ``apply_to_runtime=True`` 时重置进程内 AI 服务单例，使改动即时生效
      （仅当 ``config_dir`` 为真实生效目录时才有意义；测试传 ``False``）。
    """
    if kind not in SAVEABLE_KINDS:
        raise PlatformConsoleError(f"未知配置种类: {kind}")

    resolved_dir = Path(config_dir).resolve() if config_dir else effective_config_dir()
    target = _resolve_save_target(kind, resolved_dir)

    # 密钥红线：任何疑似明文密钥一律拒绝（先扫后写）
    _scan_for_secrets(payload)

    # 读入既有文件，做合并（保护未下发的字段）
    existing = (
        json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    )

    if kind in ("providers", "models"):
        incoming_list = payload.get(kind)
        if not isinstance(incoming_list, list):
            raise PlatformConsoleError(f"{kind} 负载必须是数组")
        existing_list = existing.get(kind, [])
        known_ids = {e.get("id") for e in existing_list}
        for upd in incoming_list:
            uid = upd.get("id")
            if uid not in known_ids:
                raise PlatformConsoleError(f"未知 {kind} id: {uid}")
        merged = []
        for e in existing_list:
            match = next(
                (u for u in incoming_list if u.get("id") == e.get("id")), None
            )
            if match:
                e = dict(e)
                for key, value in match.items():
                    if key != "id":  # id 只作匹配键，不覆盖
                        e[key] = value
            merged.append(e)
        candidate = {kind: merged}
    else:  # routing：按顶层键合并
        if not isinstance(payload, dict):
            raise PlatformConsoleError("routing 负载必须是对象")
        candidate = dict(existing)
        for key, value in payload.items():
            candidate[key] = value

    # 原子写 + 落盘前校验
    tmp = target.with_name(f".{target.name}.write.{os.getpid()}.tmp")
    try:
        tmp.write_text(
            json.dumps(candidate, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        _validate_payload(kind, tmp)  # 非法 → 抛 PlatformConsoleError
        os.replace(tmp, target)  # 原子替换
    finally:
        tmp.unlink(missing_ok=True)

    if apply_to_runtime:
        from ai.service import reset_service

        reset_service()  # 下次 get_service() 从更新后的文件重建注册表

    return ai_platform_snapshot(config_dir=str(resolved_dir))
