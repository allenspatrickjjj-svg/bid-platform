"""pytest 共享配置：路径注入 + 测试工厂 + 临时配置写入助手。"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

# 让 `import ai` 与 `import helpers` 在任意目录执行 pytest 时都可用
BACKEND_DIR = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

REPO_ROOT = BACKEND_DIR.parent
CONFIG_DIR = REPO_ROOT / "packages" / "config"

from ai.entities import AdapterType, Model, Provider  # noqa: E402


def make_provider(provider_id: str = "deepseek", **overrides) -> Provider:
    """构造合法 Provider 的测试工厂。"""
    defaults = dict(
        provider_id=provider_id,
        display_name=overrides.pop("display_name", f"Provider {provider_id}"),
        adapter=AdapterType.OPENAI_COMPAT,
        base_url="https://api.example.com/v1",
        api_key_ref="env:TEST_API_KEY",
        enabled=True,
        capabilities=("chat", "json_mode"),
    )
    defaults.update(overrides)
    return Provider(**defaults)


def make_model(model_id: str = "test-model", provider_id: str = "deepseek", **overrides) -> Model:
    """构造合法 Model 的测试工厂。"""
    defaults = dict(
        model_id=model_id,
        provider_id=provider_id,
        display_name=overrides.pop("display_name", f"Model {model_id}"),
        enabled=True,
        capabilities=("chat", "json_mode"),
        context_window=32768,
    )
    defaults.update(overrides)
    return Model(**defaults)


def write_config(tmp_path: Path, filename: str, data) -> Path:
    """把配置 dict 写入临时目录（自动复制 schema/ 供 Loader 校验）。

    返回配置文件路径。Loader 约定 schema 与配置同级 schema/ 目录。
    """
    schema_src = CONFIG_DIR / "schema"
    schema_dst = tmp_path / "schema"
    if not schema_dst.exists():
        shutil.copytree(schema_src, schema_dst)
    path = tmp_path / filename
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path
