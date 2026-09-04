"""HTTP Transport 边界 — Provider Adapter Runtime 唯一网络出口（TASK-005）。

职责：把「发一个 JSON POST」抽象为可替换的 Transport 协议，
Adapter 不允许在业务代码中直接调用 httpx.post。

安全规则：
- Authorization header 只存在于 Transport 内部，不进入
  AIRequest / AIResponse / RoutingDecision / metadata / 日志；
- 异常消息不携带 URL / headers / payload（httpx 异常原文可能含全部三者）；
- timeout 由调用方（Adapter Runtime）显式传入。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Protocol

import httpx

from ..errors import AIRequestTimeoutError, TransportError


@dataclass(frozen=True)
class TransportResponse:
    """统一传输响应（状态码 + 文本 + 尽力解析的 JSON 体）。"""

    status_code: int
    text: str = ""
    json_body: Optional[Dict[str, Any]] = None


class HttpTransport(Protocol):
    """HTTP 传输协议（可替换；测试注入 Fake 实现，禁止真实网络）。"""

    def post(
        self,
        url: str,
        headers: Dict[str, str],
        json_payload: Dict[str, Any],
        timeout_seconds: float,
    ) -> TransportResponse:
        ...  # pragma: no cover


class HttpxTransport:
    """基于 httpx 的生产 Transport 实现（同步；与 TASK-003 同步协议一致）。

    - 每次调用独立 Client（Stateless，无共享连接池生命周期）；
    - 不含业务依赖、不依赖 FastAPI；
    - httpx 异常统一映射为结构化错误，异常原文不外泄
      （httpx.TimeoutException → AIRequestTimeoutError，其余 → TransportError）。
    """

    def post(
        self,
        url: str,
        headers: Dict[str, str],
        json_payload: Dict[str, Any],
        timeout_seconds: float,
    ) -> TransportResponse:
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                response = client.post(url, headers=headers, json=json_payload)
        except httpx.TimeoutException:
            # 超时：只报「发生了超时」，不带 URL / headers
            raise AIRequestTimeoutError(
                "upstream provider request timed out"
            ) from None
        except httpx.HTTPError as exc:
            # 网络异常：只保留异常类名，不带 httpx 原文（可能含 URL/headers/payload）
            raise TransportError(
                f"transport failure: {type(exc).__name__}"
            ) from None

        json_body: Optional[Dict[str, Any]] = None
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            json_body = parsed
        return TransportResponse(
            status_code=response.status_code,
            text=response.text,
            json_body=json_body,
        )
