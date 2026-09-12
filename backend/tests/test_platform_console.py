"""Phase 13.3 — AI 平台配置台（只读快照 + REST）。

覆盖：
- 快照结构：config / summary / providers / models / routing / notes
- **密钥红线**：注入环境变量后，密钥值绝不出现在响应任何位置；只回报
  secret_ref 与 secret_configured
- 未配置的启用 Provider 如实进入 unresolved_secret_providers
- 路由敏感键递归脱敏
- 配置目录无效 → PlatformConsoleError（HTTP 503 如实上报，不静默兜底）
- REST 门禁：未登录 401 / member 403 / admin 200

隔离：临时配置目录副本（不触碰真实 packages/config）；HTTP 用内存 SQLite。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
import main as app_main
from platform_console import (
    SAVEABLE_KINDS,
    SENSITIVE_PLACEHOLDER,
    PlatformConsoleError,
    SecretWriteRejected,
    _sanitize,
    _scan_for_secrets,
    ai_platform_snapshot,
    save_ai_config,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_SRC = REPO_ROOT / "packages" / "config"
SECRET_VALUE = "super-secret-value-do-not-leak-xyz"
SECRET_ENV = "PLATFORM_CONSOLE_DEMO_KEY"


@pytest.fixture()
def cfg_dir(tmp_path):
    """packages/config 的临时副本，供测试安全改写。"""
    dst = tmp_path / "config"
    shutil.copytree(CONFIG_SRC, dst)
    return dst


def _rewrite_first_provider(cfg_dir: Path, filename: str, **changes):
    path = cfg_dir / filename
    data = json.loads(path.read_text(encoding="utf-8"))
    data["providers"][0].update(changes)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data["providers"][0]


class TestSnapshotShape:

    def test_snapshot_has_expected_sections(self, cfg_dir):
        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        assert set(snap) >= {"config", "summary", "providers", "models", "routing",
                             "notes"}
        assert snap["config"]["config_dir"] == str(cfg_dir)
        assert snap["config"]["files"]["providers"].endswith(".json")
        assert snap["summary"]["providers_total"] == len(snap["providers"])
        assert snap["summary"]["models_total"] == len(snap["models"])
        assert snap["providers"] and snap["models"]
        assert any("密钥永不外泄" in note for note in snap["notes"])

    def test_provider_row_fields(self, cfg_dir):
        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        row = snap["providers"][0]
        assert {"provider_id", "display_name", "adapter", "enabled",
                "capabilities", "model_count", "secret_ref",
                "secret_configured"} <= set(row)
        assert isinstance(row["model_count"], int)

    def test_model_row_fields(self, cfg_dir):
        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        row = snap["models"][0]
        assert {"model_id", "provider_id", "display_name", "enabled",
                "capabilities", "context_window"} <= set(row)


class TestSecretRedaction:

    def test_secret_value_never_returned(self, cfg_dir, monkeypatch):
        monkeypatch.setenv(SECRET_ENV, SECRET_VALUE)
        _rewrite_first_provider(cfg_dir, "providers.example.json",
                                api_key_ref=f"env:{SECRET_ENV}", enabled=True)

        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        blob = json.dumps(snap, ensure_ascii=False)
        assert SECRET_VALUE not in blob

        row = snap["providers"][0]
        assert row["secret_ref"] == f"env:{SECRET_ENV}"
        assert row["secret_backend"] == "env"
        assert row["secret_name"] == SECRET_ENV
        assert row["secret_configured"] is True

    def test_missing_secret_reported_as_unresolved(self, cfg_dir, monkeypatch):
        monkeypatch.delenv(SECRET_ENV, raising=False)
        provider = _rewrite_first_provider(
            cfg_dir, "providers.example.json",
            api_key_ref=f"env:{SECRET_ENV}", enabled=True)

        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        row = next(r for r in snap["providers"]
                   if r["provider_id"] == provider["id"])
        assert row["secret_configured"] is False
        assert row["provider_id"] in snap["summary"]["unresolved_secret_providers"]

    def test_non_env_secret_backend_reports_unknown(self, cfg_dir):
        _rewrite_first_provider(cfg_dir, "providers.example.json",
                                api_key_ref="vault:secret/data/starsea#api_key")
        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        row = snap["providers"][0]
        assert row["secret_backend"] == "vault"
        assert row["secret_configured"] is None  # 不猜测，如实置未知

    def test_routing_sensitive_keys_redacted(self, cfg_dir):
        path = cfg_dir / "routing.example.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["api_key"] = "plaintext-should-be-dropped"
        data["nested"] = {"webhook_token": "abc", "keep": "ok"}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")

        snap = ai_platform_snapshot(config_dir=str(cfg_dir))
        routing = snap["routing"]
        assert routing["api_key"] == SENSITIVE_PLACEHOLDER
        assert routing["nested"]["webhook_token"] == SENSITIVE_PLACEHOLDER
        assert routing["nested"]["keep"] == "ok"
        assert "plaintext-should-be-dropped" not in json.dumps(snap)

    @pytest.mark.parametrize("key", [
        "api_key", "API-KEY", "secret", "access_token", "Password",
        "credential_id", "Authorization",
    ])
    def test_sanitize_matches_sensitive_key_patterns(self, key):
        assert _sanitize({key: "x"})[key] == SENSITIVE_PLACEHOLDER

    def test_sanitize_keeps_normal_keys_and_lists(self):
        assert _sanitize({"primary": "a/b", "fallback": ["c/d"]}) == {
            "primary": "a/b", "fallback": ["c/d"]}


class TestConfigErrors:

    def test_invalid_config_dir_raises(self, tmp_path):
        empty = tmp_path / "empty-config"
        empty.mkdir()
        with pytest.raises(PlatformConsoleError):
            ai_platform_snapshot(config_dir=str(empty))


# --------------------------------------------------------------------------- #
# HTTP 面
# --------------------------------------------------------------------------- #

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


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


class TestPlatformHttp:

    def test_unauth_401(self, client):
        c, _db = client
        assert c.get("/api/platform/ai-config").status_code == 401

    def test_member_forbidden(self, client):
        c, _db = client
        r = c.get("/api/platform/ai-config", headers=_auth(c, "member"))
        assert r.status_code == 403, r.text

    def test_admin_gets_snapshot(self, client):
        c, _db = client
        r = c.get("/api/platform/ai-config", headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["summary"]["providers_total"] >= 1
        assert "routing" in body
        # 纵深防御：真实配置里也不应出现任何形如明文密钥的字段
        assert "api_key" not in json.dumps(body["routing"]).lower() or \
            SENSITIVE_PLACEHOLDER in json.dumps(body["routing"])


# --------------------------------------------------------------------------- #
# 写入收口（Phase 13.3 收口）
# --------------------------------------------------------------------------- #

class TestWriteBackUnit:

    def test_save_updates_file_and_refreshes_snapshot(self, cfg_dir):
        path = cfg_dir / "providers.example.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["providers"][0]["enabled"] = True

        snap = save_ai_config("providers", data, config_dir=str(cfg_dir),
                              apply_to_runtime=False)
        # 文件已落盘
        reread = json.loads(path.read_text(encoding="utf-8"))
        assert reread["providers"][0]["enabled"] is True
        # 快照反映新值（配置文件用 id，快照用 provider_id）
        row = next(r for r in snap["providers"]
                   if r["provider_id"] == data["providers"][0]["id"])
        assert row["enabled"] is True

    def test_save_rejects_literal_secret_key(self, cfg_dir):
        data = json.loads(
            (cfg_dir / "providers.example.json").read_text(encoding="utf-8"))
        # 48 个 A：纯字母、无 key/secret 等敏感子串，仅用于触发值启发式
        data["providers"][0]["api_key"] = "A" * 48
        with pytest.raises(SecretWriteRejected):
            save_ai_config("providers", data, config_dir=str(cfg_dir),
                          apply_to_runtime=False)
        # 原子写：临时文件应已清理，原文件未改动
        assert not list(cfg_dir.glob(".*.write.*.tmp"))

    def test_save_rejects_literal_secret_value(self, cfg_dir):
        data = json.loads(
            (cfg_dir / "providers.example.json").read_text(encoding="utf-8"))
        data["providers"][0]["metadata"] = {"note": "A" * 48}
        with pytest.raises(SecretWriteRejected):
            save_ai_config("providers", data, config_dir=str(cfg_dir),
                          apply_to_runtime=False)

    def test_save_rejects_invalid_schema(self, cfg_dir):
        bad = {"providers": [{"display_name": "缺 id", "adapter": "openai_compat"}]}
        with pytest.raises(PlatformConsoleError):
            save_ai_config("providers", bad, config_dir=str(cfg_dir),
                          apply_to_runtime=False)

    def test_save_rejects_unknown_kind(self, cfg_dir):
        with pytest.raises(PlatformConsoleError):
            save_ai_config("bogus", {}, config_dir=str(cfg_dir),
                          apply_to_runtime=False)

    def test_scan_for_secrets_detects_sensitive_key(self):
        with pytest.raises(SecretWriteRejected):
            _scan_for_secrets({"provider": {"secret": "x"}})

    def test_scan_for_secrets_allows_reference_only(self):
        # api_key_ref 这种引用字符串不应被值启发式误伤
        _scan_for_secrets({"providers": [
            {"api_key_ref": "env:DEMO_PROVIDER_REF", "base_url": "https://x.test/v1"}]})
        # 普通长串（非密钥前缀 / 非纯 base64>=48）不误报
        _scan_for_secrets({"note": "这是一段普通的中文配置说明文本，长度超过四十八个字符用于验证不会误判为密钥内容"})


class TestPlatformWriteHttp:

    @staticmethod
    def _fake_save(monkeypatch, cfg_dir):
        import routers.platform as rp
        real = rp.save_ai_config

        def fake(kind, payload, *, config_dir=None, apply_to_runtime=True):
            return real(kind, payload, config_dir=str(cfg_dir),
                        apply_to_runtime=False)

        # 重定向「路由模块内」的 save_ai_config 引用（避免污染真实 packages/config）
        monkeypatch.setattr(rp, "save_ai_config", fake)

    def test_unauth_401(self, client):
        c, _db = client
        r = c.post("/api/platform/ai-config/providers",
                   json={"payload": {"providers": []}})
        assert r.status_code == 401

    def test_member_forbidden(self, client):
        c, _db = client
        # member 在鉴权层即被拒（403），不会到达写逻辑
        r = c.post("/api/platform/ai-config/providers",
                   json={"payload": {"providers": []}}, headers=_auth(c, "member"))
        assert r.status_code == 403, r.text

    def test_admin_write_ok(self, client, cfg_dir, monkeypatch):
        c, _db = client
        self._fake_save(monkeypatch, cfg_dir)
        payload = json.loads(
            (cfg_dir / "providers.example.json").read_text(encoding="utf-8"))
        payload["providers"][0]["enabled"] = True
        r = c.post("/api/platform/ai-config/providers",
                   json={"payload": payload}, headers=_auth(c))
        assert r.status_code == 200, r.text
        assert "summary" in r.json()

    def test_admin_write_rejects_secret(self, client, cfg_dir, monkeypatch):
        c, _db = client
        self._fake_save(monkeypatch, cfg_dir)
        payload = json.loads(
            (cfg_dir / "providers.example.json").read_text(encoding="utf-8"))
        payload["providers"][0]["api_key"] = "A" * 48
        r = c.post("/api/platform/ai-config/providers",
                   json={"payload": payload}, headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_admin_write_unknown_kind_404(self, client, cfg_dir, monkeypatch):
        c, _db = client
        self._fake_save(monkeypatch, cfg_dir)
        r = c.post("/api/platform/ai-config/bogus",
                   json={"payload": {}}, headers=_auth(c))
        assert r.status_code == 404, r.text
