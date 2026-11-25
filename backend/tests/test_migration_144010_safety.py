"""TP-03 — 144010 迁移归属与降级安全（SQLite 侧；PG 侧见 MIGRATION-SAFETY.md）。"""
from __future__ import annotations

import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

COLS = ("content", "version", "updated_at", "applied_at")


@pytest.fixture()
def url(tmp_path):
    return f"sqlite:///{tmp_path/'m.db'}"


def _cfg(url):
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _cols(url):
    return {c["name"] for c in inspect(create_engine(url)).get_columns("scheme_modules")}


def _prov(url):
    eng = create_engine(url)
    try:
        with eng.connect() as c:
            if not c.execute(text(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name='schema_column_provenance'")).first():
                return []
            return list(c.execute(text(
                "SELECT object_type, object_name FROM schema_column_provenance")))
    finally:
        eng.dispose()


def test_upgrade_adds_columns_and_records_ownership(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144010")
    assert set(COLS) <= _cols(url)
    kinds = {r[0] for r in _prov(url)}
    assert "column" in kinds        # 144011 会追加 table 归属，故只断言包含
    cmd = __import__("alembic.script", fromlist=["ScriptDirectory"])
    heads = cmd.ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1        # 单一 head；接续 144011 后仍需唯一


def test_repeat_upgrade_is_noop(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144010")
    command.upgrade(cfg, "144010")
    assert set(COLS) <= _cols(url)


def test_downgrade_drops_owned_columns(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144010")
    command.downgrade(cfg, "144009")
    assert "content" not in _cols(url)


def test_downgrade_keeps_preexisting_columns(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144009")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("ALTER TABLE scheme_modules ADD COLUMN content TEXT"))
        c.execute(text("ALTER TABLE scheme_modules ADD COLUMN version INTEGER NOT NULL DEFAULT 0"))
        c.execute(text("ALTER TABLE scheme_modules ADD COLUMN updated_at VARCHAR"))
        c.execute(text("ALTER TABLE scheme_modules ADD COLUMN applied_at VARCHAR"))
    eng.dispose()
    command.upgrade(cfg, "144010")
    assert {r[0] for r in _prov(url)} == {"preexisting"}
    command.downgrade(cfg, "144009")
    assert "content" in _cols(url)          # 预存在列必须保留


def test_downgrade_refuses_without_provenance(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144010")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP TABLE schema_column_provenance"))
    eng.dispose()
    with pytest.raises(Exception) as ei:
        command.downgrade(cfg, "144009")
    assert "拒绝降级" in str(ei.value)


def test_incompatible_preexisting_column_rejected(url):
    cfg = _cfg(url)
    command.upgrade(cfg, "144009")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("ALTER TABLE scheme_modules ADD COLUMN content INTEGER"))
    eng.dispose()
    with pytest.raises(Exception) as ei:
        command.upgrade(cfg, "144010")
    assert "不兼容" in str(ei.value)
