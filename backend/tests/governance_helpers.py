"""Governance bootstrap / orphan-tenant test helpers (isolated test DBs only).

These helpers drive the REAL governance API surface, so they double as
integration coverage. They never touch the production/dev bid_platform.db —
callers must use the isolated `client` fixture (StaticPool :memory:).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

import main as app_main
from config import reload_settings
from database import get_db
from models import User


TEST_BOOTSTRAP_TOKEN = "test-deployment-bootstrap-token-32+chars-min-length-ok"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client: TestClient, username: str = "admin", password: str = "123456") -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def enable_bootstrap_token(monkeypatch, token: str = TEST_BOOTSTRAP_TOKEN) -> None:
    """Inject the deployment bootstrap token into settings for the test."""
    monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN", token)
    reload_settings()


def _db():
    return app_main.app.dependency_overrides[get_db]()


def user_id_by_username(username: str) -> int:
    return _db().query(User).filter_by(username=username).first().id


def bootstrap_platform_admin(client: TestClient, monkeypatch, username: str = "admin",
                             token: str = TEST_BOOTSTRAP_TOKEN) -> str:
    """Make `username` the first platform_admin via the deployment-token bootstrap."""
    import rbac as rbac_service
    enable_bootstrap_token(monkeypatch, token)
    # 确保系统角色（platform_admin）存在于隔离库
    rbac_service.ensure_system_rbac(_db())
    tok = login(client, username)
    r = client.post("/api/governance/system/bootstrap",
                    json={"bootstrap_token": token}, headers=auth(tok))
    assert r.status_code == 200, r.text
    return tok


def create_tenant(client: TestClient, admin_token: str, code: str, name: str) -> int:
    r = client.post("/api/tenants", json={"code": code, "name": name},
                    headers=auth(admin_token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def bootstrap_orphan_governor(client: TestClient, admin_token: str, tenant_id: int,
                              target_user_id: int, reason: str = "governance init") -> dict:
    r = client.post(f"/api/governance/system/orphans/{tenant_id}/governor",
                    json={"target_user_id": target_user_id, "reason": reason},
                    headers=auth(admin_token))
    assert r.status_code == 200, r.text
    return r.json()
