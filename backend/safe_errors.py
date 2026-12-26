"""内部异常的统一安全映射（REPAIR-39）。

原则：
    * 客户端只收到固定文案，不回显异常字符串（可能含 SQL、DSN、堆栈、路径）；
    * 内部日志只写白名单字段（structured_logging.SAFE_EXTRA_FIELDS），
      不序列化异常对象本身；
    * 不改变业务异常（404/400/403/409）的既有语义。
"""
from __future__ import annotations

import logging

from fastapi import HTTPException

logger = logging.getLogger(__name__)

PUBLIC_INTERNAL_ERROR = "服务暂时不可用"


def internal_error(exc: Exception, *, event: str = "internal.error") -> HTTPException:
    """记录安全摘要，返回脱敏 500。"""
    logger.error("internal error", extra={
        "event": event,
        "error_code": type(exc).__name__,
    })
    return HTTPException(status_code=500, detail=PUBLIC_INTERNAL_ERROR)
