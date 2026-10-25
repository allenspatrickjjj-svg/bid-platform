"""Phase 48 — Wave G（收口）：平台配置 / 运维备份的脱敏审计证据。

只覆盖两条**成本低但价值高**的路径（其余 6 个端点由静态守卫 + 既有域测试覆盖）：
- `PUT/POST /api/platform/ai-config/{kind}`：写配置 → 治理事件，**不含密钥值**；
- `POST /api/ops/backup`：运维敏感动作 → 治理事件，**不泄露服务器路径**。
"""
from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import GovernanceEvent


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _admin(c) -> dict:
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _events(db, action: str):
    return db.query(GovernanceEvent).filter_by(action=action).all()


class TestPlatformConfigAudit:

    def test_update_config_records_kind_and_keys_only(self, client, monkeypatch):
        c, db = client
        import routers.platform as platform_router
        # 隔离磁盘写入：本用例只验证审计行为
        monkeypatch.setattr(platform_router, "save_ai_config",
                            lambda kind, payload: {"ok": True, "kind": kind})
        auth = _admin(c)
        secret = "sk-LEAK-9f3a2b1c"
        r = c.post("/api/platform/ai-config/providers", headers=auth,
                   json={"payload": {"default_provider": "deepseek",
                                     "api_key_ref": f"env:{secret}"}})
        assert r.status_code == 200, r.text
        rows = _events(db, "platform.ai_config_updated")
        assert len(rows) == 1
        reason = rows[0].reason or ""
        assert "kind=providers" in reason
        assert "default_provider" in reason and "api_key_ref" in reason
        assert secret not in reason, "配置审计不得包含密钥引用中的明文片段"


class TestOpsBackupAudit:

    def test_backup_records_event_without_path(self, client, monkeypatch):
        c, db = client
        import routers.ops as ops_router
        monkeypatch.setattr(
            ops_router, "backup_snapshot",
            lambda target_dir=None: types.SimpleNamespace(
                ok=True, path="/srv/secret/dir/backup-1.db",
                created_at="2026-10-25 14:00", detail="sqlite"))
        auth = _admin(c)
        r = c.post("/api/ops/backup", headers=auth)
        assert r.status_code == 200, r.text
        rows = _events(db, "ops.backup")
        assert len(rows) == 1
        reason = rows[0].reason or ""
        assert "created_at=2026-10-25 14:00" in reason
        assert "/srv/secret" not in reason, "备份审计不得泄露服务器路径"
