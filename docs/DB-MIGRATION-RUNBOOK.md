# 数据库迁移运维手册（SQLite → PostgreSQL / Alembic）

> 适用版本：V1.0-31 起。本平台数据库从「`Base.metadata.create_all` 裸建表」
> 演进为「Alembic 迁移状态机」，同时保持 SQLite 零配置开发路径不变。

## 1. 架构概览

- **连接串单一事实来源**：`backend/database.py` 的 `SQLALCHEMY_DATABASE_URL`，
  取环境变量 `DATABASE_URL`；未设置时回退零配置 SQLite（`backend/bid_platform.db`）。
- **迁移入口**：`database.init_db()`，应用启动（`main.py`）、`seed.py`、
  `demo_flywheel.py` 三处统一调用，替代原来的裸 `create_all`。
- **Alembic 资产**：`backend/alembic.ini`（URL 留空，不写死凭据）、
  `backend/alembic/env.py`（从 `database` 模块取 URL，`import models` 注册 58 表）、
  `backend/alembic/versions/c7b88dfaf62e_baseline_schema.py`（baseline，58 张表）。
- **迁移正确性测试**：`backend/tests/test_alembic_migration.py`（在临时 SQLite 上
  验证 upgrade/downgrade/零漂移/状态机/无硬编码密钥）。
- **PostgreSQL 链路冒烟**：`backend/pg_smoke.py`（在真实 PG 上验证全链路）。

## 2. init_db() 状态机（启动时自动执行）

| 库当前状态 | 动作 | 返回值 |
|---|---|---|
| 无 `alembic_version` 且无业务表（全新库） | `alembic upgrade head` 建全部表 | `created` |
| 无 `alembic_version` 但已有业务表（历史 SQLite / 旧 PG 联调库） | 先幂等补历史缺列（`ensure_columns`），再 `alembic stamp head`，**不删数据、不重建** | `stamped` |
| 已有 `alembic_version`（受管库） | `alembic upgrade head` 升到最新 | `upgraded` |
| `BID_AUTO_MIGRATE=0/false/no` | 跳过迁移，退回裸 `create_all`（运维手动迁移时用） | `skipped` |

## 3. 日常开发（SQLite，零配置）

```bash
# 什么都不用设 —— 启动时自动建表/迁移
cd backend
python -m uvicorn main:app --reload --port 18080
# 日志会打印：[startup] 数据库初始化：created / upgraded / stamped
```

- 首次启动全新 SQLite：走 `created`（alembic 建表）。
- 已有的旧 `bid_platform.db`：走 `stamped`，数据原样保留，只补一行版本号。

## 4. 切换到 PostgreSQL

### 4.1 用 docker 起 Postgres（本地联调，无凭据 trust）

```bash
docker run -d --name bidpg \
  -e POSTGRES_DB=bid -e POSTGRES_USER=bid -e POSTGRES_PASSWORD=bid \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  -p 5432:5432 postgres:16

# 等待就绪
docker exec bidpg pg_isready -U bid -d bid
```

或用 compose（带健康检查 + 自动迁移的后端）：

```bash
# 在仓库根目录
DATABASE_URL=postgresql://bid:bid@postgres:5432/bid \
  docker compose --profile pg up --build
```

### 4.2 让后端连 PG

```bash
export DATABASE_URL=postgresql://bid:bid@localhost:5432/bid
cd backend
python -m uvicorn main:app --port 18080
# 全新 PG -> 日志打印「数据库初始化：created」，自动建 58 张表
```

### 4.3 一键链路冒烟（本地 / CI 复用）

```bash
cd backend
DATABASE_URL=postgresql://bid:bid@localhost:5432/bid python pg_smoke.py
# 逐项验证：created → upgraded → 零漂移 → downgrade/re-upgrade → 种子/演示重建
# 末行打印 [PG-SMOKE] ALL PASSED 即通过
```

> `pg_smoke.py` 要求目标库为空（用于验证全新建表路径）。重复跑前先重建容器或
> `DROP SCHEMA public CASCADE; CREATE SCHEMA public;`。

## 5. 手动迁移命令（运维）

```bash
cd backend

# 查看当前版本
alembic current

# 升级到最新
alembic upgrade head

# 回滚一个版本 / 回滚到空库
alembic downgrade -1
alembic downgrade base

# 生成增量迁移（未来新增模型/列时）
#   1. 先改 models.py
#   2. 自动生成：alembic revision --autogenerate -m "add xxx table"
#   3. 人工审核生成的 versions/ 文件（表/列/FK/索引）
#   4. alembic upgrade head
```

- URL 不写在 `alembic.ini`；命令行 `alembic` 通过 `env.py` 从 `database` 模块读取
  `DATABASE_URL`（与应用同一来源，无密钥硬编码）。

## 6. 回滚预案

- **数据库层**：`alembic downgrade base`（已在 SQLite 与 PG 双库验证可清空并重建）。
- **切回 SQLite**：`unset DATABASE_URL`（或删除该环境变量）即回零配置 SQLite 路径，
  旧 SQLite 库全程不被删除（stamp 只写 `alembic_version` 一行）。
- **代码层**：`git revert`；或设置 `BID_AUTO_MIGRATE=0` 即时停用自动迁移，
  回到手动 `alembic upgrade` 时代（此时启动行为退回裸 create_all）。

## 7. 注意事项与已知事实

- **PG 强制外键**：SQLite 默认不强制 FK，PG 强制。种子/演示/业务的写入顺序问题会在
  PG 上暴露——`pg_smoke.py` 第 5 步专门覆盖（seed + 飞轮 demo 在 PG 幂等重建）。
- **模型类型朴素**：全库无 DateTime（时间戳用 String）、无 JSON 列（JSON 用 Text +
  应用层 `json.loads`），方言差异面小；Float 在 PG 为 double precision。
- **测试隔离红线**：`backend/tests/test_test_isolation.py` 静态扫描禁止测试把真实
  `engine` 绑到 `create_all/drop_all`、禁止 `from database import engine`。
  新增测试必须用临时库（内存 SQLite + StaticPool，或传 `target_engine` 给 init_db）。
- CI：`.github/workflows/ci.yml` 的 `test-postgres` job 在真实 postgres:16 服务上
  跑 `pg_smoke.py`；SQLite 全量回归在 `test` job。
