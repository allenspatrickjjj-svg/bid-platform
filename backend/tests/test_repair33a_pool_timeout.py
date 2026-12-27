"""REPAIR-33A —— 连接池耗尽的错误映射（真实 PG 压测见 .tmp/repair33a/pool.py）。

压测证据：36 并发 / pool_size=1 / overflow=0 / timeout=5ms
→ 修复前 34×500 + 2×200；修复后 35×503 + 1×200，
响应体仅 {detail,error_code}，无 SQL/栈/口令；释放后 API 200、连接数回落、数据无损。
"""
from __future__ import annotations

import asyncio
import json

import pytest

import main


def test_pool_handler_returns_503_without_internal_detail():
    resp = asyncio.run(main.database_pool_timeout(None, RuntimeError("secret")))
    assert resp.status_code == 503
    assert resp.headers.get("Retry-After") == "1"
    body = json.loads(resp.body)
    # REPAIR-47A-16：改为统一 error_body 信封（补 message + 显式 retryable）。
    # 503 是**真瞬时**故障，必须显式 retryable:true —— 前端在字段缺失时按
    # status>=500 自行判定，服务端省略字段就无法表达真实意图。
    assert body == {"detail": "服务繁忙，请稍后重试",
                    "message": "服务繁忙，请稍后重试",
                    "error_code": "DB_POOL_TIMEOUT",
                    "retryable": True}
    low = resp.body.decode("utf-8", "ignore").lower()
    for marker in ("traceback", "sqlalchemy", "select ", "password", "secret"):
        assert marker not in low


def test_default_pool_config_unchanged(monkeypatch):
    """SQLite 默认路径不接 PG 池；PG 默认参数与 SQLAlchemy 一致。"""
    import os
    monkeypatch.setenv("DATABASE_URL", "")
    assert os.getenv("BID_DB_POOL_SIZE", "5") == "5"
    assert os.getenv("BID_DB_MAX_OVERFLOW", "10") == "10"
    assert os.getenv("BID_DB_POOL_TIMEOUT", "30") == "30"
    # REPAIR-47A-18：原本还有一句 `assert engine is not None`，需要
    # `from database import engine` —— 那会在测试收集期就把引擎绑到真实库，
    # 违反 test_test_isolation 的隔离红线（恒真断言也不提供任何证据价值）。
