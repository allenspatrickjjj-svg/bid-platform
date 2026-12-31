# ADR — 审计写入与业务事务一致性（REPAIR-47A-23）

- 状态：**ACCEPTED（D1 / D3 / D5 已落地；D4 部分落地（`biddoc.py::analyze`）；D4 其余站点仍 PENDING APPROVAL）** — 19 处（routers `_audit` 形态）
  已按 D1 落地；另 5 处（服务层 `record_audit` 形态，REPAIR-47A-29 补，见 §8.2）亦已按 D1 落地；
  **D3（REPAIR-47A-24）已批准并实施，见 §12**（31 个端点改写 + 17 处服务层 commit→flush，
  allowlist 由 25 条降至 6 条：biddoc 1 + v11 5）；**D4-biddoc（REPAIR-47A-25 第一批）已实施，见 §14**
  （allowlist 由 6 条降至 5 条，仅余 D5 v11 5 个函数）；**D5（REPAIR-47A-26）已批准并实施，见 §16**
  （allowlist 由 5 条降至 **0 条**，R1 余量归零）；D4 其余站点（agent_confirmation /
  platform_executor / external_dispatch）仍 **PENDING APPROVAL**
- 日期：2026-12-07（D3 实施记录：2026-12-31；D4-biddoc 实施记录：2026-12-31；D5 实施记录：2026-12-31）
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
| D3 | selection / pricing / canonical 三域（含 commercial / sourcing 一并裁决） | 服务层改为「只 flush、由端点提交」，审计与业务共享单次 commit | **ADOPTED**，已落地（§12） |
| D4 | 外部副作用站点 | 需独立审计事务（outbox / 补偿），非本次可安全处理 | **PARTIAL**：`biddoc.py::analyze` 已落地（§14，同库同 Session，无需 outbox）；agent_confirmation / platform_executor / external_dispatch 仍 **PENDING APPROVAL**（D） |
| D5 | `v11.py` 兼容层 | 修法不是纯位移（要插 `db.flush()` + 移 `db.refresh()`），须与 canonical 语义对齐后统一处理 | **ADOPTED**，已落地（§16） |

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

## 5. D3 — 三域服务层内部 commit（**ADOPTED**，已落地，见 §12）

> **2026-12-31 更新**：REPAIR-47A-24 获批后已按本节下方「需要的决策」的最保守方案实施 ——
> 服务层只 `flush`、端点单次提交；同时把留待 D3 一并裁决的 `commercial.py`（3 处）与
> `sourcing.py::add_to_selection`（1 处）完整纳入。以下为获批前的事实记录，保留不改。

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

## 6. D4 — 外部副作用站点（**PARTIAL**：biddoc 已落地，§14；其余仍 PENDING APPROVAL）

| 站点 | 外部副作用 | 为什么不能只位移审计 |
|---|---|---|
| `biddoc.py::analyze` | `docparse.extract_text` + `llm.chat_json` + RAG 检索 | 模型调用与文件解析**不在数据库事务内**；审计失败回滚数据库也撤不回已发生的模型计费与解析结果。重试必然重复调用模型 → **已落地（§14）：数据库侧同事务；外部调用残余如实登记** |
| `platform_executor.py::execute_dispatch_platform`（3 站点） | 外部执行器派发 | 派发一旦发出不可撤回；需要「派发前占位 / 派发后确认」的补偿状态机 |
| `agent_confirmation.py`（4 站点：`execute_confirmed` × 3、`consume_workflow_confirmation`） | 确认器单次消费语义 | 确认器是 fail-closed 安全边界，审计与确认消费必须原子；改提交时机需重新论证单次性 |
| `external_dispatch.py::submit` | 外部派发 | 同上，且该模块是全仓唯一转发 `commit` 参数的 `_audit` |

**需要的决策**：是否引入 outbox（审计事件先写本地表、由同一事务提交、异步投影到审计库）
或「派发前占位 + 派发后补偿」模式。这是新增基础设施，须单独立项。

> **2026-12-31 更新（REPAIR-47A-25 第一批，§14）**：`biddoc.py::analyze` 已落地。
> 它**不需要** outbox：本系统 `AuditLog` 与业务表同库同 Session，「审计事件先写本地表、由同一事务
> 提交」就是 `db.flush()` 取 id + `record_audit(commit=False)` + 末尾唯一一次 `db.commit()`；
> 外部调用（docparse / RAG / LLM）仍在事务外且不可回滚，这部分残余（重试会再次调用模型）
> 按原 D 类判断如实登记，不声称已消除。其余三站点（`platform_executor` ×3、`agent_confirmation` ×4、
> `external_dispatch::submit`）仍需 outbox / 派发前占位+补偿，维持 **PENDING APPROVAL**。

---

## 7. D5 — `v11.py` 兼容层（**DONE**：2026-12-31，§16；原 PENDING APPROVAL，E 类）

`v11.py::decide` 的实际序列是：

```
db.add(x); db.commit(); db.refresh(x)      # ← refresh 依赖 commit 已经发生
if suggestion_id: ... _audit(veto_ai_suggestion)   # 条件审计
_audit(decide)                                     # 必备审计
```

要让审计与业务同事务，必须插入 `db.flush()` 以取得 `x.id`，并把 `db.refresh(x)`
移到提交之后 —— 这是**三处改动**，不是一次位移；且 `v11` 是兼容层，
其语义必须与 canonical 对齐后才能定稿，否则两套入口的事务边界会不一致。

> **2026-12-31 更新（REPAIR-47A-26，§16）**：D5 已实施完成。`_audit` 助手新增并转发
> `commit` 形参；5 个写端点统一改为 `db.add(x); db.flush();` → `_audit(..., commit=False)`
> → 唯一一次 `db.commit(); db.refresh(x)`。`decide` 另把 `load_suggestion` 校验前移到写入之前
> （非法 `ai_suggestion_id` 返回 404 时不再留下已提交的 `BidDecision`），
> `veto_ai_suggestion`（条件）与 `decide` 两条审计共享同一次提交。
> `ALLOWED_POST_COMMIT_AUDIT` 由 5 条降至 **0 条**；R1 余量为 0。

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
| `REPAIR-47A-24` | D3 三域服务层「只 flush、端点提交」改造 | **DONE**（2026-12-31，§12） |
| `REPAIR-47A-25` | D4 outbox / 外部副作用补偿机制 | **PARTIAL**（2026-12-31，§14：`biddoc.py::analyze` 已落地；agent_confirmation 4 / platform_executor 3 / external_dispatch::submit 仍 **NEEDS_APPROVAL**） |
| `REPAIR-47A-26` | D5 v11 兼容层事务边界对齐 | **DONE**（2026-12-31，§16） |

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

---

## 12. 增补（REPAIR-47A-24，2026-12-31）：D3 落地 —— 服务层只 flush，端点单次提交

**授权**：用户明确批准 `REPAIR-47A-24`（D3）。实施同时把 ADR §5 登记「留到 D3 一并裁决」的
`commercial.py`（3 处）与 `sourcing.py::add_to_selection`（1 处）纳入（前者 `commercial_service`
0 处 commit、纯位移；后者 `selection_service.add_candidate` 本就只 flush，路由提交在端点内）。

**服务层改造（17 处 `db.commit()` → `db.flush()`）**：

| 模块 | 处数 | 函数 |
|---|---|---|
| `selection_service.py` | 4 | `submit_for_review` / `create_revision` / `confirm_version` / `link_quote_item_snapshot` |
| `quote_service.py` | 10 | `create_draft_version` / `edit_item` / `delete_item` / `calculate`(persist) / `bind_analysis` / `submit_for_review` / `review` / `lock_version` / `create_revision` / `create_snapshot` |
| `canonical_bridge.py` | 2 | `create_link` / `void_link` |
| `canonical_cutover.py` | 1 | `set_enabled` |

四处服务文件改造后全模块 `.commit()` 为 0；`commercial_service.py` 原本即为 0。
所有调用方已复核：路由层端点负责提交；`project_mapping.py` 原本即在调用后 `db.commit()`；
`analysis.py` / `bid_assembly.py` 调的是各自服务，不在本改造范围。

**路由层改造（35 个端点）**：

| 路由 | allowlist 站点（审计移入 `try`、先于提交） | 依赖服务提交的端点（新增审计 + 单次提交） |
|---|---|---|
| `selection.py` | 8：`ensure_selection` / `create_version` / `add_requirement` / `build_requirements` / `add_candidate` / `upsert_match` / `review_match` / `link_quote_snapshot` | 3：`submit` / `confirm` / `create_revision` |
| `pricing.py` | 3：`ensure_quote` / `add_item` / `choose_offer` | 10：`create_version` / `edit_item` / `delete_item` / `bind_analysis` / `calculate` / `submit` / `review` / `lock` / `create_revision` / `create_snapshot` |
| `canonical.py` | 4：`create_product` / `create_product_spec` / `create_task` / `create_inquiry`（`flush` 取 id → `_audit` → `db.commit()` → `refresh`） | 3：`create_link` / `void_link` / `set_cutover` |
| `commercial.py` | 3：`upsert_term` / `submit_term` / `approve_term` | — |
| `sourcing.py` | 1：`add_to_selection`（幂等分支无业务写入，移除多余 `db.commit()`） | — |

**守卫与台账**：`test_repair47a23_audit_transaction.py::ALLOWED_POST_COMMIT_AUDIT` 由 25 条降至
**6 条**（`biddoc.py::analyze` 属 D4，`v11.py` 5 个函数属 D5）；新增 `test_d3_routers_are_fixed`
参数化回归（selection / pricing / canonical / commercial / sourcing 必须 0 命中）。

**动态取证**（`backend/tests/test_repair47a24_audit_transaction_d3.py`，内存 SQLite、每请求一 Session）：
**18 passed** ——
- allowlist 形态 5 个端点（selection ensure / pricing ensure / canonical create_product /
  canonical cutover / commercial upsert）各验 3 场景：成功 1 业务 + 1 审计；审计失败 500 且
  业务 0 行、审计 0 行；重试后仍 1 行；
- 服务层 flush 路径 3 个端点：selection `submit` 审计失败后版本仍为 DRAFT、恢复后 REVIEWING
  且审计 1 条；pricing `create_version` 审计失败 QuoteVersion 0 行；sourcing bridge 审计失败时
  SelectionCandidate 与 `_canonical_for` 新建的 CanonicalProduct **一起回滚**为 0，恢复后各 1 行 + 审计 1 条。

**回归**：受影响路由/服务测试 20 个文件 **315 passed**；审计守卫家族 6 个文件 **194 passed**。

**残余**：R1 余量由 33 降至 **6**（全部为 D4/D5，待 47A-25 / 47A-26）。§2 的历史计数与 §5/§6/§7
的 D4/D5 裁决不改动。

## 13. 三条经验（D3 增补）

1. **服务层改了 flush，必须逐个复核调用方是否提交** —— 否则接口仍返回 200 但数据静默丢失。
   本次生产调用方仅路由端点与 `project_mapping.py`（已有 commit），其余同名函数属其它服务模块。
2. **跨实体单次提交要连「顺带写入」一起验收**：`sourcing` 桥接里 `_canonical_for` 也会 `db.add+flush`，
   审计失败时它必须与候选一起回滚；只断言候选表 0 行会漏掉孤儿 canonical 产品。
3. **AST 守卫是函数级的，幂等早退分支里的 `db.commit()` 也会被计入**：`sourcing` 的 `dup` 分支
   距离 `_audit` 文本更早，导致守卫继续报红；该分支并无待提交写入，移除提交后守卫与语义同时收敛。

## 14. 增补（REPAIR-47A-25 第一批，2026-12-31）：D4-biddoc 落地 —— 业务写入与审计同一次提交

**授权**：用户 2026-12-31 指示「继续 D4，先做 biddoc 1 处」——D4 四组站点中先落
`biddoc.py::analyze`；`agent_confirmation` / `platform_executor` / `external_dispatch`
不动，维持 `NEEDS_APPROVAL`。

**改动（`backend/routers/biddoc.py`）**：

| 位置 | 改前 | 改后 |
|---|---|---|
| `_audit` 助手 | 只转发 `audit_write(...)` 默认 `commit=True` | 新增 `commit: bool = True` 并转发 `audit_write(..., commit=commit)` |
| `analyze` 落库 | `db.add(doc); db.commit();` 后调 `_audit(...)`（第二次提交） | `db.add(doc); db.flush();` → `_audit(..., entity_id=doc.id, commit=False)` → 末尾唯一 `db.commit()` |
| 缺失 `legacy_tenant_id` | 落库提交后跳过审计并告警 | 语义不变：告警、不伪造租户、业务仍由末尾 `db.commit()` 提交 |

**为什么 biddoc 不需要 outbox**：本系统 `AuditLog` 与业务表在**同一个库、同一个 Session**。
outbox 的「审计事件先写本地表、由同一事务提交」在这里退化为
`db.flush()` 取 id + `record_audit(commit=False)` + 单次 `db.commit()`；
不存在第二个审计库或异步投影，因此无需新增表、无需新基础设施。

**不能消除的残余（如实登记，不声称已消除）**：外部调用（`extract_text` / RAG 检索 /
`generate_with_fallback`）发生在事务之外。审计写入或提交失败时，已发生的模型调用与
解析算力**无法撤回**；客户端重试会再次调用模型。本轮消除的是：
①「业务已落库但无审计」的孤儿 `BidDocument`；②审计失败返回 500 后重试产生的重复业务行。
一次请求只调用一次模型（无服务端自动重试）；重试的二次调用发生在新的请求里。

**守卫与台账**：`test_repair47a23_audit_transaction.py::ALLOWED_POST_COMMIT_AUDIT` 由 6 条降至
**5 条**（`biddoc.py::analyze` 移除，仅余 D5 `v11.py` 5 个函数）；新增 `test_biddoc_is_fixed`
回归守卫（`biddoc.py::` 必须 0 命中）。

**动态取证**（`backend/tests/test_repair47a25_audit_transaction_d4.py`，内存 SQLite、每请求一 Session，
与 47A-23/24 同故障注入纪律）：**4 passed** ——
- 成功（示例路径）：1 条 `BidDocument` + 1 条 `AuditLog`（`entity_type=bid_document`、
  `action=analyze`），审计 `entity_id == doc.id`、`tenant_id == 请求租户`、
  `user_id == 身份桥 principal`、`detail` 含 `engine=simulated`；
- 审计失败（`observability.record_audit` 注入异常）：HTTP 500、`BidDocument` 0 行、
  `AuditLog` 0 行；恢复后重试 → 200、恰好 1 行 + 1 条审计（无孤儿行、无重复行）；
- 大模型路径的残余：审计失败 500 时假 AI 服务被调用 1 次、库中 0 行；恢复后重试 200 时
  调用累计 **2 次**、库中 1 行 + 1 条审计（`engine=llm`）——测试钉住的是「0 行 + 重试 1 行」，
  不把「模型只调一次」写成通过条件；
- 缺失租户上下文：直接调用端点（绕过 `require_legacy_tenant`）→ 业务落库 1 行、审计 0 条。

**验证计数**（均真实运行）：
- D4 新测 + 47A-23 守卫同跑：**29 passed（35.10s）**；
- biddoc 相关 + 守卫家族 9 文件（`test_biddoc_example_parse` / `test_rag_augmentation` /
  `test_phase55_doc_autofill` / `47a28` / `47a29` / `47a31` / `47a32` / `47a34` / `phase42`）：
  **204 passed（103.64s）**；
- 守卫家族 6 文件（`47a23` / `47a28` / `47a29` / `47a31` / `47a32` / `phase42`）：
  **195 passed（105.22s）**（较 D3 时的 194 多出 `test_biddoc_is_fixed` 1 例）；
- CI Strict 同参（`-W error` + starlette/anyio/pytest 三条 ignore）跑 D4 新测：**4 passed（11.50s）**。

**影响面复核**：`biddoc.py` 内仅 `analyze` 一处 `_audit` 调用；`routers/bid_intel.py` 只 import
`require_write`；无其它生产模块调用 `biddoc._audit`。

**仍待批**：`agent_confirmation`（4 站点）/ `platform_executor`（3 站点）/
`external_dispatch::submit`（1 站点）——外部派发与确认器单次消费无法靠位移修复，
仍需 outbox / 派发前占位+补偿的状态机，维持 `REPAIR-47A-25` = **PARTIAL / NEEDS_APPROVAL**。

## 15. 三条经验（D4-biddoc 增补）

1. **D4 不等于「一律要建 outbox」**：审计与业务同库同 Session 时，outbox 的落点就是
   `flush` + `commit=False` + 单次 `commit`，无需新表；真正不可补偿的只是库外副作用。
   把「数据库侧可修」与「外部侧残余」分开写，既不夸大修复范围，也不假装残余不存在。
2. **带外部副作用的测试要诚实断言残余**：LLM 路径下审计失败后重试必然二次调用模型，
   测试应断言「失败时 0 行 → 重试后 1 行 1 审计」并显式记录调用次数为 2，
   而不是把「模型只调用一次」当作通过条件去伪造一个做不到的承诺。
3. **`_audit` 助手不转发 `commit` 时无法真正延迟提交**：biddoc 的 `_audit` 原本固定走
   `audit_write` 默认 `commit=True`，仅把调用挪到 `db.commit()` 之前等于仍由助手提前提交；
   本轮给它加 `commit` 形参并转发到 `audit_write`，末尾 `db.commit()` 才是唯一真实提交点。

## 16. 增补（REPAIR-47A-26，2026-12-31）：D5 落地 —— v11 兼容层五个写端点业务与审计同一次提交

**授权**：用户 2026-12-31 指示「继续 D5，先做 biddoc 1 处」。经核查 `biddoc.py::analyze`
已在 D4（`af74471`）落地、全仓已无 biddoc 相关审计违规站点，`ALLOWED_POST_COMMIT_AUDIT`
仅剩 D5 的 5 个 `v11.py` 函数；故本轮按 roadmap 执行 D5 = `v11.py` 5 站点的根治。

**改动（`backend/routers/v11.py`，5 个写端点 + `_audit` 助手）**：

| 端点 | 改前 | 改后 |
|---|---|---|
| `_audit` 助手 | 固定转发 `record_audit(...)` 默认 `commit=True` | 新增 `commit: bool = True` 并转发 `record_audit(..., commit=commit)` |
| `create_artifact` | `db.add(x); db.commit(); db.refresh(x);` 后 `_audit(...)` | `db.add(x); db.flush();` → `_audit(..., entity_id=x.id, commit=False)` → `db.commit(); db.refresh(x)` |
| `decide` | 先 `db.add/commit/refresh`，再 `load_suggestion`（404 时决策已落库），再按需 `_audit(veto_ai_suggestion)` 与 `_audit(decide)` | 先 `load_suggestion`（**404 前移到写入前**）并算 `veto` → `db.add(x); db.flush();` → `_audit(veto_ai_suggestion, commit=False)`（条件）+ `_audit(decide, commit=False)` → 单次 `db.commit(); db.refresh(x)` |
| `submit` | `commit` 后再 `_audit(action="submit")` | `flush` → `_audit(..., commit=False)` → 单次 `commit; refresh` |
| `result` | `commit` 后再 `_audit(action="result")` | 同上 |
| `create_quote_snapshot` | `commit` 后再 `_audit(action="create")` | 同上 |

**语义变化（修正，不是退化）**：`decide` 带非法 `ai_suggestion_id` 时，修复前会先
提交 `BidDecision` 再返回 404（调用方认为失败、库中却已有一条决策，重试还会叠加
`supersedes_id` 链）；修复后 404 发生在写入之前，`BidDecision` 0 行、审计 0 条。

**未改动**：`decision_suggestion` 与 `doc_autofill` 两处 `_audit(...)` 调用不传 `commit`
（走默认 `commit=True`，与其服务层内部提交语义保持原状，不在 D5 台账内）；
`decide` 的请求/响应结构、`ai_agreed` 字段、`serialize` 输出均不变。

**守卫与台账**：`test_repair47a23_audit_transaction.py::ALLOWED_POST_COMMIT_AUDIT` 由 5 条降至
**0 条**（`v11.py` 5 个函数全部移除）；新增 `test_v11_is_fixed` 回归守卫（`v11.py::` 必须 0 命中；
`_scan_sites()` 全量读数 = `{}`，R1 余量归零）。

**动态取证**（`backend/tests/test_repair47a26_audit_transaction_d5.py`，内存 SQLite、
每请求一 Session，故障注入纪律同 47A-23/24/25）：**10 passed** ——
- `create_artifact`：成功 1 条 `BidDocumentArtifact` + 1 条 `AuditLog`（`entity_type=bid_document_artifact`、
  `action=create`），`entity_id == 行 id`、`tenant_id == 请求租户`、`user_id == 身份桥 principal`、
  `detail` 含 `kind=technical`；审计失败 → 500、业务 0 行、审计 0 条；恢复重试 → 1 行 + 1 条审计；
- `decide`：成功 1 行 + 1 条 `action=decide` 审计；审计失败 → 500、`BidDecision` 0 行、审计 0 条，
  恢复重试 → 1 行 + 1 条审计；
- `decide` + 否决建议：`suggestion=bid` / 人工 `no_bid` → 响应 `ai_agreed=False`，审计恰为
  `["veto_ai_suggestion", "decide"]` 两条且 `entity_id` 同指该决策；veto 审计注入失败 → 500、
  决策 0 行、审计 0 条（两条审计与业务同一次提交，整体回滚）；恢复重试 → 1 行 + 2 条审计；
- `decide` + 不存在的 `ai_suggestion_id=999999` → 404、`BidDecision` 0 行、审计 0 条；
- `submit` / `result` / `create_quote_snapshot`（参数化，各用第二个租户隔离计数）：成功 1 行 + 1 审计
  （`detail` 分别含 `snapshot_no=1` / `result=won by=admin` / `product=服务器`）；审计失败 → 500、
  业务 0 行、审计 0 条；恢复重试 → 恰好 1 行 + 1 条审计（无重复）。

**验证计数**（均真实运行，CI Strict 同参：`-W error` + starlette/anyio/pytest 三条 ignore）：
- D5 新测：**10 passed（35.92s）**；
- `test_repair47a23_audit_transaction.py`（含 `test_v11_is_fixed`）：**26 passed（28.61s）**；
- 守卫家族 6 文件（`47a21` / `47a28` / `47a31` / `47a33` / `47a34` / `phase42`）：**137 passed（50.41s）**；
- v11 相关回归 6 文件（`phase40_governance` / `phase51_ai_decision_advice` / `phase54_veto_report` /
  `result_canonical_chain` / `result_chain_r2` / `phase55_doc_autofill`）：**115 passed（85.92s）**；
- 其余审计与相关功能回归 10 文件（`47a24` / `47a25` / `47a18` / `47a29` / `47a30` / `47a32` /
  `47a35` / `47a36` / `phase56_abolitions` / `phase57_inquiry_letters`）：**171 passed（202.79s）**。

**影响面复核**：`v11.py` 内 `_audit` 调用点共 7 处（5 个已修端点 + `decision_suggestion` +
`doc_autofill`）；其余写端点/只读端点未改动；全仓库内无其它模块 import `v11._audit`。

## 17. 三条经验（D5 增补）

1. **「先 commit 后校验」不只是事务问题，还会留下脏数据**：`decide` 的 `load_suggestion`
   在修复前位于 `db.commit()` 之后，404 时库里已经多了一条 `BidDecision`；同事务改造时
   必须把「纯校验」前移到写入之前，否则回滚范围把已提交的行也排除在外。
2. **条件审计与必备审计要一起验收**：`decide` 的 `veto_ai_suggestion` 是条件分支，
   只测「两条审计都存在」不够；还要在第一条审计写失败时证明决策与两条审计**全部回滚**
   （注入点选在 `record_audit` 上，覆盖首次调用）。
3. **兼容层的独立函数要单独守卫**：`v11.py` 无服务层、router 直写 ORM，D3 的
   「服务层只 flush」模式不适用；其修复仍是 `flush + commit=False + 单次 commit` 的
   路由内形态，必须单独加 `test_v11_is_fixed` 防止回退，不能只靠 allowlist 归零。
