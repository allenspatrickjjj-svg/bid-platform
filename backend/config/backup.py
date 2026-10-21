"""TASK-027 — Production / SaaS 备份与监控骨架（Backup / Monitoring）。

提供：
- backup_snapshot()：生成数据库备份快照。
    - SQLite：直接拷贝 bid_platform.db 到目标目录（生产可落地）。
    - PostgreSQL：调用 `pg_dump` 导出 .sql（需生产镜像/主机安装 PostgreSQL 客户端）。
- restore_snapshot()：从备份快照恢复（SQLite 拷回 / PostgreSQL `psql` 导入）。
- monitoring_metrics()：输出基础监控指标（DB 健康 + 配置状态）。

方向性交付：真实生产备份/监控由运维按此接入（对象存储 / 云监控），
本模块提供可测试的骨架 + 真实可用的 SQLite/PG 实现。
"""
from __future__ import annotations

import datetime
import os
import shutil
import subprocess
from dataclasses import dataclass


@dataclass
class BackupResult:
    """备份结果。"""
    ok: bool
    path: str
    created_at: str
    detail: str


def _now() -> str:
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def _parse_pg_url(database_url: str):
    """解析 postgresql:// 连接串为 pg_dump/psql 所需参数。

    返回 dict；解析失败抛 ValueError（由调用方转 BackupResult）。
    """
    try:
        from sqlalchemy.engine.url import make_url
        url = make_url(database_url)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法解析 DATABASE_URL: {exc}") from exc
    if url.drivername and url.drivername.startswith("sqlite"):
        raise ValueError("非 PostgreSQL 连接串")
    return {
        "host": url.host or "localhost",
        "port": str(url.port or 5432),
        "username": url.username or "postgres",
        "password": url.password or "",
        "database": url.database or "",
    }


def _pg_env(password: str) -> dict:
    """pg_dump/psql 经 PGPASSWORD 环境变量传口令，避免命令行明文泄露。"""
    env = dict(os.environ)
    if password:
        env["PGPASSWORD"] = password
    return env


def backup_snapshot(target_dir: str | None = None) -> BackupResult:
    """生成数据库备份快照。

    - SQLite：拷贝 bid_platform.db 到目标目录。
    - PostgreSQL：调用 pg_dump 导出 .sql（密码经 PGPASSWORD 环境变量，
      命令以列表形式传参，不启用 shell，避免注入）。
    """
    from config import get_settings
    cfg = get_settings()
    now = _now()

    if not cfg.is_sqlite:
        try:
            pg = _parse_pg_url(cfg.database_url)
        except ValueError as exc:
            return BackupResult(ok=False, path="", created_at=now, detail=str(exc))

        target_dir = target_dir or os.path.join(os.getcwd(), "backups")
        os.makedirs(target_dir, exist_ok=True)
        target = os.path.join(target_dir, f"bid_platform_{now}.sql")
        cmd = [
            "pg_dump", "--no-owner", "--clean", "--if-exists",
            "-h", pg["host"], "-p", pg["port"], "-U", pg["username"],
            "-f", target, pg["database"],
        ]
        try:
            proc = subprocess.run(
                cmd, env=_pg_env(pg["password"]),
                capture_output=True, text=True, timeout=600,
            )
        except FileNotFoundError:
            return BackupResult(
                ok=False, path="", created_at=now,
                detail="pg_dump 未安装（生产镜像/主机需安装 PostgreSQL 客户端）",
            )
        except Exception as exc:  # noqa: BLE001
            return BackupResult(ok=False, path="", created_at=now, detail=str(exc))
        if proc.returncode != 0:
            return BackupResult(
                ok=False, path="", created_at=now,
                detail=f"pg_dump 失败(rc={proc.returncode}): {proc.stderr[:200]}",
            )
        return BackupResult(
            ok=True, path=target, created_at=now,
            detail=f"已 pg_dump 备份至 {os.path.basename(target)}",
        )

    # SQLite 拷贝
    target_dir = target_dir or os.path.join(os.getcwd(), "backups")
    os.makedirs(target_dir, exist_ok=True)
    db_path = cfg.database_url.replace("sqlite:///", "")
    if not os.path.isfile(db_path):
        return BackupResult(ok=False, path="", created_at=now,
                            detail=f"数据库文件不存在: {db_path}")
    target = os.path.join(target_dir, f"bid_platform_{now}.db")
    try:
        shutil.copy2(db_path, target)
        return BackupResult(ok=True, path=target, created_at=now,
                            detail=f"已备份 {os.path.basename(db_path)}")
    except Exception as exc:  # noqa: BLE001
        return BackupResult(ok=False, path="", created_at=now, detail=str(exc))


def restore_snapshot(snapshot_path: str) -> BackupResult:
    """从备份快照恢复数据库。

    - SQLite：将 .db 快照拷回 DATABASE_URL 指向的文件路径。
    - PostgreSQL：调用 psql 执行 .sql 快照（密码经 PGPASSWORD，列表参数无 shell）。
    """
    from config import get_settings
    cfg = get_settings()
    now = _now()

    if not os.path.isfile(snapshot_path):
        return BackupResult(ok=False, path="", created_at=now,
                            detail=f"快照不存在: {snapshot_path}")

    if not cfg.is_sqlite:
        try:
            pg = _parse_pg_url(cfg.database_url)
        except ValueError as exc:
            return BackupResult(ok=False, path="", created_at=now, detail=str(exc))
        cmd = [
            "psql", "-h", pg["host"], "-p", pg["port"], "-U", pg["username"],
            "-d", pg["database"], "-f", snapshot_path,
        ]
        try:
            proc = subprocess.run(
                cmd, env=_pg_env(pg["password"]),
                capture_output=True, text=True, timeout=600,
            )
        except FileNotFoundError:
            return BackupResult(
                ok=False, path="", created_at=now,
                detail="psql 未安装（生产镜像/主机需安装 PostgreSQL 客户端）",
            )
        except Exception as exc:  # noqa: BLE001
            return BackupResult(ok=False, path="", created_at=now, detail=str(exc))
        if proc.returncode != 0:
            return BackupResult(
                ok=False, path="", created_at=now,
                detail=f"psql 恢复失败(rc={proc.returncode}): {proc.stderr[:200]}",
            )
        return BackupResult(
            ok=True, path=snapshot_path, created_at=now,
            detail=f"已从 {os.path.basename(snapshot_path)} 恢复 PostgreSQL",
        )

    # SQLite 拷回
    db_path = cfg.database_url.replace("sqlite:///", "")
    db_dir = os.path.dirname(db_path) or "."
    os.makedirs(db_dir, exist_ok=True)
    try:
        shutil.copy2(snapshot_path, db_path)
        return BackupResult(ok=True, path=db_path, created_at=now,
                            detail=f"已从 {os.path.basename(snapshot_path)} 恢复 SQLite")
    except Exception as exc:  # noqa: BLE001
        return BackupResult(ok=False, path="", created_at=now, detail=str(exc))


def monitoring_metrics() -> dict:
    """输出基础监控指标（DB 健康 + 配置）。"""
    from healthcheck import database_check
    from config import env_flag, get_settings
    cfg = get_settings()
    db_ok, db_detail = database_check()
    return {
        "database": db_detail,
        "env": cfg.env,
        "is_production": cfg.is_production,
        "worker_ready": cfg.worker_ready,
        "observability_enabled": env_flag(cfg.observability_enabled),
        "timestamp": datetime.datetime.now().isoformat(),
    }
