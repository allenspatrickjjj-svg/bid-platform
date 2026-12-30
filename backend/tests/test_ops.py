"""V1.0-21 — Ops（Backup / Monitoring / Status）REST API 测试。

覆盖：admin 可读 status/metrics、可触发 backup；member 403；未登录 401。
"""
from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
from config import reload_settings
import main as app_main


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client, username="admin"):
    r = client.post("/api/auth/login",
                    json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


class TestOpsApi:

    def test_admin_status_and_metrics(self, client):
        c, db = client
        auth = _login(c)

        r = c.get("/api/ops/status", headers=auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] in ("ok", "degraded")
        assert "database" in body and "checks" in body

        r = c.get("/api/ops/metrics", headers=auth)
        assert r.status_code == 200, r.text
        m = r.json()
        for key in ("database", "env", "is_production", "worker_ready",
                    "observability_enabled", "timestamp"):
            assert key in m, f"缺 key {key}"

    def test_admin_backup_sqlite(self, client, monkeypatch, tmp_path):
        c, db = client
        auth = _login(c)

        # 备份源只归当前用例所有，不依赖会话级 SQLite 文件是否存在。
        src = tmp_path / "app.db"
        source_engine = create_engine("sqlite:///" + src.as_posix())
        with source_engine.begin() as conn:
            conn.execute(text("CREATE TABLE backup_marker (value TEXT)"))
            conn.execute(text("INSERT INTO backup_marker VALUES ('source')"))
        source_engine.dispose()
        monkeypatch.setenv("DATABASE_URL", "sqlite:///" + src.as_posix())
        reload_settings()

        out = tmp_path / "backups"
        r = c.post(f"/api/ops/backup?target_dir={out.as_posix()}", headers=auth)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["ok"] is True, b
        snapshot = out / b["path"].replace("\\", "/").rsplit("/", 1)[-1]
        assert snapshot.is_file()
        with sqlite3.connect(snapshot) as conn:
            marker = conn.execute("SELECT value FROM backup_marker").fetchone()
        assert marker == ("source",)

    def test_member_forbidden(self, client):
        c, db = client
        auth = _login(c, "member")
        for method, path in [("get", "/api/ops/status"),
                             ("get", "/api/ops/metrics"),
                             ("post", "/api/ops/backup")]:
            r = c.request(method, path, headers=auth)
            assert r.status_code == 403, f"{method} {path} -> {r.status_code}"

    def test_unauth_401(self, client):
        c, db = client
        assert c.get("/api/ops/status").status_code == 401
        assert c.get("/api/ops/metrics").status_code == 401
        assert c.post("/api/ops/backup").status_code == 401
