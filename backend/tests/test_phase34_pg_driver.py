"""Phase 34.7 — PostgreSQL 驱动显式化（CI 实证缺陷回归锁）。

背景：新版 SQLAlchemy 对无驱动的 ``postgresql://`` 默认回退到 psycopg(v3)，
而本仓库依赖清单提供的是 ``psycopg2-binary``，导致 CI ``test-postgres`` 在
``database.py`` 导入期即 ``ModuleNotFoundError: No module named 'psycopg'``
（发生在任何业务代码之前）。修复：无驱动时固定为 ``postgresql+psycopg2://``。
"""
from database import _normalize_pg_driver


def test_bare_postgresql_url_is_pinned_to_psycopg2():
    assert _normalize_pg_driver("postgresql://bid@localhost:5432/bid") == \
        "postgresql+psycopg2://bid@localhost:5432/bid"


def test_explicit_driver_urls_are_preserved():
    assert _normalize_pg_driver("postgresql+psycopg2://u:p@h:5432/d") == \
        "postgresql+psycopg2://u:p@h:5432/d"
    assert _normalize_pg_driver("postgresql+psycopg://u:p@h:5432/d") == \
        "postgresql+psycopg://u:p@h:5432/d"


def test_non_postgres_urls_are_untouched():
    assert _normalize_pg_driver("sqlite:///x.db") == "sqlite:///x.db"
