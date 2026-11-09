"""Config Loader — 把 packages/config/*.json 转换为运行时对象。

职责边界（TASK-002）：
- 读取 providers / models / routing 配置文件；
- 按 packages/config/schema/ 的 JSON Schema 校验（Schema 是唯一契约来源）；
- 转换为 Provider / Model 实体并装载进 Registry（providers → models 顺序）；
- routing 仅做基础读取 + Schema 校验（路由执行属于后续 TASK）。

明确不做：
- Secret Resolution（只校验 api_key_ref 格式，不读取真实密钥）；
- 网络调用（完全离线）；
- 数据库 / Redis 持久化。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from jsonschema import Draft7Validator

from .entities import AdapterType, Model, Provider
from .errors import InvalidConfigurationError
from .model_registry import ModelRegistry

from config import get_settings
from .provider_registry import ProviderRegistry

# Schema 文件名（与 packages/config/schema/ 保持一致）
_SCHEMA_FILES = {
    "providers": "provider.schema.json",
    "models": "model.schema.json",
    "routing": "routing.schema.json",
}

# 允许的执行模式（routing 基础结构校验用，与 schema enum 一致）
_EXECUTION_MODES = {"internal_model", "external_ai"}


def _read_json(path: Union[str, Path]) -> Any:
    path = Path(path)
    if not path.is_file():
        raise InvalidConfigurationError(f"config file not found: {path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise InvalidConfigurationError(f"invalid JSON in {path.name}: {e}") from None


def _validate_with_schema(data: Any, schema_path: Path, label: str) -> None:
    """按 JSON Schema（draft-07）校验配置文件。"""
    if not schema_path.is_file():
        raise InvalidConfigurationError(f"schema file not found: {schema_path}")
    schema = _read_json(schema_path)
    validator = Draft7Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        first = errors[0]
        location = "/".join(str(p) for p in first.absolute_path) or "<root>"
        raise InvalidConfigurationError(
            f"{label}: schema validation failed at '{location}': {first.message}"
        )


def _schema_path_for(config_path: Path, schema_name: str) -> Path:
    """Schema 与配置文件同级 schema/ 目录（packages/config/schema/）。"""
    return config_path.parent / "schema" / schema_name


# ---------- Provider ----------

def load_providers(path: Union[str, Path]) -> List[Provider]:
    """读取并校验 providers 配置，返回 Provider 实体列表。

    Schema 校验（含 api_key_ref 格式）+ 实体级校验（ID 规则等）双重把关；
    文件内重复 ID 直接拒绝（禁止静默覆盖）。
    """
    path = Path(path)
    data = _read_json(path)
    _validate_with_schema(data, _schema_path_for(path, _SCHEMA_FILES["providers"]), path.name)

    if not isinstance(data, dict) or not isinstance(data.get("providers"), list):
        raise InvalidConfigurationError(f"{path.name}: 'providers' must be a list")

    providers: List[Provider] = []
    seen: set = set()
    for entry in data["providers"]:
        provider = Provider(
            provider_id=entry["id"],
            display_name=entry["display_name"],
            adapter=AdapterType.from_str(entry["adapter"]),
            base_url=entry.get("base_url", ""),
            api_key_ref=entry.get("api_key_ref", ""),
            enabled=bool(entry.get("enabled", False)),
            capabilities=tuple(entry.get("capabilities", [])),
            metadata={
                k: entry[k]
                for k in ("auth", "limits", "pricing", "health", "metadata")
                if k in entry
            },
        )
        if provider.provider_id in seen:
            raise InvalidConfigurationError(
                f"{path.name}: duplicate provider id {provider.provider_id!r}"
            )
        seen.add(provider.provider_id)
        providers.append(provider)
    return providers


# ---------- Model ----------

def load_models(path: Union[str, Path]) -> List[Model]:
    """读取并校验 models 配置，返回 Model 实体列表。

    引用完整性（Model.provider_id → 已注册 Provider）在
    register_models() / load_all() 装配时校验。
    """
    path = Path(path)
    data = _read_json(path)
    _validate_with_schema(data, _schema_path_for(path, _SCHEMA_FILES["models"]), path.name)

    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise InvalidConfigurationError(f"{path.name}: 'models' must be a list")

    models: List[Model] = []
    seen: set = set()
    for entry in data["models"]:
        model = Model(
            model_id=entry["id"],
            provider_id=entry["provider_id"],
            display_name=entry["display_name"],
            enabled=bool(entry.get("enabled", True)),
            capabilities=tuple(entry.get("capabilities", [])),
            context_window=entry.get("context_window"),
            max_output=entry.get("max_output"),
            cost_tier=entry.get("cost_tier"),
            quality_tier=entry.get("quality_tier"),
            latency_tier=entry.get("latency_tier"),
            tags=tuple(entry.get("tags", [])),
            metadata={
                **(entry.get("metadata", {}) or {}),
                **(entry.get("overrides", {}) or {}),
            },
        )
        if model.model_id in seen:
            raise InvalidConfigurationError(
                f"{path.name}: duplicate model id {model.model_id!r}"
            )
        seen.add(model.model_id)
        models.append(model)
    return models


# ---------- Routing（仅基础校验，不执行路由） ----------

def load_routing(path: Union[str, Path]) -> Dict[str, Any]:
    """读取并校验 routing 配置，返回原始配置字典。

    只做 Schema 校验 + 基础结构验证；
    模型路由 / fallback 执行 / external AI 执行属于后续 TASK。
    """
    path = Path(path)
    data = _read_json(path)
    _validate_with_schema(data, _schema_path_for(path, _SCHEMA_FILES["routing"]), path.name)

    mode = data.get("default_execution_mode")
    if mode is not None and mode not in _EXECUTION_MODES:
        raise InvalidConfigurationError(
            f"{path.name}: invalid default_execution_mode {mode!r}"
        )
    return data


# ---------- 装配 ----------

def register_providers(registry: ProviderRegistry, providers: List[Provider]) -> None:
    """按顺序注册 Provider（重复 ID 由 Registry 拒绝）。"""
    for provider in providers:
        registry.register(provider)


def register_models(registry: ModelRegistry, models: List[Model]) -> None:
    """按顺序注册 Model（引用不存在的 Provider 时由 Registry 拒绝）。"""
    for model in models:
        registry.register(model)


def _find_config_dir(start: Path) -> Path:
    """自 start 向上逐级查找 `packages/config`（可独立测试，便于覆盖容器布局）。"""
    for parent in start.parents:
        cand = parent / "packages" / "config"
        if cand.is_dir():
            return cand
    return start.parents[2] / "packages" / "config"


def _default_config_dir() -> Path:
    """定位 packages/config 目录。

    【V1.0-18】原实现固定用 `parents[2] / packages / config`，仅在
    `<repo>/backend/ai/config_loader.py` 布局下成立。容器镜像把 backend 拷到
    /app 后，parents[2] 变成 `/`，配置目录必然缺失 → AI Provider/Model 装配失败。

    解析顺序（保持默认布局行为不变，仅新增容器/自定义场景能力）：
      1. 环境变量 BID_CONFIG_DIR（生产部署显式指定）；
      2. 自本文件向上逐级查找 `packages/config`（兼容 /app/ai/... 布局）；
      3. 回退到原约定路径，让错误保持可预期。
    """
    # V1.0-37 — 集中配置：BID_CONFIG_DIR 由 Settings 提供
    env_dir = get_settings().bid_config_dir
    if env_dir:
        return Path(env_dir)
    here = Path(__file__).resolve()
    return _find_config_dir(here)


def load_all(
    config_dir: Optional[Union[str, Path]] = None,
    providers_file: str = "providers.example.json",
    models_file: str = "models.example.json",
    routing_file: str = "routing.example.json",
) -> Tuple[ProviderRegistry, ModelRegistry, Dict[str, Any]]:
    """完整装配：providers → Provider Registry → models → Model Registry → routing。

    加载顺序固定：必须先加载 Provider 再加载 Model（引用校验依赖）。
    返回 (provider_registry, model_registry, routing_config)。
    """
    if config_dir is None:
        # 默认：<repo>/packages/config（兼容容器内 /app 布局，见 _default_config_dir）
        config_dir = _default_config_dir()
    config_dir = Path(config_dir)

    provider_registry = ProviderRegistry()
    model_registry = ModelRegistry(provider_registry)

    register_providers(provider_registry, load_providers(config_dir / providers_file))
    register_models(model_registry, load_models(config_dir / models_file))
    routing_config = load_routing(config_dir / routing_file)

    return provider_registry, model_registry, routing_config


def effective_config_dir() -> Path:
    """公开的配置目录解析（Phase 13.3 管理台 / 部署诊断用）。

    与 ``load_all(config_dir=None)`` 的取值完全一致（BID_CONFIG_DIR →
    向上查找 packages/config → 约定回退），便于管理台如实展示"实际生效"的目录。
    """
    return _default_config_dir()
