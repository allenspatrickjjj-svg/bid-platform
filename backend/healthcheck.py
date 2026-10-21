"""TASK-027 — Production / SaaS 健康检查（Health Check）。

提供平台健康检查：
- database_check()：DB 连通性（SQLite 默认可用；PostgreSQL 配置化后可检查）。
- health_status()：聚合健康状态（DB + 配置项）。

不改变现有数据库/架构；是纯只读检查层。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class HealthStatus:
    """健康状态。"""
    status: str                  # ok / degraded
    database: str                # ok / error
    env: str
    checks: dict


def database_check() -> tuple[bool, str]:
    """检查数据库连通性（只读 SELECT 1）。"""
    try:
        from database import engine
        with engine.connect() as conn:
            conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        return True, "ok"
    except Exception as exc:
        return False, f"error: {exc}"


def health_status() -> HealthStatus:
    """聚合健康状态。"""
    from config import env_flag, get_settings
    cfg = get_settings()
    db_ok, db_detail = database_check()
    checks = {
        "database": db_detail,
        "worker_enabled": cfg.worker_ready,
        "observability_enabled": env_flag(cfg.observability_enabled),
    }
    status = "ok" if db_ok else "degraded"
    return HealthStatus(status=status,
                        database=("ok" if db_ok else db_detail),
                        env=cfg.env,
                        checks=checks)
