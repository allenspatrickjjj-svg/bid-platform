# REPAIR-37 — canonical / legacy 渐进收敛实施计划（DESIGN_ONLY / NEEDS_APPROVAL）

| 项 | 内容 |
|---|---|
| 状态 | PLAN COMPLETE，**禁止实施** |
| 关联 | ADR-2026-12-05-H（PROPOSED）、`docs/PROJECT_LINKAGE_AUDIT.md` |

## 阶段与启动条件

| 阶段 | 内容 | 启动条件 |
|---|---|---|
| S1（当前） | 新表一律 canonical；legacy 只读投影 | 无需 |
| S2 | 补齐 `canonical_entity_links` 覆盖 | 逐表映射清单 + 业务确认 |
| S3 | 页面改读 canonical 投影，旧看板入口下线 | 旧看板下线时间表 |
| S4 | legacy 表停止写入 | 发布窗口 + 回滚预案 |
| S5 | legacy 表改名 `_archive_` 前缀 | 一个发布周期无读取 |

## 硬约束
- 不做双写；
- 不按 ID 相等或名称自动归属；
- 不在同一迁移里既改 schema 又迁数据；
- S5 只改名，**不 DROP**。

## 已知存量
1 条招标（`DEMO-FLY-001`）无项目归属，按原则不自动归属，保持 NULL 并留档。
