# REPAIR-47A-35 — 检查点本体持久化治理

> 执行模式：自主续跑 / 分阶段验收 / 先只读核查
> 日期：2026-12-10 · 执行人：WorkBuddy
> 基线 HEAD：`f41e77cb2856d503e32ea0f320970187e8433b72`（master，未变）
> 前置：REPAIR-47A-32（审计事件持久化）已完成

---

## 0. 一句话结论

`ExecutionCheckpoint` 的四个方法此前**全是桩**（保存不落库、加载返回伪造检查点、列表恒空、删除恒成功），崩溃恢复能力从未真正存在。本次新增专用表 `execution_checkpoints` + 迁移 `144034`，把 save/load/list/delete 全部改为真实数据库读写，并与 `CHECKPOINT_SAVED` 审计事件置于**同一事务**；SQLite 专项 31 例全绿、隔离 PG16 定向实测 16/16 PASS、合并回归 163 例中 162 通过（唯一红灯经取证属他会话未提交的 `144029` 非幂等缺陷，与本次改动无因果关系，详见 §10）。

---

## 1. 任务范围与边界

| 项 | 内容 |
|---|---|
| 处理对象 | `backend/execution_runtime/checkpoint.py` 的 `save/load/list/delete_checkpoint` |
| 明确不做 | 47A-33/34 业务事务边界；47A-36（agent 审计写入点）；Phase 10.4 开放；30 个路由 `_audit`；`proposal_generation` 事务架构；`proposal_generation_orchestrator` 嵌套 Session |
| 数据面 | 只新增一张运行态表；**未触碰** `audit_logs` / `governance_events` / `ai_execution_events` 的既有语义 |
| 环境 | 只用临时 SQLite 与隔离 PG `m1a2-pg:55445`；**未连接生产库、未触碰 local-prod、未启停任何容器** |
| Git | 未 commit、未 push、未 stash、未 reset；HEAD 保持 `f41e77c` |
| 他会话 WIP | `models.py`、`tests/test_alembic_migration.py` 含他人未提交改动，本次只做**追加式**最小编辑，未回退任何他人内容 |

---

## 2. 基线核实（只读，未假设历史报告有效）

| 检查项 | 实测 |
|---|---|
| `git rev-parse HEAD` | `f41e77cb2856d503e32ea0f320970187e8433b72` |
| 分支 / staged / stash | `master` / 0 / 0 |
| 引擎任务总数 | 71（60 COMPLETED / 1 BLOCKED / 6 NEEDS_APPROVAL / 4 READY） |
| `REPAIR-47A-35` 状态 | `READY`，无 `claimed_at` / `pid`，无其他执行者持有 |
| 依赖 | `REPAIR-47A-32` = `COMPLETED`（`2026-12-10T23:05:35`） |
| 隔离 PG | 容器 `m1a2-pg` Up 3 days，`0.0.0.0:55445->5432`，PostgreSQL **16.15** |
| `local-prod` | api / web / postgres 均 Up（**只读观察，未操作**） |

**迁移 DAG 现状**：82 个版本文件，单一 head `144033`；`144034` 未被占用 → 可安全续接。

---

## 3. 缺陷复现（改前原文，四桩全部确认仍在）

```python
# load_checkpoint —— 无论是否存在都返回「检查点」
return {
    "execution_id": execution_id,
    "completed_nodes": [],
    "pending_nodes": [],
    "failed_nodes": {},
    "created_at": utcnow(),
}

# list_checkpoints
return []

# delete_checkpoint
return True

# save_checkpoint —— 只构造内存 dict，未调用任何写入
```

**关键取证：无生产调用方。** 全仓 `ExecutionCheckpoint` 生产构造点只有 `agent_optimization/performance_analyzer.py:149` 一处，且该文件此后**再无任何 `_checkpoint` 使用**（`grep -c` 仅命中 149 行）。因此四个桩从未被生产路径触发 —— 这不是「跑起来才发现」的缺陷，而是「从未实现过」的能力，也因此没有任何调用方契约需要兼容改造。

**全仓无 checkpoint 表**：`models.py` 零命中、`__tablename__` 零命中、`alembic/versions/` 零命中。

**为什么不复用 `AgentExecutionStep`**：该表是步骤执行日志（`task_id / step_type / tool_name / status / input_params / result_summary`），语义是「某一步做了什么」，无法承载「某次执行的完整快照序列」，且无 `tenant_id`、无 `execution_id`。

---

## 4. 存储面选型（先比较，未预设必须新建表）

| 方案 | 可行性 | 否决 / 采纳理由 |
|---|---|---|
| 复用 `AgentExecutionStep` | ❌ | 步骤日志，无租户列、无 execution_id，语义错位；强行复用会把恢复快照塞进 result_metadata，污染既有查询 |
| 复用 `ai_execution_events`（47A-32 用的表） | ❌ | 该表是 append-only **事件流**，一个检查点需要 5 类节点集合 + 快照引用；序列化进 `details_json` 后无法按 `checkpoint_id` 建唯一约束、无法可靠删除，且会污染审计检索 |
| 复用 `audit_logs` | ❌ | `entity_id` 为 Integer（装不下 `checkpoint-<hex16>`），`detail` 截断 500 字符，`user_id` FK → `tenant_users` |
| 复用 `governance_events` | ❌ | `actor_user_id` NOT NULL 且 FK → `users`，与系统检查点主体不符 |
| **新增 `execution_checkpoints` + 迁移** | ✅ | 语义独立、可建唯一约束与租户索引、可物理删除；表数 161 → 162，与 §2 的 DAG 单 head 一致 |

> ⚠️ 特别区分：**47A-32 解决的是「检查点保存这件事有没有被记录」，47A-35 解决的是「检查点本体在不在」。** 审计事件写入成功 **不能** 被当作检查点已保存 —— 这正是本任务存在的理由，也是 §7 中「审计失败必须连带回滚检查点行」这条用例的由来。

---

## 5. 实施内容

### 5.1 模型（`backend/models.py` 末尾追加）

```python
class ExecutionCheckpointRow(Base):
    __tablename__ = "execution_checkpoints"
    __table_args__ = (
        Index("ix_execution_checkpoint_execution", "execution_id", "id"),
        Index("ix_execution_checkpoint_tenant", "tenant_id", "id"),
    )
    id = Column(Integer, primary_key=True)
    checkpoint_id = Column(String, nullable=False, unique=True)
    execution_id = Column(String, nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    graph_id = Column(String, nullable=False)
    completed_nodes_json = Column(Text, nullable=False, default="[]")
    pending_nodes_json = Column(Text, nullable=False, default="[]")
    failed_nodes_json = Column(Text, nullable=False, default="{}")
    context_snapshot_id = Column(String)
    status = Column(String, nullable=False, default="saved")
    created_at = Column(String, nullable=False)
```

设计要点：
- `checkpoint_id` 唯一 —— 业务主键，同时是审计事件 `event_id` 的前缀（`<checkpoint_id>-saved`），单条事件可反查回具体检查点；
- 同一 `execution_id` **允许多条** —— 崩溃恢复需要历史序列；「最新」按自增 `id` 倒序判定（单调、跨方言一致，不用 `created_at` 字符串比较，避免同秒内无法区分先后）；
- 节点集合以 JSON **文本** 存储（`*_json`）—— 规避 SQLite / PG 的 JSON 类型差异；
- **物理删除**：检查点是运行态数据，不是合规审计；「曾经保存过」的留痕在 `ai_execution_events`，删行不会抹掉证据。

### 5.2 迁移（`backend/alembic/versions/144034_execution_checkpoints.py`，新建）

`revision='144034'` / `down_revision='144033'`；`upgrade()` 与 `downgrade()` 均先用 `_has_table()` / `_has_index()` 探测，**幂等**。理由：dev/测试路径可能已由 `Base.metadata.create_all` 建好该表，非幂等迁移会在 legacy 库上直接炸（§10 的 F-7 就是反面教材）。

### 5.3 四个接口（`backend/execution_runtime/checkpoint.py`）

| 方法 | 实现要点 |
|---|---|
| `save_checkpoint(..., commit=True)` | 构造 ORM 行 → `add` → **`flush()`**（提前暴露唯一/外键错误，不把脏状态留到 commit）→ 写审计事件（`commit=False`，同事务）→ `commit`；`tenant_id is None` → `ValueError`（fail closed）；异常回滚 + 上抛 |
| `load_checkpoint(execution_id)` | `_tenant_rows()` + `execution_id` 过滤 + `order_by(id.desc()).first()`；**无记录如实返回 `None`**（旧实现返回伪检查点，调用方无法区分「没有」与「为空」） |
| `list_checkpoints(execution_id)` | 同上过滤，`order_by(id.asc())`，返回真实行列表 |
| `delete_checkpoint(checkpoint_id, commit=True)` | 租户过滤后 **ORM 对象级删除**（不用 Core bulk `delete()`：租户 scoped 会话禁 bulk 写，且 `synchronize_session=False` 会在 identity map 留已删脏对象）；删到行返回 `True`，否则 `False`（旧实现恒 `True`） |

三个模块级辅助：`_checkpoint_row()`（延迟导入模型，避免执行域与中央模型注册耦合）、`_row_to_dict()`（对外键集合保持 47A-35 之前的形状）、`_tenant_rows()`（读/删唯一入口，杜绝漏加租户过滤）。

---

## 6. 事务与失败语义

| 场景 | 行为 |
|---|---|
| 正常保存 | 检查点行 + `CHECKPOINT_SAVED` 事件**同一事务**提交；任一失败整体回滚 |
| 审计写入抛错 | `rollback()` 后**上抛**，不留「检查点已存但无审计」的半写状态 |
| 无效租户（FK 违约） | `flush()` 阶段 `IntegrityError`，回滚后 0 行 |
| 重复 `checkpoint_id` | 唯一约束拒绝（`IntegrityError`），已有行不受影响 |
| `commit=False` | 加入调用方事务，由调用方决定提交/回滚（删除语义同样支持） |
| 删除不存在 / 跨租户 | 返回 `False`，且不产生任何删除 |

---

## 7. SQLite 专项实测

`backend/tests/test_repair47a35_checkpoint_persistence.py`（新建，597 行）

| 类 | 例数 | 覆盖 |
|---|---|---|
| `TestCrossSession` | 5 | 保存后新 Session 可读、字段逐项往返、`context_snapshot_id`、库里真有行、`get_recovery_state` 包装真实数据 |
| `TestSaveSemantics` | 4 | 重复保存生成新行不覆盖、`load` 取最新、`checkpoint_id` 前缀与唯一、手工重复插入被唯一约束拒绝 |
| `TestReadPaths` | 4 | 不存在返回 `None`（反伪造）、列表空、列表与库内行逐一比对、按 execution 隔离 |
| `TestDelete` | 4 | 删除后行消失 + `load` 为 `None`、跨 Session 删除持久、删不存在返回 `False`（反伪造）、`commit=False` 可回滚 |
| `TestFailureSemantics` | 5 | 无租户 `ValueError`、无效租户 FK 拒绝、审计失败连带回滚（检查点 0 行 + 事件 0 行）、成功时检查点与审计同时存在且双向关联、两条检查点对应两条事件不重复 |
| `TestTenantIsolation` | 4 | 跨租户读 / 列表 / 删除均被拒、同 execution_id 在两租户互不干扰 |
| `TestConcurrency` | 3 | 两会话各自落库、同 execution 两会话保留两个版本且 latest 正确、同会话连续 5 次保存 id 单调不重复 |
| `TestMigration144034` | 2 | `upgrade → downgrade → upgrade` 往返（列集合 + 两个索引 + `alembic_version=144033`）、表已存在时 upgrade 不炸 |

**结果：31 / 31 passed，0 failed / 0 error / 0 skipped，exit 0，10.29s。**

另单独验证迁移主链：`test_upgrade_head_creates_all_tables` + `test_downgrade_base_clears_then_reupgrade` + `test_migration_matches_metadata_zero_drift` 三例 **exit 0**，其中表数断言由 `161` 更新为 **`162`**（`EXPECTED_HEAD_TABLES`），零漂移断言确认迁移建成 schema 与 ORM metadata 完全一致。

---

## 8. 隔离 PostgreSQL 16 实测

脚本 `D:/tmp_r47a35_pg.py`，隔离方式：专用 schema `r47a35_verify`（`search_path` 定向），结束时 `DROP SCHEMA ... CASCADE`，**不触碰 public**。

| # | 项 | 结果 |
|---|---|---|
| PG-01 | `144034.upgrade` 建表 | PASS |
| PG-02 | 列集合与模型一致（11 列） | PASS |
| PG-03 | 两个索引存在 | PASS |
| PG-04 | `144034.downgrade` 删表 | PASS |
| PG-05 | 再次 upgrade 可重建（可逆） | PASS |
| PG-06 | save 落库 1 行 | PASS |
| PG-07 | 新 Session 读取 + JSON 往返（含中文） | PASS |
| PG-08 | list 与库内记录一致且升序 | PASS |
| PG-09 | load 返回最新（按 id 倒序） | PASS |
| PG-10 | `checkpoint_id` 唯一约束生效 | PASS（IntegrityError，预期） |
| PG-11 | 无效租户被外键拒绝 | PASS（IntegrityError，预期） |
| PG-12 | 租户隔离（读 / 列表 / 删除） | PASS |
| PG-13 | 审计事件同事务落库并双向关联（含 `integrity_hash` 非空） | PASS |
| PG-14 | 审计失败 → 检查点不留半写 | PASS |
| PG-15 | 删除真实生效 + 重复删除返回 False | PASS |
| PG-16 | 清理后零残留 | PASS（schema 已删；`public.execution_checkpoints` = 0，证明未污染 public） |

**TOTAL=16 PASS=16 FAIL=0，exit 0。**

---

## 9. 回归与守卫

合并回归（JUnit `D:/tmp_r47a35_junit.xml`）：**163 tests / 162 passed / 1 failed / 0 error / 0 skipped / exit 1 / 86.31s**

| 模块 | 例数 | 失败 |
|---|---|---|
| `test_repair47a35_checkpoint_persistence`（**新**） | 31 | 0 |
| `test_repair47a32_audit_persistence` | 22 | 0 |
| `test_repair47a31_audit_coverage_matrix` | 33 | 0 |
| `execution_runtime/test_execution_runtime` | 17 | 0 |
| `execution_runtime/test_execution_runtime_simple` | 8 | 0 |
| `agent_optimization_tests/test_agent_optimization` | 18 | 0 |
| `agent_optimization_tests/test_integration` | 12 | 0 |
| `test_alembic_migration::TestBaselineMigration` | 16 | 0 |
| `test_alembic_migration::TestInitDbStateMachine` | 4 | **1** |
| `test_alembic_migration::TestNoHardcodedSecrets` | 2 | 0 |

### 9.1 必须记录的夹具改造（不是删测试）

`tests/execution_runtime/test_execution_runtime.py::TestExecutionCheckpoint` 的两例原本用 `Mock()` 会话，改造后 `load_checkpoint` 会对 Mock 行做 `json.loads` → 实测 `TypeError: the JSON object must be str, bytes or bytearray, not Mock`（**先复现、后修复**）。修复方式：新增 `checkpoint_db` 夹具（真实内存 SQLite + StaticPool + `PRAGMA foreign_keys=ON` + 真实 `Tenant`），两例改用它。**断言未改、用例未删、未加 skip、未加 xfail。**

### 9.2 唯一红灯（见 §10，非本轮引入）

`tests/test_alembic_migration.py::TestInitDbStateMachine::test_legacy_db_stamped_without_data_loss`
`sqlite3.OperationalError: table retrospectives already exists`

---

## 10. 新发现缺陷（记录，不在本任务修复）

**F-7：`144029_retrospectives.py` 迁移非幂等。**

`test_legacy_db_stamped_without_data_loss` 先用 `Base.metadata.create_all()` 模拟 Alembic 接管前的旧库（此时 `retrospectives` 已由 ORM 建出），再走 `init_db()` 的 stamp + 增量迁移；`144029` 直接 `op.create_table('retrospectives', ...)` 而无存在性探测 → 冲突。

**归属取证的三个事实**：

1. 该迁移是**他会话未提交**文件：`git status` = `?? backend/alembic/versions/144029_retrospectives.py`；
2. 幂等探测计数：`144029` = **0**，`144034` = **4**（`_has_table` ×2 + `_has_index` 路径）；
3. 迁移日志最后一行是 `Running upgrade 144028 -> 144029`，**从未执行到 144033/144034** —— 按 Alembic 的线性执行顺序，**未运行的迁移不可能引发该错误**。

结论：该红灯由他会话的 WIP 迁移与 legacy 建库模拟组合导致，与 47A-35 无因果关系。按边界纪律**未修改他人文件、未改测试、未加豁免**。建议后续以「`144029` 补 `_has_table` 幂等探测」单独处理（本报告不改动）。

---

## 11. 未完成与边界声明

- **未运行全量 pytest**（本机约 50 min）。本次只跑与改动相关的 163 例。
- **未在 PG 上跑 pytest 全套**：只做定向脚本实测（16 项），PG 依赖型用例的 CI 门禁不在本任务范围。
- 未提交、未推送；工作树保持原状供复核。
- 引擎 `checkpoint` 字段未更新 —— 该字段仅由 `run` 批次结束写入，本任务是 manual 任务；完成证据由 `mark` 写入 state（`finished_at` + `evidence`），**未伪造 checkpoint**。
- `REPAIR-47A-33/34` 业务事务边界、`REPAIR-47A-36`、Phase 10.4 均未触碰。

- **`docs/SESSION_HANDOFF.md` / `AUTONOMOUS_DEVELOPMENT_BACKLOG.md` / `PLATFORM_CAPABILITY_MATRIX.md` 在本工作树中本就未被 Git 跟踪**（`git log -- <file>` 无任何提交、`git check-ignore` 无忽略规则），因此三份文档的更新不会出现在 `git diff` 里，只以文件内容为准。

### 两条工程事实（供后续复用）

1. **文件型 SQLite 上 `Base.metadata.create_all()` 建 141 张表要 ~35s**；测试夹具应只建依赖表（本任务 3 张 = 0.83s）。
2. **本机 `--basetemp` 指向 D: 盘时，pytest `tmp_path` 每例创建要 15–17s**（同一套用例换 C: 盘 basetemp 后 setup 仅 0.02s）。夹具改用 `tempfile.mkdtemp()` 可绕开，31 个用例从 8 分钟降到 10 秒。

---

## 12. 复现命令

```bash
cd /d/bid-platform/bid-platform/backend
PY=C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe

# 专项（31 例）
$PY -m pytest tests/test_repair47a35_checkpoint_persistence.py \
  -W error -W "ignore::starlette.exceptions.StarletteDeprecationWarning" \
  -W "ignore:The anyio.abc.BlockingPortal alias is deprecated" \
  -W "ignore::pytest.PytestUnraisableExceptionWarning" \
  --basetemp=C:/Users/louka/AppData/Local/Temp/r47a35run

# 迁移主链三例
$PY -m pytest \
  "tests/test_alembic_migration.py::TestBaselineMigration::test_upgrade_head_creates_all_tables" \
  "tests/test_alembic_migration.py::TestBaselineMigration::test_downgrade_base_clears_then_reupgrade" \
  "tests/test_alembic_migration.py::TestBaselineMigration::test_migration_matches_metadata_zero_drift"

# PG16 隔离实测（专用 schema，结束即 DROP）
$PY D:/tmp_r47a35_pg.py
```

---

## 三条经验

1. **「审计写入成功」不等于「本体已保存」。** 47A-32 让 `CHECKPOINT_SAVED` 落了库，很容易让人以为检查点问题解决了；实际上那张表证明的只是「保存动作被调用过」。判断持久化是否成立，必须去读被持久化的**那张表**，而不是它的旁证。
2. **桩方法往往没有调用方，所以「改成真实现」不会撞契约，但一定会撞夹具。** 四个桩从未被生产路径调用，改造的阻力全在测试：`Mock()` 会话撑不起真实往返。此时正确做法是把夹具换成真实库，而不是把断言放宽——后者会让用例退化成「断言 Mock 自己」。
3. **迁移必须幂等，否则 legacy 模拟测试会替你把账算清。** 本任务一开始就给 `144034` 加了 `_has_table` / `_has_index` 探测，因此 `create_all` 后再 upgrade 不炸；而隔壁未提交的 `144029` 没有这层探测，直接让 `test_legacy_db_stamped_without_data_loss` 变红。同一份代码里两种写法并存，本身就是最好的对照实验。

---

## 入库说明（2026-12-24）

- 迁移 `144034` 入库时临时 re-parent 到已跟踪 head `144026`（`down_revision='144026'`，docstring `Revises: 144026`）：
  `144027`~`144033` 仍为工作树未提交 WIP，若直接指向 `144033`，干净树 `alembic upgrade head` 会报
  `Can't locate revision identified by '144033'`（已在干净导出树复现）。
- 对应调整：`test_repair47a35_checkpoint_persistence.py` 的 downgrade/stamp 基准同步改为 `144026`；
  `test_alembic_migration.py` 的 `EXPECTED_HEAD_TABLES` = **160**（159 + execution_checkpoints 1 张）。
- 待 `144027`~`144033` 单独入库后：把 `144034.down_revision` 改回 `144033`、测试基准改回 `144033`、
  `EXPECTED_HEAD_TABLES` 同步为 162。
- `models.py` 仅入库 `ExecutionCheckpointRow` 块；同文件其余 hunk（Retrospective / KnowledgeBase / AIJob /
  TenderAnalysisVersion / ImportSource / ImportField）属 144027~144033 链，未纳入本次入库。

---

## 链条补齐（2026-12-25）

- `144027`~`144033` 已单独入库，迁移链恢复线性：`144034.down_revision` 由临时的 `144026` 改回 `144033`；
  `test_repair47a35_checkpoint_persistence.py` 的 downgrade/stamp 基准回到 `144033`；
  `test_alembic_migration.py::EXPECTED_HEAD_TABLES` 同步为 **162**（159 + retrospectives/retrospective_findings 2 + execution_checkpoints 1）。
- 本次同批入库的 schema 侧文件：迁移 `144027`~`144033`、`models.py`（KnowledgeBase / AIJob / TenderAnalysisVersion /
  ImportSource / ImportField / Retrospective / RetrospectiveFinding + 已入库的 ExecutionCheckpointRow）、
  `models_bid_knowledge.py`（BidCase / FailureCase 的复盘来源与归属列）。
