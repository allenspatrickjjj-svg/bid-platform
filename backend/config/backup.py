"""TASK-027 — Production / SaaS 备份与监控骨架（Backup / Monitoring）。

提供：
- backup_snapshot()：生成数据库备份快照（SQLite 拷贝；PostgreSQL 走 pg_dump 方向）。
- monitoring_metrics()：输出基础监控指标（DB 健康 + 配置状态）。

方向性交付：真实生产备份/监控由运维按此接入（对象存储 / 云监控），
本模块提供可测试的骨架。
"""
from __future__ import annotations

import datetime
import os
from dataclasses import dataclass


@dataclass
class BackupResult:
    """备份结果。"""
    ok: bool
    path: str
    created_at: str
    detail: str


def backup_snapshot(target_dir: str | None = None) -> BackupResult:
    """生成数据库备份快照。

    SQLite 默认：拷贝 bid_platform.db 到目标目录。
    PostgreSQL 方向：建议生产使用 pg_dump（在此预留）。
    """
    from config import get_settings
    cfg = get_settings()
    now = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    if not cfg.is_sqlite:
        # PostgreSQL 方向：返回指引（真实备份走 pg_dump/托管快照）
        return BackupResult(ok=True, path="pg_dump://(prod)",
                            created_at=now,
                            detail="PostgreSQL 生产备份建议使用 pg_dump 或托管快照")

    # SQLite 拷贝
    target_dir = target_dir or os.path.join(os.getcwd(), "backups")
    os.makedirs(target_dir, exist_ok=True)
    db_path = cfg.database_url.replace("sqlite:///", "")
    if not os.path.isfile(db_path):
        return BackupResult(ok=False, path="", created_at=now,
                            detail=f"数据库文件不存在: {db_path}")
    target = os.path.join(target_dir, f"bid_platform_{now}.db")
    try:
        import shutil
        shutil.copy2(db_path, target)
        return BackupResult(ok=True, path=target, created_at=now,
                            detail=f"已备份 {os.path.basename(db_path)}")
    except Exception as exc:
        return BackupResult(ok=False, path="", created_at=now, detail=str(exc))


def monitoring_metrics() -> dict:
    """输出基础监控指标（DB 健康 + 配置）。"""
    from healthcheck import database_check
    from config import get_settings
    cfg = get_settings()
    db_ok, db_detail = database_check()
    return {
        "database": db_detail,
        "env": cfg.env,
        "is_production": cfg.is_production,
        "worker_ready": cfg.worker_ready,
        "observability_enabled": cfg.observability_enabled == "true",
        "timestamp": datetime.datetime.now().isoformat(),
    }
