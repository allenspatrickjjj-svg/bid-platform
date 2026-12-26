"""REPAIR-42 —— 统一 API 错误契约。

目标（不破坏既有客户端）：
    成功响应结构**不变**；错误响应在保留 ``detail`` 的前提下，补齐
    ``message`` / ``error_code``，可选 ``field_errors`` / ``retryable``。

字段：
    detail       兼容字段（既有前端读它）
    message      人类可读文案（与 detail 相同或更具体）
    error_code   稳定机读码（VALIDATION_ERROR / NOT_FOUND / ...）
    field_errors 仅 422： [{field, message, type}]
    retryable    可重试语义（REPAIR-47A-16 起 5xx/429 恒给出显式布尔值）

红线：
    * 500 不返回异常字符串（SQL/DSN/堆栈/路径）；
    * 4xx 保留业务语义，不把 409 降级为 400；
    * 不改变 401 的前端跳登录行为（detail 仍含原文案）。
    * 500 默认 **不** 可重试（确定性缺陷不重试，保护非幂等写端点）。
"""
from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

DEFAULT_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE",
}

#: 可按原样重试的状态码（REPAIR-47A-16）。
#:
#: **500 已被移出**。原集合是 {429, 500, 502, 503, 504}，等于宣称"所有服务器内部
#: 错误都是瞬时的"。但落到 500 的绝大多数是**确定性缺陷**（TypeError / KeyError /
#: AttributeError / 约束冲突 / 手写 ``HTTPException(500)``），重试必然复现；而
#: 本平台大量写端点是**非幂等**的（生成章节、审批、投递、外部结果回传），被诱导
#: 重试会产生重复副作用，且掩盖真实缺陷。
#:
#: 真正的瞬时故障在本项目里已有**更精确的状态码**，不需要借 500 表达：
#:   * 连接池耗尽 -> main.database_pool_timeout -> 503 + Retry-After
#:   * 限流       -> 429
#:   * 网关/上游  -> 502 / 504
#: 未被显式分类、直穿到兜底 handler 的瞬时异常（``OperationalError`` 等），
#: 由 :func:`is_transient_exception` 单独判定并显式标 ``retryable: true``。
RETRYABLE = frozenset({429, 502, 503, 504})

PUBLIC_500 = "服务暂时不可用"


def is_transient_exception(exc: BaseException) -> bool:
    """判断未捕获异常是否属于**可重试的瞬时故障**（而非确定性缺陷）。

    只认基础设施层的瞬时类型；白名单之外一律视为确定性 —— 未知错误不重试，
    这是对非幂等写端点的安全默认。
    """
    # SQLAlchemy 的瞬时类：连接失效 / 驱动接口错误 / 池等待超时。
    # 刻意**不**包含 DBAPIError 基类：IntegrityError(约束冲突)、
    # ProgrammingError(语法/类型错) 都继承它，那些是确定性的。
    try:
        from sqlalchemy.exc import (InterfaceError, OperationalError,
                                    TimeoutError as SQLTimeoutError)
        transient_types: tuple = (OperationalError, InterfaceError, SQLTimeoutError)
    except Exception:  # pragma: no cover - sqlalchemy 是本项目硬依赖
        transient_types = ()
    transient_types += (TimeoutError, ConnectionError)
    return isinstance(exc, transient_types)


def error_body(status: int, detail, *, error_code: str = "",
               field_errors=None, retryable=None) -> dict:
    if isinstance(detail, dict):
        message = str(detail.get("message") or detail.get("detail") or "")
    else:
        message = str(detail or "")
    body = {
        "detail": detail,
        "message": message,
        "error_code": error_code or DEFAULT_CODES.get(status, "ERROR"),
    }
    if field_errors:
        body["field_errors"] = field_errors
    if retryable is None:
        retryable = status in RETRYABLE
        # REPAIR-47A-16：5xx / 429 **必须显式给出布尔值**。
        # 前端 api.js 在字段缺失时按 ``status >= 500`` 自行判定为可重试
        # （``err.retryable = ... || res.status >= 500``），所以"省略字段"等价于
        # "允许重试"，服务端根本没有办法表达"这个 500 不要重试"。
        explicit = status >= 500 or status == 429
    else:
        explicit = True
    if retryable or explicit:
        body["retryable"] = bool(retryable)
    return body


async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    code = ""
    headers = getattr(exc, "headers", None) or {}
    if isinstance(detail, dict):
        code = str(detail.get("error_code") or "")
    if not code:
        code = headers.get("X-Error-Code", "") if headers else ""
    return JSONResponse(status_code=exc.status_code,
                        content=error_body(exc.status_code, detail, error_code=code),
                        headers=headers or None)


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    fields = []
    for err in exc.errors()[:20]:
        loc = [str(x) for x in err.get("loc", []) if x != "body"]
        fields.append({"field": ".".join(loc) or "body",
                       "message": str(err.get("msg", "")),
                       "type": str(err.get("type", ""))})
    return JSONResponse(status_code=422,
                        content=error_body(422, "参数校验失败",
                                           error_code="VALIDATION_ERROR",
                                           field_errors=fields))


async def unhandled_exception_handler(request: Request, exc: Exception):
    # 只记类名，不落异常字符串（可能含 SQL/DSN）
    logger.error("unhandled exception", extra={
        "event": "api.unhandled_error",
        "error_code": type(exc).__name__,
        "path": getattr(getattr(request, "url", None), "path", ""),
    })
    # REPAIR-47A-16：未捕获异常默认**不可重试**。
    # 兜底 handler 收到的是"没人预期的异常"，其中绝大多数是代码缺陷（确定性），
    # 重试只会把同一缺陷再打一遍；而本平台写端点多为非幂等（生成/审批/投递/
    # 外部结果回传），盲目重试会造成重复副作用。仅当异常本身属于基础设施层的
    # 瞬时类型（连接失效 / 驱动接口错 / 超时）才显式标 retryable:true。
    return JSONResponse(status_code=500,
                        content=error_body(500, PUBLIC_500,
                                           error_code="INTERNAL_ERROR",
                                           retryable=is_transient_exception(exc)))


def install(app) -> None:
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
