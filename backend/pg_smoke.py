#!/usr/bin/env python
"""V1.0-31 — PostgreSQL 链路冒烟（本地 / CI 复用）。

前置：环境变量 DATABASE_URL 指向一个【空的】PostgreSQL 库（可连通、有建表权限）。

逐项验证（任一失败即非零退出）：
  1. init_db() 在全新 PG 上 -> "created"，建出业务表（数量 ≥ 基线 101）+ alembic_version；
  2. 再次 init_db() -> "upgraded"（受管库幂等）；
  3. 迁移 schema 与 ORM metadata 零漂移（表集合一致）；
  4. downgrade base -> 业务表清空；re-upgrade -> 表集合与 created 完全一致（回滚路径真实成立）；
  5. PG 强制外键下，种子/演示数据可在空库重建（seed.seed 幂等 + 飞轮 demo）。

本脚本【只】操作 DATABASE_URL 指定的库，不读取、不触碰任何 SQLite 开发库。

【Phase 40 债务 — 已清偿（V1.0-40）】原「!= 101」绝对表数断言为 brittle 断言
（每加表即红，Phase 36 已 91→101 手工同步一次）。现按结构/相对断言重写：
  - 数量下限 ≥ 101（V1.0-31 基线；低于基线说明迁移/建表链路损坏，高于基线为正常演进）；
  - 表集合 == ORM metadata（第 3 步；此前只 import models 单文件，漏 6 个模型模块
    导致 119 vs 125 假漂移、断言恒红，现补齐全部 7 个模型模块的注册）；
  - 回滚前后表集合一致（第 4 步；比裸数字更强，防 downgrade/upgrade 不对称）。
沙箱/本地联调可用无凭据容器：
  docker run -d --name bidpg -e POSTGRES_PASSWORD=bid -e POSTGRES_DB=bid \
    -e POSTGRES_HOST_AUTH_METHOD=trust -p 5432:5432 postgres:16
"""
from __future__ import annotations

import os
import sys


def _fail(msg: str) -> None:
    print(f"[PG-SMOKE][FAIL] {msg}")
    sys.exit(1)


def _biz_tables(eng) -> set[str]:
    from sqlalchemy import inspect
    return {t for t in inspect(eng).get_table_names()
            if t != "alembic_version" and not t.startswith("sqlite_")
            and not t.startswith("pg_")}


# V1.0-31 建表基线（当时 101 张业务表，后续演进至 125）。schema 只会增长，
# 此处作【下限】断言：低于基线说明迁移/建表链路损坏；高于基线为正常演进。
# （V1.0-40：原「!= 101」绝对断言每加表即红，已按结构/相对断言重写。）
_MIN_BIZ_TABLES = 101


def _check_biz_tables(eng, stage: str) -> set[str]:
    """业务表数量下限断言；返回当前业务表集合供调用方做集合级比对。"""
    tables = _biz_tables(eng)
    if len(tables) < _MIN_BIZ_TABLES:
        _fail(f"{stage}：业务表数 {len(tables)} 低于基线 {_MIN_BIZ_TABLES}"
              f"（迁移/建表链路异常）：{sorted(tables)[:5]}...")
    return tables


def main() -> None:
    # V1.0-37 — 集中配置：DATABASE_URL 由 Settings 提供（OS env 优先）
    from config import get_settings
    url = get_settings().database_url
    if not url.startswith(("postgresql://", "postgresql+psycopg2://")):
        _fail("DATABASE_URL 必须指向 PostgreSQL（postgresql://...），当前未设置或非 PG")

    # 延迟到校验通过后导入，确保连的是 PG
    import database
    from sqlalchemy import inspect, text

    eng = database.engine
    if eng.url.get_backend_name() != "postgresql":
        _fail(f"engine 方言不是 postgresql：{eng.url.get_backend_name()}")

    # --- 1. 全新库 created ---
    action1 = database.init_db()
    if action1 != "created":
        _fail(f"全新 PG 库应返回 created，实际 {action1!r}（库非空？请用空库重跑）")
    insp = inspect(eng)
    if not insp.has_table("alembic_version"):
        _fail("created 后缺少 alembic_version 表")
    tables = _check_biz_tables(eng, "created 后")
    print(f"[PG-SMOKE] 1. 全新库 created：{len(tables)} 表 + alembic_version OK")

    # --- 2. 受管库 upgraded（幂等） ---
    action2 = database.init_db()
    if action2 != "upgraded":
        _fail(f"受管 PG 库应返回 upgraded，实际 {action2!r}")
    print("[PG-SMOKE] 2. 受管库 upgraded（幂等）OK")

    # --- 3. schema 与 metadata 零漂移（表集合） ---
    # 注册全部 ORM（V1.0-40 修复）：models.py + 3 个 models_* 分文件
    # + 3 个 runtime 子包。此前只 import models 单文件，漏 6 个模型模块
    # → metadata 119 vs 库 125 假漂移，第 3 步断言恒红、掩盖真实 schema 问题。
    import models  # noqa: F401
    import models_bid_knowledge  # noqa: F401
    import models_agent_collaboration  # noqa: F401
    import models_proposal_generation  # noqa: F401
    import agent_runtime.models  # noqa: F401
    import mcp_runtime.models  # noqa: F401
    import context_intelligence.models  # noqa: F401
    meta_tables = set(database.Base.metadata.tables.keys())
    if tables != meta_tables:
        only_db = tables - meta_tables
        only_meta = meta_tables - tables
        _fail(f"表集合漂移：仅库有={sorted(only_db)} 仅ORM有={sorted(only_meta)}")
    print(f"[PG-SMOKE] 3. PG schema 与 ORM metadata 表集合零漂移（{len(meta_tables)} 表）OK")

    # --- 4. downgrade base -> 空；re-upgrade -> 表集合与 created 一致（回滚路径） ---
    from alembic import command
    cfg = database._alembic_config(eng)
    command.downgrade(cfg, "base")
    if _biz_tables(eng):
        _fail("downgrade base 后业务表未清空")
    command.upgrade(cfg, "head")
    rebuilt = _check_biz_tables(eng, "re-upgrade 后")
    if rebuilt != tables:
        only_before = tables - rebuilt
        only_after = rebuilt - tables
        _fail(f"回滚前后表集合不一致：仅created有={sorted(only_before)} "
              f"仅re-upgrade有={sorted(only_after)}")
    print(f"[PG-SMOKE] 4. downgrade base 清空 + re-upgrade 重建 OK"
          f"（{len(rebuilt)} 表，集合与 created 一致，回滚路径成立）")

    # --- 5. PG 强制外键下种子/演示数据可重建（幂等） ---
    import seed as seed_module
    seed_module.seed()
    seed_module.seed()  # 第二次必须幂等跳过、不报错
    try:
        from demo_flywheel import ensure_flywheel_demo
        ensure_flywheel_demo()
        ensure_flywheel_demo()  # 幂等
    except Exception as e:  # noqa: BLE001
        _fail(f"飞轮示范数据在 PG 上重建失败（可能是 FK 顺序问题）：{e}")
    # 种子确实写入
    with eng.connect() as conn:
        n_projects = conn.execute(text("SELECT COUNT(*) FROM projects")).scalar()
        n_demo_tender = 0
        if insp.has_table("tenders"):
            n_demo_tender = conn.execute(
                text("SELECT COUNT(*) FROM tenders WHERE code = :c"),
                {"c": "DEMO-FLY-001"},
            ).scalar()
    if not n_projects:
        _fail("seed 后 projects 表为空，种子未写入 PG")
    print(f"[PG-SMOKE] 5. PG 强制 FK 下 seed + 飞轮 demo 幂等重建 OK"
          f"（projects={n_projects}）")

    print("[PG-SMOKE] ALL PASSED —— PostgreSQL 迁移 + 运行时 + 种子链路真实通过")


if __name__ == "__main__":
    main()
