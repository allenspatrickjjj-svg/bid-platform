"""pytest 共享配置：路径注入。

工厂函数与配置助手在 helpers.py（测试模块显式导入）。
"""
import sys
from pathlib import Path

import pytest

# 让 `import ai` 与 `import helpers` 在任意目录执行 pytest 时都可用
BACKEND_DIR = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(scope="session", autouse=True)
def _ensure_real_db_initialized():
    """会话开始时按「应用启动行为」初始化真实库（幂等）。

    V1.0-38 起数据库初始化从 `import main` 的顶层副作用移入 ASGI lifespan，
    因此干净环境（CI 全新 checkout，backend/ 下没有 bid_platform.db）里
    任何测试都不会再顺带建表。测试隔离守卫
    `test_test_isolation.py::TestRealDatabaseSurvives` 的语义是
    「经历前面所有测试后真实库的表必须还在」，它必须先有一个真实库，
    否则会把「从未建库」误报成「被测试清空」。

    这里在会话最开始跑一次 init_db()，等价于应用启动；随后若真有测试对真实
    engine 执行 drop_all，守卫依旧会因无表而失败 —— 红线检测能力不削弱。
    """
    import database
    database.init_db()
    yield


# V1.0-37 — 集中配置：Settings 是 lru_cache 单例。
# 每项测试前后隔离缓存；单项测试中修改环境后需显式 reload_settings()。
@pytest.fixture(autouse=True)
def _reset_settings_cache():
    from config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
