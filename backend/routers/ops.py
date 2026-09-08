"""V1.0-21 — Ops（Backup / Monitoring / Status）REST 访问面（admin 专属）。

TASK-027 的 backup_snapshot() / monitoring_metrics() 服务层此前无 HTTP 面，
前端/运维无法通过 API 触发备份、读取监控指标。本文件补上。

【红线】备份 / 监控属运维敏感操作，仅 admin 可调用（require_admin）；
非 admin 一律 403，未登录 401。跨租户无关（平台级运维能力，不含业务数据）。
"""
from fastapi import APIRouter, Depends, Query

from auth import require_admin
from config.backup import backup_snapshot, monitoring_metrics
from healthcheck import health_status

router = APIRouter(prefix="/api/ops", tags=["ops"])


@router.get("/status")
def ops_status(user=Depends(require_admin)):
    """平台级健康状态（admin 视图，含 checks 明细）。"""
    h = health_status()
    return {
        "status": h.status,
        "database": h.database,
        "env": h.env,
        "checks": h.checks,
    }


@router.get("/metrics")
def ops_metrics(user=Depends(require_admin)):
    """平台级监控指标（DB 健康 + 配置 + 时间戳）。"""
    return monitoring_metrics()


@router.post("/backup")
def ops_backup(target_dir: str | None = Query(None), user=Depends(require_admin)):
    """触发数据库备份快照。

    SQLite：拷贝 bid_platform.db 到目标目录（默认 <backend>/backups）。
    PostgreSQL：返回 pg_dump 方向指引（真实备份走 pg_dump / 托管快照）。
    """
    r = backup_snapshot(target_dir)
    return {"ok": r.ok, "path": r.path, "created_at": r.created_at, "detail": r.detail}
