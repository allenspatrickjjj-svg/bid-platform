# REPAIR-47A-23 — 审计写入与业务事务一致性治理

- 日期：2026-12-07
- HEAD：`f41e77c`（未变；本轮零提交、零暂存、零推送）
- 结论：**PASS（代码 + SQLite 19 例 + PostgreSQL 19 例 + 独立连接数据对账全部通过）**；余 33 站点仍属架构门禁

---

## 1. 结论速览

| 项 | 结果 |
|---|---|
| 第一阶段：28 个无 try/except 的 `_audit` 助手核查 | **完成** |
| 第二阶段：A–E 风险矩阵 | **完成**（`docs/adr-phase-47a-23-audit-transaction.md`） |
| 第三阶段：可安全修复项 | **19 处**（`milestones` 9 + `logistics` 3 + `inquiries` 7） |
| 第四阶段：故障注入 | SQLite **19 例全绿**；PostgreSQL 16.15 **19 例全绿**（11 个 DB 场景，200.8s） |
| 第四阶段：真实数据库核对 | **PASS**：独立 psycopg2 连接直查，业务表与审计表行数/`entity_id` 逐条对账 |
| 第五阶段：文档/队列/检查点 | **完成** |
| 已知红灯 | `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（他会话 WIP，非本轮引入） |

---

## 2. 第一阶段：只读核查结论

| 核查项 | 结论 | 依据 |
|---|---|---|
| 28 个助手中是否转发 `commit` | **27/28 不转发**，一律走 `audit_write` 默认 `commit=True` | 仅 `routers/external_dispatch.py:_audit` 暴露并转发 |
| `audit_write(commit=True)` 是否提交同一 Session 的业务事务 | **是** | `observability.record_audit`：`db.add(log); db.commit(); db.refresh(log)` |
| 审计是否用独立连接 | **否** | 入参 `db` 即业务 Session，无独立 engine/session |
| 调用点总数 | **172** | AST 全量（`routers/` + `agent_confirmation` + `platform_executor`） |
| 「业务已显式 commit 后才审计」 | 修复前 **52**，本轮修 **19**，余 **33** | 见 ADR §2 |

**关键机制**：`record_audit` 的 `db.commit()` 提交的是**当前 Session 全部待提交变更**。
所以安全边界不是「有没有 try/except」，而是「审计与业务是否在同一次 commit」：

- 业务只 `flush` → 审计 `commit=True` → **一次提交**，一起成功/回滚 → 500 是真失败，重试安全；
- 业务先 `commit` → 审计再 `commit` → **两次提交**，业务已在库、审计缺失 → 500 是假失败，重试重复写入。

---

## 3. 第二阶段：A–E 矩阵

| 类 | 定义 | 站点 |
|---|---|---|
| **A** 可安全同事务 | 业务只 `flush` | `milestones`(9) / `logistics`(3) / `inquiries`(7) → **已修**；`commercial`(3) / `sourcing`(1) → 可修未修 |
| **B** 业务已提交 | 审计是第二次提交 | 余下站点，见 ADR |
| **C** 必须失败关闭 | 已修 19 处即属此类 | 故障注入已验证 |
| **D** 需独立事务/补偿 | 外部副作用 | `biddoc.analyze` / `agent_confirmation`(4) / `platform_executor`(3) |
| **E** 需架构审批 | 服务层内部 commit | `selection_service`(4) / `quote_service`(10) / `canonical_bridge`(2)+`cutover`(1) / `v11` |

**为什么不是 A 类就一定安全**：`selection_service` 等**在服务内部就 commit**，
路由层把 `_audit` 前移毫无作用 —— 业务早已落库。这是本轮最重要的负面发现。

---

## 4. 第三阶段：修法（只位移，不加 try/except）

三个模块的改法完全一致：`_audit(...)` 从 `db.commit()` **之后**移到**之前**，且留在
`try` 内；随后 `db.commit()` 在该事务已提交后为空操作，保留仅为显式收尾。

```python
        row = svc.create_xxx(...)      # 服务层 db.add + db.flush()，不 commit
        _audit(db, tid, action="create", principal=principal, entity_id=row.id, ...)
        db.commit()                    # ← record_audit 已提交，此处为空操作
```

未做（明确禁止）：批量加 `try/except`、统一吞掉审计异常、改 `audit_write`/`record_audit`
语义、为保 200 而丢审计、业务已提交后返回诱导重试的 500。

| 文件 | 站点 | 服务层事实 |
|---|---|---|
| `backend/routers/milestones.py` | 9（create/update/complete/cancel/backplan/reminder create/scan/cancel/dismiss） | `milestone_service`：0 处 `db.commit()`，`db.flush()` × 5 |
| `backend/routers/logistics.py` | 3（create/confirm/cancel） | `submission_service`：0 处 commit，`flush()` × 3 |
| `backend/routers/inquiries.py` | 7（create/update/draft/send/reply/close/cancel） | `inquiry_service`：0 处 commit，`flush()` × 7；无 smtp/requests/httpx/open |

---

## 5. 第四阶段：故障注入与真实数据库核对

### 5.1 SQLite（19 例，全绿）

`backend/tests/test_repair47a23_audit_transaction.py`：

| 场景 | 断言 |
|---|---|
| 成功 | 业务 1 行 + 审计 1 行且 `entity_id` 对上 |
| 业务成功、审计失败（含审计库不可用） | HTTP 500 且业务 0 行、审计 0 行 |
| 业务提交失败、审计已写入 | 不允许半提交（业务数 == 审计数） |
| 同一请求重试 | 连续 2 次 500 后业务仍 0 行；恢复后仅 1 行 |
| 并发/连续写入 | 3 次 → 业务 3 行、审计 3 行、`entity_id` 集合与业务 id 集合**相等** |
| 静态守卫 | 三模块专项必须 0 命中；余 26 站点登记 allowlist，新增条目必须写理由 |

### 5.2 PostgreSQL 16.15 —— milestones 阶段（13 例全绿，547s；后由 §5.3 的 19 例复跑覆盖）

隔离库 `r47a23`（`m1a2-pg` 一次性实例，非生产），每条用例前
`DROP SCHEMA public CASCADE` + `create_all` 重建；故障注入用同一套断言，另加
**独立 psycopg2 连接**直查 `select count(*)`，证明数据确实已提交/已回滚，
而不是只在本 Session 里"看起来"正确。

独立连接核对结果（`test_concurrent_writes_each_get_own_audit` 结束态）：

```
project_milestones   = 3
audit_logs           = 3
milestones ids       = [1, 2, 3]
audit entity_id set  = [1, 2, 3]
MATCH                = True
```

### 5.3 PostgreSQL 复跑（inquiries / logistics，结束态 19/19 全绿，200.8s）

Docker 引擎恢复后重跑**全部 19 例**（11 个 DB 场景 + 8 条静态守卫），全部通过：

| 用例 | 耗时 |
|---|---|
| `TestMilestoneAuditTransaction::*`（5） | 14.3s ~ 23.3s |
| `TestWriteEndpointAuditTransaction::*[inquiries]`（3） | 16.0s ~ 20.3s |
| `TestWriteEndpointAuditTransaction::*[logistics]`（3） | 15.1s ~ 16.0s |
| 静态守卫（8） | < 3.4s |

结束态（最后一个用例 `retry_after_audit_failure[logistics]`）用**独立 psycopg2 连接**直查：

```
submission_logistics = 1     (id=3)
inquiry_letters      = 0
project_milestones   = 0
audit_logs           = 1     (entity_type=submission_logistics, entity_id=3, action=create)
audit entity_ids = [3] / logistics ids = [3] / MATCH = True
```

即：审计持续失败期间两次请求均未留下业务行，恢复后重试只留 1 行、审计 1 条且
`entity_id` 精确对上 —— 与 SQLite 侧断言完全一致，且已排除「数据库方言差异」这一变量。

> 环境说明（诚实记录）：首次复跑（`/tmp/r47a23_pg4.log`）因 Docker 引擎停止而
> 全部 `connection refused`，当时按 USER ACTION REQUIRED 暂停；经用户授权启动 Docker 后
> 重跑通过。`bid-platform-local-prod-*` 容器组的启动时间是 `14:21:04Z`（早于本次操作），
> 本次仅 `docker start m1a2-pg`（隔离审计实例），未触碰 local-prod 任何容器。

---

## 6. 相关回归

```
264 例 · 1 失败 · 0 错误 · 0 skip · 96s
tests/test_repair47a23_audit_transaction.py   (19)
tests/test_phase38_milestones.py
tests/test_phase39_inquiry.py
tests/test_phase39_logistics.py
tests/test_phase42_audit_coverage.py
tests/test_phase57_inquiry_letters.py
tests/test_repair47a21_audit_swallow.py
tests/test_repair47a22_transition_contract.py
```

### 已知红灯（非本轮引入）

`test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`
→ `AssertionError: ai.py::apply_review 路由已不存在，请更新映射`

取证：

```
grep -c "def apply_review" backend/routers/ai.py        → 0   （工作树缺失）
git show HEAD:backend/routers/ai.py | grep -c ...       → 1   （HEAD 存在）
git diff --numstat backend/routers/ai.py                → 6  64
```

即另一会话未提交地回退了 APPLY-01C，**本轮未触碰 `ai.py`**，不得据此判定本轮回归失败。

---

## 7. 局限（显式标注）

1. **余 33 站点仍是线上风险**：业务已提交 → 审计失败 → 500 → 重试重复写入。
   本 ADR 拒绝用 try/except 掩盖，缓解只能靠消除第二次提交（`REPAIR-47A-24` 起）。
2. **PG 覆盖已补齐但仍有边界**：11 个 DB 场景（milestones 5 + inquiries 3 + logistics 3）
   已在 PG 16.15 上通过；但仅覆盖这三个模块，余 33 站点未做 PG 故障注入。
3. **静态守卫只扫 `routers/`**：`agent_confirmation`(4) 与 `platform_executor`(3)
   的站点未纳入自动守卫，只在 ADR 中登记 → 已立 `REPAIR-47A-28`。
4. **并发只做连续写入**：不是真并发线程，未验证 PG 行锁下的写冲突。
5. **`v11.decide` 未修**：需插 `db.flush()` + 移 `db.refresh()`，非纯位移，属 D5。

---

## 8. 三条经验

1. **同样的 `*_service` 命名，可修性完全相反。**
   `milestone_service`/`submission_service`/`inquiry_service` 是 0 处 `db.commit()`；
   `selection_service` 4 处、`quote_service` 10 处。前者位移审计即生效，后者位移毫无作用
   —— 必须先按模块数 commit，不能按命名推断。
2. **"审计失败返回 500" 未必是安全行为。**
   如果业务已经提交，这个 500 就是假失败：数据在库里、客户端以为失败、重试产生重复。
   判断口径只有一条：审计与业务是否落在同一次 commit。
3. **验证必须换一条连接读库。**
   ORM 断言走应用自己的 Session，未提交事务与身份映射都可能让它"看起来正确"；
   独立 psycopg2 连接读同一张表，才能证明数据真的落在 PostgreSQL 里。
