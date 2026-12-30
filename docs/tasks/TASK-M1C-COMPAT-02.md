# TASK-M1C-COMPAT-02 — 发布架构兼容性核验

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL**（结论被 COMPAT-03 修复后实质收口） |
| 时间 | 2026-12-04 |
| 完整报告 | 根目录 `TASK-M1C-RELEASE-COMPAT-02-FINAL.md` |

## 关键结论
1. B′ 链（`144025 → 144027 → 144028`）单 head，可升级、可降级、数据保全。
2. 普通 `alembic stamp 144025` 在 B′ 树**失败**（`Can't locate revision '144026'`）；只有 `stamp --purge 144025` 可用。
3. 发现 `BID_AUTO_MIGRATE=0` 走 `create_all`，会把 `remediation_tasks` 隐式建出来（159→160）。
4. 缺表时 `/api/quality/remediations`、`/api/quality/alerts` 返回 500 并回显完整 SQL。

## 遗留 → 已由 COMPAT-03 处理
- create_all 旁路：已关闭（发布模式）
- 503 结构化 + 禁止 SQL 回显：已实现
