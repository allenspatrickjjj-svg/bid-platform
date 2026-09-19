"""登录端点防爆破限流（V1.0 / Phase 16.2）。

进程内存滑动窗口实现：按（client_ip, username）记录连续失败次数，
在 LOGIN_WINDOW_SECONDS 内超过 LOGIN_FAIL_MAX 次 → HTTP 429。

设计边界：
- 仅防爆破（失败计数），成功登录立即清零该主体的失败窗口；
- 不持久化、不引入新表 / Redis / 迁移（与 AI 网关进程内存限流一致）；
- 多进程部署（多 uvicorn worker / 多副本）时各进程独立计数，
  属已知局限；如需集群级统一限流，应上移到反向代理 / Redis（后续演进）。
- 线程安全（threading.Lock）；窗口外记录惰性清理，避免内存无限增长。
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import List, Tuple

_lock = threading.Lock()
# key = (client_ip, username) -> [失败时间戳, ...]
_failures: dict[Tuple[str, str], List[float]] = defaultdict(list)


def _prune(entry: List[float], now: float, window: float) -> List[float]:
    """剔除窗口外的旧失败记录（惰性清理）。"""
    return [t for t in entry if now - t < window]


def check_login_allowed(client_ip: str, username: str) -> Tuple[bool, float]:
    """判定该主体当前是否允许继续尝试登录。

    返回 (allowed, retry_after_seconds)。allowed=False 时 retry_after
    为最早一条失败记录滑出窗口的剩余秒数（供 HTTP 429 Retry-After）。
    """
    from config import get_settings
    cfg = get_settings()
    max_fails = max(1, int(cfg.login_fail_max))
    window = max(1, int(cfg.login_window_seconds))

    now = time.monotonic()
    with _lock:
        entry = _prune(_failures.get((client_ip, username), []), now, window)
        _failures[(client_ip, username)] = entry
        if len(entry) < max_fails:
            return True, 0.0
        retry_after = max(0.0, window - (now - entry[0]))
        return False, retry_after


def record_login_failure(client_ip: str, username: str) -> None:
    """记录一次登录失败（在窗口内追加时间戳）。"""
    from config import get_settings
    cfg = get_settings()
    window = max(1, int(cfg.login_window_seconds))
    now = time.monotonic()
    with _lock:
        entry = _prune(_failures.get((client_ip, username), []), now, window)
        entry.append(now)
        _failures[(client_ip, username)] = entry


def clear_login_failures(client_ip: str, username: str) -> None:
    """登录成功后清零该主体的失败窗口。"""
    with _lock:
        _failures.pop((client_ip, username), None)


def _reset_for_tests() -> None:
    """测试专用：清空全部失败计数。"""
    with _lock:
        _failures.clear()
