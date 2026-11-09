"""Config Loader 测试（TASK-002 §39 全部 8 项）+ 集成装配测试。"""
from __future__ import annotations

import json

import pytest
from helpers import CONFIG_DIR, write_config
from ai import (
    InvalidConfigurationError,
    load_all,
    load_models,
    load_providers,
    load_routing,
)

PROVIDERS_EXAMPLE = CONFIG_DIR / "providers.example.json"
MODELS_EXAMPLE = CONFIG_DIR / "models.example.json"
ROUTING_EXAMPLE = CONFIG_DIR / "routing.example.json"


def _mutated_example(source, mutate):
    data = json.loads(source.read_text(encoding="utf-8"))
    mutate(data)
    return data


# ---------- 1. Provider example 加载 ----------

def test_providers_example_loads():
    providers = load_providers(PROVIDERS_EXAMPLE)
    assert len(providers) == 12
    ids = {p.provider_id for p in providers}
    assert {"openai", "anthropic", "gemini", "doubao", "lingxi",
            "deepseek", "qwen", "zhipu", "kimi", "relay", "private",
            "starsea"} == ids
    # spot check：示例中 enabled 的 Provider（deepseek + starsea）
    enabled = sorted(p.provider_id for p in providers if p.enabled)
    assert enabled == ["deepseek", "starsea"]
    # metadata 收纳扩展字段
    deepseek = next(p for p in providers if p.provider_id == "deepseek")
    assert "limits" in deepseek.metadata and "pricing" in deepseek.metadata
    # starsea：OpenAI 兼容中转站，密钥经 env 引用（不含值）
    starsea = next(p for p in providers if p.provider_id == "starsea")
    assert starsea.base_url == "https://starseaapi.com/v1"
    assert starsea.api_key_ref == "env:STARSEA_API_KEY"


# ---------- 2. Model example 加载 ----------

def test_models_example_loads():
    models = load_models(MODELS_EXAMPLE)
    assert len(models) == 14
    m = next(m for m in models if m.model_id == "deepseek-chat")
    assert m.provider_id == "deepseek"
    assert m.context_window == 65536
    assert m.full_id == "deepseek/deepseek-chat"
    # deepseek-v4.1-flash（starsea 中转，仅声明 chat+json_mode，不声明 long_context）
    nm = next(m for m in models if m.model_id == "deepseek-v4.1-flash")
    assert nm.provider_id == "starsea"
    assert nm.enabled is True
    assert set(nm.capabilities) == {"chat", "json_mode"}
    assert "long_context" not in nm.capabilities
    assert nm.full_id == "starsea/deepseek-v4.1-flash"


# ---------- 3. 集成装配：load_all + 引用正确性 ----------

def test_load_all_assembles_registries_with_valid_references():
    providers, models, routing = load_all()
    assert len(providers) == 12
    assert len(models) == 14
    # 每个 Model 的 provider_id 都必须指向已注册 Provider（无孤儿）
    for m in models.list():
        assert m.provider_id in providers, f"orphan model {m.model_id}"
    # routing 配置已通过读取 + Schema 校验
    assert routing["default_execution_mode"] in ("internal_model", "external_ai")


def test_load_all_default_discovery():
    """默认路径发现 packages/config（无需显式传参）。"""
    providers, models, _ = load_all()
    assert len(providers) == 12 and len(models) == 14


# ---------- 4. 非法 provider_id 拒绝 ----------

def test_invalid_provider_id_rejected(tmp_path):
    data = _mutated_example(PROVIDERS_EXAMPLE,
                            lambda d: d["providers"][0].update(id="BAD ID"))
    path = write_config(tmp_path, "providers.json", data)
    with pytest.raises(InvalidConfigurationError):
        load_providers(path)


# ---------- 5. 非法 api_key_ref 拒绝 ----------

def test_invalid_api_key_ref_rejected(tmp_path):
    data = _mutated_example(PROVIDERS_EXAMPLE,
                            lambda d: d["providers"][0].update(api_key_ref="sk-plaintext-key"))
    path = write_config(tmp_path, "providers.json", data)
    with pytest.raises(InvalidConfigurationError):
        load_providers(path)


# ---------- 6. 重复 Provider ID 拒绝 ----------

def test_duplicate_provider_id_rejected(tmp_path):
    def mutate(d):
        d["providers"][1]["id"] = d["providers"][0]["id"]
    path = write_config(tmp_path, "providers.json", _mutated_example(PROVIDERS_EXAMPLE, mutate))
    with pytest.raises(InvalidConfigurationError, match="duplicate provider id"):
        load_providers(path)


# ---------- 7. 重复 Model ID 拒绝 ----------

def test_duplicate_model_id_rejected(tmp_path):
    def mutate(d):
        d["models"][1]["id"] = d["models"][0]["id"]
        d["models"][1]["provider_id"] = d["models"][0]["provider_id"]
    path = write_config(tmp_path, "models.json", _mutated_example(MODELS_EXAMPLE, mutate))
    with pytest.raises(InvalidConfigurationError, match="duplicate model id"):
        load_models(path)


# ---------- 7a. Model metadata / overrides 合并 ----------

def test_model_metadata_loaded_and_overrides_have_priority(tmp_path):
    def mutate(d):
        model = d["models"][0]
        model["metadata"] = {
            "upstream_model_id": "metadata-upstream",
            "source": "metadata",
            "shared": "metadata-value",
        }
        model["overrides"] = {
            "upstream_model_id": "override-upstream",
            "shared": "override-value",
        }
    path = write_config(
        tmp_path, "models.json",
        _mutated_example(MODELS_EXAMPLE, mutate),
    )
    models = load_models(path)
    model = models[0]
    assert model.metadata["upstream_model_id"] == "override-upstream"
    assert model.metadata["source"] == "metadata"
    assert model.metadata["shared"] == "override-value"


def test_model_metadata_without_overrides_is_loaded(tmp_path):
    def mutate(d):
        d["models"][0]["metadata"] = {
            "upstream_model_id": "provider:upstream-model",
        }
        d["models"][0].pop("overrides", None)
    path = write_config(
        tmp_path, "models.json",
        _mutated_example(MODELS_EXAMPLE, mutate),
    )
    models = load_models(path)
    assert models[0].metadata["upstream_model_id"] == "provider:upstream-model"


# ---------- 8. Routing example 加载 + 基础校验 ----------

def test_routing_example_loads_and_validates():
    routing = load_routing(ROUTING_EXAMPLE)
    assert routing["default_strategy"] == "balanced"
    assert routing["default_execution_mode"] == "internal_model"
    # MCP 安全边界：示例配置 task_scope 双开关恒为 false
    ext = routing["execution"]["external_ai"]
    assert ext["task_scope"]["allow_database_access"] is False
    assert ext["task_scope"]["allow_sql"] is False
    assert ext["enabled"] is False  # 外部执行 runtime 未实现，配置关闭


def test_routing_invalid_execution_mode_rejected(tmp_path):
    data = _mutated_example(ROUTING_EXAMPLE,
                            lambda d: d.update(default_execution_mode="magic"))
    path = write_config(tmp_path, "routing.json", data)
    with pytest.raises(InvalidConfigurationError):
        load_routing(path)


# ---------- 13. 配置目录解析（V1.0-18 容器布局修复） ----------

def test_find_config_dir_container_layout(tmp_path):
    """模拟容器布局：backend 拷到 /app，packages 在 /app/packages。

    旧写法固定 parents[2] 会解析到 <sim>/packages/config（不存在）→
    镜像内 AI Provider/Model 装配失败。修复后应命中 <sim>/app/packages/config。
    """
    from ai.config_loader import _find_config_dir

    app = tmp_path / "app"
    (app / "ai").mkdir(parents=True)
    fake_module = app / "ai" / "config_loader.py"
    fake_module.write_text("", encoding="utf-8")

    cfg = app / "packages" / "config"
    cfg.mkdir(parents=True)
    (cfg / "providers.example.json").write_text("[]", encoding="utf-8")

    resolved = _find_config_dir(fake_module.resolve())
    assert resolved == cfg.resolve()

    # 旧写法的解析结果必须确实不存在（证明缺陷真实存在）
    assert not (fake_module.resolve().parents[2] / "packages" / "config").is_dir()


def test_find_config_dir_repo_layout_unchanged():
    """仓库布局（backend/ai/...）解析结果不变：仍指向 <repo>/packages/config。"""
    from ai.config_loader import _default_config_dir

    resolved = _default_config_dir()
    assert resolved.is_dir()
    assert (resolved / "providers.example.json").is_file()


def test_default_config_dir_env_override(tmp_path, monkeypatch):
    """生产部署可用 BID_CONFIG_DIR 显式指定配置目录。"""
    from ai.config_loader import _default_config_dir

    cfg = tmp_path / "custom-config"
    cfg.mkdir()
    monkeypatch.setenv("BID_CONFIG_DIR", str(cfg))
    assert _default_config_dir() == cfg


# ---------- 13. 配置目录解析（V1.0-18 容器布局修复） ----------

def test_find_config_dir_container_layout(tmp_path):
    """模拟容器布局：backend 拷到 /app，packages 在 /app/packages。

    旧写法固定 parents[2] 会解析到 <sim>/packages/config（不存在）→
    镜像内 AI Provider/Model 装配失败。修复后应命中 <sim>/app/packages/config。
    """
    from ai.config_loader import _find_config_dir

    app = tmp_path / "app"
    (app / "ai").mkdir(parents=True)
    fake_module = app / "ai" / "config_loader.py"
    fake_module.write_text("", encoding="utf-8")

    cfg = app / "packages" / "config"
    cfg.mkdir(parents=True)
    (cfg / "providers.example.json").write_text("[]", encoding="utf-8")

    resolved = _find_config_dir(fake_module.resolve())
    assert resolved == cfg.resolve()

    # 旧写法的解析结果必须确实不存在（证明缺陷真实存在）
    assert not (fake_module.resolve().parents[2] / "packages" / "config").is_dir()


def test_find_config_dir_repo_layout_unchanged():
    """仓库布局（backend/ai/...）解析结果不变：仍指向 <repo>/packages/config。"""
    from ai.config_loader import _default_config_dir

    resolved = _default_config_dir()
    assert resolved.is_dir()
    assert (resolved / "providers.example.json").is_file()


def test_default_config_dir_env_override(tmp_path, monkeypatch):
    """生产部署可用 BID_CONFIG_DIR 显式指定配置目录。"""
    from ai.config_loader import _default_config_dir

    cfg = tmp_path / "custom-config"
    cfg.mkdir()
    monkeypatch.setenv("BID_CONFIG_DIR", str(cfg))
    assert _default_config_dir() == cfg
