"""backup.config.backup_snapshot / restore_snapshot 单元测试。

覆盖：SQLite 拷贝与恢复、PostgreSQL pg_dump/psql 成功与失败分支。
所有 PG 路径均 mock subprocess，不依赖真实数据库或 PostgreSQL 客户端。
"""
from __future__ import annotations

import os

import pytest

from config import backup, reload_settings


@pytest.fixture(autouse=True)
def _reset_settings():
    # 每个测试结束后重置配置缓存，避免 PG 连接串泄漏到其它测试。
    yield
    reload_settings()


def _set_db(monkeypatch, url: str):
    monkeypatch.setenv("DATABASE_URL", url)
    reload_settings()


def test_sqlite_backup_creates_file(tmp_path, monkeypatch):
    db = tmp_path / "bid_platform.db"
    db.write_bytes(b"sqlite-magic")
    _set_db(monkeypatch, f"sqlite:///{db}")

    res = backup.backup_snapshot(str(tmp_path / "backups"))
    assert res.ok, res.detail
    assert res.path.endswith(".db")
    assert os.path.isfile(res.path)
    assert res.path != str(db)


def test_sqlite_restore_copies_snapshot_to_db_path(tmp_path, monkeypatch):
    src = tmp_path / "src.db"
    src.write_bytes(b"original-data")
    _set_db(monkeypatch, f"sqlite:///{src}")

    snap = backup.backup_snapshot(str(tmp_path / "backups"))
    assert snap.ok

    # 将 DATABASE_URL 切到一个新文件，恢复应把快照拷回该路径。
    dst = tmp_path / "dst.db"
    _set_db(monkeypatch, f"sqlite:///{dst}")
    res = backup.restore_snapshot(snap.path)
    assert res.ok, res.detail
    assert dst.read_bytes() == b"original-data"


def test_pg_backup_success_passes_pgpassword(tmp_path, monkeypatch):
    _set_db(monkeypatch, "postgresql://user:secret@localhost:5432/mydb")

    captured = {}

    class _Proc:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = kwargs.get("env", {})
        return _Proc()

    monkeypatch.setattr(backup.subprocess, "run", _fake_run)
    res = backup.backup_snapshot(str(tmp_path / "backups"))
    assert res.ok, res.detail
    assert res.path.endswith(".sql")
    assert captured["cmd"][0] == "pg_dump"
    assert captured["env"].get("PGPASSWORD") == "secret"


def test_pg_backup_missing_client(tmp_path, monkeypatch):
    _set_db(monkeypatch, "postgresql://user:secret@localhost:5432/mydb")

    def _fake_run(cmd, **kwargs):
        raise FileNotFoundError("pg_dump")

    monkeypatch.setattr(backup.subprocess, "run", _fake_run)
    res = backup.backup_snapshot(str(tmp_path / "backups"))
    assert not res.ok
    assert "pg_dump 未安装" in res.detail


def test_pg_backup_nonzero_returncode(tmp_path, monkeypatch):
    _set_db(monkeypatch, "postgresql://user:secret@localhost:5432/mydb")

    class _Proc:
        returncode = 1
        stderr = "permission denied"

    def _fake_run(cmd, **kwargs):
        return _Proc()

    monkeypatch.setattr(backup.subprocess, "run", _fake_run)
    res = backup.backup_snapshot(str(tmp_path / "backups"))
    assert not res.ok
    assert "pg_dump 失败" in res.detail


def test_pg_restore_success(tmp_path, monkeypatch):
    _set_db(monkeypatch, "postgresql://user:secret@localhost:5432/mydb")
    snap = tmp_path / "bid_platform_20260101_000000.sql"
    snap.write_text("SELECT 1;")

    captured = {}

    class _Proc:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Proc()

    monkeypatch.setattr(backup.subprocess, "run", _fake_run)
    res = backup.restore_snapshot(str(snap))
    assert res.ok, res.detail
    assert captured["cmd"][0] == "psql"


def test_backup_missing_source_file(tmp_path, monkeypatch):
    db = tmp_path / "absent.db"  # 不存在
    _set_db(monkeypatch, f"sqlite:///{db}")
    res = backup.backup_snapshot(str(tmp_path / "backups"))
    assert not res.ok
    assert "不存在" in res.detail
