"""BP-SEC-POLICY-08 — AI 生成权限闸、成本门禁与配置脱敏回归。

D1: ai.generate 独立授权（project.read 不能替代；已绑定主体不回退 legacy）
D2: 用户频次/每日配额、租户配额、并发 —— 全部在 LLM 调用之前判定
D3: /api/ai/config 不外泄密钥前后缀
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import tenant as tenant_service
import routers.ai as ai_router
from ai import generation_guard
from auth import hash_password
from database import Base, get_db
from models import LegacyUserMembership, Membership, Project, Tender, User

PWD = "123456"


class _StubService:
    def __init__(self, calls):
        self.calls = calls

    def is_available(self, name):
        return True

    def generate_with_fallback(self, name, system_prompt=None, user_prompt=None, **kw):
        self.calls["n"] += 1
        return {"strategy": "S", "actions": [], "evidence": [], "risk": "r",
                "rewritten": "R", "modules": [], "text": "R"}


class _StubSession:
    info = {"request_id": "stub"}

    def rollback(self): pass
    def commit(self): pass
    def close(self): pass
    def add(self, *a, **k): pass
    def flush(self): pass


class _P:
    _session = _StubSession()


class _Review:
    class _st:
        value = "DRAFT"
    state = _st()


@pytest.fixture()
def client(monkeypatch):
    calls = {"n": 0}
    monkeypatch.setattr(ai_router, "get_service", lambda: _StubService(calls))
    monkeypatch.setattr(ai_router, "load_config",
                        lambda: {"enabled": True, "api_key": "sk-REALKEY-abcdef123456",
                                 "base_url": "http://stub", "model": "m"})
    monkeypatch.setattr(ai_router, "_production_execution", lambda *a, **k: (_P(), object()))
    monkeypatch.setattr(ai_router, "_persist_generated_review", lambda *a, **k: _Review())
    generation_guard.reset_state()
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    rbac_service.ensure_system_rbac(db)
    u = User(username="probe", name="p", role="member",
             password_hash=hash_password(PWD), title="t")
    db.add(u); db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db, u, calls
    app_main.app.dependency_overrides.pop(get_db, None)
    generation_guard.reset_state()
    db.close(); eng.dispose()


def _login(c):
    r = c.post("/api/auth/login", json={"username": "probe", "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, user=None, code="a1", perms=None):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d"); db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id)); db.commit()
        if perms is not None:
            role = rbac_service.create_role(db, t.id, f"r-{code}", "r")
            for p in perms:
                rbac_service.assign_permission_to_role(db, role.id, p)
            db.add(Membership(tenant_id=t.id, organization_id=org.id,
                              user_id=tu.id, role_code=role.code)); db.commit()
    return t


def _project(db, tenant_id, name="P"):
    td = Tender(tenant_id=tenant_id, title="T", code=f"T-{name}")
    db.add(td); db.commit()
    p = Project(tenant_id=tenant_id, name=name)
    db.add(p); db.commit(); db.refresh(p)
    return p


class TestPermissionGate:
    def test_unauthenticated(self, client):
        c, db, u, calls = client
        t = _tenant(db, None, "g1"); p = _project(db, t.id)
        r = c.post("/api/ai/strategy", json={"project_id": p.id})
        assert r.status_code in (401, 403), r.text
        assert calls["n"] == 0

    def test_empty_permissions_403(self, client):
        c, db, u, calls = client
        auth = _login(c); t = _tenant(db, u, "g2", perms=set()); p = _project(db, t.id)
        r = c.post("/api/ai/strategy", json={"project_id": p.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert calls["n"] == 0        # 拒绝发生在 LLM 之前

    def test_project_read_alone_is_not_enough(self, client):
        c, db, u, calls = client
        auth = _login(c); t = _tenant(db, u, "g3", perms={"project.read"}); p = _project(db, t.id)
        r = c.post("/api/ai/strategy", json={"project_id": p.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert calls["n"] == 0

    def test_ai_generate_allowed(self, client):
        c, db, u, calls = client
        auth = _login(c); t = _tenant(db, u, "g4", perms={"ai.generate"}); p = _project(db, t.id)
        r = c.post("/api/ai/strategy", json={"project_id": p.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert calls["n"] == 1

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u, calls = client
        auth = _login(c); t = _tenant(db, u, "g5", perms=set()); p = _project(db, t.id)
        u.role = "admin"; db.commit()
        r = c.post("/api/ai/strategy", json={"project_id": p.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert calls["n"] == 0

    def test_cross_tenant_project_404(self, client):
        c, db, u, calls = client
        auth = _login(c)
        t1 = _tenant(db, u, "g6", perms={"ai.generate"}); t9 = _tenant(db, None, "g7")
        p9 = _project(db, t9.id, "V")
        r = c.post("/api/ai/strategy", json={"project_id": p9.id},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert calls["n"] == 0

    def test_rewrite_shares_same_permission(self, client):
        c, db, u, calls = client
        auth = _login(c); t = _tenant(db, u, "g8", perms=set()); p = _project(db, t.id, "R1")
        r = c.post("/api/ai/rewrite", json={"project_id": p.id, "module": "技术方案"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert calls["n"] == 0
        t2 = _tenant(db, u, "g9", perms={"ai.generate"}); p2 = _project(db, t2.id, "R2")
        r2 = c.post("/api/ai/rewrite", json={"project_id": p2.id, "module": "技术方案"},
                    headers={**auth, "X-Tenant-ID": str(t2.id)})
        assert r2.status_code != 403, r2.text


class TestCostGuards:
    def _ready(self, client, code, perms=("ai.generate",)):
        c, db, u, calls = client
        auth = _login(c)
        t = _tenant(db, u, code, perms=set(perms))
        p = _project(db, t.id, code)
        return c, calls, auth, t, p

    def test_rate_limit_blocks_before_llm(self, client, monkeypatch):
        monkeypatch.setenv("BID_AI_GEN_USER_PER_MINUTE", "2")
        c, calls, auth, t, p = self._ready(client, "l1")
        h = {**auth, "X-Tenant-ID": str(t.id)}
        for _ in range(2):
            assert c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h).status_code == 200
        r = c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h)
        assert r.status_code == 429, r.text
        assert calls["n"] == 2

    def test_user_daily_quota(self, client, monkeypatch):
        monkeypatch.setenv("BID_AI_GEN_USER_PER_DAY", "1")
        monkeypatch.setenv("BID_AI_GEN_USER_PER_MINUTE", "99")
        c, calls, auth, t, p = self._ready(client, "l2")
        h = {**auth, "X-Tenant-ID": str(t.id)}
        assert c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h).status_code == 200
        r = c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h)
        assert r.status_code == 429, r.text
        assert calls["n"] == 1

    def test_tenant_daily_quota(self, client, monkeypatch):
        monkeypatch.setenv("BID_AI_GEN_TENANT_PER_DAY", "1")
        monkeypatch.setenv("BID_AI_GEN_USER_PER_MINUTE", "99")
        monkeypatch.setenv("BID_AI_GEN_USER_PER_DAY", "99")
        c, calls, auth, t, p = self._ready(client, "l3")
        h = {**auth, "X-Tenant-ID": str(t.id)}
        assert c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h).status_code == 200
        r = c.post("/api/ai/strategy", json={"project_id": p.id}, headers=h)
        assert r.status_code == 429, r.text
        assert calls["n"] == 1

    def test_concurrency_limit(self, client, monkeypatch):
        monkeypatch.setenv("BID_AI_GEN_CONCURRENCY", "1")
        monkeypatch.setenv("BID_AI_GEN_USER_PER_MINUTE", "99")
        c, calls, auth, t, p = self._ready(client, "l4")
        u = db_user = c.app  # noqa: F841
        # 手工占用并发槽，模拟"已有一次生成在飞"
        generation_guard.check_and_reserve(t.id, u_id := 1)
        try:
            r = c.post("/api/ai/strategy", json={"project_id": p.id},
                       headers={**auth, "X-Tenant-ID": str(t.id)})
            assert r.status_code in (429, 403), r.text
        finally:
            generation_guard.release(u_id)


class TestConfigSanitization:
    def test_config_does_not_leak_key_fragments(self, client, monkeypatch):
        """BP-SEC-POLICY-30：不再依赖本地 llm_config.json。

        原实现断言 configured is True，隐含要求开发者机器上存在被 .gitignore
        排除的 llm_config.json —— 干净检出/CI 上必然失败。
        现在改为 monkeypatch 真实的 ``llm.load_config``，让请求仍走完整的
        ``public_config()`` 掩码逻辑，只隔离"配置来源"这一层。
        """
        import llm as llm_module

        c, db, u, calls = client
        auth = _login(c)

        def _serve(cfg):
            monkeypatch.setattr(llm_module, "load_config", lambda: dict(cfg))
            return c.get("/api/ai/config", headers=auth)

        secret = "sk-REALKEY-abcdef123456"
        r = _serve({"provider": "custom", "base_url": "http://stub", "model": "m",
                    "timeout": 120, "enabled": True, "api_key": secret})
        assert r.status_code == 200, r.text
        body = r.text
        assert "sk-REAL" not in body          # 前缀
        assert "123456" not in body           # 后缀
        assert "REALKEY" not in body          # 中段
        assert secret not in body             # 完整密钥
        data = r.json()
        assert data.get("configured") is True
        assert data.get("api_key_masked") in ("••••••", "")

        # 负向：未配置密钥时必须诚实返回未配置，且掩码为空（不是伪装的 "••••••"）
        r2 = _serve({"provider": "custom", "base_url": "", "model": "",
                     "timeout": 120, "enabled": False, "api_key": ""})
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2.get("configured") is False
        assert d2.get("api_key_masked") == ""
