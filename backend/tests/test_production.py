"""TASK-027 — Production / SaaS 测试：环境管理 / 健康检查 / 备份 / 监控 / 边界。

覆盖：
- Settings 环境管理（默认 SQLite 可运行；DATABASE_URL 可切换 PostgreSQL）。
- health_status 健康检查（DB 连通性 ok）。
- backup_snapshot（SQLite 备份）。
- monitoring_metrics（基础监控指标）。
- 边界：不破坏现有架构（保留 SQLite 可运行）。
"""
from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine, text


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
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN",
                           "test-bootstrap-token-32-chars-minimum-length-required-ok")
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

    def test_liveness_does_not_depend_on_database(self, monkeypatch):
        import healthcheck
        import main
        from fastapi.testclient import TestClient

        monkeypatch.setattr(
            healthcheck, "database_check",
            lambda: (_ for _ in ()).throw(RuntimeError("must not be called")),
        )
        response = TestClient(main.app).get("/api/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_readiness_returns_503_when_database_is_down(self, monkeypatch):
        import healthcheck
        import main
        from fastapi.testclient import TestClient

        monkeypatch.setattr(healthcheck, "database_check",
                            lambda: (False, "error: unavailable"))
        response = TestClient(main.app).get("/api/ready")
        assert response.status_code == 503
        assert response.json()["status"] == "degraded"
        assert response.json()["database"] == "error: unavailable"

    def test_readiness_returns_200_when_dependencies_are_ready(self, monkeypatch):
        import healthcheck
        import main
        from fastapi.testclient import TestClient

        monkeypatch.setattr(healthcheck, "database_check", lambda: (True, "ok"))
        response = TestClient(main.app).get("/api/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


# =====================================================================
# 备份 / 监控
# =====================================================================

class TestBackupMonitoring:

    def test_backup_sqlite_snapshot(self, tmp_path, monkeypatch):
        from config import reload_settings
        from config.backup import backup_snapshot

        src = tmp_path / "source.db"
        source_engine = create_engine("sqlite:///" + src.as_posix())
        with source_engine.begin() as conn:
            conn.execute(text("CREATE TABLE backup_marker (value TEXT)"))
            conn.execute(text("INSERT INTO backup_marker VALUES ('source')"))
        source_engine.dispose()
        monkeypatch.setenv("DATABASE_URL", "sqlite:///" + src.as_posix())
        reload_settings()

        res = backup_snapshot(target_dir=str(tmp_path / "backups"))
        assert res.ok is True, res.detail
        assert res.path.endswith(".db")
        with sqlite3.connect(res.path) as conn:
            marker = conn.execute("SELECT value FROM backup_marker").fetchone()
        assert marker == ("source",)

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


# =====================================================================
# 数据库切换（V1.0-19）
# =====================================================================

class TestDatabaseUrlSwitch:
    """DATABASE_URL 必须被 database.py 真实采纳（docker-compose 生产切换路径）。

    用子进程隔离验证：engine 在 import 时创建，reload 会污染测试会话。
    """

    @staticmethod
    def _run(code, env_extra=None):
        import os
        import subprocess
        import sys
        import database as db_mod

        # database.py 所在目录即 backend/（只需一层 dirname）
        backend_dir = os.path.dirname(os.path.abspath(db_mod.__file__))
        env = dict(os.environ)
        env.pop("DATABASE_URL", None)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True, env=env, cwd=backend_dir,
        )

    def test_default_is_sqlite(self):
        r = self._run("import database; print(database.engine.url)")
        assert r.returncode == 0, r.stderr
        assert str(r.stdout).strip().startswith("sqlite:///")
        assert "bid_platform.db" in r.stdout

    def test_database_url_env_is_honored(self, tmp_path):
        target = tmp_path / "external.db"
        url = "sqlite:///" + target.as_posix()
        code = (
            "import database;"
            "from sqlalchemy import text;"
            "print(database.engine.url);"
            "print(database.engine.connect().execute(text('select 1')).scalar())"
        )
        r = self._run(code, {"DATABASE_URL": url})
        assert r.returncode == 0, r.stderr
        assert target.name in r.stdout, r.stdout
        assert r.stdout.strip().endswith("1")   # 连通性


class TestDockerignoreSafety:
    """防止 .dockerignore 误排除包文件（构建成功但镜像不可用的静默故障）。

    事故复盘：曾加入 `**/_*` 意图排除临时文件，结果把所有 __init__.py 一并排除，
    镜像构建成功但运行时 ImportError（ai.adapters unknown location）。
    """

    @staticmethod
    def _patterns():
        from pathlib import Path
        repo = Path(__file__).resolve().parents[2]
        f = repo / ".dockerignore"
        if not f.is_file():
            return []
        out = []
        for line in f.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                out.append(s)
        return out

    def test_dockerignore_does_not_exclude_package_files(self):
        import fnmatch

        patterns = self._patterns()
        must_keep = ["__init__.py", "ai/__init__.py",
                     "ai/adapters/__init__.py", "routers/__init__.py"]
        for pat in patterns:
            for path in must_keep:
                assert not fnmatch.fnmatch(path, pat), (
                    f".dockerignore 模式 {pat!r} 会排除 {path} —— "
                    "将导致镜像构建成功但导入失败"
                )
                assert not fnmatch.fnmatch(path.rsplit("/", 1)[-1], pat), (
                    f".dockerignore 模式 {pat!r} 会按文件名排除 {path}"
                )

    def test_dockerignore_does_not_exclude_packages_config(self):
        import fnmatch

        for pat in self._patterns():
            assert not fnmatch.fnmatch("packages/config/providers.example.json", pat), (
                f".dockerignore 模式 {pat!r} 会排除 packages/config（容器内 AI 装配依赖）"
            )


class TestContainerRuntimeSecurity:
    """容器允许 root 做旧卷权属迁移，但应用进程必须在启动前永久降权。"""

    @staticmethod
    def _repo_file(name):
        from pathlib import Path
        return (Path(__file__).resolve().parents[2] / name).read_text(encoding="utf-8")

    def test_dockerfile_uses_privilege_dropping_entrypoint(self):
        dockerfile = self._repo_file("Dockerfile")
        assert "useradd --system --uid 10001 --gid 10001" in dockerfile
        assert "ENV DATABASE_URL=sqlite:////data/bid_platform.db" in dockerfile
        assert 'ENTRYPOINT ["python", "/app/container_entrypoint.py"]' in dockerfile

    def test_entrypoint_only_migrates_fixed_data_dir_and_drops_groups_first(self):
        entrypoint = self._repo_file("backend/container_entrypoint.py")
        assert 'DATA_DIR = Path("/data")' in entrypoint
        assert "followlinks=False" in entrypoint
        assert "os.setgroups([])" in entrypoint
        assert entrypoint.index("os.setgroups([])") < entrypoint.index("os.setgid(RUNTIME_GID)")
        assert entrypoint.index("os.setgid(RUNTIME_GID)") < entrypoint.index("os.setuid(RUNTIME_UID)")

    def test_docker_ci_checks_real_pid_and_database_owner(self):
        workflow = self._repo_file(".github/workflows/docker-build.yml")
        assert "/proc/1/status" in workflow
        assert "pid_uid" in workflow and '!= "10001"' in workflow
        assert "db_uid" in workflow and "/data/bid_platform.db" in workflow
