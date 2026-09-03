"""数据库连接与会话管理（SQLite，零安装即可运行）。"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bid_platform.db")
SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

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
