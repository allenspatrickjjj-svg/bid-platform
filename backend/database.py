"""数据库连接与会话管理。

【V1.0-19】支持通过环境变量 DATABASE_URL 切换到 PostgreSQL 等生产数据库：
- 未设置 DATABASE_URL 时保持原 SQLite 行为（零安装即可运行，向后兼容）；
- 设置后（如 postgresql://user:pwd@host:5432/db）直接采用，不再附加 SQLite 专属参数。
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bid_platform.db")

# 生产切换：DATABASE_URL=postgresql://... （docker-compose 中已按此约定预留）
DATABASE_URL = os.environ.get("DATABASE_URL")
SQLALCHEMY_DATABASE_URL = DATABASE_URL or f"sqlite:///{DB_PATH}"

if DATABASE_URL:
    engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)
else:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False},
    )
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


def serialize(obj, exclude=None):
    """把单个 ORM 对象转成 dict（只含列字段）。"""
    from sqlalchemy import inspect
    exclude = exclude or set()
    return {
        c.name: getattr(obj, c.name)
        for c in inspect(obj.__class__).columns
        if c.name not in exclude
    }
