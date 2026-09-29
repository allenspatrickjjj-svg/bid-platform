# TASK-AI-CORE-006B-R1C — Bid Commander 精确 13 命令契约恢复
## Exact 13-Command Contract Restoration（受控重建第二步：仅契约，不实现）

### 元信息（Metadata）

- ROLE = ACTIVE_WRITER
- MODE = CONTRACT RESTORATION / SPEC ONLY（仅契约恢复，不实现任何代码）
- CANONICAL REPOSITORY = D:\bid-platform\bid-platform
- CANONICAL BASELINE = ca076317f5cc9f2e2d633fb494ad540c97289401
- BASELINE SUBJECT = docs(commander): restore Bid Commander architecture spec (TASK-AI-CORE-006A-R)
- BRANCH = master
- VERSION = 1.1.0（保持不变，不 bump）
- V1.2.0 RC = FROZEN（冻结，不接受，不推进发布）
- REFERENCE SPEC = docs/architecture/TASK-AI-CORE-006A-R-SPEC.md（SEALED，本任务不修改）

---

## 0. Architecture Controller Decision（架构控制者裁决）

- TASK-AI-CORE-006B-R1 = AUDIT COMPLETE（审计完成）。
- 006B-R1 从现有业务权威重建的 **NEW 13-command registry = NOT ACCEPTED / NOT FROZEN**。
- 理由：丢失的 Git/源码 **不授权** 对已冻结架构决策的重新设计。Architecture Controller 在 bid-platform 受控重建（丢失开发线审计之后）**采用并冻结**了精确 13 命令契约。
- **溯源更正（PROVENANCE）**：该精确 13 命令契约由 Architecture Controller 在 bid-platform 受控重建期间**采用并冻结**，对当前实现具有权威性；但**不构成**其曾作为 bid-platform Git 历史（源码/提交）存在的证据。历史上关联的另一开发上下文（`D:\AI-Platform\projects\ai-platform`）的 006B 实现**不得**被表述为 bid-platform Git 的先前历史。
- 因此：恢复（Controller 采用并冻结的）精确命令 ID，006B-R1 候选 ID 仅作为 **source capabilities / projection inputs / execution-owner mappings / navigation targets**，而 **不是** 替换命令 ID。

---

## 1. Exact 13 Command IDs — FROZEN（精确 13 命令 ID — 已冻结）

COMMAND COUNT = EXACTLY 13

| # | COMMAND_ID | 类别 |
|---|------------|------|
| CMD-01 | `commander.situation.inspect.v1` | SITUATION |
| CMD-02 | `commander.attention.list.v1` | ATTENTION |
| CMD-03 | `commander.next-actions.plan.v1` | NEXT-ACTION |
| CMD-04 | `advisory.reanalyze.v1` | ADVISORY |
| CMD-05 | `advisory.human-review.request.v1` | ADVISORY |
| CMD-06 | `inquiry.candidate.materialize.request.v1` | ORCHESTRATION |
| CMD-07 | `automated-bid.observe.v1` | ORCHESTRATION |
| CMD-08 | `automated-bid.retry.request.v1` | ORCHESTRATION |
| CMD-09 | `workflow.observe.v1` | ORCHESTRATION |
| CMD-10 | `reminder.create.request.v1` | ORCHESTRATION |
| CMD-11 | `external-execution.prepare.v1` | ORCHESTRATION |
| CMD-12 | `proposal.external-result-apply.request.v1` | ORCHESTRATION |
| CMD-13 | `commercial.external-result-apply.request.v1` | ORCHESTRATION |

**冻结约束**：
- 不得重命名（rename）、替换（replace）、重排序（reorder）。
- 不得扩展到 14 个（expand to 14）。
- 不得减到 13 以下（reduce below 13）。

**006B-R1 候选 ID（NOT canonical command IDs，仅作能力/映射输入）**：
`project.inspect_dashboard` / `tender_analysis.inspect` / `scoring.inspect_weighted` / `strategy.inspect_swot` / `ai_execution.inspect_list` / `selection.open_workspace` / `pricing.open_workspace` / `bid_assembly.open_workspace` / `pricing.calculate_quote` / `bid_assembly.validate_package` / `analysis.suggest` / `scoring.coverage_check` / `strategy.optimize`

这些是有用的能力发现（useful capability findings），但它们 **不是** canonical Commander 命令 ID；它们可成为：source capabilities / projection inputs / execution-owner mappings / navigation targets，但不得作为替换命令 ID。

---

## 2. Commander Semantic Model（语义模型）

在已封存的 **非权威（NON-AUTHORITATIVE）** Commander 架构下恢复精确 13 命令：

Commander **是（IS）**：
- Situation（态势）
- Attention（关注）
- Next Action Planning（下一步动作规划）
- Advisory（建议）
- Orchestration（编排）

Commander **不是（NOT）**：
- 第二个领域权威（second domain authority）
- 第二个工作流引擎（second workflow engine）
- 第二个运行时（second runtime）
- 第二个 AI 权威（second AI authority）
- 第二个 Human Accept 权威（second Human Accept authority）

---

## 3–15. Per-Command Semantic Contract（逐命令语义契约）

### CMD-01 — commander.situation.inspect.v1（SITUATION）
- 目的：构建/读取项目作用域 Commander Situation。
- Situation 必须派生自现有权威（existing authorities）。
- 维度（Situation dimensions，含可用的 canonical source）：
  - project state → `Project`（backend/models.py:192）
  - tender analysis → `Tender` + Structured Tender Analysis（Phase 33）
  - scoring → ScoreCard / ScoreItem
  - strategy → TenderStrategy / TenderStrategyVersion
  - selection → Product Selection（Phase 35）
  - pricing → CostQuote / Quote（Phase 34）
  - bid assembly → BidDocument / SchemeModule
  - AI/external execution → AIJob / ExternalDispatch / ExternalExecutionAttempt
  - workflow state → workflow authority（backend/workflow_runtime.py + routers/workflow.py）
  - **deadlines** → `Project.deadline`（models.py:201）+ `Tender.bid_deadline`（models.py:731）【SITUATION DIMENSION / READ-MODEL INPUT，非命令】
  - **milestones** → `BidTask`（models.py:273，含 deadline/status；经 `Project.tasks` 关系 models.py:215）【SITUATION DIMENSION / READ-MODEL INPUT，非命令】
  - results / relevant readiness signals → BidResult / Risk 等
- 重要：Deadlines / Milestones 是 **Situation 维度 / 读模型输入**，不是额外 Commander 命令。
- 源不可用/降级必须保持 **UNKNOWN / DEGRADED**，绝不得转换为 0 / complete / ready / safe / no-risk。

### CMD-02 — commander.attention.list.v1（ATTENTION）
- 目的：从 Situation 与现有权威状态派生项目作用域 attention 项。
- Attention 是 **派生（derived）/ 源关联（source-linked）/ 非权威（non-authoritative）**。
- 每个 attention 项必须保留：`source` / `reason` / `availability` / `severity/priority`（若支持）/ `related next-action reference`。
- 无假风险（No fake risk）；无假就绪（No fake readiness）。

### CMD-03 — commander.next-actions.plan.v1（NEXT-ACTION）
- 目的：从 Situation / Attention / RBAC / tenant·project scope / source availability / 现有业务生命周期推导 permitted next actions。
- 它 **不得执行** 最终人工权威动作。
- 输出是 action plan / projection（动作计划/投影）。
- 现有权威工作区/动作可作为 targets 被引用（navigate / reference），但不得复制其 mutation。

### CMD-04 — advisory.reanalyze.v1（ADVISORY）
- 目的：使用现有 AI 执行架构请求受治理的 AI 辅助重分析/建议。
- **不得** 创建 Commander AI 执行权威。
- 复用现有：Business AI（backend/routers/business_ai.py + backend/ai_task_registry.py）/ AI Gateway / Model Router / Provider·Model adapters，或现有受治理外部执行（task 契约允许处）。
- AI 结果保持 advisory（建议性）。

### CMD-05 — advisory.human-review.request.v1（ADVISORY）
- 目的：通过现有人工评审权威请求/路由案例到 human review。
- 此命令 **不得**：perform Human Accept / auto approve / auto confirm / auto lock / auto freeze。
- 仅经现有权威请求/路由 human review（review.accept 权限域；routing 见 backend/routers/jobs.py、workspace.py、backend/result_pipeline.py）。

### CMD-06 — inquiry.candidate.materialize.request.v1（ORCHESTRATION）
- 目的：通过现有 inquiry/business 权威请求 materialize 一个 inquiry candidate。
- **不得** 创建第二个 inquiry 权威。
- 源审计（read-only）：canonical 基线 **存在** Inquiry 权威 —— `models.Inquiry`（models.py:286，字段 source/question/understanding/suggested/status）+ `routers/canonical.py:create_inquiry`（`inquiry.write` 权限，rbac.py SYSTEM_PERMISSIONS）。
- 但 **缺失** "candidate materialize" 子能力（无 `InquiryCandidate` 实体 / materialize 流程；006B-R1 全局检索无匹配）。
- 因此：command **保持已注册但 AVAILABLE = FALSE**，REASON = SOURCE_CAPABILITY_UNAVAILABLE。Fail closed。不发明持久化。

### CMD-07 — automated-bid.observe.v1（ORCHESTRATION）
- 目的：观察现有 automated-bid / execution 状态。
- READ / OBSERVE only。
- 源审计（read-only）：canonical 基线 **无** automated-bid 运行时（全局检索 `automated[-_]?bid` 仅命中 mcp_transport.py 的 JSON-RPC `notifications/`，与业务无关）。
- 因此：若无当前执行 owner，返回 **unavailable / degraded contract state**。不捏造执行状态。
- EXECUTION_OWNER = NONE；AVAILABLE = NO。

### CMD-08 — automated-bid.retry.request.v1（ORCHESTRATION）
- 目的：仅经 **现有受治理执行 owner** 请求 retry。
- 它 **不是** 创建第二个 retry 引擎的许可。
- 源审计：同上，canonical 源 **无** safe retry owner（automated-bid 不存在）。
- 因此：command 必须 **REGISTERED BUT UNAVAILABLE**，带 fail-closed 理由。无假 retry。
- EXECUTION_OWNER = NONE；AVAILABLE = NO。

### CMD-09 — workflow.observe.v1（ORCHESTRATION）
- 目的：观察现有 workflow / 项目生命周期状态。
- READ / OBSERVE。
- 源审计：存在 workflow 权威 —— `backend/workflow_runtime.py` + `backend/routers/workflow.py`（GET `/catalog`、GET `/templates`、POST `/templates/{id}/instantiate` 等；另有 `/confirmations/prepare`、`/confirmations/execute` 写面）。
- 无新工作流引擎；无工作流 mutation 权威（Commander 仅 observe）。
- EXECUTION_OWNER = workflow authority（backend/workflow_runtime.py + routers/workflow.py GET 端点）。AVAILABLE = YES（READ/OBSERVE）。SIDE_EFFECT = NONE。

### CMD-10 — reminder.create.request.v1（ORCHESTRATION）
- 目的：经现有 reminder/notification 权威（若存在）请求创建提醒。
- 重要：**不得在 006B-R 中创建 reminder 基础设施**。
- 源审计：canonical 基线 **无** reminder/notification 权威（全局检索 `reminder` 零命中；`notification` 仅命中 mcp_transport.py 的 JSON-RPC 通知，无关）。
- 因此：command 保留在精确注册表中但 **AVAILABLE = FALSE**，EXECUTION_OWNER = NONE，FAIL_CLOSED_REASON = REMINDER_CAPABILITY_NOT_AVAILABLE。
- 这保护了冻结契约，且不发明基础设施。

### CMD-11 — external-execution.prepare.v1（ORCHESTRATION）
- 目的：使用现有受治理外部执行准备执行：
  - `AITaskPackage`（backend/task_package.py）
  - `ExternalDispatch`（backend/routers/external_dispatch.py）
  - MCP
  - WorkBuddy
  - `ExternalExecutionAttempt`（backend/models.py）
- 此命令 **不得**：
  - 直接 dispatch 到 WorkBuddy
  - 从 WorkBuddy 访问 DB
  - 绕过 task scope
  - 绕过 ExternalDispatch 权威
- 源审计：存在 ExternalDispatch 权威 —— `backend/routers/external_dispatch.py`（POST `""` create_dispatch 控制面、GET `""` list_dispatches、claim/heartbeat/submit/process/deposit-knowledge/retry；数据面仅经 MCP authenticated executor）+ `backend/task_package.py`。
- Preparation != final result（准备 ≠ 最终结果）。EXECUTION_OWNER = ExternalDispatch 控制面（create_dispatch）。AVAILABLE = YES（复用现有 create_dispatch，不新建权威）。

### CMD-12 — proposal.external-result-apply.request.v1（ORCHESTRATION）
- 目的：通过现有 review/human 权威，请求将外部结果应用到 proposal/solution 流。
- REQUEST only。
- 它 **不得** 直接：make result final / Human Accept / write formal final content / deposit knowledge。
- 现有 review/simulation/human 权威保持强制。
- 源审计：Proposal/Solution 权威 = `models.Solution`（models.py:1053）+ `solution.write` 权限；结果应用须经 `review.accept` 权威（backend/result_pipeline.py 等）。
- EXECUTION_OWNER = Solution 权威（models.Solution）+ routes to review.accept。AVAILABLE = YES（REQUEST only）。

### CMD-13 — commercial.external-result-apply.request.v1（ORCHESTRATION）
- 目的：通过现有 business/review/human 权威，请求将外部结果应用到 commercial/pricing 流。
- REQUEST only。
- 它 **不得** 绕过：pricing 权威 / quote lock / review / human confirmation。
- 源审计：Commercial/Pricing 权威 = `backend/routers/pricing.py` + `quote.write` / `quote.review` / `quote.lock` 权限（Phase 34）。
- EXECUTION_OWNER = Pricing 权威（routers/pricing.py）+ routes to quote.review / quote.lock。AVAILABLE = YES（REQUEST only）。

---

## 16. Human Authority — FROZEN（人工权威 — 已冻结）

Architecture Controller 接受：human-authority 操作 **不是** 自动的 Commander 受治理动作。

Commander **不得** 自动执行：
`analysis.confirm` / `selection.confirm` / `strategy.approve` / `quote.lock` / `bid_assembly.freeze` / `review.accept` / `knowledge.deposit`

Commander **可以**：plan（规划）/ recommend（建议）/ request review（请求评审）/ navigate·reference existing authority（导航/引用现有权威）。

最终权威保留在现有服务端业务流（existing server-side business flow）。

---

## 17. solution.generate_section Decision（决策）

Architecture Controller 决策：**不**将 `solution.generate_section` 加入精确 13 命令 Commander V1 注册表。

理由：它具有 formal-target / Human Accept 含义，属于现有受治理 solution AI 流。Commander 后续可 recommend / navigate / request 该现有能力，但它 **不是** CMD-01..CMD-13 中任一的替换。

COMMAND COUNT 保持 = 13。

---

## 18. Deadlines / Milestones Correction（截止时间/里程碑 纠正）

006B-R1 未显式审计 Deadlines / Milestones。本契约补正（read-only 审计 canonical 源）：

- **DEADLINE SOURCE** =
  - `Project.deadline`（backend/models.py:201，投标截止时间）
  - `Tender.bid_deadline`（backend/models.py:731，投标截止时间；另 `open_time`）
  - 二者均为现有权威上的字段（field），无独立 Deadline 表/服务。
- **MILESTONE SOURCE** =
  - `BidTask`（backend/models.py:273，项目作用域任务/里程碑实体，含 `deadline` 与 `status`：未开始/进行中/已完成；经 `Project.tasks` 关系 models.py:215 访问）。
  - 无独立 Milestone 表/服务。

二者均为 **Situation 维度（Situation dimensions）**，**不增加命令计数**。
若不可用：Situation 标记其为 DEGRADED / UNAVAILABLE。不创建表或迁移。

---

## 19. Current Capability Mapping（当前能力映射）

> 映射基于 ca076317 基线 read-only 审计。EXECUTION_OWNER = 实际现有服务/模块 / NONE。
> 不为了凑齐 13 个 AVAILABLE 而捏造执行 owner。冻结命令在现有基线上可合法地 unavailable。

| CMD | EXECUTION_OWNER（实际现有） | SOURCE_CAPABILITIES | AVAILABLE | PERMISSION（catalog 实名校验） | PROJECT_SCOPE | TENANT_SCOPE | SIDE_EFFECT | HUMAN_GATE | FAIL_CLOSED |
|-----|----------------------------|--------------------|-----------|-------------------------------|---------------|--------------|-------------|------------|-------------|
| 01 | Commander 应用读模型（006B-R 实现，投影现有权威） | Project/Tender/Scoring/Strategy/Selection/Pricing/BidAssembly/AIExec/Workflow | YES | `project.read` | YES | YES | NONE | — | 源不可用→DEGRADED |
| 02 | Commander 应用投影（006B-R） | 由 Situation 派生 | YES | `project.read` | YES | YES | NONE | — | 派生，无假风险 |
| 03 | Commander 应用投影（006B-R） | 由 Situation/Attention/RBAC 派生 | YES | `project.read` | YES | YES | NONE（仅规划） | 引用现有权威 | 不执行最终权威 |
| 04 | Business AI 权威（routers/business_ai.py + ai_task_registry.py） | AI Gateway / Model Router / adapters | YES | `analysis.read`（上下文读）+ 受治理 advisory 执行 | YES | YES | REQUEST_ONLY（经 business_ai） | AI 结果 advisory | 复用现有 AI 权威 |
| 05 | 现有 human review 权威（jobs.py / workspace.py / result_pipeline.py，权限域 `review.accept`） | review.accept 路由 | YES | `project.read`（Commander 作用域）+ routes to `review.accept` | YES | YES | REQUEST_ONLY | `review.accept`（须人工） | 不 auto-accept |
| 06 | 现有 Inquiry 权威（models.Inquiry + routers/canonical.py:create_inquiry） | `inquiry.write` 权限；**缺 candidate-materialize 子能力** | FALSE（PARTIAL） | `inquiry.write`（存在） | YES | YES | NONE（不可用） | — | SOURCE_CAPABILITY_UNAVAILABLE |
| 07 | NONE（无 automated-bid 运行时） | — | NO | NONE | — | — | NONE | — | 返回 UNAVAILABLE/DEGRADED |
| 08 | NONE（无 safe retry owner） | — | NO | NONE | — | — | NONE | — | REGISTERED BUT UNAVAILABLE |
| 09 | workflow 权威（workflow_runtime.py + routers/workflow.py GET） | `/catalog` `/templates` 等 | YES | `project.read`（项目作用域；workflow 无专属权限） | YES | YES | NONE（仅 observe） | — | 仅读，无 mutation |
| 10 | NONE（无 reminder 权威） | — | FALSE | NONE | — | — | NONE | — | REMINDER_CAPABILITY_NOT_AVAILABLE |
| 11 | ExternalDispatch 控制面（routers/external_dispatch.py create_dispatch + task_package.py） | AITaskPackage / ExternalDispatch / MCP / WorkBuddy / ExternalExecutionAttempt | YES | `project.read`（作用域）+ ExternalDispatch 控制面（无专属权限） | YES | YES | REQUEST_ONLY（prepare，非最终） | 经 ExternalDispatch | 不绕过 ExternalDispatch |
| 12 | Solution 权威（models.Solution）+ routes to `review.accept` | `solution.write` + review.accept | YES | `solution.write` + routes to `review.accept` | YES | YES | REQUEST_ONLY | `review.accept`（须人工） | 不 Human Accept |
| 13 | Pricing 权威（routers/pricing.py）+ routes to `quote.review`/`quote.lock` | `quote.write` + quote.review/lock | YES | `quote.write` + routes to `quote.review`/`quote.lock` | YES | YES | REQUEST_ONLY | `quote.lock`/`review`（须人工） | 不绕过 quote lock |

**AVAILABLE 汇总**：
- AVAILABLE = YES（9）：CMD-01, 02, 03, 04, 05, 09, 11, 12, 13
- PARTIAL / 能力缺（1）：CMD-06（Inquiry 权威存在；candidate-materialize 子能力缺失 → 契约上 AVAILABLE=FALSE）
- UNAVAILABLE = NO（3）：CMD-07, 08, 10

---

## 20. Permission Catalog Verification（权限目录校验）

006B-R1 提议的权限名：`project.read` / `tender.read` / `analysis.read` / `selection.read` / `quote.read` / `quote.write` / `bid_assembly.read` / `bid_assembly.review`。

对照 `backend/rbac.py` 的 `SYSTEM_PERMISSIONS` 实际目录逐条校验（**全部存在**）：

- `project.read` ✅（查看项目）
- `tender.read` ✅（查看招标文件）
- `analysis.read` ✅（查看结构化招标分析）
- `selection.read` ✅（查看选型工作区）
- `quote.read` ✅（查看报价版本/分项）
- `quote.write` ✅（建版本、算价、提交评审等）
- `bid_assembly.read` ✅（查看投标文件组装工作区）
- `bid_assembly.review` ✅（复核投标文件包）

附加相关已存在权限（本契约引用）：`inquiry.write` ✅、`solution.write` ✅、`review.accept` ✅、`quote.review` ✅、`quote.lock` ✅。

**PERMISSION CATALOG VERIFIED = YES**。
**PERMISSION GAPS = NONE**（无需要但缺失的权限；不发明缺失权限）。
若实现时某命令需要但权限不存在：STOP with ARCHITECTURE DECISION REQUIRED（本基线无需）。

---

## 21. Weak Router Security Decision（弱路由安全决策）

006B-R1 在以下处发现弱授权面（weak authorization surfaces）：
- `backend/routers/projects.py`（`/api/projects/{id}/dashboard` 仅 `Depends(get_db)`，无 RBAC 强制）
- `backend/routers/scorestrategy.py`（评分/策略路由仅 `Depends(get_db)` + tenant_id query，无 RBAC 强制）

Architecture Controller 决策：**此发现有效（VALID）**。

但：Commander **不得** 将这些弱路由当作可信授权边界（trusted authorization boundaries）。

- 006B-R 应用服务必须接受 **服务端解析的 actor/tenant/project 上下文**，并 fail closed。
- 006C-R 公开端点必须 **独立强制**：authentication / Identity Bridge / RBAC / tenant scope / project scope。
- **不得信任客户端 tenant_id**（Do NOT trust client tenant_id）。
- **不得内部调用未认证 HTTP 路由** 并假定其已授权。
- 可复用的领域/服务函数 → 复用之；仅 router-local 逻辑处 → 006B-R2 可抽取/复用非权威查询逻辑（不创建新业务权威）。

---

## 22. Security Debt Record（安全债务记录）

**SECURITY DEBT** = 既有 `projects.py` / `scorestrategy.py` 弱授权面。

- 性质：PRE-EXISTING（既有）/ NOT CREATED BY COMMANDER（非 Commander 创建）/ RELEASE-BLOCKING BEFORE V1.2.0 RC ACCEPTANCE（V1.2.0 RC 接受前发布阻塞）。
- 本任务 **不修复** 这些路由。
- 不静默声称 Commander 级授权修复了原始路由。
- 单独的 **security correction task** 将在最终 V1.2.0 RC 之前发出。

---

## 23. Contract File（契约文件）

本文件 = `docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md`，包含：
- baseline（ca076317）
- 对封存 006A-R 的引用
- 精确 CMD-01..CMD-13 ID
- 每个命令的语义契约
- 当前 execution-owner 映射
- 每命令可用性
- 每命令权限
- fail-closed 行为
- Situation 维度
- Deadline / Milestone 映射
- Attention 派生边界
- Next Action 规划边界
- AI / 外部执行复用
- 人工权威边界
- solution.generate_section 排除
- 弱路由安全债务
- 零表/零迁移规则
- 006C-R 映射

**不修改** 封存的 `docs/architecture/TASK-AI-CORE-006A-R-SPEC.md`。

---

## 24. 006C-R Mapping（006C-R 映射）

保留精确公开 API 族（exactly 3）：

```
GET  /projects/{project_id}/bid-commander/situation
GET  /projects/{project_id}/bid-commander/actions
POST /projects/{project_id}/bid-commander/advisory-runs
```

- API COUNT = 3。无第四个端点。
- 映射：
  - `situation` → CMD-01（`commander.situation.inspect.v1`）+ 源维度（含 Deadline/Milestone 维度）
  - `actions` → CMD-02（`commander.attention.list.v1`）+ CMD-03（`commander.next-actions.plan.v1`）+ permitted registered actions
  - `advisory-runs` → 仅契约下**实际**需要受治理 advisory / 外部执行的命令流（CMD-04 advisory.reanalyze；CMD-11 external-execution.prepare 经现有 ExternalDispatch；CMD-12/13 的 REQUEST-only 外部结果应用）。
- **不得暴露** `POST /commands/{id}/execute` 或通用任意命令执行（no generic arbitrary command execution）。

---

## 25. Database / Authority（数据库 / 权威）

- NEW TABLES = 0
- MIGRATIONS = 0
- NEW AI AUTHORITY = 0
- NEW WORKFLOW ENGINE = 0
- NEW REMINDER INFRASTRUCTURE = 0
- NEW EXTERNAL EXECUTION AUTHORITY = 0

若实现确实要求上述任一：STOP with **ARCHITECTURE DECISION REQUIRED**。

---

## 26. DEP-001

DEP-001 保持：**CANCELLED FOR CURRENT BASELINE**。不添加 greenlet。

---

## 27. Validation（校验）

- 恰好 13 个命令 ID ✅
- 无重复 ID ✅
- 无重命名 ID ✅
- CMD 顺序 01..13 精确 ✅
- Deadline / Milestone 维度显式存在 ✅
- solution.generate_section 不在注册表 ✅
- 3 个精确 006C API 操作 ✅
- 零新表 / 零迁移 / 零新权威 ✅
- 权限名对照实际源校验 ✅（PERMISSION GAPS = NONE）
- `git diff --check` = 0（提交前校验）✅

---

## 28. Governance Update（治理更新）

最小受控治理更新（本任务允许）：
- `docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md`（新建）
- 仅最低必要的：`WORK_HANDOFF.md` / `docs/roadmap.md` / `docs/PROJECT_STATUS.md` / `PROJECT_CONTEXT.md`（追加一小节）

记录：
- 006A-R = SEALED
- 006B-R1 = AUDIT COMPLETE / PROPOSED NEW REGISTRY NOT FROZEN
- 006B-R1C = EXACT HISTORICAL CONTRACT RESTORATION
- next = 006B-R2 IMPLEMENTATION（仅 Architecture Controller 接受之后）
- RC = FROZEN

---

## 29. Protected Artifacts（受保护工件）

不 stage / 修改 / 删除：
- `docs/V1.2.0-RC-REPORT.md`
- `rc-head.tar`

不修改：`D:\bid-platform\.workbuddy\memory\2026-09-28.md`

---

## 30. Commit（提交）

若契约校验通过：
- 仅 stage 受权受控 tracked 文件（**不使用** `git add -A`）。
- 独立提交：`docs(commander): restore exact 13-command contract`
- 不 amend；不 push。

---

## 31. Hard Stop（硬停止）

提交恢复后的契约后：**STOP**。

- 不实现 006B-R2。
- 不创建 006C API。
- 不修改弱 legacy 路由。
- 不启动前端。
- 不启动 RC。
- 等待 Architecture Controller 接受。

---

## DEP-001 / VERSION / RC

- DEP-001 = CANCELLED（当前基线）
- VERSION = 1.1.0（不变）
- RC = FROZEN
- PUSH = DEFERRED
- PRODUCTION = NOT AUTHORIZED
- NEXT = ARCHITECTURE CONTROLLER 006B-R1C ACCEPTANCE → THEN 006B-R2 IMPLEMENTATION
