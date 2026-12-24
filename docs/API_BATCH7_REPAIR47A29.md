# API BATCH7 — REPAIR-47A-29 knowledge_traceability 审计原子性修复

> 任务来源：`REPAIR-47A-29`（由 REPAIR-47A-28 完成后的只读普查登记并领取）。
> 授权依据：用户明确批准按 `docs/adr-phase-47a-23-audit-transaction.md` **D1** 方案实施。
> 修改范围：仅 `backend/knowledge_traceability.py` 的五处审计调用链 + 守卫扩面。
> HEAD `f41e77c`（未变）· staged 0 · 未 commit / 未 push

---

## 0. 结论速览

| 项 | 结果 |
|---|---|
| **五处修复** | `create` L192-199 / `update` L260-265 / `approve` L300-305 / `reject` L332-337 / `link` L374-380：`record_audit(..., commit=False)` 与业务变更交给**同一次** `db.commit()` |
| **原子性** | 审计失败 → 业务回滚（业务行数不变）；业务失败 → 审计未被调用；commit 失败 → 两者都不存在；重试只产生 1 行 |
| **专项测试** | SQLite **31/31 全绿**（0 失败 / 0 错误 / 0 skip）；PostgreSQL 16.15 **31/31 全绿**（0 失败 / 0 错误 / 0 skip / 407.5s） |
| **独立核对** | 每个用例都用**独立连接**（SQLite 直连文件 / PG 用 psycopg2）读已提交行数，不看返回值 |
| **守卫扩面** | R1 新增识别 `record_audit`；新增 **R5**「审计入口自行提交」；三项负向控制真实抓红；修复后模块扫描 0 命中，HEAD 原版 5+5 命中 |
| **相关回归** | **342 例 / 1 失败 / 0 错误 / 0 skip / 86.7s**，唯一红为已知 `ai.py::apply_review`（他会话 WIP，未触碰） |
| **门禁** | `REPAIR-47A-24/25/26` 仍 **NEEDS_APPROVAL**，本任务**未**改任何审批状态；未引入双写 / 补偿队列，未改人工确认机制，未开放 Phase 10.4 |
| **Git** | HEAD `f41e77c` 未变、分支 `master`、staged 0、dirty 349；`M backend/knowledge_traceability.py`(36/19)、`?? tests/test_repair47a29_knowledge_trace_atomicity.py`(532 行)、`?? tests/audit_guard.py`（47A-28 起未提交） |

---

## 1. 第一阶段：基线重新核实（不用旧行号）

```
git rev-parse --short HEAD        → f41e77c（branch master）
git diff --cached --name-only     → 空（staged 0）
git status --porcelain | wc -l    → 347（本轮改动前）
git diff backend/knowledge_traceability.py → 空（该文件无他会话 WIP）
```

五处位置与普查登记一致（L181/L247/L286/L313/L357 提交 → L184/L250/L289/L319/L360 审计）。
本轮以**当前代码**为准重读全文（389 行），并额外核实了两件普查没做的事：

1. **无生产调用方**：`create/update/approve/reject/link` 在 `backend/` 内**没有任何路由或其他服务调用**，
   仅被测试调用（`grep` 全仓无引用，除 `knowledge_traceability.py` 自身与 tests）。
   → 因此本任务的「调用方拿到失败响应」是**服务层调用方**语义，不是 HTTP 端点；报告不把它写成「5 个写端点」。
2. **业务语义各自保留**：`update` 仅 PENDING 可改、`approve/reject` 改状态并递增 `version`、
   `link` 需 `ACCEPTED` 门禁 —— 全部原样未动，只改提交边界。

---

## 2. 审计助手的真实提交语义（修复依据）

`observability.record_audit(db, tenant_id, *, ..., commit: bool = True)`（`observability.py:185-201`）：

```python
db.add(log)
if commit:
    db.commit()     # ← 提交的是**入参 db 这个 Session 的全部待提交变更**
    db.refresh(log)
else:
    db.flush()
```

| 问题 | 事实 |
|---|---|
| 默认是否提交 | **是**，`commit=True` |
| 是否支持 `commit=False` | **是**，改为 `db.flush()`，由调用方统一提交 |
| 是否内部 `db.commit()` | `commit=True` 时是；`commit=False` 时否 |
| 是否创建独立 Session | **否**，只用入参 Session，无独立连接、无独立事务 |

**这决定了修复形态**：仅把 `record_audit(...)` 挪到 `db.commit()` 之前、仍用默认 `commit=True`，
只是「让助手先提交」——业务与审计依旧是两次提交（只是顺序反了），指令明令禁止。
必须显式 `commit=False`，让审计进入业务事务，末尾一次 `db.commit()` 一起落库。

---

## 3. 五处修改前后的事务结构

| # | 函数 | 修复前 | 修复后 |
|---|---|---|---|
| 1 | `create_knowledge_trace` | `add`(L180) → `commit`(L181) → `refresh`(L182) → `record_audit`(L184，内部再 commit+refresh) | `add` → **`flush`(L192)** → `record_audit(commit=False)`(L193) → `commit`(L199) → `refresh` |
| 2 | `update_knowledge_trace` | 字段变更 → `commit`(L247) → `refresh`(L248) → `record_audit`(L250) | 字段变更 → `record_audit(commit=False)`(L260) → `commit`(L265) → `refresh` |
| 3 | `approve_knowledge_trace` | 状态/版本变更 → `commit`(L286) → `refresh`(L287) → `record_audit`(L289) | 变更 → `record_audit(commit=False)`(L300) → `commit`(L305) → `refresh` |
| 4 | `reject_knowledge_trace` | 变更 → `commit`(L313) → `refresh`(L314) → `record_audit`(L319) | 变更 → `record_audit(commit=False)`(L332) → `commit`(L337) → `refresh` |
| 5 | `link_knowledge_document` | 变更 → `commit`(L357) → `refresh`(L358) → `record_audit`(L360) | 变更 → `record_audit(commit=False)`(L374) → `commit`(L380) → `refresh` |

**ID 获取**：只有 `create` 需要数据库生成的主键 → 用 `db.flush()`（发 INSERT、取 `trace.id`、**不提交**），
没有用「提前 commit」换 id。`update/approve/reject/link` 操作的是已存在行，无需 flush。

`git diff --numstat` = **36 / 19**（新增注释与结构，无逻辑删改）。

---

## 4. 故障注入结果（SQLite 与 PG 同一套断言）

| 注入 | 预期 | 实测（SQLite / PG 均通过） |
|---|---|---|
| 正常写入（5 个用例逐一） | 业务与审计都落库 | `knowledge_traces` +1（create）/ +0（其余），`audit_logs` +1，`action` 与 `entity_id` 对齐 |
| **审计写入失败**（`record_audit` 抛错） | 业务回滚 | 业务行数与审计行数均**不变**；`update` 的字段未被改 |
| **业务写入失败**（`_now()` 抛错，早于审计） | 审计不落库、不被调用 | 审计 spy **零调用**；两表行数不变 |
| **commit 失败** | 无部分提交 | 业务与审计都不存在（回滚后独立连接仍为基线） |
| **flush 取 ID** | 审计指向真实业务 ID | `audit.entity_id == trace.id` 且该 id 在业务表真实存在 |
| **重复请求** | 不产生非预期重复 | 第二次抛 `DuplicateKnowledgeTraceError`，两表行数不变 |
| **审计失败后重试** | 只产生 1 行 | 失败时 0 行；恢复后 1 行，1 条审计且 `entity_id` 对齐 |

修复前该场景会留下 **2 行业务**（第一次业务已提交、重试再写一次），本轮把这一点做成了显式回归用例
（`test_retry_after_audit_failure_succeeds_once`）。

---

## 5. SQLite 测试结果

```
tests/test_repair47a29_knowledge_trace_atomicity.py
tests=31  failures=0  errors=0  skipped=0  time≈44.4s（含在 342 例回归内）
退出码：见 §7 说明（单跑时 exit=0；PG 单跑出现 safe-delete 守卫伪 exit=1，已按 XML 复核）
```

覆盖：5 操作 × (正常 / 审计失败 / 业务失败 / commit 失败) = 20，加 flush-ID、重复请求、
审计失败重试、守卫登记 3 例、负向控制 3 例、正确形态精度 1 例、嵌套去重 1 例 = **31**。

数据库隔离：每个用例一个 `tmp_path` 独立 SQLite 文件（`StaticPool`），独立 `sqlite3` 连接核对已提交行；
不触碰开发库（`tests/test_test_isolation.py` 9 例全绿）。

---

## 6. PostgreSQL 测试结果与独立数据库核对

**环境身份**（先核对再跑）：

```
容器         m1a2-pg（postgres:16），0.0.0.0:55445->5432，独占该端口
版本         PostgreSQL 16.15 (Debian 16.15-1.pgdg13+2)
库           r47a29（本次新建的一次性库；非生产、非开发）
local-prod   未使用其 postgres 实例；本轮未启动/停止任何容器
```

**结果**：

```
BID_TEST_PG_URL=postgresql+psycopg2://bid:***@127.0.0.1:55445/r47a29
tests=31  failures=0  errors=0  skipped=0  time=407.459s
```

**隔离方式**：模块级 `DROP SCHEMA public CASCADE` + `CREATE SCHEMA public` + `create_all` 一次；
函数级 `TRUNCATE ... RESTART IDENTITY CASCADE` 清空全部业务/审计表并归零 sequence
→ 每例数据独立，且不污染同容器内其它一次性库（`bid` / `r47a23` / `m1c_*` 未触碰）。

**独立连接核对（绕过应用 Session，psycopg2 直读）**：每个用例内部都用独立连接 `select count(*)`；
结束态实际读数：

```
public tables          = 140
knowledge_traces       = 1     (id=2)
audit_logs             = 1     (action=knowledge_trace.create, entity_type=knowledge_trace, entity_id=2)
```

> `entity_id=2` 而业务表只有 1 行，是**正确的 PG 行为**：最后一次运行包含「审计失败 → 回滚 → 重试」用例，
> 回滚把 INSERT 撤掉但 sequence 不回退，因此重试拿到 id=2。这条读数本身就是「回滚真实发生、
> 且审计指向重试后的真实行」的证据，不是漂移。

---

## 7. 退出码与「safe-delete」伪失败（必须记录的坑）

- **SQLite 回归**：`exit=1`，唯一失败是已知 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`
  （工作树 `grep -c "def apply_review"`=0、HEAD=1、`ai.py` diff 6/64 → 他会话未提交回退，**本轮未触碰**）。
- **PG 单跑**：31 个点全通过（`...............................  [100%]`），但进程 `exit=1`，
  原因不是测试失败，而是本机 safe-delete 守卫拦下了 pytest 对**临时目录的批量清理**：

```
[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":120,"threshold":50,...}
```

  JUnit XML 复核为 `tests=31 failures=0 errors=0 skipped=0`。**若只看退出码会把这条判成失败**，
  所以本轮一律以 XML 计数为准，并在此显式标注该 artifact。

---

## 8. 自动化守卫扩面与负向控制

### 8.1 新增/修改的规则

| 规则 | 变化 | 说明 |
|---|---|---|
| **R1 顺序** | 审计入口从只认 `_audit` 扩到 **`_audit` + `record_audit`** | `AUDIT_ENTRY_NAMES`；`audit_write` **刻意未纳入**（见 §9 限制） |
| **R5 入口自行提交** | **新增** | `record_audit`/`audit_write` 未传 `commit=False` 且同函数另有 `db.commit()` → 审计那一行本身就是一次提交，后面的 commit 成空操作 |
| 去重 | `_dedupe` 按 `(func, lineno, kind)` | 嵌套函数会内外各报一次；精确去重只去掉真重复，宁多报不漏报 |

### 8.2 修复前后扫描（同一份守卫）

```
当前 knowledge_traceability.py :  R1=0  R5=0  scan_tree=0
HEAD  knowledge_traceability.py:  R1=5  R5=5  scan_tree=10
                                   （184 / 250 / 289 / 319 / 360 —— 与修复前行号完全一致）
```

这是最有力的一组证据：同一守卫、同一条规则，修复前 5 处全部命中、修复后 0 命中。

### 8.3 三项负向控制（每项都确认真红）

| 注入 | 结果 |
|---|---|
| 业务 commit 移回审计之前（`create` 的 `flush` 后补 `db.commit()`，并去掉 `commit=False` → 忠实复现修复前形态） | R1 命中 `create_knowledge_trace`，R5 也命中 |
| 审计改独立提交（删掉代码里的 `commit=False`） | R5 命中，`kind=audit_entry_self_commits` |
| 审计异常处加 `try/except: pass` | R2 命中 `_audit` |

> 注入必须断言「替换确实命中代码」：第一版注入改的是**注释里**的同名字符串
> （注释里也写了 `commit=False)`），代码没变，守卫当然不红。改成代码锚点后三注入全部真红。

### 8.4 一次被证据推翻的收紧（诚实记录）

曾把 R1 的 `commit=False` 豁免收紧为「仅当后续没有提交时才豁免」，理由是「前有提交、后有提交」也可疑。
结果 `test_scanner_agrees_with_47a23_on_routers` 当场失配：
`routers/external_dispatch.py` 的 `submit:380` / `retry:478` 被判成缺陷，而它们其实是**合法两段式**
（先抢占/租约提交，再写业务结果 + 审计 `commit=False`，末尾 `_commit_operation` 统一提交）。
结论：R1 在 AST 层无法区分「更早那句提交是抢占」还是「是业务落库」，因此不能拿「前有提交」当缺陷信号；
已恢复原豁免，并在 docstring 写明这次翻案。延迟提交的正确性由 R5 反向把关（没传 `commit=False` 就会被抓）。

---

## 9. 已知限制

1. **`audit_write` 入口未纳入 R1 默认集**。实测 `routers/` 内存在 2 处「先提交后 `audit_write`」，
   它们不在任何 allowlist 内；若纳入默认集，两套守卫在 `routers/` 上的交叉验证会失配。
   归属需单独评审 → 后续任务，本轮**不悄悄放大范围**。
2. **R1 无法区分「抢占提交」与「业务提交」**（§8.4）。两段式函数只能靠 R5 + 人工评审兜住。
3. **R3 只解析一层调用**、**R2 只认 `pass`/`...`**（`logging.debug` 式的「有语句无处置」不会被判静默）—— 与 47A-28 相同，未变。
4. **五处函数无生产调用方**（仅测试调用）。本轮修的是服务层事务语义；若将来接入路由，
   端点层仍需保证「失败即返回错误、由 `get_db` 关闭 Session 回滚」，不要在路由里吞异常。
5. **`update` 的幂等性**不受影响（同值更新 0 行变更），但**未做并发写测试**：本轮验证的是
   「原子性」与「重试不重复」，不是 PG 行锁下的写冲突。

---

## 10. 文档、引擎与检查点

- 新增 `docs/API_BATCH7_REPAIR47A29.md`（本文）
- `docs/SESSION_HANDOFF.md` §3.53
- `docs/AUTONOMOUS_DEVELOPMENT_BACKLOG.md` 2026-12-07 台账
- `docs/PLATFORM_CAPABILITY_MATRIX.md` 47A-29 补充
- `docs/adr-phase-47a-23-audit-transaction.md` §8.2 追加证据（**不改** D1–D5 审批状态）
  + §2 口径提醒（52/19/33 是「routers 内 `_audit` 形态」的口径，不含服务层 `record_audit`）
- 执行引擎：`REPAIR-47A-29 = COMPLETED`（`2026-12-08T01:04:33`，evidence 首句订正了领取时
  「`record_audit(commit=True)`」的口径错误）；`REPAIR-47A-30 = NEEDS_APPROVAL`（普查后登记）
- checkpoint：`01:04:38 batch_end`（结项时）→ `01:07:45 batch_end`（文档定稿后刷新），
  两次均为 `QUEUE_EMPTY`、`git_head=f41e77c`、`processed=[]`

---

## 11. 三条经验

1. **「只移动调用位置」不是修复。** `record_audit` 默认 `commit=True`，把它挪到 `db.commit()` 之前
   只会让审计先提交、业务后提交，仍然是两次事务。必须用助手**已有的** `commit=False` 让审计加入
   业务事务——判断依据是助手源码，不是调用点的长相。
2. **负向控制必须打到代码上，而且必须断言「替换生效」。** 第一版注入改的是注释里的同名字符串，
   测试红了却给不出「守卫能抓缺陷」的结论；改成代码锚点 + `assert mutated != text` 之后，
   「守卫在真实模块上从 5 命中降到 0」才成为可辩护的证据。
3. **收紧规则要用既有交叉验证兜底。** 我一度把 `commit=False` 的豁免收紧，被 47A-23/28 的
   交叉验证立刻抓出对合法两段式的误报——两套独立实现对同一批文件必须给出相同结果，
   这条互校规则的价值就在这里；没有它，那次收紧会以「测试全绿」的形式把误报留在库里。

## 12. 附录：§十一 只读普查与后续登记（同一轮完成，不改本轮结论）

指令 §十一 要求「完成后重读队列；无 READY 则只读普查 → 找真实缺口 → 按证据登记 → 引擎领取」。
队列实测 `QUEUE_EMPTY`（`pick_next` 跳过 `NEEDS_APPROVAL`），故做了全仓普查。

**方法**：纯 AST 分类 `backend/` 下全部审计写入调用点（`_audit` / `record_audit` / `audit_write` /
`_write_*audit` / `log_audit`），共 **258 个**；按「审计调用前是否有 commit」+「是否显式
`commit=False`」+「入口是否自提交」三轴分类。不连库、不写文件。

| 分类 | 数量 | 处置 |
|---|---|---|
| 扩面守卫 R1（`_audit`+`record_audit`，提交后审计） | **33** | 与 47A-23 §2「余 33」**逐一对应**；归 `47A-24/25/26`，不重复登记 |
| 服务层 `record_audit` 形态提交后审计 | **0** | 本轮已修 5 处，已知缺口清零 |
| R5（入口自提交 + 同函数另有 `db.commit()`） | **2** | `routers/projects.py` 开标结果两函数 → 新登记 `REPAIR-47A-30`（NEEDS_APPROVAL） |
| 误报 A（4 处） | — | `_write_audit` 助手只 `db.add+db.flush`、不自提交，且审计之后另有 `db.commit()`：`external_agent_gateway::dispatch_task:475` / `import_result_as_draft:790`、`proposal_generation_orchestrator::execute_section_internal:436` / `advance_section_external:735` |
| 误报 B（51 处） | — | 粗分类把「审计在提交之前」一律算可疑；`milestones`/`logistics`/`inquiries` 的 `_audit` 形态是 `add→flush→审计即提交`，**一次提交**，47A-23 的 19 处不是假修复 |

**新缺口事实（`REPAIR-47A-30`）**：`create_opening_record` / `delete_opening_record` 均为
`db.commit()` → `audit_write(...)`，后者经 `record_audit` 默认 `commit=True` 再提交一次。
R1 结构性看不到（入口名不含 `audit_write`），R5 抓到。**本轮未修**。

**一处必须记录的自我订正**：我最初在登记证据里写「`git diff` 该文件为空」，实测不成立——
`routers/projects.py` 已有**他会话未提交 WIP**（`git diff --numstat` = 164/13，三个 hunk 全在
`project_dashboard` 区域、未触及开标结果两函数；mtime `2026-12-05 20:00:27`）。
正确表述是「**本任务对该文件改动为 0**」，而不是「文件干净」。行号因此需双口径：
工作树 `540→543` / `576→579`，`HEAD` 版 `388→392` / `426→428`，两版缺陷相同。
这正是本项目的老坑——工作树常躺着他会话「已修未提交」的补丁，任何「干净/为空」的判断
必须先 `git diff --numstat` 核实，不能凭 `status` 的一行 `??`/` M` 想当然。
