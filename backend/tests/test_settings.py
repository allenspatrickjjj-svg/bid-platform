"""V1.0-37 configuration contract regression tests."""
from pathlib import Path
import pytest
from pydantic import ValidationError
from config import Settings, get_settings, reload_settings

@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for field in Settings.model_fields.values():
        monkeypatch.delenv(field.alias, raising=False)
    get_settings.cache_clear()


def test_defaults():
    s = Settings()
    assert s.env == "dev" and s.port == 8000
    assert s.session_ttl_hours == 12 and s.is_sqlite and s.log_level == "INFO"


def test_env_beats_dotenv_beats_defaults(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("PORT=8123\nHOST=localhost\nUNRELATED_KEY=ignored\n", encoding="utf-8")
    monkeypatch.setenv("PORT", "9123")
    s = Settings(_env_file=env)
    assert (s.port, s.host, s.env) == (9123, "localhost", "dev")


def test_path_independent_of_cwd(tmp_path, monkeypatch):
    import config
    configured = Path(config.__file__).resolve().parents[1] / ".env"
    # Restore production path; never modify the user's actual .env.
    monkeypatch.setitem(Settings.model_config, "env_file", str(configured))
    monkeypatch.chdir(tmp_path)
    assert Path(Settings.model_config["env_file"]).is_absolute()
    assert Path(Settings.model_config["env_file"]) == configured


@pytest.mark.parametrize("env", ["prod", "production", "PROD"])
@pytest.mark.parametrize("key", ["", "   "])
def test_prod_rejects_missing_or_blank_secret(env, key):
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(APP_ENV=env, SECRET_KEY=key)


def test_prod_web_does_not_require_mcp_token():
    assert Settings(
        APP_ENV="prod", SECRET_KEY="test-only",
        bid_system_bootstrap_token="test-bootstrap-token-32-chars-minimum-length-required-ok",
    ).mcp_auth_token == ""


def test_reload_is_single_source(monkeypatch):
    old = get_settings()
    monkeypatch.setenv("PORT", "9124")
    assert get_settings() is old and old.port == 8000
    new = reload_settings()
    assert new is get_settings() and new is not old and new.port == 9124


@pytest.mark.parametrize("mode", ["token", "launcher", "unknown"])
@pytest.mark.parametrize("token", ["", "   "])
def test_mcp_missing_token_denies(mode, token, monkeypatch):
    from mcp_transport import resolve_auth_provider
    monkeypatch.setenv("MCP_AUTH_MODE", mode)
    monkeypatch.setenv("MCP_AUTH_TOKEN", token)
    monkeypatch.setenv("MCP_LAUNCHER_TENANT_ID", "1")
    reload_settings()
    assert resolve_auth_provider()({"token": "untrusted", "tenant_id": 1}) is None


def test_secrets_not_in_repr_or_validation_text():
    assert "sensitive-test-value" not in repr(Settings(SECRET_KEY="sensitive-test-value"))
    with pytest.raises(ValidationError) as exc:
        Settings(APP_ENV="prod", SECRET_KEY="", ADMIN_PASSWORD="sensitive-test-value")
    assert "sensitive-test-value" not in str(exc.value)


def test_typed_invalid_port_rejected():
    with pytest.raises(ValidationError):
        Settings(PORT="not-a-number")


def test_constructor_field_names():
    assert Settings(
        env="production", secret_key="test-only",
        bid_system_bootstrap_token="test-bootstrap-token-32-chars-minimum-length-required-ok",
    ).is_production


def test_provider_env_resolver_stays_independent(tmp_path, monkeypatch):
    from ai.adapters.secrets import EnvSecretResolver
    from ai.errors import SecretResolutionError
    env = tmp_path / ".env"
    env.write_text("V37_PROVIDER_KEY=dotenv-only\n", encoding="utf-8")
    Settings(_env_file=env)
    monkeypatch.delenv("V37_PROVIDER_KEY", raising=False)
    with pytest.raises(SecretResolutionError):
        EnvSecretResolver().resolve("env:V37_PROVIDER_KEY")
