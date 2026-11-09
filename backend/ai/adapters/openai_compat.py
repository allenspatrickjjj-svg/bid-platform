"""OpenAI-Compatible Adapter — Runtime 的第一个真实协议 Adapter（TASK-005）。

职责（Provider-specific 逻辑全部封装在本文件内）：
    AIRequest → OpenAI-compatible payload → HttpTransport
    → Provider response → 统一 AIResponse

边界规则：
- 只依据 Provider.adapter（openai_compat）分派，绝不按 provider_id 分派
  （deepseek / qwen / zhipu / kimi 等均可为 openai_compat）；
- 不访问 Registry（只处理传入的已解析 Provider / Model 对象）；
- Base URL 只来自 Provider.base_url（AIRequest 不允许指定 URL，防 SSRF）；
- Secret 只来自 SecretResolver（Authorization header 仅存在于 Transport 调用）；
- 不做自动 Retry、不做 Streaming、不计算成本（estimated_cost 恒 None）；
- 错误消息只含安全字段（provider_id / model_id / HTTP status / 安全错误码）。
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from ..entities import (
    AIRequest,
    AIResponse,
    AdapterType,
    Model,
    Provider,
    RequestContext,
    ToolCall,
    ToolChoiceFunction,
    ToolFunction,
    Usage,
)
from ..errors import (
    AdapterAuthenticationError,
    AdapterConfigurationError,
    AdapterRequestError,
    CapabilityNotSupportedError,
    ProviderResponseError,
    ProviderUnavailableError,
    RateLimitError,
)
from .secrets import SecretResolver
from .transport import HttpTransport, TransportResponse

#: finish_reason 标准化映射（未识别 → unknown，原始值保留在 metadata）
_FINISH_REASON_MAP = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_call",
    "function_call": "tool_call",
    "content_filter": "content_filter",
}

#: Adapter 默认超时（秒）——仅当 RequestContext 未携带生效 timeout 时兜底
ADAPTER_DEFAULT_TIMEOUT_SECONDS = 30.0

#: Provider-specific upstream model ID mapping; stricter than the global
#: internal MODEL_ID_PATTERN and intentionally allows a colon separator.
_UPSTREAM_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class OpenAICompatibleAdapter:
    """OpenAI-compatible /chat/completions 协议 Adapter。

    Stateless、Business Agnostic；可服务所有 adapter=openai_compat
    的 Provider（OpenAI / DeepSeek / Qwen / Zhipu / Kimi / vLLM 等），
    具体可用性取决于各 Provider 配置与真实协议兼容性。
    """

    adapter_type = AdapterType.OPENAI_COMPAT

    def __init__(
        self,
        transport: HttpTransport,
        secret_resolver: SecretResolver,
        default_timeout_seconds: float = ADAPTER_DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._transport = transport
        self._secrets = secret_resolver
        self._default_timeout = default_timeout_seconds

    # ---------- 主入口 ----------

    def generate(
        self,
        request: AIRequest,
        context: RequestContext,
        provider: Provider,
        model: Model,
    ) -> AIResponse:
        # 1) 第二层 capability 校验（Provider-specific）：
        #    json 响应格式要求模型声明 json_mode，不满足则不发请求
        if (
            request.response_format == "json"
            and "json_mode" not in model.capabilities
        ):
            raise CapabilityNotSupportedError(
                f"model {model.model_id!r} does not declare the "
                f"'json_mode' capability required by response_format='json'",
                request_id=context.request_id,
            )

        # 2) 配置校验：Base URL 只来自 Provider.base_url
        if not provider.base_url:
            raise AdapterConfigurationError(
                f"provider {provider.provider_id!r} has no base_url configured",
                request_id=context.request_id,
                metadata={"provider_id": provider.provider_id,
                          "adapter_type": self.adapter_type.value},
            )

        # 3) 请求映射（AIRequest → OpenAI-compatible payload）
        payload = self._build_payload(request, model)

        # 4) Secret 解析（只在此处发生；值不进入任何日志/响应/metadata）
        headers = {"Content-Type": "application/json"}
        if provider.api_key_ref:
            secret = self._secrets.resolve(provider.api_key_ref)
            headers["Authorization"] = f"Bearer {secret}"

        # 5) 超时：使用 Gateway 已规范化的 RequestContext 生效值
        timeout = context.timeout_seconds or self._default_timeout

        # 6) 传输（无自动 Retry：429/5xx 直接映射错误）
        url = provider.base_url.rstrip("/") + "/chat/completions"
        response = self._transport.post(
            url=url,
            headers=headers,
            json_payload=payload,
            timeout_seconds=float(timeout),
        )

        # 7) 响应映射（HTTP 错误 → 结构化错误；正常体 → AIResponse）
        self._raise_for_status(response, context, provider, model)
        return self._map_response(response, context, provider, model)

    # ---------- 请求映射 ----------

    def _build_payload(self, request: AIRequest, model: Model) -> Dict:
        """AIRequest → OpenAI-compatible payload；只发送实际存在的可选字段。"""
        messages = self._merge_system_prompt(request)
        # Upstream model ID mapping is provider-transport-only. Registry, Router,
        # Gateway, logs and AIResponse continue to use the schema-safe internal ID.
        upstream_model_id = model.metadata.get("upstream_model_id")
        if upstream_model_id is not None and (
                not isinstance(upstream_model_id, str)
                or not _UPSTREAM_MODEL_ID_PATTERN.match(upstream_model_id)):
            raise AdapterConfigurationError(
                "invalid upstream_model_id mapping",
                request_id=getattr(request.context, "request_id", None),
                metadata={"provider_id": request.provider_id,
                          "model_id": model.model_id,
                          "adapter_type": self.adapter_type.value},
            )
        payload: Dict = {
            "model": upstream_model_id or model.model_id,
            "messages": messages,
        }
        if request.tools:
            payload["tools"] = [tool.to_payload() for tool in request.tools]
        if request.tool_choice is not None:
            payload["tool_choice"] = (
                request.tool_choice.to_payload()
                if isinstance(request.tool_choice, ToolChoiceFunction)
                else request.tool_choice
            )
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _merge_system_prompt(request: AIRequest) -> List[Dict[str, str]]:
        """system_prompt 快捷字段与 messages 内 system 的明确合并策略。

        - 两者都有 → 合并为唯一一条 system message（system_prompt 在前），
          其余消息按原顺序跟随；
        - 只有 system_prompt → 作为首条 system message 前置；
        - 只有 messages → 原样传递（允许多条 system，由 Provider 语义决定）。
        """
        messages = [{"role": m.role, "content": m.content} for m in request.messages]
        system_messages = [m for m in messages if m["role"] == "system"]
        if request.system_prompt and system_messages:
            merged = "\n\n".join(
                [request.system_prompt] + [m["content"] for m in system_messages]
            )
            rest = [m for m in messages if m["role"] != "system"]
            return [{"role": "system", "content": merged}] + rest
        if request.system_prompt:
            return [{"role": "system", "content": request.system_prompt}] + messages
        return messages

    # ---------- 响应映射 ----------

    def _raise_for_status(
        self,
        response: TransportResponse,
        context: RequestContext,
        provider: Provider,
        model: Model,
    ) -> None:
        """HTTP 错误状态 → 结构化 Adapter 错误（消息不含响应原文/prompt）。"""
        status = response.status_code
        if 200 <= status < 300:
            return
        safe_code = self._safe_provider_error_code(response)
        detail = f"status={status}" + (f" code={safe_code}" if safe_code else "")
        metadata = {
            "provider_id": provider.provider_id,
            "model_id": model.model_id,
            "adapter_type": self.adapter_type.value,
            "http_status": status,
        }
        if safe_code:
            metadata["provider_error_code"] = safe_code
        if status in (401, 403):
            raise AdapterAuthenticationError(
                f"provider rejected credentials ({detail})",
                request_id=context.request_id, metadata=metadata,
            )
        if status == 429:
            raise RateLimitError(
                f"provider rate limit exceeded ({detail})",
                request_id=context.request_id, metadata=metadata,
            )
        if status >= 500:
            raise ProviderUnavailableError(
                f"provider server error ({detail})",
                request_id=context.request_id, metadata=metadata,
            )
        # 400 / 404 / 408 等其余 4xx
        raise AdapterRequestError(
            f"provider rejected the request ({detail})",
            request_id=context.request_id, metadata=metadata,
        )

    @staticmethod
    def _safe_provider_error_code(response: TransportResponse) -> Optional[str]:
        """提取安全的 Provider 错误码（仅 type/code 字段，截断 + 去控制字符）。

        绝不提取 error.message（可能回显 prompt 或包含其他敏感内容）。
        """
        body = response.json_body
        if not isinstance(body, dict):
            return None
        error = body.get("error")
        if not isinstance(error, dict):
            return None
        for key in ("type", "code"):
            value = error.get(key)
            if isinstance(value, (str, int)):
                cleaned = "".join(
                    ch for ch in str(value) if ch.isprintable()
                )[:100]
                if cleaned:
                    return cleaned
        return None

    def _map_response(
        self,
        response: TransportResponse,
        context: RequestContext,
        provider: Provider,
        model: Model,
    ) -> AIResponse:
        """Provider response → 统一 AIResponse（不伪造 usage / cost）。"""
        body = response.json_body
        if not isinstance(body, dict):
            raise ProviderResponseError(
                "provider response is not a JSON object",
                request_id=context.request_id,
                metadata=self._safe_meta(provider, model),
            )
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderResponseError(
                "provider response has no 'choices'",
                request_id=context.request_id,
                metadata=self._safe_meta(provider, model),
            )
        choice = choices[0]
        if not isinstance(choice, dict):
            raise ProviderResponseError(
                "provider response has an invalid choice",
                request_id=context.request_id,
                metadata=self._safe_meta(provider, model),
            )
        message = choice.get("message")
        if not isinstance(message, dict):
            raise ProviderResponseError(
                "provider response has no valid message",
                request_id=context.request_id,
                metadata=self._safe_meta(provider, model),
            )
        content = message.get("content")
        raw_tool_calls = message.get("tool_calls")
        if content is None and raw_tool_calls:
            content = ""
        if not isinstance(content, str):
            raise ProviderResponseError(
                "provider response has no text content",
                request_id=context.request_id,
                metadata=self._safe_meta(provider, model),
            )

        tool_calls: List[ToolCall] = []
        if raw_tool_calls:
            if not isinstance(raw_tool_calls, list):
                raise ProviderResponseError(
                    "provider returned malformed tool_calls",
                    request_id=context.request_id,
                    metadata=self._safe_meta(provider, model),
                )
            for raw_call in raw_tool_calls:
                if not isinstance(raw_call, dict):
                    raise ProviderResponseError(
                        "provider returned malformed tool_calls",
                        request_id=context.request_id,
                        metadata=self._safe_meta(provider, model),
                    )
                function = raw_call.get("function")
                if not isinstance(function, dict):
                    raise ProviderResponseError(
                        "provider returned malformed tool call function",
                        request_id=context.request_id,
                        metadata=self._safe_meta(provider, model),
                    )
                arguments = function.get("arguments")
                if not isinstance(arguments, str):
                    raise ProviderResponseError(
                        "provider returned malformed tool call arguments",
                        request_id=context.request_id,
                        metadata=self._safe_meta(provider, model),
                    )
                try:
                    parsed_arguments = json.loads(arguments)
                except json.JSONDecodeError as exc:
                    raise ProviderResponseError(
                        "provider returned malformed tool call arguments",
                        request_id=context.request_id,
                        metadata=self._safe_meta(provider, model),
                    ) from exc
                tool_calls.append(ToolCall(
                    id=raw_call.get("id"),
                    name=function.get("name"),
                    arguments=parsed_arguments,
                ))

        raw_finish = choice.get("finish_reason")
        raw_finish_str = raw_finish if isinstance(raw_finish, str) else "unknown"
        finish_reason = _FINISH_REASON_MAP.get(raw_finish_str, "unknown")

        metadata: Dict = {
            "provider_id": provider.provider_id,
            "model_id": model.model_id,
            "adapter_type": self.adapter_type.value,
            "provider_finish_reason": raw_finish_str,
        }

        usage = None
        raw_usage = body.get("usage")
        if isinstance(raw_usage, dict):
            usage = Usage(
                input_tokens=raw_usage.get("prompt_tokens"),
                output_tokens=raw_usage.get("completion_tokens"),
                total_tokens=raw_usage.get("total_tokens"),
            )
            extra = {
                k: v for k, v in raw_usage.items()
                if k not in ("prompt_tokens", "completion_tokens", "total_tokens")
            }
            if extra:
                metadata["provider_usage_extra"] = extra

        return AIResponse(
            content=content,
            request_id=context.request_id,
            provider_id=provider.provider_id,
            model_id=model.model_id,
            finish_reason=finish_reason,
            usage=usage,
            estimated_cost=None,  # 成本系统属后续 TASK，不自动计算
            trace_id=context.trace_id,
            metadata=metadata,
            tool_calls=tuple(tool_calls),
        )

    @staticmethod
    def _safe_meta(provider: Provider, model: Model) -> Dict:
        return {
            "provider_id": provider.provider_id,
            "model_id": model.model_id,
            "adapter_type": AdapterType.OPENAI_COMPAT.value,
        }
