# TASK-M1C-COMPAT-03 — 发布兼容修复与真实启动验收

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE**（含 R1 补跑） |
| 时间 | 2026-12-04 |
| 完整报告 | `TASK-M1C-RELEASE-COMPAT-03-FINAL.md`、`TASK-M1C-RELEASE-COMPAT-03-R1-FINAL.md` |

## 修复
1. `init_db()` 发布模式不再 `create_all`（`BID_RELEASE_MODE` / `APP_ENV=prod`）
2. 质量整改路由级闸门：默认关闭 → 503 `QUALITY_REMEDIATION_NOT_INCLUDED`；数据库异常 → 503 `..._STORAGE_UNAVAILABLE`，不回显 SQL
3. `compose.release.yml` 注入两项开关

## 验收证据（R1 实测）
- 场景 A（144028/160 表/1 条整改记录）：启动后表数与版本不变、记录仍在、质量端点 503、业务端点 200、冷启动 27s
- 场景 B（144028/159 表/无表）：启动后仍 159、无 `remediation_tasks`、冷启动 15s
- 回归 51 项通过（102s，exit=0）

## 遗留
- 正式迁移链未改（`144026` 原位），B′ 落地仍需一次授权变更
