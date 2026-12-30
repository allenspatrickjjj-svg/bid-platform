# ADR — Agent 审计事件的存储面选型（REPAIR-47A-32）

- 状态：**ACCEPTED**（本轮已落地，含 SQLite 与隔离 PG16 实测）
- 日期：2026-12-10
- 任务：`REPAIR-47A-32`（审计空实现持久化）
- 事实依据：`backend/tests/test_repair47a32_audit_persistence.py`（22 例）+
  `D:/tmp_r47a32_pg.py`（PG16 定向冒烟 17 项）+ 逐模型读码
- 本 ADR **不含**迁移变更（决策正是「不新增表」）

---

## 0. 结论速览

| # | 裁决点 | 决定 | 状态 |
|---|---|---|---|
| D1 | `AgentAuditCenter` 的审计事件存哪 | **复用 `ai_execution_events`（`AIExecutionEvent`）**，不新建表、不改用 `audit_logs` | **ADOPTED** |
| D2 | 写入路径 | 复用 `ExecutionPersistenceService.persist_audit_event`（脱敏 + sha256 完整性哈希 + `flush`），不在本模块另写一套 | **ADOPTED** |
| D3 | 提交语义 | `record_event(commit=True)` 默认自提交；`commit=False` 加入调用方事务。失败**不吞**：`commit=True` 先 `rollback` 再 `raise` | **ADOPTED** |
| D4 | 非执行域事件的 `execution_id` | 用 `agent:<agent_id>` 作为 scope 并标记 `execution_scoped=false`；回读还原为 `None` | **ADOPTED** |
| D5 | 检查点本体持久化 | **不在本任务做**（需新表 + 迁移，会改变 PG 业务表计数），登记 `REPAIR-47A-35` | **DEFERRED** |

---

## 1. 问题

`AgentAuditCenter.record_event` 只把事件 append 到实例内存列表 `_pending_records`；
而 `AgentAuditCenter` 在 `agent_governance/api.py:364/448` 的每个请求里新建一次，
记录随请求结束丢弃。`ExecutionCheckpoint._log_checkpoint_to_audit` 则是注释 + `pass`。
两者都被 `REPAIR-47A-31` 的 R7 规则（`audit_entry_noop`）抓出。

问题不是「加一行 `db.add`」那么简单，而是**选哪个存储面**。选错的代价是长期的：
字段不够会逼出 JSON 里掏字段的查询，约束不合会逼出静默丢字段。

## 2. 候选比较（字段与约束，而非名字）

| 候选 | 关键字段 / 约束 | 裁决 |
|---|---|---|
| `ai_execution_events` | `event_id` unique、`execution_id` NOT NULL、`tenant_id` NOT NULL FK、`event_type`、`timestamp`、`actor` NOT NULL default `system`、`details_json`、`integrity_hash` NOT NULL；已有 `persist_audit_event` / `get_execution_audit` / `get_tenant_audit_events` | **采用** |
| `audit_logs` | `tenant_id` NOT NULL、`user_id` FK→`tenant_users`、`entity_id` **Integer**、`detail` 被 `record_audit` 截断到 **500 字符** | 否 |
| `governance_events` | `actor_user_id` **NOT NULL FK→users**；agent 事件 actor 是字符串 | 否 |
| `agent_confirmation_events` | `action IN ('issue','consume','reject')` CHECK | 否 |
| 新建 `agent_audit_events` | 需迁移；改变 PG 业务表计数（133）与 schema 快照类断言 | 否（D5 另议） |

`AuditLog` 是最容易被名字骗到的选项：它叫 audit，但 `entity_id` 是整数、
装不下 `execution_id`（字符串 UUID），`detail` 还会把审计详情截到 500 字符。
`AIExecutionEvent` 名字里没有 audit，字段却与 `AuditRecord` 几乎 1:1。

## 3. 后果

**正面**

- 零迁移、零表计数变化；
- 直接继承既有的脱敏（`_sanitize_metadata` 剔除 `api_key/secret/password/credential`）
  与完整性哈希（`_event_hash`，sha256 over 7 个字段）；
- `verify_append_only()` 从「遍历内存看布尔字段」升级为**逐行复算哈希**，篡改可检出
  （SQLite 与 PG 均已实测）；
- 重复事件被 `event_id` 唯一约束在数据库层拒绝。

**负面 / 已知代价**

1. `ai_execution_events` 没有 `agent_id` 列，`get_agent_audit` 只能对 `details_json`
   做 LIKE 匹配。已转义 `%`/`_`/`\`，并在取回后按 `details.agent_id` 精确复核；
   但这是**文本匹配，不是结构化列**，agent 事件量大时应考虑加列（届时需要迁移）。
2. 非执行域事件借用 `execution_id` 列承载 `agent:<agent_id>` scope。已用
   `execution_scoped` 显式标记，回读时还原为 `None`，但库层仍能看到合成 scope。
3. `AIExecutionEvent` 的语义边界因此扩展为「执行域 + agent 治理域事件」。
   `event_type` 不做枚举白名单校验（`ExecutionAuditEvent` 是 AI 执行链的封闭词汇，
   检查点事件不属于它），所以新增事件类型不受编译期约束。

## 4. 被否决的替代方案

- **给 `AuditLog` 加 `execution_id` 列**：需要迁移，且 `detail` 截断问题仍在；
- **把 `record_event` 改成只 `flush`、由调用方提交**：当前生产路径**没有任何**
  `record_event` 调用方，改为纯 flush 等于「仍然不落库」，缺陷换了个形式存在；
- **在 `agent_governance` 里自建写入器**：会与执行域产生两套脱敏/哈希实现，
  未来必然分叉。

## 5. 复核方式

```bash
cd D:/bid-platform/bid-platform/backend
python -m pytest tests/test_repair47a32_audit_persistence.py -q -W error
python D:/tmp_r47a32_pg.py        # 隔离 PG16，事务内回滚
```
