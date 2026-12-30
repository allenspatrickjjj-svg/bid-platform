# REPAIR-33A — 数据库连接池耗尽与恢复验证

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（含 500→503 错误映射修复）** |
| 时间 | 2026-12-05 22:23–23:10 |
| 环境 | 独立库 `bid_pool_test`（Alembic 144031）+ 独立 API 进程 **18097**，验证后 DROP |

## 1. 实测池参数

```
SQLAlchemy QueuePool
pool_size      = 5      （SQLAlchemy 默认）
max_overflow   = 10
pool_timeout   = 30.0 s
pool_recycle   = -1
pool_pre_ping  = True
```

原代码未显式配置这些值。本轮增加环境变量 `BID_DB_POOL_SIZE` / `BID_DB_MAX_OVERFLOW` /
`BID_DB_POOL_TIMEOUT`，**默认完全不变**（5/10/30），便于隔离压测用小池复现。

## 2. 压测（真实 PG，非 SQLite）

隔离进程：`BID_DB_POOL_SIZE=1 BID_DB_MAX_OVERFLOW=0 BID_DB_POOL_TIMEOUT=0.005`。
36 个线程同步释放，同时请求 `GET /api/projects`：

| 阶段 | 状态分布 | 错误体 |
|---|---|---|
| 修复前 | `{500: 34, 200: 2}` | `Internal Server Error` |
| 修复后 | `{503: 35, 200: 1}` | `{"detail":"服务繁忙，请稍后重试","error_code":"DB_POOL_TIMEOUT"}` + `Retry-After: 1` |

**修复**：`main.py` 增加 `sqlalchemy.exc.TimeoutError` 全局处理器。
池耗尽是可恢复的容量问题，用 503 而非 500；响应不回显 SQL、驱动、连接串或堆栈。

## 3. 恢复与完整性

| 检查 | 结果 |
|---|---|
| 释放后 `/api/ready` | 200 |
| 释放后 `/api/projects` | 200 |
| PG 活动连接数 | 压测前后均为 1（无泄漏） |
| `biz_projects` 行数 | 压测前后均为 0（数据无损） |
| 敏感信息标记 | `traceback`/`psycopg2`/`select `/`postgresql://`/`password`/`m1a2`/`sqlalchemy`/`stack` 全部 0 |

## 4. 回归

- 新测试 `test_repair33a_pool_timeout.py` + 引擎测试：**10 passed**
- 相关回归 8 文件：**40 passed**，exit=0
- 前端 tsc 0 错误、vite build 成功

## 5. 清理

`bid_pool_test` DROP，剩余仅 `bid` 与 `bid_mig_test`；未重启 PG、未触碰生产。
