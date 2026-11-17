"""BP-SEC-POLICY-08 — AI 生成调用的统一成本与频次门禁。

设计要点：
- **所有判定都在调用 LLM 之前**完成（超额直接 429，不产生任何模型费用）。
- 配置化：全部阈值来自环境变量，不散落在各 handler。
- 单次请求的 token 上限复用 ``ai.budget_policy.resolve_request_budget``（既有能力）。
- 本模块只管"能否调用"；业务权限（ai.generate）由调用方用
  ``_require_project_permission`` 判定，两者职责分离。

限制（如实声明）：计数器为**进程内**内存结构，适用于单进程部署；
多进程/多副本需换成共享存储（Redis/DB），否则限额会被放大 N 倍。
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from datetime import date
from typing import Dict, Iterator, Tuple

from fastapi import HTTPException

_DAILY: Dict[Tuple[str, str, str], int] = {}
_RATE: Dict[str, list] = {}
_INFLIGHT: Dict[int, int] = {}
_LOCK = threading.Lock()


def _env_int(name: str, default: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def limits() -> dict:
    """读取限额配置（每次调用读取，便于测试与运行时调整）。"""
    return {
        "user_per_minute": _env_int("BID_AI_GEN_USER_PER_MINUTE", 6),
        "user_per_day": _env_int("BID_AI_GEN_USER_PER_DAY", 100),
        "tenant_per_day": _env_int("BID_AI_GEN_TENANT_PER_DAY", 500),
        "concurrency": _env_int("BID_AI_GEN_CONCURRENCY", 2),
    }


def reset_state() -> None:
    """清空计数器（仅供测试使用）。"""
    with _LOCK:
        _DAILY.clear(); _RATE.clear(); _INFLIGHT.clear()


def _deny(code: str, message: str) -> None:
    raise HTTPException(status_code=429, detail={"code": code, "message": message})


def check_and_reserve(tenant_id: int, user_id: int) -> None:
    """在调用 LLM 之前执行全部门禁；通过则占用一次配额与一个并发槽。"""
    cfg = limits()
    today = date.today().isoformat()
    now = time.time()

    with _LOCK:
        # 1) 用户维度频次（滑动 60 秒窗口）
        window = [t for t in _RATE.get(str(user_id), []) if now - t < 60]
        if len(window) >= cfg["user_per_minute"]:
            _RATE[str(user_id)] = window
            _deny("AI_RATE_LIMITED", "请求过于频繁，请稍后再试")
        window.append(now)
        _RATE[str(user_id)] = window

        # 2) 用户维度每日配额
        ukey = ("user", today, str(user_id))
        if _DAILY.get(ukey, 0) >= cfg["user_per_day"]:
            _deny("AI_USER_QUOTA_EXCEEDED", "今日个人 AI 调用额度已用尽")

        # 3) 租户维度每日预算（调用次数口径；token 预算由请求级 budget 控制）
        tkey = ("tenant", today, str(tenant_id))
        if _DAILY.get(tkey, 0) >= cfg["tenant_per_day"]:
            _deny("AI_TENANT_QUOTA_EXCEEDED", "租户今日 AI 调用额度已用尽")

        # 4) 并发控制
        if _INFLIGHT.get(user_id, 0) >= cfg["concurrency"]:
            _deny("AI_CONCURRENCY_LIMITED", "并发生成请求过多，请稍后重试")

        _DAILY[ukey] = _DAILY.get(ukey, 0) + 1
        _DAILY[tkey] = _DAILY.get(tkey, 0) + 1
        _INFLIGHT[user_id] = _INFLIGHT.get(user_id, 0) + 1


def release(user_id: int) -> None:
    with _LOCK:
        n = _INFLIGHT.get(user_id, 0)
        if n <= 1:
            _INFLIGHT.pop(user_id, None)
        else:
            _INFLIGHT[user_id] = n - 1


@contextmanager
def reservation(tenant_id: int, user_id: int) -> Iterator[None]:
    """门禁 + 并发槽的上下文管理器；异常路径同样释放槽位。"""
    check_and_reserve(tenant_id, user_id)
    try:
        yield
    finally:
        release(user_id)
