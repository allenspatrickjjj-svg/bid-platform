"""V1.0-21 — Ops（Backup / Monitoring / Status）REST API 测试。

覆盖：admin 可读 status/metrics、可触发 backup；member 403；未登录 401。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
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

        # 指向临时 sqlite 文件，避免触碰真实开发库
        src = tmp_path / "app.db"
        src.write_bytes(b"sqlite-placeholder")
        monkeypatch.setenv("DATABASE_URL", "sqlite:///" + src.as_posix())

        out = tmp_path / "backups"
        r = c.post(f"/api/ops/backup?target_dir={out.as_posix()}", headers=auth)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["ok"] is True, b
        assert (out / (src.stem + ".db")).exists() or any(
            p.name.endswith(".db") for p in out.iterdir())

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
