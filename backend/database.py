"""数据库连接与会话管理。

【V1.0-19】支持通过环境变量 DATABASE_URL 切换到 PostgreSQL 等生产数据库：
- 未设置 DATABASE_URL 时保持原 SQLite 行为（零安装即可运行，向后兼容）；
- 设置后（如 postgresql://user:pwd@host:5432/db）直接采用，不再附加 SQLite 专属参数。
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# V1.0-37 — 集中配置（roadmap 4.3）：DATABASE_URL 从 Settings 读取，
# 保留向后兼容：未设置时回落 SQLite 默认路径。
from config import get_settings as _get_settings

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bid_platform.db")


def _normalize_pg_driver(url: str) -> str:
    """把无显式驱动的 ``postgresql://`` 固定为 ``postgresql+psycopg2://``。

    原因（Phase 34.7 CI 实证）：新版 SQLAlchemy 对 ``postgresql://`` 的默认 DBAPI
    已回退到 psycopg(v3)，而本项目的依赖清单提供的是 ``psycopg2-binary``
    （requirements.txt）。不固定驱动时，CI/生产会在 ``create_engine`` 处直接
    ``ModuleNotFoundError: No module named 'psycopg'``（发生在导入期，早于任何业务代码）。

    显式化后：已带驱动的 URL（``+psycopg2`` / ``+psycopg`` 等）原样保留，行为不变。
    """
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


# 生产切换：DATABASE_URL=postgresql://... （docker-compose 中已按此约定预留）
DATABASE_URL = _get_settings().database_url or None
SQLALCHEMY_DATABASE_URL = _normalize_pg_driver(DATABASE_URL) if DATABASE_URL else f"sqlite:///{DB_PATH}"

if DATABASE_URL:
    # REPAIR-33A：连接池参数可显式配置（默认值与 SQLAlchemy QueuePool 一致：
    # size=5 / overflow=10 / timeout=30）。隔离压测用小池复现耗尽与恢复。
    _pool_size = int(os.getenv("BID_DB_POOL_SIZE", "5"))
    _max_overflow = int(os.getenv("BID_DB_MAX_OVERFLOW", "10"))
    _pool_timeout = float(os.getenv("BID_DB_POOL_TIMEOUT", "30"))
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL, pool_pre_ping=True,
        pool_size=_pool_size, max_overflow=_max_overflow,
        pool_timeout=_pool_timeout)
    engine.pool._r33a_config = (_pool_size, _max_overflow, _pool_timeout)
else:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False},
    )
# Enforce SQLite FKs on application connections, not only in PostgreSQL.
if engine.dialect.name == "sqlite":
    from sqlalchemy import event
    @event.listens_for(engine, "connect")
    def _sqlite_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_columns(engine, table: str, columns: dict):
    """轻量迁移：为已存在的表补齐新增列（SQLite ALTER TABLE ADD COLUMN，幂等）。

    columns 形如 {"engine": "VARCHAR", "content": "TEXT"}。
    """
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    if not insp.has_table(table):
        return
    existing = {c["name"] for c in insp.get_columns(table)}
    with engine.begin() as conn:
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))


# 历史库（Alembic 接管前由 create_all 建表）可能缺失的列，stamp 前幂等补齐。
_LEGACY_PATCH_COLUMNS = {
    "bid_documents": {"engine": "VARCHAR", "content": "TEXT", "parsed_json": "TEXT"},
    # V1.0-35：历史 SQLite stamp 到新 head 前补首登强制改密标记（NOT NULL 需带默认值）。
    "users": {"must_change_password": "BOOLEAN NOT NULL DEFAULT 0"},
    # V1.0-36：会话过期字段（可空，历史会话走 created_at + TTL 兜底）。
    "session_tokens": {"expires_at": "VARCHAR", "last_seen_at": "VARCHAR"},
}


def _alembic_config(eng=None):
    """构造指向 backend/alembic 的 Alembic 配置（URL 由 env.py 从本模块读取）。

    若传入 ``eng``，则把其连接串注入 ``sqlalchemy.url``，使 stamp/upgrade 精确
    作用到该引擎（env.py 优先读注入值，命令行无注入时回退到全局 URL）。
    """
    from alembic.config import Config

    ini_path = os.path.join(BASE_DIR, "alembic.ini")
    cfg = Config(ini_path)
    # 显式给绝对路径，避免调用方工作目录不同导致找不到 script_location。
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "alembic"))
    if eng is not None:
        # ``str(URL)`` intentionally redacts the password as ``***``.  Alembic
        # needs the executable URL for a real PostgreSQL migration, so render
        # the URL explicitly with its password while keeping it out of logs.
        cfg.set_main_option(
            "sqlalchemy.url", eng.url.render_as_string(hide_password=False)
        )
    return cfg


def _inspect_schema(eng) -> tuple[bool, list[str]]:
    """返回 (是否已有 alembic_version 表, 业务表名列表)。"""
    from sqlalchemy import inspect

    insp = inspect(eng)
    tables = [n for n in insp.get_table_names()
              if n != "alembic_version" and not n.startswith("sqlite_")]
    return insp.has_table("alembic_version"), tables


def init_db(target_engine=None) -> str:
    """启动时数据库初始化：从「裸 create_all」演进为「Alembic 迁移状态机」。

    根据库的当前状态选择动作（幂等、不删数据）：

    - 全新库（无 alembic_version、无业务表）：``alembic upgrade head`` 建全部表；
    - 旧库（无 alembic_version、但已有业务表，如历史 SQLite / V1.0-20 联调库）：
      先幂等补历史缺列（ensure_columns），stamp 到最后一个兼容基线，再执行后续
      增量迁移，**不重建、不删除任何业务数据**；
    - 受管库（已有 alembic_version）：``alembic upgrade head`` 升到最新。

    环境变量 ``BID_AUTO_MIGRATE=0``（或 false/no）关闭自动迁移：
    - 非发布模式：退回 ``Base.metadata.create_all``（dev/测试的既有能力）；
    - 发布模式（``APP_ENV=prod`` 或 ``BID_RELEASE_MODE=1``）：**不建任何表**，
      结构与内容完全交给运维执行的 ``alembic upgrade``。否则启动过程会隐式
      创建迁移链已排除的表，让"排除某模块"在运行时失效。

    返回动作标记："created" / "stamped" / "upgraded" / "skipped"。
    """
    eng = target_engine or engine

    # V1.0-37 — 从统一缓存读取；进程内环境改变需 reload_settings()
    if _get_settings().auto_migrate_disabled:
        if _get_settings().schema_create_all_enabled:
            Base.metadata.create_all(bind=eng)
        return "skipped"

    from alembic import command

    has_version, biz_tables = _inspect_schema(eng)
    cfg = _alembic_config(eng)

    if has_version:
        # 已受 Alembic 管理：升级到最新 revision。
        command.upgrade(cfg, "head")
        return "upgraded"

    if not biz_tables:
        # 全新库：用基线迁移建立全部表（PG / SQLite 均由 Alembic 渲染方言 DDL）。
        command.upgrade(cfg, "head")
        return "created"

    # 旧库：补齐历史缺列后标记到 7.2 前基线，再执行可审计的增量迁移。
    for table, cols in _LEGACY_PATCH_COLUMNS.items():
        ensure_columns(eng, table, cols)
    command.stamp(cfg, "3f1c0b7a9d24")
    command.upgrade(cfg, "head")
    return "stamped"



def serialize(obj, exclude=None):
    """把单个 ORM 对象转成 dict（只含列字段）。"""
    from sqlalchemy import inspect
    exclude = exclude or set()
    return {
        c.name: getattr(obj, c.name)
        for c in inspect(obj.__class__).columns
        if c.name not in exclude
    }
