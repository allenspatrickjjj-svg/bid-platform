# ADR — Phase 47A-35：执行检查点本体持久化

- 状态：Accepted
- 日期：2026-12-10
- 关联：`REPAIR-47A-32`（审计事件持久化，已采纳 `ai_execution_events`）
- 影响面：`backend/execution_runtime/checkpoint.py`、`backend/models.py`、新增迁移 `144034`

---

## 1. 背景

`ExecutionCheckpoint` 的 `save/load/list/delete_checkpoint` 四个方法全是桩：保存只构造内存 dict、加载返回伪造检查点、列表恒 `[]`、删除恒 `True`。崩溃恢复能力因此从未真正可用。

`REPAIR-47A-32` 解决的是**审计事件**持久化（`CHECKPOINT_SAVED` 写入 `ai_execution_events`），该事件只证明「保存被调用过」，**检查点本体并不存在**。本 ADR 决策本体存在哪里。

---

## 2. 决策

**D1 — 新建专用表 `execution_checkpoints`，不复用任何现有表。**

| 候选 | 否决理由 |
|---|---|
| `AgentExecutionStep` | 步骤执行日志，无 `tenant_id` / `execution_id`，语义是「某一步做了什么」，承载不了「某次执行的快照序列」 |
| `ai_execution_events` | append-only 事件流。检查点需要 5 类节点集合 + 快照引用，塞进 `details_json` 后无法对 `checkpoint_id` 建唯一约束、无法可靠删除，且会污染审计检索 |
| `audit_logs` | `entity_id` 为 Integer（装不下 `checkpoint-<hex16>`）、`detail` 截断 500 字符、`user_id` FK → `tenant_users` |
| `governance_events` | `actor_user_id` NOT NULL 且 FK → `users`，与系统主体不符 |

**D2 — `checkpoint_id` 为业务主键（唯一），同时是审计事件 `event_id` 的前缀。**

关联关系：`event_id = "<checkpoint_id>-saved"`，`execution_id` 落 `ai_execution_events.execution_id` 列，`checkpoint_id` 落 `details`。因此「某次执行的检查点序列」可按 `execution_id` 直接检索，单条事件也可反查回具体检查点。

**D3 — 同一 `execution_id` 允许多条；「最新」按自增 `id` 倒序判定。**

崩溃恢复需要历史序列，不能用「一 execution 一行 upsert」；`id` 单调且跨方言一致，不用 `created_at` 字符串比较（同秒内无法区分先后，且字符串排序依赖格式假设）。

**D4 — 节点集合用 JSON 文本列（`*_json`）。**

规避 SQLite / PG 的 JSON 类型差异与方言函数差异；读取侧统一 `json.loads`，对外仍暴露 Python 集合。

**D5 — 物理删除，不做软删。**

检查点属运行态数据，不是合规审计；「曾经保存过」的留痕在 `ai_execution_events`，删行不抹证据。软删会让表无限膨胀且与「删除即释放」的语义冲突。

**D6 — 检查点行与审计事件同一事务，任一失败整体回滚。**

`save_checkpoint` 内先 `flush()`（提前暴露唯一/外键错误），再写审计（`commit=False`），最后按 `commit` 参数决定提交；异常 `rollback()` + 上抛，绝不静默降级。禁止「检查点已存但无审计」或反向的半写状态。

**D7 — 迁移 `144034` 必须幂等（`_has_table` / `_has_index` 探测）。**

dev / 测试路径可能已由 `Base.metadata.create_all` 建好该表（`init_db` 的 legacy 分支正是如此），非幂等迁移会在该类库上直接失败。

---

## 3. 后果

**正面**

1. 崩溃恢复首次具备真实数据基础：`load` 能区分「没有检查点」（`None`）与「检查点为空」。
2. 对外 key 集合与改造前一致（`checkpoint_id / execution_id / graph_id / tenant_id / created_at / completed_nodes / pending_nodes / failed_nodes / context_snapshot_id / status`），无调用方契约破坏。
3. 租户过滤集中在 `_tenant_rows()` 一处，读/删路径不可能漏。
4. 检查点与审计天然可对齐（`event_id` 前缀即 `checkpoint_id`），排查时无需额外映射表。

**负面 / 代价**

1. 业务表数 161 → 162，`EXPECTED_HEAD_TABLES` 需同步（已从 161 改为 162）。
2. 新增一张随执行量增长的运行态表，需要运维层面的归档/清理策略（本任务未涉及）。
3. 检查点行与审计事件同事务，写入路径变长；`save_checkpoint` 的失败面扩大为「审计故障也会导致保存失败」——这是刻意的取舍：宁可保存失败，也不要「存了但无痕」。

---

## 4. 被否决的替代方案

| 方案 | 否决点 |
|---|---|
| 复用 `ai_execution_events` 存 JSON 快照 | 无唯一约束、无法删除、污染审计检索；且会让「事件」与「状态」混在一张表 |
| 内存缓存 + 定期落盘 | 进程崩溃即丢，与「崩溃恢复」的用途直接矛盾 |
| 复用 `context_cache` / `agent_context_snapshots` | 语义是上下文，不是执行进度；且已有 FK 指向 canonical 项目域，混入检查点会破坏既有约束语义 |
| 「一 execution 一行 + upsert」 | 丢失历史序列，无法回溯「在哪一步崩溃」 |

---

## 5. 复核方式

1. `backend/tests/test_repair47a35_checkpoint_persistence.py`（31 例）—— 覆盖跨 Session 往返、重复保存、列表与库一致、删除生效、失败回滚、租户隔离、多会话、迁移往返。
2. `D:/tmp_r47a35_pg.py`（16 项）—— 隔离 schema 上的真实 PG16 行为，含唯一约束、外键、审计同事务、零残留。
3. `tests/test_alembic_migration.py` 的 `upgrade/downgrade/零漂移` 三例 —— 迁移与 ORM metadata 零漂移。
