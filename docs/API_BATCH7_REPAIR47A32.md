# REPAIR-47A-32 — 审计空实现持久化治理

- 任务：`REPAIR-47A-32`（`kind=manual`，READY → CLAIMED → COMPLETED）
- 日期：2026-12-10
- 基线 HEAD：`f41e77cb2856d503e32ea0f320970187e8433b72`（分支 `master`）
- 前置任务：`REPAIR-47A-31`（全仓审计写入覆盖率与守卫盲区治理，已 COMPLETED）
- 授权边界：不 commit / 不 push；不触碰生产；不覆盖他会话 WIP；不扩大范围到 47A-33/34

---

## §0 一句话结论

`REPAIR-47A-31` 登记的两处「名为写审计、实际没有落库」的空实现**已改为真实持久化**：
`AgentAuditCenter.record_event` 与 `ExecutionCheckpoint._log_checkpoint_to_audit`
统一复用执行域既有的 append-only 审计存储（`ai_execution_events` +
`ExecutionPersistenceService.persist_audit_event`，含 sha256 完整性哈希与元数据脱敏），
读路径改为真实查库。**未新建表、未新增迁移、未改动任何路由的审计调用契约**。
新增专项测试 22 例；SQLite 与隔离 PostgreSQL 16 均以数据库真实读数验收；
全仓 `audit_entry_noop` 命中由 2 降为 **0**。

---

## §1 任务范围与边界

### 1.1 在范围内

| 编号 | 缺陷 | 位置 |
|---|---|---|
| F-1 | 「审计中心」只 append 内存列表，每请求新建即丢弃 | `backend/agent_governance/audit_center.py` |
| F-2 | 名为写检查点审计，函数体为注释 + `pass` | `backend/execution_runtime/checkpoint.py` |

### 1.2 明确不在范围内（保持原状态）

| 任务 | 状态 | 说明 |
|---|---|---|
| `REPAIR-47A-33` | READY | crud 8 + proposal_generation 2 的 C 类事务原子化，需单独评审 |
| `REPAIR-47A-34` | READY | 30 个路由 `_audit` 默认自提交 + orchestrator 嵌套提交，需专项授权 |
| `REPAIR-47A-24/25/26` | NEEDS_APPROVAL | 本轮未触碰 |
| Phase 10.4 | 关闭 | 未触碰 |

本轮**没有**批量修改路由 `_audit`、**没有**改 `proposal_generation` 事务架构、
**没有**动 `proposal_generation_orchestrator` 的嵌套 Session、**没有**为守卫添加任何豁免。

---

## §2 基线核实（环境恢复）

上一轮会话已停止，本轮从实际工作树重建基线，不假设任何进程/锁/队列仍然存在。

| 项 | 实测值 | 判定 |
|---|---|---|
| 仓库根 | `D:/bid-platform/bid-platform` | OK |
| 分支 | `master` | OK |
| HEAD | `f41e77cb2856d503e32ea0f320970187e8433b72` | 与历史记录一致 |
| staged | 0 | OK |
| dirty | 354（开工前） | 与上一轮终态一致 |
| stash | 0 | 无 |
| 引擎任务 | 69 个：`COMPLETED 59 / BLOCKED 1 / NEEDS_APPROVAL 6 / READY 3` | OK |
| READY | `REPAIR-47A-32 / 33 / 34` | 无其他执行者领取 |
| 运行中任务锁 | 无（`IN_PROGRESS` 空、无 `claimed_at`/`pid`） | 可安全领取 |
| checkpoint | `2026-12-08T15:56:32+08:00`，`git_head=f41e77c…` | 与 HEAD 一致 |
| 隔离 PG | `m1a2-pg` Up 3 days，`0.0.0.0:55445->5432` | 可用 |
| local-prod | `running(3)` | 未启停 |
| 其他会话容器 | `r005p12-bid`、`v2integ-phase2b-pg` 等 | 未触碰 |

**结论**：环境可访问，按实时引擎状态领取 `REPAIR-47A-32`；未修改任务状态以外的东西。

---

## §3 缺陷复现（修复前证据）

### 3.1 F-1：`record_event` 只写内存

`git show HEAD:backend/agent_governance/audit_center.py` 原文：

```python
        self._db = db
        self._tenant_id = tenant_id
        self._pending_records = []  # In-memory buffer for new records
...
        # Store in database (in production)
        # For this phase, keep in pending records
        self._pending_records.append(record)

        # In production would write to database with tenant isolation
        # and enforce append-only constraint via unique ID

        return record
```

影响链：

1. 全文件无 `db.add` / `db.commit` / `db.flush`（47A-31 R7 实测命中）；
2. 构造点仅 `agent_governance/api.py:364`、`:448`，**每个请求新建一次**；
3. 因此 `GET /…/audit` 与 `GET /…/audit/statistics` 永远读不到任何历史 —— 请求结束即丢。

### 3.2 F-2：`_log_checkpoint_to_audit` 是 `pass`

```python
    def _log_checkpoint_to_audit(self, execution_id: str, checkpoint: Dict[str, Any]) -> None:

        """Log checkpoint creation to audit trail."""

        # In real implementation, add to audit logs

        pass
```

调用方 `save_checkpoint` 在返回前调用它，注释写着「Also log checkpoint to audit trail」，
实际什么也没做 —— 调用方以为检查点已进审计链。

### 3.3 复现命令

```bash
cd D:/bid-platform/bid-platform/backend
python -c "import ast,sys; sys.path.insert(0,'tests'); import audit_guard as g; \
  print(g.audit_entry_without_write(ast.parse(open('agent_governance/audit_center.py').read())))"
python -c "import ast,sys; sys.path.insert(0,'tests'); import audit_guard as g; \
  print(g.audit_entry_without_write(ast.parse(open('execution_runtime/checkpoint.py').read())))"
```

修复前两条各返回一个 `Site(kind='audit_entry_noop')`；修复后均为 `[]`。

---

## §4 存储面选型：为什么复用 `ai_execution_events`

47A-31 已确认全仓审计存储面共 7 处。逐项比较后选择 `AIExecutionEvent`：

| 候选 | 结论 | 理由 |
|---|---|---|
| `ai_execution_events`（`AIExecutionEvent`） | **采用** | append-only；已有 `tenant_id` NOT NULL、唯一 `event_id`、`event_type`、`timestamp`、`actor`、`details_json`、`integrity_hash`；已有写入器 `persist_audit_event`（脱敏 + 哈希 + flush）与读方法 `get_execution_audit`；与 `AuditRecord` 字段几乎 1:1 |
| `audit_logs`（`AuditLog`） | 否 | 面向人工操作（`user_id` FK→`tenant_users`、`entity_id` 为 Integer），无 `execution_id`；`record_audit` 把 `detail` 截断到 500 字符，会丢审计详情；按 execution/agent 检索只能 LIKE 拼 JSON |
| `governance_events` | 否 | `actor_user_id` NOT NULL 且 FK→`users`，而 agent 事件 actor 是字符串（可为空） |
| `agent_confirmation_events` | 否 | 有 `action IN ('issue','consume','reject')` 的 CHECK 约束，语义专用于确认凭据 |
| 新建 `agent_audit_events` 表 | 否 | 需要新迁移、会改变 PG 业务表计数（133）与 schema 快照类断言，收益与风险不匹配；任务要求「优先复用现有审计存储模型和写入机制」 |

**没有制造重复审计记录**：每次 `record_event` 恰好 1 行；`event_id = audit_id`（uuid4），
表上有唯一约束，重复插入同一事件会被数据库拒绝（SQLite 与 PG 均已实测）。

---

## §5 修复实现

### 5.1 `backend/agent_governance/audit_center.py`（+185 / −51）

| 位置 | 内容 |
|---|---|
| L106 `_persist_event(db, payload)` | 延迟导入 `ExecutionPersistenceService` 并调用 `persist_audit_event`。延迟导入避免把 `agent_governance` 的导入顺序耦合进 `ai` 子系统 |
| L117 `_coerce_event_type` | 回读时还原枚举；未知类型（如 `CHECKPOINT_SAVED`）保留原字符串，不静默丢弃 |
| L125 `_record_from_row` | 行 → `AuditRecord`；**强制覆盖 `audit_id`/`timestamp`** 为库中值，否则同一条事件每次读取都换 UUID |
| L164 `__init__` | 删除 `_pending_records`；docstring 由「read-only for queries」改为真实读写语义 |
| L174 `_tenant_rows()` | 所有读路径的统一基座，强制 `tenant_id` 过滤 |
| L181 `record_event` | 落库主路径：构造 payload → `flush` →（`commit=True`）`commit`；异常时 `rollback` + `logger.exception` + `raise` |
| L313 `get_execution_audit` | 按 `execution_id` + `tenant_id` 查库，按 `id` 升序 |
| L332 `get_agent_audit` | 按 `details_json` LIKE 过滤（已转义 `%`/`_`/`\`），取最近 `limit` 条后再按 `details.agent_id` 精确复核，避免子串误匹配 |
| L367 `verify_append_only` | 逐行复算 `_event_hash` 并与 `integrity_hash` 比对 —— 从「遍历内存看布尔字段」变成真实的篡改检测 |
| L393 `get_audit_statistics` | 从库 `GROUP BY` 语义计数（`with_entities(event_type)`） |

`record_event` 新增 `commit: bool = True` 关键字参数（**向后兼容**，不影响任何现有调用点）。
签名其余部分未变，`record_policy_validation` / `record_human_approval` 两个包装器无需修改。

非执行域事件的 scope 约定：`execution_id` 为空时落 `agent:<agent_id>`，
并在 `details` 中标记 `execution_scoped=false`；回读时 `AuditRecord.execution_id` 还原为 `None`，
不会把合成 scope 当成真实执行 ID 返回给调用方。

### 5.2 `backend/execution_runtime/checkpoint.py`（+71 / −6）

| 位置 | 内容 |
|---|---|
| L97 | `save_checkpoint(..., commit: bool = True)`，新增参数置于末位，位置参数调用不受影响 |
| L289 `_log_checkpoint_to_audit` | 写入 `CHECKPOINT_SAVED` 事件：`event_id = "<checkpoint_id>-saved"`，`execution_id` 落列，`details` 落 `checkpoint_id / graph_id / completed_nodes / pending_nodes / failed_node_count / context_snapshot_id / status` |
| 同上 | 失败处理：`commit=True` 时 `rollback` 后 `raise`；`commit=False` 时直接 `raise`（事务归调用方） |

`event_type` 使用字符串 `"CHECKPOINT_SAVED"` 而不是 `ExecutionAuditEvent` 枚举成员：
后者是 AI 执行链的封闭词汇，检查点事件不属于该枚举，硬塞会污染执行域语义。

---

## §6 事务与失败语义（明确声明）

| 场景 | 行为 |
|---|---|
| `record_event(commit=True)`（默认） | `flush` → `commit`；失败 `rollback` + 日志 + `raise` |
| `record_event(commit=False)` | 只 `flush`，与调用方其它改动同一事务；**失败不回滚**（回滚会误伤调用方待提交改动），异常直接上抛 |
| `tenant_id is None` | `ValueError`，fail closed，不写无租户审计行 |
| 无效 `tenant_id` | 数据库外键拒绝（`IntegrityError`），不留半条记录 |
| `save_checkpoint(commit=True)` | 审计行独立提交；检查点本体仍是内存结构 |
| `save_checkpoint(commit=False)` | 审计行加入调用方事务 |
| 审计写入失败 | **不静默降级**：`save_checkpoint` 整体失败并上抛，调用方不会拿到「已保存」的假结果 |

为什么默认 `commit=True`：两处都是「记录即留痕」的审计写，本身不包裹其它业务写入，
没有可被切分的外层事务；这与仓库既有约定（`record_audit(commit=True)`、
`audit_write(commit=True)`）一致。需要加入外层事务的调用方显式传 `commit=False`。

---

## §7 SQLite 实测

命令：

```bash
cd D:/bid-platform/bid-platform/backend
python -m pytest tests/test_repair47a32_audit_persistence.py -q -W error \
  -W "ignore::starlette.exceptions.StarletteDeprecationWarning" \
  -W "ignore:The anyio.abc.BlockingPortal alias is deprecated" \
  -W "ignore::pytest.PytestUnraisableExceptionWarning" \
  --basetemp=D:/tmp_r47a32c
```

**22 passed / 0 failed / 0 error / 0 skipped，exit 0。**

测试隔离：独立 `:memory:` SQLite + `StaticPool` + `PRAGMA foreign_keys=ON`
（与 `database.py` 的 application 连接一致），绝不触碰 `backend/bid_platform.db`。

| 类 | 例数 | 覆盖 |
|---|---|---|
| `TestRecordEventPersists` | 5 | 落库 1 行 / 返回值与主键一致 / 内存缓冲已移除 / 两次调用两行 / 无租户 fail closed |
| `TestTransactionSemantics` | 5 | `commit=True` 跨会话可见 / `commit=False` 回滚即丢 / 调用方提交后可见 / 持久化异常上抛且会话可用 / 无效租户被外键拒绝 |
| `TestReadPaths` | 7 | 租户隔离 / 字段往返 / agent 精确匹配（`a` 不匹配 `ab`）/ limit 与顺序 / 统计来自库 / 未篡改为 True / 篡改后 False |
| `TestCheckpointAudit` | 4 | 审计落库 + 双向关联 / 两次保存两事件不重复 / `commit=False` 可回滚 / 失败不吞 |
| `TestGuardRegression` | 1 | 全仓 `audit_entry_noop` 为 0 |

---

## §8 PostgreSQL 16 实测（隔离实例）

连接：`postgresql+psycopg2://bid@127.0.0.1:55445/bid`（容器 `m1a2-pg`，隔离开发实例）。
**全部写入在单个事务内完成并 ROLLBACK**，脚本在仓库外（`D:/tmp_r47a32_pg.py`），不污染工作树。

| # | 检查 | 结果 |
|---|---|---|
| 1 | `ai_execution_events` 存在，列为 `id/event_id/execution_id/tenant_id/event_type/timestamp/actor/details_json/integrity_hash` | PASS |
| 2 | tenant 行事务内 flush 成功 | PASS |
| 3 | `record_event` 写入 2 行 | PASS |
| 4 | 非执行域事件 `execution_id = agent:agent-pg` | PASS |
| 5 | `execution_scoped` 标记正确 | PASS |
| 6 | `integrity_hash` 非空 | PASS |
| 7 | `get_execution_audit` 命中 1 条且 id 与库一致 | PASS |
| 8 | `get_agent_audit` 的 JSON LIKE 在 PG 上可用 | PASS |
| 9 | `get_agent_audit` 子串不误匹配（`agent-p` → 0 条） | PASS |
| 10 | `get_audit_statistics` 从库计数正确 | PASS |
| 11 | `verify_append_only` 未篡改为 True | PASS |
| 12 | checkpoint 审计落库 | PASS |
| 13 | checkpoint 事件与检查点双向关联 | PASS |
| 14 | 篡改后 `verify_append_only` 变 False | PASS |
| 15 | 重复 `event_id` 被唯一约束拒绝（`IntegrityError`） | PASS |
| 16 | 回滚后无残留 tenant | PASS |
| 17 | 回滚后无残留审计事件 | PASS |

**17 passed / 0 failed，exit 0。**

诚实标注两点：
1. 事务回滚不影响序列：`tenants.id` 序列会前进（本次用到 id=6），这是 PG 序列的非事务特性，
   **不是残留数据**；复核 `SELECT count(*) WHERE code=…` 为 0。
2. 本轮**未**在 PG 上跑 pytest 全套（PG 依赖型用例在 CI 无 PG 时会红），
   PG 只做上面这段针对本次改动的定向冒烟。

---

## §9 守卫结果

对两个修改文件逐规则扫描（`tests/audit_guard.py`）：

| 规则 | 修复前 | 修复后 |
|---|---|---|
| R1 `post_commit_audit` | 0 | 0 |
| R2 `silent_swallow` | 0 | 0（新增 `except` 体为 `rollback`+`raise`，非空体） |
| R5 `audit_entry_self_commits` | 0 | 0（两个函数不在 `SELF_COMMITTING_ENTRY_NAMES`） |
| R6 `unregistered_entry_post_commit` | 0 | 0（`persist_audit_event` 不在同文件，R6 一跳语义不误报） |
| **R7 `audit_entry_noop`** | **2** | **0** |

全仓扫描：`audit_entry_noop` 命中集从
`{(agent_governance/audit_center.py, record_event), (execution_runtime/checkpoint.py, _log_checkpoint_to_audit)}`
变为**空集**，由 `TestGuardRegression` 与 47A-31 的 `test_hit_set_matches_ledger_exactly` 双向锁定。

台账处理：47A-31 的 `R7_LEDGER` **收缩为空**（缺陷已修，台账必须跟着收缩），
原两条移入 `R7_FIXED` 并新增 `test_fixed_entries_still_write` —— 若哪天又退回空实现，
该用例会立刻变红。**没有通过扩大任何 allowlist 来消除命中。**

---

## §10 回归（JUnit 计数）

### 10.1 合并回归（本轮改动直接影响面）

```bash
cd D:/bid-platform/bid-platform/backend
python -m pytest tests/test_repair47a32_audit_persistence.py \
  tests/test_repair47a31_audit_coverage_matrix.py tests/test_repair47a28_audit_guard_scope.py \
  tests/test_repair47a23_audit_transaction.py tests/test_repair47a21_audit_swallow.py \
  tests/test_test_isolation.py tests/execution_runtime/ tests/agent_optimization_tests/ \
  tests/test_agent_console.py tests/test_agent_confirmation.py \
  tests/test_repair47a29_knowledge_trace_atomicity.py \
  tests/test_repair47a30_opening_record_audit_atomicity.py \
  -q --junitxml=D:/tmp_r47a32_junit.xml -W error \
  -W "ignore::starlette.exceptions.StarletteDeprecationWarning" \
  -W "ignore:The anyio.abc.BlockingPortal alias is deprecated" \
  -W "ignore::pytest.PytestUnraisableExceptionWarning" \
  --basetemp=D:/tmp_r47a32_j
```

| 模块 | tests | failures | errors | skipped |
|---|---|---|---|---|
| `test_repair47a32_audit_persistence` | 22 | 0 | 0 | 0 |
| `test_repair47a31_audit_coverage_matrix` | 33 | 0 | 0 | 0 |
| `test_repair47a28_audit_guard_scope` | 28 | 0 | 0 | 0 |
| `test_repair47a23_audit_transaction` | 19 | 0 | 0 | 0 |
| `test_repair47a21_audit_swallow` | 9 | 0 | 0 | 0 |
| `test_test_isolation` | 9 | 0 | 0 | 0 |
| `execution_runtime/` | 25 | 0 | 0 | 0 |
| `agent_optimization_tests/` | 30 | 0 | 0 | 0 |
| `test_agent_console` | 22 | 0 | 0 | 0 |
| `test_agent_confirmation` | 16 | 0 | 0 | 0 |
| `test_repair47a29_knowledge_trace_atomicity` | 31 | 0 | 0 | 0 |
| `test_repair47a30_opening_record_audit_atomicity` | 19 | 0 | 0 | 0 |
| **合计** | **263** | **0** | **0** | **0** |

**exit code 0，耗时 16m05s。**

### 10.2 已知长期红（非本轮引入、未修、未豁免）

| 套件 | tests | failures | errors | skipped | exit |
|---|---|---|---|---|---|
| `test_phase42_audit_coverage` | 56 | **1** | 0 | 0 | 1 |

失败用例：`test_service_layer_audit_chain[ai.py]` → `AssertionError: ai.py::apply_review 路由已不存在`。

取证（与 47A-31 记录一致，本轮未变）：
- 工作树 `grep -c "def apply_review" backend/routers/ai.py` = **0**
- `git show HEAD:backend/routers/ai.py | grep -c "def apply_review"` = **1**
- `git diff --numstat -- backend/routers/ai.py` = **6 / 64**（mtime 2026-11-15）

本轮**未触碰** `ai.py`、**未修改**该测试、**未添加**任何豁免。

### 10.3 未跑

全量 `pytest`（约 50 分钟，且会残留临时目录）。**本报告不宣称全仓测试通过。**

---

## §11 新发现缺陷（已保留证据，本轮不修，已登记）

| # | 位置 | 性质 | 登记 |
|---|---|---|---|
| F-3 | `execution_runtime/checkpoint.py::load_checkpoint` | 不查库，返回 `completed_nodes=[]` 的**伪检查点**；调用方无法区分「没有检查点」与「检查点为空」 | `REPAIR-47A-35` |
| F-4 | `execution_runtime/checkpoint.py::list_checkpoints` / `delete_checkpoint` | 前者恒返回 `[]`，后者恒返回 `True`（假成功，未删除任何东西） | `REPAIR-47A-35` |
| F-5 | `execution_runtime/checkpoint.py::save_checkpoint` | 检查点本体仍不落库，只返回内存 dict；崩溃恢复实际不可用（需新表 + 迁移） | `REPAIR-47A-35` |
| F-6 | `agent_governance/api.py:364/448` | 两个端点现在读的是真实库，但生产路径**没有任何代码调用 `record_event`** —— 机制已正确，写入点仍缺 | `REPAIR-47A-36`（需产品确认哪些 agent 事件必须留痕） |

F-3～F-5 合并为一个任务（同一模块同一根因：检查点从未持久化），F-6 单独登记
（属「该写什么」的产品决策，不是技术缺陷）。

---

## §12 未完成与边界声明

1. **检查点本体持久化未做**（F-5）：需要新表 + 迁移，超出本任务「审计落库」范围，
   且会改变 PG 业务表计数。已登记，未擅自实施。
2. **`REPAIR-47A-33/34` 未动**：事务边界调整需专项授权。
3. **`REPAIR-47A-24/25/26` 维持 NEEDS_APPROVAL**：本轮未触碰。
4. **未 commit / 未 push / 未启停容器 / 未连生产库**。
5. 本轮**未**跑全量 `pytest`（约 50 分钟且会残留临时目录）；只跑受影响套件，
   **不能据此宣称全仓测试通过**。

### 复现命令

```bash
# 专项
cd D:/bid-platform/bid-platform/backend
python -m pytest tests/test_repair47a32_audit_persistence.py -q --junitxml=D:/j1.xml -W error

# 审计守卫链路
python -m pytest tests/test_repair47a31_audit_coverage_matrix.py \
  tests/test_repair47a28_audit_guard_scope.py tests/test_repair47a23_audit_transaction.py \
  tests/test_repair47a21_audit_swallow.py tests/test_test_isolation.py -q -W error

# PG 冒烟（隔离实例，事务内回滚）
python D:/tmp_r47a32_pg.py
```

### 三条经验

1. **「审计中心」这种名字最容易骗过评审。** `AgentAuditCenter` 的类注释写着
   「append-only、immutable、tenant-isolated」，`verify_append_only()` 也返回 `True` ——
   但它检查的是内存对象上的一个布尔字段。**只有把断言钉在数据库真实读数上**，
   （行数、主键、哈希复算、跨会话可见性），这类「自证清白」的实现才藏不住。
2. **修空实现要顺手把台账收缩，而不是把规则放宽。** R7 命中归零后，47A-31 的
   `R7_LEDGER` 必须变空；如果选择「往 ledger 里补一条已修理由」，门禁就永久失效了。
   正确做法是把已修条目移到 `R7_FIXED` 并加一条「必须持续有写入证据」的用例。
3. **复用存储面要先比字段，不要先比名字。** `AuditLog` 名字最像「审计」，
   但它的 `entity_id` 是 Integer、`detail` 截断 500 字符，装不下 execution 级事件；
   `AIExecutionEvent` 名字里没有 audit，字段却与 `AuditRecord` 几乎 1:1，
   还自带完整性哈希与现成写入器。**选型看字段和约束，不看名字。**

---

## 入库说明（2026-12-24）

- `agent_governance/audit_center.py` 持久化已随 47A-36 前置提交 `b300035` 入库。
- `execution_runtime/checkpoint.py` 的 `_log_checkpoint_to_audit` → `ai_execution_events`（`CHECKPOINT_SAVED`）
  与 47A-35 本体持久化同处一个文件，随本依赖链一并入库；测试 `test_repair47a32_audit_persistence.py` 同批入库。
