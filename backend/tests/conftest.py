"""pytest 共享配置：路径注入 + 独立测试库隔离。

【默认 pytest 绝不触碰开发库】
``database`` 模块在导入时即依据 ``Settings.database_url`` 建立 engine，随后
``init_db()`` 会对其执行建表 / Alembic 迁移。历史上 conftest 的会话级 fixture
直接对**真实** ``backend/bid_platform.db`` 调 ``init_db()``，导致每次跑回归
都会初始化（并可能变更）开发库。

pytest 保证**先导入 conftest、再导入测试模块**，因此这里在模块顶层——早于
``database`` / ``config`` / ``main`` 的首次导入——把 ``DATABASE_URL`` 指向
会话级临时库，使默认 pytest 全程运行在独立测试库上。

开发库此后只允许被「隔离守卫」以**只读**方式指纹校验，用于证明它确实没被改动。

工厂函数与配置助手在 helpers.py（测试模块显式导入）。
"""
import hashlib
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

# 让 `import ai` 与 `import helpers` 在任意目录执行 pytest 时都可用
BACKEND_DIR = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# ---- 独立测试库：必须早于 database / config / main 首次导入 ----
DEV_DB_PATH = BACKEND_DIR / "bid_platform.db"
_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="bid-pytest-db-"))
TEST_DB_PATH = _TEST_DB_DIR / "test.db"
os.environ["DATABASE_URL"] = "sqlite:///" + TEST_DB_PATH.as_posix()


def _dev_db_fingerprint(path=None):
    """开发库只读指纹：存在性 / mtime / 字节 sha256 / schema / 各表行数。

    以 ``mode=ro`` 打开，物理上杜绝写入可能。本函数是隔离守卫校验开发库
    「未被改动」的唯一手段，且只读不改。
    """
    target = Path(path) if path is not None else DEV_DB_PATH
    if not target.exists():
        return {"exists": False}
    st = target.stat()
    digest = hashlib.sha256()
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    con = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True)
    try:
        tables = sorted(r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"))
        counts, schema = {}, []
        for t in tables:
            counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            schema.append((t, tuple(con.execute(f'PRAGMA table_info("{t}")'))))
    finally:
        con.close()
    return {"exists": True, "mtime_ns": st.st_mtime_ns, "size": st.st_size,
            "sha256": digest.hexdigest(), "tables": tables,
            "counts": counts, "schema": schema}


_DEV_DB_BEFORE = None


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """在独立临时库上完成「等价应用启动」的初始化，并全程守护开发库。

    V1.0-38 起数据库初始化从 ``import main`` 的顶层副作用移入 ASGI lifespan，
    因此测试会话需要显式初始化一次。这里初始化的是**临时测试库**而非开发库；
    会话结束时再比对开发库指纹，任何变更立即失败。
    """
    global _DEV_DB_BEFORE
    _DEV_DB_BEFORE = _dev_db_fingerprint(DEV_DB_PATH)
    import database
    action = database.init_db()
    info = {"action": action,
            "dev_db_path": str(DEV_DB_PATH),
            "test_db_path": str(TEST_DB_PATH),
            "engine_url": str(database.engine.url),
            "dev_db_before": _DEV_DB_BEFORE}
    yield info
    after = _dev_db_fingerprint(DEV_DB_PATH)
    assert after == _DEV_DB_BEFORE, (
        "默认 pytest 会话变更了开发库 backend/bid_platform.db（严格禁止）：\n"
        f"before={_DEV_DB_BEFORE}\nafter={after}")


@pytest.fixture(scope="session")
def dev_db_path():
    return DEV_DB_PATH


@pytest.fixture(scope="session")
def test_db_path():
    return TEST_DB_PATH


@pytest.fixture(scope="session")
def dev_db_snapshot():
    """会话开始时捕获的开发库指纹（供隔离守卫比对）。"""
    return _DEV_DB_BEFORE


@pytest.fixture(scope="session")
def fingerprint_db():
    return _dev_db_fingerprint


# V1.0-37 — 集中配置：Settings 是 lru_cache 单例。
# 每项测试前后隔离缓存；单项测试中修改环境后需显式 reload_settings()。
@pytest.fixture(autouse=True)
def _reset_settings_cache():
    from config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
