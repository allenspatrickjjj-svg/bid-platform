"""V1.0-33 — 默认启动账号的环境化口令策略测试（TD-03 加固）。

分支约定：
  - 开发/演示（APP_ENV 未设或非 prod）：admin/manager/member 三账号，统一口令 123456；
  - 生产（APP_ENV=prod）：只创建 admin；manager/member 演示账号绝不创建；
      * ADMIN_PASSWORD 已注入 → admin 使用该口令；
      * 未注入 → 生成一次性随机口令（不等于 123456），并在启动日志打印一次。

全部用例使用独立内存 SQLite + StaticPool，并 monkeypatch seed.SessionLocal，
绝不触碰真实库（V1.0-05 测试隔离红线）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from auth import verify_password
import seed as seed_mod
from models import User


@pytest.fixture()
def tmp_db(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    db = Session()
    yield db
    db.close()
    tmp_engine.dispose()


def _users_by_name(db):
    return {u.username: u for u in db.query(User).all()}


class TestDevDemoAccounts:
    def test_dev_creates_three_demo_users_with_demo_password(self, tmp_db, monkeypatch):
        monkeypatch.delenv("APP_ENV", raising=False)
        seed_mod.ensure_default_users()
        users = _users_by_name(tmp_db)
        assert set(users) == {"admin", "manager", "member"}
        for u in users.values():
            assert verify_password("123456", u.password_hash)

    def test_dev_is_idempotent(self, tmp_db, monkeypatch):
        monkeypatch.delenv("APP_ENV", raising=False)
        seed_mod.ensure_default_users()
        seed_mod.ensure_default_users()
        assert tmp_db.query(User).count() == 3


class TestProductionAdmin:
    @pytest.fixture(autouse=True)
    def _prod_bootstrap_token(self, monkeypatch):
        # prod 模式必须注入部署层引导令牌（V1.0 一次性系统引导硬约束）
        monkeypatch.setenv(
            "BID_SYSTEM_BOOTSTRAP_TOKEN",
            "test-bootstrap-token-32-chars-minimum-length-required-ok",
        )

    def test_prod_with_injected_password(self, tmp_db, monkeypatch):
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        monkeypatch.setenv("ADMIN_PASSWORD", "Str0ng!Injected-2026")
        seed_mod.ensure_default_users()
        users = _users_by_name(tmp_db)
        # 生产只建 admin，绝无演示账号
        assert set(users) == {"admin"}
        assert verify_password("Str0ng!Injected-2026", users["admin"].password_hash)
        assert not verify_password("123456", users["admin"].password_hash)

    def test_prod_without_password_generates_random_and_prints_once(
        self, tmp_db, monkeypatch, capsys
    ):
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
        seed_mod.ensure_default_users()
        admin = _users_by_name(tmp_db)["admin"]
        # 随机口令绝不等于弱口令
        assert not verify_password("123456", admin.password_hash)
        out = capsys.readouterr().out
        assert "一次性口令" in out
        assert "admin" in out

    def test_prod_random_password_is_distinct_across_runs(self, tmp_db, monkeypatch):
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
        seed_mod.ensure_default_users()
        first = _users_by_name(tmp_db)["admin"].password_hash

        # 全新库再跑一次（模拟另一次全新部署）→ 随机口令不应相同
        tmp_engine2 = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=tmp_engine2)
        Session2 = sessionmaker(bind=tmp_engine2)
        monkeypatch.setattr(seed_mod, "SessionLocal", Session2)
        seed_mod.ensure_default_users()
        db2 = Session2()
        second = db2.query(User).filter(User.username == "admin").one().password_hash
        assert first != second
        db2.close()
        tmp_engine2.dispose()

    def test_prod_existing_admin_is_not_reset_or_reprinted(
        self, tmp_db, monkeypatch, capsys
    ):
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        # 预置一个 admin（模拟升级/重启，账号已存在）
        existing_hash = seed_mod.hash_password("PreExisting!9")
        tmp_db.add(User(username="admin", name="管理员",
                        role="admin", title="系统管理员",
                        password_hash=existing_hash))
        tmp_db.commit()
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

        seed_mod.ensure_default_users()
        users = _users_by_name(tmp_db)
        assert set(users) == {"admin"}  # 不补建演示账号
        # 既有口令保持不变（未被随机口令覆盖）
        assert users["admin"].password_hash == existing_hash
        assert verify_password("PreExisting!9", users["admin"].password_hash)
        # 已存在 → 不应打印一次性口令
        assert "一次性口令" not in capsys.readouterr().out

    def test_production_marker_accepts_production_alias(self, tmp_db, monkeypatch):
        monkeypatch.setenv("APP_ENV", "PRODUCTION")
        monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
        monkeypatch.setenv("ADMIN_PASSWORD", "Alias!Prod-1")
        seed_mod.ensure_default_users()
        assert set(_users_by_name(tmp_db)) == {"admin"}
