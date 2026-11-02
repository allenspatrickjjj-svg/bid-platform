"""V1.0-49 — 安全的单行 JSON 日志与请求追踪上下文。"""
from __future__ import annotations

import contextvars
import datetime
import json
import logging
import math
import re
import uuid
from typing import Optional


request_id_var = contextvars.ContextVar("request_id", default="")
trace_id_var = contextvars.ContextVar("trace_id", default="")
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

SAFE_EXTRA_FIELDS = (
    "event", "method", "path", "status_code", "duration_ms",
    "error_code", "capability", "provider_id", "model_id", "count", "outcome",
    # 业务管理员启动期补授的可观测字段（2026-11-02 补）：均为固定、非敏感的
    # 运维值（整型标识 / 被拒的权限点编码）。**仅增补具名字段**，绝不放宽为
    # 「序列化任意 extra」——那会打开凭据/PII 外泄口子（见 REDACTIONS 的取舍）。
    # rejected 用于让「配置错权限码被拒」如实告警，避免静默失效。
    "role_id", "tenant_id", "rejected",
)
REDACTIONS = (
    re.compile(r"(?i)Bearer\s+\S+"),
    re.compile(r"(?i)(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|secret|credential|cookie)\s*[=:]\s*\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
)


def normalize_id(value: Optional[str], prefix: str) -> str:
    candidate = (value or "").strip()
    if ID_PATTERN.fullmatch(candidate):
        return candidate
    return f"{prefix}_{uuid.uuid4().hex}"


def bind_request_context(request_id: str, trace_id: str):
    return request_id_var.set(request_id), trace_id_var.set(trace_id)


def current_request_id() -> str:
    return request_id_var.get()


def current_trace_id() -> str:
    return trace_id_var.get()


def reset_request_context(tokens) -> None:
    request_id_var.reset(tokens[0])
    trace_id_var.reset(tokens[1])


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = request_id_var.get()
        if not getattr(record, "trace_id", None):
            record.trace_id = trace_id_var.get()
        return True


class JSONLogFormatter(logging.Formatter):
    """只输出白名单元数据；不序列化任意 LogRecord extra。"""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": self._safe(record.getMessage(), 1000),
        }
        request_id = getattr(record, "request_id", "") or request_id_var.get()
        trace_id = getattr(record, "trace_id", "") or trace_id_var.get()
        if request_id:
            payload["request_id"] = self._safe(request_id, 128)
        if trace_id:
            payload["trace_id"] = self._safe(trace_id, 128)
        for field in SAFE_EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None and value != "":
                if isinstance(value, float) and not math.isfinite(value):
                    payload[field] = "non_finite"
                else:
                    payload[field] = (value if isinstance(value, (bool, int, float))
                                      else self._safe(str(value), 300))
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    @staticmethod
    def _safe(value: str, limit: int) -> str:
        safe = "".join(ch for ch in value if ch.isprintable())
        for pattern in REDACTIONS:
            safe = pattern.sub("[REDACTED]", safe)
        return safe[:limit]


def configure_structured_logging(level: str = "INFO") -> None:
    """幂等配置应用 root logger；重复 lifespan 不叠加 handler。"""
    resolved = getattr(logging, (level or "INFO").upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(resolved)
    # In-process Alembic installs the generic ``alembic.ini`` console sink.
    # Remove only that precisely identified handler so application records are
    # not duplicated; pytest capture and host-provided handlers remain intact.
    for candidate in tuple(root.handlers):
        formatter = getattr(candidate, "formatter", None)
        if (getattr(candidate, "name", None) == "console"
                and getattr(formatter, "_fmt", "")
                == "%(levelname)-5.5s [%(name)s] %(message)s"):
            root.removeHandler(candidate)
            candidate.close()
    existing = next((handler for handler in root.handlers
                     if getattr(handler, "_bid_structured", False)), None)
    if existing is None:
        handler = logging.StreamHandler()
        handler._bid_structured = True
        handler.addFilter(RequestContextFilter())
        handler.setFormatter(JSONLogFormatter())
        root.addHandler(handler)
    else:
        existing.setLevel(resolved)

    # Uvicorn installs its own human-readable handlers before lifespan starts.
    # Route subsequent server/access records through the same JSON handler.
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(logger_name)
        server_logger.handlers.clear()
        server_logger.propagate = True
        # Uvicorn access messages include the raw query string. The application
        # middleware below emits a safer replacement without query or headers.
        server_logger.disabled = logger_name == "uvicorn.access"
