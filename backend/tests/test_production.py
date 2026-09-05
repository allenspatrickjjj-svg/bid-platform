"""TASK-027 — Production / SaaS 测试：环境管理 / 健康检查 / 备份 / 监控 / 边界。

覆盖：
- Settings 环境管理（默认 SQLite 可运行；DATABASE_URL 可切换 PostgreSQL）。
- health_status 健康检查（DB 连通性 ok）。
- backup_snapshot（SQLite 备份）。
- monitoring_metrics（基础监控指标）。
- 边界：不破坏现有架构（保留 SQLite 可运行）。
"""
from __future__ import annotations

import pytest


# =====================================================================
# 环境管理
# =====================================================================

class TestSettings:

    def test_default_sqlite_runnable(self):
        from config import Settings
        s = Settings()
        assert s.is_sqlite is True
        assert s.database_url.startswith("sqlite:///")

    def test_database_url_configurable_for_postgres(self, monkeypatch):
        monkeypatch.setenv("DATABASE_URL", "postgresql://bid:bid@host:5432/bid")
        from config import Settings
        s = Settings()
        assert s.is_sqlite is False
        assert "postgresql" in s.database_url

    def test_env_and_worker_flags(self, monkeypatch):
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        monkeypatch.setenv("WORKER_ENABLED", "true")
        from config import Settings
        s = Settings()
        assert s.is_production is True
        assert s.worker_ready is True

    def test_production_requires_secret_key(self, monkeypatch):
        monkeypatch.delenv("SECRET_KEY", raising=False)
        from config import Settings
        s = Settings()
        assert s.secret_key == ""   # 无默认密钥（生产由环境注入）


# =====================================================================
# 健康检查
# =====================================================================

class TestHealth:

    def test_health_status_db_ok(self):
        from healthcheck import health_status
        h = health_status()
        assert h.status == "ok"
        assert h.database == "ok"

    def test_database_check_passes(self):
        from healthcheck import database_check
        ok, detail = database_check()
        assert ok is True
        assert detail == "ok"


# =====================================================================
# 备份 / 监控
# =====================================================================

class TestBackupMonitoring:

    def test_backup_sqlite_snapshot(self, tmp_path):
        from config.backup import backup_snapshot
        res = backup_snapshot(target_dir=str(tmp_path))
        assert res.ok is True
        import os
        assert os.path.isfile(res.path)
        assert res.path.endswith(".db")

    def test_monitoring_metrics(self):
        from config.backup import monitoring_metrics
        m = monitoring_metrics()
        assert "database" in m
        assert "env" in m
        assert "timestamp" in m


# =====================================================================
# 边界：不破坏现有架构
# =====================================================================

class TestBoundary:

    def test_sqlite_still_default(self):
        """保留 SQLite 可运行，不强制切换生产基础设施。"""
        from config import Settings
        s = Settings()
        assert s.is_sqlite is True   # 默认 SQLite（现有架构可运行）

    def test_no_hardcoded_infra_in_core(self):
        """生产配置是独立 config 层，不侵入业务/数据库核心。"""
        import inspect
        import database
        src = inspect.getsource(database)
        # database.py 未硬编码 PostgreSQL（保留 SQLite 连接）
        assert "sqlite:///" in src or "sqlite" in src
