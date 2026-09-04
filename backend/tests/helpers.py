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

from ai.entities import (  # noqa: E402
    AdapterType,
    AIRequest,
    AIResponse,
    AIMessage,
    Model,
    Provider,
    RequestContext,
    Usage,
)
from ai.gateway import AdapterRegistry, DefaultAIGateway  # noqa: E402
from ai.model_registry import ModelRegistry  # noqa: E402
from ai.provider_registry import ProviderRegistry  # noqa: E402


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


# =====================================================================
# Gateway 测试基建（TASK-003，仅测试代码，禁止进入生产 Runtime）
# =====================================================================

class FakeProviderAdapter:
    """测试专用 Fake Adapter：证明 Gateway → ProviderAdapter 边界可跑通。

    返回的 usage 为显式测试数据（input=10/output=20/total=30），
    生产 Gateway 不得伪造真实 usage。
    """

    def __init__(self, content: str = "fake-model-response",
                 fail_with: Exception | None = None,
                 response: AIResponse | None = None):
        self.calls: list[dict] = []
        self.content = content
        self.fail_with = fail_with
        self._response = response

    def generate(self, request: AIRequest, context: RequestContext,
                 provider: Provider, model: Model) -> AIResponse:
        self.calls.append({
            "request": request,
            "context": context,
            "provider": provider,
            "model": model,
        })
        if self.fail_with is not None:
            raise self.fail_with
        if self._response is not None:
            return self._response
        return AIResponse(
            content=self.content,
            finish_reason="stop",
            usage=Usage(input_tokens=10, output_tokens=20, total_tokens=30),
            metadata={"origin": "fake-adapter-test-data"},
        )


class GatewayFixture:
    """已装配的 Gateway 测试环境（默认 1 Provider + 1 Model + Fake Adapter）。"""

    def __init__(self, provider_overrides: dict | None = None,
                 model_overrides: dict | None = None,
                 adapter: FakeProviderAdapter | None = None,
                 with_adapter: bool = True):
        self.providers = ProviderRegistry()
        self.models = ModelRegistry(self.providers)
        provider_kw = dict(
            adapter=AdapterType.OPENAI_COMPAT,
            enabled=True,
            capabilities=("chat", "json_mode", "vision"),
        )
        provider_kw.update(provider_overrides or {})
        self.providers.register(make_provider("testprov", **provider_kw))
        model_kw = dict(
            provider_id="testprov",
            enabled=True,
            capabilities=("chat", "json_mode", "vision"),
        )
        model_kw.update(model_overrides or {})
        self.models.register(make_model("test-model", **model_kw))
        self.adapters = AdapterRegistry()
        self.fake = adapter if adapter is not None else FakeProviderAdapter()
        if with_adapter:
            self.adapters.register(AdapterType.OPENAI_COMPAT, self.fake)
        self.gateway = DefaultAIGateway(self.providers, self.models, self.adapters)

    def request(self, **overrides) -> AIRequest:
        """构造指向 testprov/test-model 的合法请求。"""
        defaults = dict(
            provider_id="testprov",
            model_id="test-model",
            messages=(AIMessage(role="user", content="你好"),),
        )
        defaults.update(overrides)
        return AIRequest(**defaults)


def make_message(role: str = "user", content: str = "hello") -> AIMessage:
    return AIMessage(role=role, content=content)
