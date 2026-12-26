"""平台环境与版本信息（PLATFORM_ENV_ALIGNMENT_01）。

用途：让 /guide 页面能显示「当前运行的是哪个版本、哪些功能在本环境真的部署了」，
避免把开发机上才有的功能当成线上可用。
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from auth import require_password_current
from config import get_settings
from database import get_db
from legacy_tenant_http import require_legacy_tenant
from safe_errors import internal_error

router = APIRouter(prefix="/api/platform", tags=["platform-info"])

FEATURE_TABLES = {
    "import": "import_sessions",
    "workbench": "wb_tasks",
    "delivery": "delivery_packages",
    "supplier": "suppliers",
    "clarification": "clarification_letters",
}


def _version() -> str:
    root = Path(__file__).resolve().parents[2]
    for p in (Path("/app/VERSION"), root / "VERSION"):
        try:
            if p.exists():
                return p.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return os.environ.get("BID_BUILD_VERSION", "unknown")


def _commit() -> str:
    env = os.environ.get("BID_BUILD_COMMIT")
    if env:
        return env[:12]
    root = Path(__file__).resolve().parents[2]
    try:
        head = root / ".git" / "HEAD"
        if head.exists():
            raw = head.read_text(encoding="utf-8").strip()
            if raw.startswith("ref: "):
                ref = root / ".git" / raw[5:]
                if ref.exists():
                    return ref.read_text(encoding="utf-8").strip()[:12]
            return raw[:12]
    except OSError:
        pass
    return "unknown"


@router.get("/info")
def info_api(tenant_id: int = Depends(require_legacy_tenant),
             db: Session = Depends(get_db),
             user=Depends(require_password_current)):
    try:
        tables = set(inspect(db.get_bind()).get_table_names())
        rev = None
        try:
            # 用独立连接读 alembic_version：租户 scoped 会话对原生 SQL 有限制
            with db.get_bind().connect() as conn:
                if "alembic_version" in tables:
                    rev = conn.execute(text("select version_num from alembic_version")).scalar()
        except Exception:  # noqa: BLE001
            rev = None
        deployed = {k: (t in tables) for k, t in FEATURE_TABLES.items()}
        # 与 artifact_store / template_library 走同一条权威解析链（OS env > .env > 默认），
        # 不再裸读 env，避免展示值与实际读写根不一致。
        settings = get_settings()
        return {
            "version": _version(),
            "commit": _commit(),
            "db_revision": rev,
            "env": os.environ.get("APP_ENV", "dev"),
            "mode": "docker" if Path("/app").exists() else "local",
            "deployed": deployed,
            "artifact_root": settings.bid_artifact_root,
            # 业务文件根（templates/ imports/）；与制品目录分离后单独暴露，
            # 便于运维一眼看出两类挂载是否错位。
            "data_root": settings.bid_data_root,
            "table_count": len(tables),
        }
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-17：脱敏（原为 HTTPException(500, str(exc))）
        raise internal_error(exc, event="platform_info.describe")
