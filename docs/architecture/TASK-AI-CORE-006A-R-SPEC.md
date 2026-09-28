# TASK-AI-CORE-006A-R — Bid Commander 架构规范恢复
## Architecture Spec Restoration（受控重建第一步：仅规范，不实现）

### 元信息（Metadata）

- ROLE = ACTIVE_WRITER
- MODE = SPEC RESTORATION ONLY（仅规范恢复，不实现任何代码）
- CANONICAL REPOSITORY = D:\bid-platform\bid-platform
- CANONICAL BASELINE = 85d42d4f68a7636ea775832cb7c80079644d654f
- BASELINE SUBJECT = fix(phase37.3): correct stale Business AI launch test contract (CASE B + CASE E)
- BRANCH = master
- VERSION = 1.1.0（保持不变，不 bump）
- V1.2.0 RC = FROZEN（冻结，不接受，不推进发布）

---

## 1. Purpose（目的）

本规范恢复 Bid Commander（投标指挥官）的架构契约。

Bid Commander 是一个**非权威的（NON-AUTHORITATIVE）**应用层，职责为：

- ORCHESTRATION（编排）
- SITUATION（态势）
- ATTENTION（关注）
- NEXT-ACTION（下一步动作）
- ADVISORY（建议）

它读取并编排现有的业务权威（existing business authorities），但**不拥有其真相**（does not own their truth）。

本规范仅做架构规范恢复（spec restoration），冻结后续 006B-R / 006C-R / 006D-R / 006E-R 的边界。

本规范不实现任何代码、不创建任何数据库表、不创建任何迁移、不创建任何新 AI 权威。

---

## 2. Lost-line reconstruction context（丢失开发线恢复背景）

经 STEP 0（Git 开发线真相恢复）与 STEP 1（本地源码恢复与工件发现）审计确认：

- 006D 曾报告的 commit `dd0232f1...` → NOT FOUND（当前仓库无有效证据）
- DEP-001 曾报告的 commit `a89151dd...` → NOT FOUND（当前仓库无有效证据）
- 006E → NOT PRESENT IN CANONICAL GIT HISTORY（当前仓库 Git 历史中不存在）
- 本地源码恢复（D:\bid-platform、WorkBuddy 工作区、Git worktrees）→ SOURCE NOT FOUND
- 曾被引用的 006E commit `59cc8e4`（feat(web): add automated bid command center home + intake/analysis）→ NOT current Git truth（不可作为实现假设）

因此历史实现产物不可信、不可当作代码证据。本规范是**受控重建（controlled reconstruction）**的起点。

重建顺序（reconstruction order）：

```
006A-R（本规范：架构规范恢复）
  → 006B-R（Commander 应用基础 / 13 命令应用基础）
  → 006C-R（专用 Commander API / 3 API）
  → 006D-R（Project Commander Workspace 前端工作区）
  → 006E-R（Commander Home / intake / analysis）
  → V1.2.0 RC baseline decision（基线决策）
```

历史 Commander 架构已冻结一个专用的非权威应用/编排层。**丢失源码不授权架构重新设计**（Lost source does not authorize architecture redesign）。

因此「直接从通用 dashboard API 重建 006D」的建议被**拒绝（REJECTED）**；改为按上述顺序恢复专用 Commander 应用 / API / 工作区。

本规范恢复的是架构契约；若历史精确命令名不可恢复，则按第 13 节保留契约、不捏造。

---

## 3. Product placement（产品定位）

- Bid Commander 是**项目作用域（PROJECT-SCOPED）**。
- Canonical project Commander route（规范项目 Commander 路由）=
  `/projects/[projectId]/commander`
- 全局 `/projects` 保持为项目选择 / 项目中心入口（project selection / project center entry）。
- 现有 `/projects/[projectId]/dashboard` 保持为现有项目驾驶舱（existing project dashboard）；**在 006A-R 中不替换它**。
- 现有硬编码导航 `/project/1`（App.jsx 中「项目驾驶舱」入口写死 `/project/1`）**不是**可接受的 Commander 权威路由（NOT an acceptable Commander authority route）。
  - 006A-R **不修复**它；仅在此记录，留给 006D-R 做导航修正（navigation correction）。
  - 本规范**不将 `/project/1` 确立为 canonical Commander route**。
- 006D-R = Project Commander Workspace / shell（项目 Commander 工作区/外壳），路由 `/projects/[projectId]/commander`。
- 006E-R = 项目作用域 Commander 工作区内的默认 Commander Home 体验（default Commander Home experience），包括 intake/analysis（受理/分析）导向呈现。
- 006E-R **不是**：新的全局权威、第二个 Commander 后端、硬编码项目路由。

---

## 4. Commander non-authoritative architecture（Commander 非权威架构）

Commander **是**：

- NON-AUTHORITATIVE（非权威）
- ORCHESTRATION（编排）
- SITUATION（态势）
- ATTENTION（关注）
- NEXT-ACTION（下一步动作）
- ADVISORY（建议）

Commander **不是（NOT）**：

- 第二个 Project 权威（second Project authority）
- 第二个 Workflow 引擎（second Workflow engine）
- 第二个 Runtime（second Runtime）
- 第二个 Pipeline（second Pipeline）
- 第二个 AI 权威（second AI authority）
- 第二个 Review 权威（second Review authority）
- 第二个 Human Accept 权威（second Human Accept authority）

概念流（Conceptual flow）：

```
Existing Business Authorities（现有业务权威）
        ↓
Commander Application Projection（Commander 应用投影）
        ↓
Situation / Attention / Next Actions（态势 / 关注 / 下一步动作）
        ↓
Optional Advisory Execution（可选建议执行）
        ↓
Existing Governed AI Execution（现有受治理 AI 执行）
        ↓
Existing Review / Human Authority（现有评审 / 人工权威）
```

Commander 读取/编排现有权威；Commander **不拥有它们的真相**。

---

## 5. Existing authority reuse map（现有权威复用映射）

Commander 必须复用（不得复制）以下现有权威：

- Projects（项目）
- Tender Analysis（招标分析 / Structured Tender Analysis）
- Scoring（评分）
- Strategy（策略）
- Selection（选型 / Product Selection）
- Pricing（定价 / Quote）
- Bid Assembly（投标文档编制 / Bid Document Assembly）
- Deadlines（截止时间）
- Milestones（里程碑）
- Business AI Execution（业务 AI 执行）
- WorkBuddy External Execution（WorkBuddy 外部执行）
- AI Review（AI 评审）
- Score Simulation（评分仿真）
- Human Accept（人工确认 / 接受）
- Knowledge（知识库）
- Results / Retrospective（结果 / 复盘）

Commander **不得复制**其中任何一个。Commander 只做投影（projection）与编排（orchestration）。

---

## 6. Situation model（态势模型）

Commander 提供项目投标态势（Situation）的聚合投影：

- 项目基本信息与阶段（来自 Projects 权威）
- 关键截止时间 / 里程碑状态（来自 Deadlines / Milestones）
- 招标分析覆盖与状态（来自 Tender Analysis）
- 评分 / 覆盖情况（来自 Scoring）
- 策略状态（来自 Strategy）
- 选型 / 定价 / 文档编制进度（来自 Selection / Pricing / Bid Assembly）
- AI 执行与评审状态（来自 Business AI Execution / AI Review）
- 人工确认与结果状态（来自 Human Accept / Results）

态势是**只读投影**，不写入任何权威。每个数据源保留其可用性语义（见第 11 节）。

---

## 7. Attention model（关注模型）

Commander 提供 Attention（关注 / 风险提醒）投影：

- 逾期或临期截止时间
- 阻塞或缺失的分析 / 评分 / 策略输入
- 待人工确认（pending Human Accept）事项
- 降级 / 不可用数据源（degraded / unavailable sources）
- 待处理的风险项

Attention 是**派生（derived）信号**，不是新的风险权威。不得把 UNAVAILABLE 转成「无风险」。

---

## 8. Next Actions model（下一步动作模型）

Commander 提供 Next Actions（下一步建议动作）投影：

- 基于现有权威状态派生建议动作
- 动作是**建议（advisory）**，不是强制执行
- 动作可用性（availability）必须由**服务端授权状态**派生（server-authorized state），不得信任客户端
- 动作可导航到现有权威业务模块（navigate to existing authoritative business modules），但**不得复制其变更（mutation）**

---

## 9. Advisory execution model（建议执行模型）

Commander 的建议性 AI 执行（advisory execution）必须复用现有受治理 AI 架构（existing governed AI architecture），**不得创建第三条路径（third path）**。

Platform AI 路径保持：

```
Business Task（业务任务）
→ Agent
→ AI Gateway
→ Model Router
→ Provider/Model Adapter
→ Model
```

WorkBuddy 路径保持：

```
Business Task
→ AITaskPackage
→ ExternalDispatch
→ MCP
→ WorkBuddy
→ ExternalExecutionAttempt
→ submit_result
```

Commander 不得创建第三条路径。

若规范基线中存在 ContextManifest / 受治理执行服务（governed execution services），006B-R / 006C-R 必须复用它们（reuse ContextManifest / GovernedAgentExecutor where advisory AI execution is needed）。

---

## 10. IAM / tenant boundaries（身份 / 租户边界）

Commander 必须使用现有服务端（server-side）：

- Identity Bridge（身份桥）
- RBAC（基于角色的访问控制）
- tenant scope（租户作用域）
- project scope（项目作用域）

**绝不信任客户端提供的（Never trust client-supplied）**：

- tenant authority（租户权威）
- actor authority（操作者权威）
- role authority（角色权威）
- accept actor（接受者 / 确认者）
- system authority（系统权威）

跨租户访问：按现有契约 **DENY / 404**（Cross-tenant access: DENY / 404 according to existing contract），**不泄露存在性（No existence leakage）**。

Commander 动作可用性必须由服务端授权状态派生。

---

## 11. Partial / degraded source semantics（部分 / 降级数据源语义）

Commander 聚合多个现有权威，因此一个数据源可能是：

- AVAILABLE（可用）
- EMPTY（空）
- UNAVAILABLE / DEGRADED（不可用 / 降级）

**不得将 UNAVAILABLE 转换为**：

- ZERO（零）
- NO RISK（无风险）
- COMPLETE（完成）
- READY（就绪）

Commander Situation 投影必须**保留数据源可用性语义**（preserve source availability semantics）。

禁止：假就绪（no fake readiness）、假分数（no fake score）、假进度（no fake progress）。

---

## 12. 006B-R application boundary（006B-R 应用边界）

006B-R 将恢复 Commander 应用基础（Commander application foundation）。本规范冻结其边界：

- Situation projection（态势投影）
- Attention projection（关注投影）
- Next Actions（下一步动作）
- exactly 13 application commands（恰好 13 个应用命令）
- fail-closed IAM（失败关闭的 IAM）
- partial/degraded source semantics（部分 / 降级数据源语义）
- 复用现有 ContextManifest（existing ContextManifest reuse）
- 在需要建议性 AI 执行处复用现有 GovernedAgentExecutor

006B-R **禁止（NO）**：

- public API（不提供公开 API）
- frontend（不做前端）
- database tables（不建数据库表）
- migration（不做迁移）

---

## 13. 13-command contract reservation（13 命令契约保留）

- 历史丢失开发线曾存在 Commander 命令层（command layer），含 13 个应用命令。
- 当前规范仓库（85d42d4）中**不存在** Commander 命令层：
  - COMMANDER COMMAND LAYER = ABSENT
  - COMMAND COUNT = 0（当前仓库实测）
- 已检索 tracked 治理 / 历史文件（docs/、.agent/、.roo/、WORK_HANDOFF.md、PROJECT_CONTEXT.md、README*），**未恢复出精确历史命令名称**（no exact historical command names recovered）。
- 因此：

```
COMMAND NAMES = TO BE RECONSTRUCTED IN 006B-R FROM BUSINESS AUTHORITY CAPABILITIES
```

- 本规范**不捏造（do not fabricate）**命令名称。006B-R 必须从现有业务权威能力（business authority capabilities）重建 13 个命令。
- 契约保留（不因当前仓库缺失而改变）：

```
COMMAND COUNT = 13
```

---

## 14. 006C-R exact 3-API contract（006C-R 精确 3 API 契约）

006C-R 将暴露**恰好**以下 Commander API 操作：

```
GET  /projects/{project_id}/bid-commander/situation
GET  /projects/{project_id}/bid-commander/actions
POST /projects/{project_id}/bid-commander/advisory-runs
```

- API COUNT = 3
- 这些是应用投影 / 编排 API（application projection/orchestration APIs），**不创建第二个业务权威**。
- 006A-R **仅文档化**它们，**不实现路由（Do NOT implement routes now）**。
- NEW TABLES = 0
- MIGRATIONS = 0

---

## 15. 006D-R workspace boundary（006D-R 工作区边界）

006D-R 将是以前端为主的 Project Commander Workspace（项目 Commander 工作区）。

- Canonical route（规范路由）= `/projects/[projectId]/commander`
- 必须**消费（consume）** 006C-R 的专用 Commander API，而不是把 Commander 悄悄重定义为通用项目 dashboard（rather than silently redefining Commander as the generic project dashboard）。
- 可导航到现有权威业务模块（may navigate to existing authoritative business modules）。
- 不得复制变更（must not duplicate mutations）。
- 不新建数据库权威（No new DB authority）。
- 不做迁移（No migration）。
- 不新建 AI 权威（No new AI authority）。
- 006D-R 负责修正「项目驾驶舱」硬编码导航：`/project/1` → 指向 `/projects/[projectId]/commander`（问题记录于第 3 节；006A-R 不修复）。

---

## 16. 006E-R home placement（006E-R Home 定位）

006E-R = Bid Commander Home。

- Placement（定位）：项目作用域 Commander 工作区**内部**（inside the project-scoped Commander workspace）。
- Canonical project context（规范项目上下文）= `/projects/[projectId]/commander`
- 006E-R 为该工作区提供默认 Home 导向体验（default Home-oriented experience），包括 intake/analysis（受理 / 分析）呈现。
- **不得创建**：
  - `/commander` 全局权威（global authority）
  - `/project/1`
  - 第二个项目 dashboard 权威（a second project dashboard authority）
  - 新的后端权威（a new backend authority）
- 006E-R 的确切 UI 构成（exact UI composition）将在 **006D-R 恢复并被接受之后**指定。

---

## 17. Database / migration prohibition（数据库 / 迁移禁止）

- 006A-R：NEW TABLES = 0，MIGRATIONS = 0
- 006B-R 预期：NEW TABLES = 0，MIGRATIONS = 0
- 006C-R 预期：NEW TABLES = 0，MIGRATIONS = 0
- Commander 初始为对现有数据的投影 / 应用编排（projection/application orchestration over existing data）。
- 若实现后续证明确实需要持久化 Commander 权威（persistent Commander authority is actually required）：
  - STOP with：ARCHITECTURE DECISION REQUIRED
  - **不得自主新增表**（Do not add tables autonomously）。

---

## 18. AI execution reuse（AI 执行复用）

- Commander 建议执行必须复用现有受治理 AI 架构（见第 9 节）。
- 不创建第三条执行路径（Platform AI / WorkBuddy 两条路径保持）。
- 复用 ContextManifest / GovernedAgentExecutor（若基线中存在）。
- 维护不变量：DUPLICATE_AI_GATEWAY=0、DUPLICATE_MODEL_ROUTER=0、DUPLICATE_AIJOB_AUTHORITY=0、DUPLICATE_EXTERNAL_EXECUTION_AUTHORITY=0。

---

## 19. Human authority rules（人工权威规则）

- Commander 建议 / 动作**不是最终真相**（Commander recommendations/actions are not final truth）。
- AI Recommendation != Final Version（AI 推荐 ≠ 最终版本）。
- Human Accept **保持权威**（Human Accept remains authoritative）。
- Commander 不得：
  - auto-finalize（自动定稿）
  - auto-accept（自动接受）
  - 自动沉淀未确认 AI 结果（auto-deposit unconfirmed AI result）
  - bypass review（绕过评审）
  - bypass score simulation（绕过评分仿真）
  - bypass existing Phase 33-36 authorities（绕过现有 Phase 33-36 权威）

---

## 20. Security invariants（安全不变量）

必须永久维持：

```
BUSINESS_UI_DIRECT_PROVIDER_CALL=0
DUPLICATE_AI_GATEWAY=0
DUPLICATE_MODEL_ROUTER=0
DUPLICATE_AIJOB_AUTHORITY=0
DUPLICATE_EXTERNAL_EXECUTION_AUTHORITY=0
PLATFORM_AI_FAKE_EXTERNAL_DISPATCH=0
WORKBUDDY_BYPASS_EXTERNAL_DISPATCH=0
WORKBUDDY_DIRECT_DB_ACCESS=0
CLIENT_TRUSTED_TASK_SCOPE=0
CLIENT_TRUSTED_TENANT=0
CLIENT_TRUSTED_ACCEPT_ACTOR=0
RAW_SYSTEM_PROMPT_EXPOSED=0
SECRET_EXPOSED_TO_BUSINESS_USER=0
FAKE_AI_PROGRESS=0
FAKE_WORKBUDDY_ONLINE_STATUS=0
FAKE_TOKEN_COST=0
AI_RESULT_AS_FORMAL_WITHOUT_HUMAN_ACCEPT=0
UNCONFIRMED_AI_RESULT_TO_KNOWLEDGE=0
CROSS_TENANT_AI_EXECUTION=0
CROSS_TENANT_TASK_PACKAGE=0
CROSS_TENANT_AI_RESULT=0
```

---

## 21. Acceptance criteria（验收标准）

本规范（006A-R）为 spec-only，无产品测试。验收标准：

- 规范文件存在：`docs/architecture/TASK-AI-CORE-006A-R-SPEC.md`
- COMMANDER ROLE = NON-AUTHORITATIVE ORCHESTRATION
- PROJECT PLACEMENT = `/projects/[projectId]/commander`
- 006C-R API COUNT = 3，且路径与第 14 节完全一致
- NEW TABLES = 0
- MIGRATIONS = 0
- NEW AI AUTHORITY = 0
- 未将 `/project/1` 确立为 canonical Commander route（仅记录为 006D-R 待修正项）
- `git diff --check` = 0（无空白错误）
- 规范内部无自相矛盾（no contradictions）
- 已记录：canonical recovery baseline = 85d42d4；lost 006A-006E 实现线不在 canonical Git 中；V1.2.0 RC = FROZEN；next authorized implementation = 006B-R（仅在 Architecture Controller 接受 006A-R 之后）
- 不声称旧缺失 commit（dd0232f1 / a89151dd / 59cc8e4 等）为真实

---

## 22. Reconstruction sequence（重建顺序）

```
1. 006A-R — Bid Commander 架构规范恢复（本规范，当前）
2. 006B-R — Commander 应用基础（13 命令应用基础，无 public API、无前端、无表、无迁移）
3. 006C-R — 专用 Commander API（3 个 API）
4. 006D-R — Project Commander Workspace（前端工作区，路由 /projects/[projectId]/commander，含导航修正）
5. 006E-R — Commander Home / intake / analysis（项目作用域内默认 Home）
6. V1.2.0 RC baseline decision（基线决策）
```

每一步仅在 Architecture Controller 接受前一步之后执行。

下一步授权实现 = **006B-R**（本规范被接受之后）。

---

## DEP-001 DECISION（DEP-001 决策）

TASK-DEP-001 当前对 canonical 85d42d4 基线视为：**CANCELLED AS LOST/UNNECESSARY**（作为丢失 / 不必要而取消）。

- 当前审计发现：GREENLET DECLARED = NO
- SQLAlchemy 核心用法：sync-oriented（同步导向）
- 当前无证据需要 greenlet。
- **不添加 greenlet（Do NOT add greenlet）**。
- 若未来执行产生 `MissingGreenlet`，或实际 SQLAlchemy 依赖需要它：开启一个新的基于证据的依赖更正（open a new evidence-based dependency correction）。**不复活丢失的 DEP-001 报告（Do not resurrect the lost DEP-001 report）**。

---

## Governance / recovery truth（治理 / 恢复真相记录）

- canonical recovery baseline = 85d42d4f68a7636ea775832cb7c80079644d654f
- lost 006A-006E implementation line = not present in canonical Git（不在 canonical Git 中）
- 006A-R = spec restoration（规范恢复）
- next authorized implementation = 006B-R only after Architecture Controller accepts 006A-R
- V1.2.0 RC = FROZEN
- VERSION = 1.1.0（不变）
- 不声称旧缺失 commit（dd0232f1 / a89151dd / 59cc8e4 等）为真实
