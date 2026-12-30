# ADR — 审计写入与业务事务一致性（REPAIR-47A-23）

- 状态：**PARTIALLY ACCEPTED** — 19 处（routers `_audit` 形态）已按 D1 落地；另 5 处
  （服务层 `record_audit` 形态，REPAIR-47A-29 补，见 §8.2）亦已按 D1 落地；
  余 33 处（D3/D4/D5）**PENDING APPROVAL**
- 日期：2026-12-07
- 任务：`REPAIR-47A-23`（A 类修复已合入工作树）／`REPAIR-47A-24`（余项审批门禁）／
  `REPAIR-47A-28`（守卫扩面，§8.1）／`REPAIR-47A-29`（服务层 5 处原子性，§8.2）
- 事实依据：`backend/tests/test_repair47a23_audit_transaction.py` 的 AST 全量扫描 + 逐模块读码
- 本 ADR 不含新的代码/迁移变更；已落地的 19 处修复见 D1。

---

## 0. 结论速览

| # | 裁决点 | 决定 | 状态 |
|---|---|---|---|
| D1 | A 类站点的标准修法 | **把 `_audit` 移到 `db.commit()` 之前**，让 `record_audit(commit=True)` 成为这次提交；不改 `record_audit` 语义、不加 try/except | **ADOPTED**，已落地 19 处 |
| D2 | B 类站点能否靠 try/except 修 | **不能**。加 try/except 或吞异常只会把「审计丢失」变成「静默丢失」，是更坏的结局 | **ADOPTED**（禁止项） |
| D3 | selection / pricing / canonical 三域 | 服务层**各自内部 commit**，路由侧单方面前移审计无效；须先把服务改成「只 flush、由端点提交」 | **PENDING APPROVAL**（E） |
| D4 | 外部副作用站点 | 需独立审计事务（outbox / 补偿），非本次可安全处理 | **PENDING APPROVAL**（D） |
| D5 | `v11.py` 兼容层 | 修法不是纯位移（要插 `db.flush()` + 移 `db.refresh()`），须与 canonical 语义对齐后统一处理 | **PENDING APPROVAL**（E） |

---

## 1. 已核验的机制事实（这是全部裁决的依据）

1. `observability.record_audit(db, ..., commit=True)` 的实现是
   `db.add(AuditLog); db.commit(); db.refresh(log)`（`observability.py:185-201`）。
   **它提交的是入参 `db` 这个 Session 里所有待提交变更**，不是只提交审计行。
2. 入参 `db` 就是业务 Session —— 全仓 28 个无 try/except 的 `_audit` 助手，
   **27 个不转发 `commit` 参数**，一律走默认 `commit=True`；审计**没有**独立数据库连接。
   唯一暴露并转发 `commit` 的是 `routers/external_dispatch.py::_audit`。
3. 因此安全与否的分界**不是「有没有 try/except」**，而是
   **「审计与业务是否落在同一次 commit」**：

   | 顺序 | 提交次数 | 审计失败时的真实语义 |
   |---|---|---|
   | 业务 `flush` → `_audit`（commit=True）| 1 次 | 业务与审计一起回滚 → 500 是**真失败**，重试安全 |
   | 业务 `commit` → `_audit`（commit=True）| 2 次 | 业务已在库、审计缺失 → 500 是**假失败**，重试即重复写入 |

4. `database.get_db()` 是 `yield db` / `finally: db.close()`，**不 commit 也不 rollback**；
   `Session.close()` 会回滚未提交事务。生产是「每请求一 Session」，所以
   「端点里那次 `db.commit()` 是唯一业务提交」这一点在服务层不 commit 时才成立。

---

## 2. 全量站点分类（修复前 52 个，已修 19，余 33）

扫描口径：同一函数体内，`_audit(...)` 之前已出现 `db.commit(` / `_commit_operation(` /
`commit_or_flush(` / `_commit(`，且该调用未显式写 `commit=False`。

| 域（router） | 站点 | 依赖模块 | 该模块内部 `db.commit()` | 判定 |
|---|---|---|---|---|
| `milestones.py` | 9 | `milestone_service` | **0**（`db.flush()` × 5） | **A → 已修** |
| `logistics.py` | 3 | `submission_service` | **0**（`db.flush()` × 3） | **A → 已修** |
| `inquiries.py` | 7 | `inquiry_service` | **0**（`db.flush()` × 7），且无 smtp/requests/httpx/open | **A → 已修** |
| `commercial.py` | 3 | `commercial_service` | **0**（`db.flush()` × 1） | A 类**可修未修**（见 D3 备注） |
| `sourcing.py` | 1 | 无服务层，router 直写 ORM | —（提交在路由内） | A 类**可修未修**（跨域写入，见 D3 备注） |
| `canonical.py` | 4 | `canonical_bridge`(2) / `canonical_cutover`(1) | **1~2** | **D3 / E** |
| `selection.py` | 8 | `selection_service` | **4**（`db.flush()` × 11） | **D3 / E** |
| `pricing.py` | 3 | `quote_service` | **10** | **D3 / E** |
| `v11.py` | 6 | 无服务层，router 直写 `BidDecision` 等 | — | **D5 / E** |
| `biddoc.py` | 1 | `docparse` + `llm` + `rag` | —（外部调用） | **D4 / D** |
| `agent_confirmation.py` | 4 | 确认器签发/消费 | — | **D4 / D** |
| `platform_executor.py` | 3 | 外部执行器 | — | **D4 / D** |

合计：9+3+7+3+1+4+8+3+6+1+4+3 = **52**；已修 19（前三行），余 **33**。

> **口径提醒（2026-12-07，REPAIR-47A-29 补）**：上表的 52 是「**routers 内 `_audit()` 形态**」
> 这个口径下的总体，扫描器只认 `_audit`。服务层直接调 `record_audit()` 的站点**不在这个分母内**，
> 用本表的 19/33 去推断「全仓还剩多少」会漏算。全仓口径见 §8.2。

---

## 3. D1 — A 类标准修法（ADOPTED，已落地 19 处）

**修法**：仅做一次位移 —— 把 `_audit(...)` 从 `db.commit()` **之后**移到**之前**，
并保持在 `try` 内；紧随其后的 `db.commit()` 在该事务已提交后为空操作，保留仅为显式收尾。

**为什么不改 `record_audit` 的 `commit` 默认值**：改默认值会让所有**没有**显式
`db.commit()` 的调用路径失去提交点，等于静默改变全仓事务边界，风险远大于收益。
A 类站点不需要它改变语义 —— 需要的只是调用顺序。

**为什么不用 `commit=False` 再统一提交**：`commit=False` 走 `db.flush()`，
调用方仍需一次 `db.commit()`；对已有 `db.commit()` 的端点来说，两种写法等价，
但 `commit=False` 会把「谁负责提交」的知识散到 172 个调用点。位移方案不动调用契约。

**已落地的三个模块共同前提**（逐一核过）：
- 服务层全模块 0 处 `db.commit()`，只有 `db.flush()` → 端点那次 commit 确实是唯一业务提交；
- 路由层无外部 I/O（无 smtp / requests / httpx / open）；
- 端点返回体用 `*_dict(row)`，不依赖「提交前」的 ORM 状态。

**验证**：`tests/test_repair47a23_audit_transaction.py` 的故障注入 5 场景在
**内存 SQLite** 与 **真实 PostgreSQL 16.15**（独立 `r47a23` 库、每条用例前
`DROP SCHEMA public CASCADE` 重建）上均全绿，且用**独立 psycopg2 连接**复核
（不是只看 HTTP 状态码，也不只看应用自己的 Session）：
审计失败 → `project_milestones=0` 且 `audit_logs=0`；成功 → 各 1 行且 `entity_id` 对得上。

---

## 4. D2 — 明令禁止的"修法"（ADOPTED）

以下三种写法在本项目内**不得**用于处理审计失败，任何 PR 一律拒绝：

1. 给 28 个 `_audit` 助手批量加 `try/except: pass` —— 审计丢失不可观测，
   而 `test_phase42_audit_coverage` 全是 AST 静态断言，静默吞异常恰好让它**全绿**。
   （历史事实：`routers/import_intel.py` 与 `routers/scoring_workbench.py` 就曾如此，
   已在 `REPAIR-47A-21` 改为「保留吞异常但必留 ERROR 日志」。）
2. 业务已提交后，为保证 HTTP 200 而吞掉审计异常 —— 直接违反「不得丢失必须保留的审计」。
3. 业务已提交后仍返回 500 并期望客户端"不要重试" —— `api_errors.RETRYABLE`
   确实不含 500，但前端 `api.js` 在字段缺失时按 `status>=500` 自判可重试，
   且 5xx 恒下发 `retryable` 布尔；靠客户端自觉无法守住。

**因此余下 33 处的正确处理是「消除第二次提交」，不是「兜住第二次提交的异常」。**

---

## 5. D3 — 三域服务层内部 commit（PENDING APPROVAL，E 类）

**事实**：`selection_service.py` 4 处、`quote_service.py` 10 处、
`canonical_bridge.py` 2 处 / `canonical_cutover.py` 1 处 `db.commit()`。
业务在这些服务内部就提交了，**路由层把 `_audit` 前移没有任何作用** ——
业务早已落库，审计仍是第二次提交。

**需要的决策**：是否把这些服务改造为「只 `flush`，由端点统一提交」。
影响面横跨报价、选型、canonical 三个核心域，且这些服务同时被
`agent_confirmation` / `platform_executor` 与批量导入路径复用，
改造会改变**多条既有调用链的提交时机**，属架构级变更。

**本轮为何不动**：动它需要先确认「每一处内部 commit 是否承担了跨语句的可见性职责」
（例如先提交版本再读回自增 id），逐处核实成本高且一旦漏判会造成
「半提交」——比当前缺陷严重得多。用户明确要求不批量改动、不擅自改变事务语义。

**两个 A 类可修但未修的模块及理由（诚实登记，不是"已判定不安全"）**：
- `commercial.py`（3 处）：`commercial_service` 0 处 commit，技术上可纯位移修复；
  但商务条款的提交/审批属**合规留痕**，是否必须与业务严格不可分需业务方确认口径，
  故留到 D3 一并裁决。
- `sourcing.py::add_to_selection`（1 处）：无服务层、提交在路由内，同样可纯位移；
  但它是**跨域写入**（寻源 → 选型），需与 selection 域一起评审，避免两域提交时机不一致。

---

## 6. D4 — 外部副作用站点（PENDING APPROVAL，D 类）

| 站点 | 外部副作用 | 为什么不能只位移审计 |
|---|---|---|
| `biddoc.py::analyze` | `docparse.extract_text` + `llm.chat_json` + RAG 检索 | 模型调用与文件解析**不在数据库事务内**；审计失败回滚数据库也撤不回已发生的模型计费与解析结果。重试必然重复调用模型 |
| `platform_executor.py::execute_dispatch_platform`（3 站点） | 外部执行器派发 | 派发一旦发出不可撤回；需要「派发前占位 / 派发后确认」的补偿状态机 |
| `agent_confirmation.py`（4 站点：`execute_confirmed` × 3、`consume_workflow_confirmation`） | 确认器单次消费语义 | 确认器是 fail-closed 安全边界，审计与确认消费必须原子；改提交时机需重新论证单次性 |
| `external_dispatch.py::submit` | 外部派发 | 同上，且该模块是全仓唯一转发 `commit` 参数的 `_audit` |

**需要的决策**：是否引入 outbox（审计事件先写本地表、由同一事务提交、异步投影到审计库）
或「派发前占位 + 派发后补偿」模式。这是新增基础设施，须单独立项。

---

## 7. D5 — `v11.py` 兼容层（PENDING APPROVAL，E 类）

`v11.py::decide` 的实际序列是：

```
db.add(x); db.commit(); db.refresh(x)      # ← refresh 依赖 commit 已经发生
if suggestion_id: ... _audit(veto_ai_suggestion)   # 条件审计
_audit(decide)                                     # 必备审计
```

要让审计与业务同事务，必须插入 `db.flush()` 以取得 `x.id`，并把 `db.refresh(x)`
移到提交之后 —— 这是**三处改动**，不是一次位移；且 `v11` 是兼容层，
其语义必须与 canonical 对齐后才能定稿，否则两套入口的事务边界会不一致。

---

## 8. 残余风险（必须显式记录）

在本 ADR 获批并实施 D3/D4/D5 之前，余下 **33 处** 站点的线上行为仍然是：

> 业务已提交 → 审计写入失败 → 端点返回 500 → 调用方重试 → **业务重复写入**。

本 ADR **没有**通过任何代码手段缓解该风险（D2 已论证三种"缓解"都比缺陷本身更坏）。
缓解的唯一路径是消除第二次提交。门禁：**`REPAIR-47A-24` = NEEDS_APPROVAL**。

### 8.1 证据补充（2026-12-07，REPAIR-47A-28；**不改变任何审批状态**）

- **风险面已全部纳入自动守卫**：`agent_confirmation`(4) + `platform_executor`(3) 共 **7 个**
  「审计晚于业务提交」站点，原先只在本文与任务报告中文字登记；现已进入
  `backend/tests/audit_guard.py`（R1 顺序 / R2 静默吞 / R3 服务层内部提交 / R4 权限异常降级 500），
  R1 在范围内命中**恰好 7**，未登记即红。
- **`platform_executor` L173/L178 的不可修性已由 AST 取证钉死**：`job.set_job_result` 与
  `job.transition_job` **各自内部提交**，因此 D3 的「路由层前移审计」对这两个站点**无效** ——
  必须走服务层改造（`REPAIR-47A-24`）或补偿（`REPAIR-47A-25`）。
- **分类维持 D 类**：业务提交与外部副作用已发生、不可回滚，按 C 类失败关闭会制造假失败
  （客户端重试 + 模型重复计费 + 凭据已消费）。本文 §6 D4 的裁决不变。
- **D3 / D4 / D5 仍为 PENDING APPROVAL**，`REPAIR-47A-24` / `47A-25` / `47A-26` 维持
  **NEEDS_APPROVAL**；本轮未引入双写、补偿队列，未改人工确认机制，未开放 Phase 10.4。

### 8.2 证据补充（2026-12-07，REPAIR-47A-29；**不改变任何审批状态**）

- **D1 在服务层又落地 5 处，且真正同事务**：`backend/knowledge_traceability.py` 的
  `create`/`update`/`approve`/`reject`/`link` 五处，原形态是「业务 `db.commit()` 成功 →
  再 `record_audit`」。现改为 `db.flush()` 取数据库生成 ID → `record_audit(..., commit=False)`
  → 末尾单次 `db.commit()`。**关键点：必须显式传 `commit=False`。**
  `observability.py:185` 的 `record_audit(db, ..., commit: bool = True)` 默认**自己提交**
  （`commit=True` → `db.commit(); db.refresh(log)`），提交边界是入参 `db` 这个 Session 的
  全部待提交变更、无独立连接/Session/事务。仅把调用位置前移到 `db.commit()` 之前而保留默认
  `commit=True`，等于让助手先提交——**仍是两次提交，不构成 D1 修复**，§4 D2 的裁决正适用于此。
- **回滚语义已在 PostgreSQL 16.15 上取证**：一次性库 `r47a29`（模块级重建 schema、函数级
  `TRUNCATE ... RESTART IDENTITY CASCADE`），专项 **31/31 全绿（407.459s）**。
  独立 psycopg2 连接（非应用 Session）核对：`knowledge_traces=1(id=2)`、
  `audit_logs=1(action=knowledge_trace.create, entity_id=2)`。
  **`id=2` 是回滚真实发生的证据**：审计失败那次事务的业务行被回滚，但 sequence 不回退。
- **五处的生产可观测性边界（必须记住）**：这五个函数**当前无生产调用方**（全仓 `grep` 仅
  tests 调用）。因此本轮证明的是**服务层事务语义成立**，不能读成「5 个写端点已修好」，
  也不能据此下调 §2 的残余站点计数。
- **本 ADR 的 33 处残余站点计数不变**，§2/§3/§5/§6/§7 的分类与结论**均不改动**；
  `REPAIR-47A-24` / `47A-25` / `47A-26` 维持 **NEEDS_APPROVAL**。
- **守卫同时收紧了「助手自行提交」这一漏网形态**：`audit_guard.py` 新增
  R5 `self_committing_audit_entries` —— `record_audit`/`audit_write` 未传 `commit=False`
  且同函数另有 `db.commit()` 即命中。对 HEAD 原版 `knowledge_traceability.py` 实测
  **R1=5 / R5=5 / `scan_tree`=10**（命中 184/250/289/319/360，与历史定位逐一吻合），
  修复后 **0/0/0**。
- **一条被证据推翻的收紧，留在守卫 docstring 里**：曾把 R1 的 `commit=False` 豁免收紧为
  「仅当后续无提交时豁免」，随即被 47A-28 交叉验证判红——`routers/external_dispatch.py::submit:380`
  与 `retry:478` 是**合法两段式**（抢占先提交、业务与审计后由 `_commit_operation` 统一提交）。
  **AST 层无法区分「更早那句提交是抢占还是业务落库」**，故恢复原豁免；延迟提交的正确性
  改由 R5 反向把关（没传 `commit=False` 就一定被 R5 抓）。
- **计数口径必须分清（避免把 33 当成全仓余量）**：§2 的 52/19/33 是「**routers 内 `_audit()`**」
  口径。服务层直接调 `record_audit()` 的站点过去**不被任何扫描器识别**，故从未进入分母。
  47A-29 修掉的 `knowledge_traceability.py` 5 处即属此类。以扩面后的守卫
  （`AUDIT_ENTRY_NAMES = ("_audit", "record_audit")`）重跑全仓：**R1 = 33**，与 §2 的
  「余 33」逐一对应（`agent_confirmation` 4 / `platform_executor` 3 / `v11` 6 /
  `selection` 8 / `canonical` 4 / `pricing` 3 / `commercial` 3 / `sourcing` 1 / `biddoc` 1）。
  → **结论：服务层 `record_audit` 形态的已知缺口已清零；余量仍是 §2 那 33 处，不增不减。**
- **R5 顺带抓出 2 处 R1 结构性看不到的缺口，已登记待批（本轮未修）**：
  `routers/projects.py::create_opening_record` 与 `delete_opening_record` 都是
  `db.commit()` 之后调 `audit_write(...)`（工作树 L540→543、L576→579；
  `HEAD` 版 L388→392、L426→428，缺陷相同，行号差异来自该文件他会话未提交 WIP 的位移）。
  R1 认不出它们，因为 R1 的入口名刻意不含
  `audit_write`（详见下方「刻意不含」条）；R5 靠「助手自提交 + 同函数另有 `db.commit()`」
  这个签名抓到。**同一缺陷类，不在本轮授权范围内**，登记为新任务待批，不改 `projects.py`。

---

### 8.3 证据补充（2026-12-08，REPAIR-47A-30B；**不改变任何审批状态**）

- **R5 从「发现」变成「归零」，D1 在 routers 层又落地 2 处**：`backend/routers/projects.py` 的
  `create_opening_record` / `delete_opening_record` 原形态是「业务 `db.commit()` → `audit_write(...)`」，
  正是 47A-29 新增 R5 抓出的两处。现改为 `flush()`（create 取库生成 id，delete 无需）→
  `audit_write(..., commit=False)` → 末尾单次 `db.commit()`。**同样必须显式 `commit=False`**，
  理由与 §8.2 第一条完全一致（`audit_ops.py:42` 的 `commit` 默认 `True`）。
- **本轮修的形态与 §2 的 33 处不同，不能混算**：33 处是 **R1**（`_audit`/`record_audit` 在提交之后），
  本轮两处是 **R5**（入口未传 `commit=False` 且同函数另有 commit）。**R1 余量仍为 33，
  §2/§3/§5/§6/§7 的分类与结论均不改动**；`REPAIR-47A-24` / `47A-25` / `47A-26` 维持
  **NEEDS_APPROVAL**。
- **R5 归零的可核对读数**：`routers/projects.py` 修复前 R5 命中 `create:543` / `delete:579`，
  修复后 R1=0 / R5=0 / R2=0 / R3=0 / `scan_file`=0；`routers/` 全目录 112 处全部为既有台账内站点，
  无新增；`git diff --check` 退出码 0。
- **这一轮暴露出 R5 单独存在时「顺序对但归属错」仍可能通过**：仅消除两次提交，审计仍会把
  legacy `projects.id` 写进指向 canonical `biz_projects.id` 的外键。因此两函数同时引入
  `_audit_project_ref`：只查 `canonical_entity_links` 的显式桥接（**禁 ID 相等推断**，
  与 `canonical_bridge` 的 NO-ID-equality 红线一致），无桥接降级为 `project_id=None`，
  歧义/目标缺失/跨租户一律失败关闭。**事务正确性不等于归属正确性 —— 守卫只覆盖前者。**
- **回滚在双后端取证**：SQLite **19/19**（341.582s）与 PostgreSQL **16.15** 一次性库 `r47a30`
  **19/19**（432.668s），均 0 失败/0 错误/0 skip、exit 0；端到端脚本用独立连接读库，
  跨租户脏桥场景实测 **500 且记录/审计零残留**，终态孤儿引用 0、跨租户引用 0。
- **一处必须记住的夹具约束（会决定断言真假）**：`get_db` 的测试覆盖必须写成生成器
  （每请求一个 Session，`finally: close()`）。既有写法 `dependency_overrides[get_db] = lambda: shared_db`
  不执行 `close()`，失败请求里已 `flush` 的行会留在 Session，任何后续 `commit()` 就把它写进库，
  于是「审计失败 → 业务回滚」的断言会**假绿**。另 SQLite 侧必须显式 `PRAGMA foreign_keys=ON`
  （与 `database.py:55-61` 同口径），否则跨平面错写在本机根本不报错。

## 9. 审批门禁与后续

| 项 | 内容 | 状态 |
|---|---|---|
| `REPAIR-47A-24` | D3 三域服务层「只 flush、端点提交」改造 | **NEEDS_APPROVAL** |
| `REPAIR-47A-25` | D4 outbox / 外部副作用补偿机制 | **NEEDS_APPROVAL**（待登记） |
| `REPAIR-47A-26` | D5 v11 兼容层事务边界对齐 | **NEEDS_APPROVAL**（待登记） |

未经批准不得改动：`selection_service`、`quote_service`、`canonical_bridge`、
`canonical_cutover` 的提交时机；`platform_executor` / `external_dispatch` /
`agent_confirmation` 的派发语义；`v11.py` 的写路径。

---

## 10. 三条经验

1. **审计与业务是否同事务，取决于调用顺序，不取决于有没有 try/except。**
   `record_audit(commit=True)` 提交的是整个 Session；把它放在业务 `commit` 之后，
   就必然产生「业务在库、审计缺失、接口报错」的三重不一致。
2. **"服务层到底有没有 commit" 必须逐模块数，不能按命名推断。**
   `milestone_service` / `submission_service` / `inquiry_service` 是 0 处；
   `selection_service` 4 处、`quote_service` 10 处。同样叫 `*_service`，
   可修性完全相反 —— 这一条差异决定了 19 处能改、12 处不能改。
3. **验证必须换一条连接读库。**
   ORM 断言走的是应用自己的 Session，未提交事务与身份映射都可能让它"看起来正确"；
   用独立 psycopg2 连接读同一张表，才能证明数据真的落在 PostgreSQL 里。

---

## 11. 增补（REPAIR-47A-31，2026-12-09）：守卫识别范围的边界被实测推翻

原文 §8 记录的取舍是「`AUDIT_ENTRY_NAMES` 只含 `_audit` + `record_audit`，刻意不含
`audit_write`，以免 47A-23 交叉验证失配」。REPAIR-47A-31 的全仓普查证明这个取舍的代价被低估了：

| 事实 | 数据 |
|---|---|
| 实际审计入口 | **48 个**，覆盖 13 个不在名单内的名字 |
| 名单外调用点 | **132 / 322（41%）** |
| 属性形式调用 | **66 处**（`_write_audit` 22 处全为属性形式，此前 100% 不可见） |
| 自带提交的入口 | **36 个**，R5 只覆盖 2 个 |
| 空实现 | **2 处**（`_log_checkpoint_to_audit`、`AgentAuditCenter.record_event`） |

因此本轮采用**双轨**而不是直接改 `AUDIT_ENTRY_NAMES`：

- `AUDIT_ENTRY_NAMES` **保持两元素不变**，47A-23 的独立实现与交叉验证不受影响；
- 新增 `AUDIT_ENTRY_NAMES_EXTENDED` 与规则 R6/R7，只在新规则内使用；
- R6 额外要求「同文件内该助手确实自带提交」（`_module_entry_self_commits`），
  因此 `external_agent_gateway._write_audit`（只 add+flush）不会被误判。

**没有扩大任何 allowlist，也没有把既有台账条目重新解释为「已通过」。**
47A-23 的 26 条 `ALLOWED_POST_COMMIT_AUDIT` 仍然是欠条：理由写着「C 类，改法需评审」，
说明缺陷仍在。R6 的 10 条 C 类进入了新的登记表（`test_repair47a31_audit_coverage_matrix.py`
的 `R6_LEDGER`），并已拆出 `REPAIR-47A-33` 承担修复。
