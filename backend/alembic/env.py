"""Alembic 迁移环境。

设计约束（投标作战一张图平台）：
- URL 单一事实来源 = ``database.SQLALCHEMY_DATABASE_URL``（环境变量 DATABASE_URL，
  缺省回退零配置 SQLite）。alembic.ini 不写死 URL，避免密钥硬编码。
- target_metadata = ``database.Base.metadata``；``import models`` 以确保
  全部 ORM 类（52 张表）注册到 metadata，供 autogenerate / 离线比对使用。
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# 保证无论从哪个工作目录调用 alembic，都能 import 到 backend/ 下的扁平模块
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import database  # noqa: E402
import models  # noqa: E402,F401  —— 注册全部 ORM 类到 Base.metadata

config = context.config

if config.config_file_name is not None:
    # disable_existing_loggers=False：fileConfig 默认会把 ini 未声明的已有
    # logger 全部置为 disabled。init_db() 在应用进程内跑迁移时，这会连带禁用
    # ai.gateway / ai.adapter_runtime 等应用 logger（导致后续日志/caplog 抓不到）。
    # 迁移只需配置 alembic 自身日志，故显式保留已有 logger。
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# 目标 metadata（autogenerate 依据）
target_metadata = database.Base.metadata

# 连接串解析优先级：
# 1) 调用方通过 ``cfg.set_main_option("sqlalchemy.url", ...)`` 注入（init_db 对
#    target_engine 跑迁移时使用，保证 stamp/upgrade 作用到传入的引擎）；
# 2) 命令行 alembic（无注入）回退到应用单一事实来源 database.SQLALCHEMY_DATABASE_URL。
DATABASE_URL = (
    config.get_main_option("sqlalchemy.url")
    or database.SQLALCHEMY_DATABASE_URL
)


def _url_kwargs() -> dict:
    """返回覆盖到 alembic 配置里的连接参数。

    SQLite 需要 check_same_thread=False 以外的默认即可（迁移为单线程）；
    PostgreSQL 走 pool_pre_ping，与应用运行时一致。
    """
    kwargs = {"url": DATABASE_URL}
    return kwargs


def run_migrations_offline() -> None:
    """离线模式：生成 SQL 脚本而不连库。"""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：真实连库执行迁移。"""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = DATABASE_URL
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        # sqlite3 legacy transaction mode does not BEGIN for DDL. Explicit BEGIN
        # makes expand/backfill/verify/enforce atomic, including Alembic version.
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN")
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        if connection.dialect.name == "sqlite":
            connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
