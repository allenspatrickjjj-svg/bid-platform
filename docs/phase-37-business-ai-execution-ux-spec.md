# PHASE 37 — BUSINESS-USER AI EXECUTION UX · SPEC（PROPOSED / TARGET）

权威代码：`D:\bid-platform\bid-platform` ｜ 基线：AUDIT（phase-37-business-ai-execution-ux-audit.md）@ HEAD 6c7e4b1
性质：本文记录 Phase 37 **proposed/frozen target architecture**。凡标注〔现有〕为已存在能力；其余为 proposal，**不得读作 existing capability**。

---

## 1. 核心体验目标

业务用户在投标平台业务页面直接完成：

```
业务任务 → 选择 AI 执行方式 → 平台自动构造 Task Package → 预览授权上下文
→ Human Launch → 执行 → 状态跟踪 → 结果回传 → AI Review → Score Simulation
→ Human Review → Human Accept → 正式业务成果
```

> 一次点击启动，一处查看执行，一处完成审查和人工确认。

---

## 2. 架构分离（冻结不变）

UI 统一，执行架构不混淆。

- **PLATFORM_AI**：Business → Agent → AI Gateway → Model Router → Provider/Model Adapter → Model。〔现有〕
- **WORKBUDDY**：Business → AI Task Package → ExternalDispatch → MCP → WorkBuddy → ExternalExecutionAttempt → submit_result。〔现有〕

禁止：Platform AI → fake ExternalDispatch；WorkBuddy → internal Model Adapter。
UI 抽象 `Execution Mode: PLATFORM_AI / WORKBUDDY`；未来可扩展 `DOUBAO_DESKTOP / OTHER_EXTERNAL_EXECUTOR`，但 Phase 37 不得伪造当前未支持状态。

---

## 3. Business Task Launcher

目标：TASK-ORIENTED AI EXECUTION，非普通聊天框。从业务上下文发起（Solution/Scoring/Strategy/Selection 等）。不机械地给所有页面加 AI 按钮——按 §12 Business Task Matrix 的有业务价值的 Task Type 布点。

---

## 4. Task Type Registry（PROPOSED，新增）

服务端受控 `BusinessAITaskType` Registry。每个 Task Type 定义：

| 字段 | 说明 |
|---|---|
| task_type | 唯一标识（如 `solution.generate_section`） |
| business_domain | Solution/Scoring/Strategy/Selection/Pricing/BidAssembly/Analysis |
| allowed_execution_modes | [PLATFORM_AI, WORKBUDDY] 子集 |
| required_permissions | 复用现有 RBAC 码（见 §14） |
| required_authoritative_inputs | 权威输入（如 CONFIRMED Analysis） |
| optional_inputs | 可选输入 |
| context_builder | 引用 §5 的构建器标识 |
| output_schema | 输出类型 |
| downstream_review_type | review 类型 |
| score_simulation_applies | bool |
| human_accept_applies | bool |
| formal_target_entity | 正式目标实体（仅 Solution 非空） |
| retry_semantics | 复用 attempt lineage |

**红线**：前端不得发送任意 system_prompt / SQL / database scope / context query / MCP resource path 作为执行 authority。

落点（A4）：服务端 module（如 `backend/ai_task_registry.py`），启动时注册内置 Task Type，**非 DB 表**（见 §16 Migration）。

---

## 5. Context Builder（PROPOSED 编排器，复用现有三件套）

用户点「使用 WorkBuddy 编写技术方案」时，平台自动解析：Tenant / Project / Tender / latest CONFIRMED Tender Analysis / ScoreCard / Tender Strategy(approved) / selected products+snapshots / quote facts（授权时）/ solution outline / existing accepted solution content / relevant knowledge chunks / writing requirements / prohibited items / task instructions。

**复用**：`ai/context/entities.py ContextPackage` + `task_package.build_allowed_context`（授权快照+敏感黑名单+批准策略门槛）+ `rag_augmentation.retrieve_authorized_context`。〔现有〕

**约束**：TASK-SCOPED / MINIMUM NECESSARY / SERVER RESOLVED。不 dump 全库/全 tenant/全历史/全知识库。`MINIMUM_NECESSARY_CONTEXT = 1`。

新增编排器 `build_task_context(task_type, business_refs)`：业务对象→授权解析→RAG→ContextPackage/TaskPackage 落库，一次调用。

---

## 6. Context Preview（PROPOSED）

执行前向用户展示本次 AI 将获得的**上下文类别**：项目背景 / 招标要求 / 评分标准 / 策略 / 产品信息 / 知识引用 / 现有章节。

- 这是**授权范围透明度**，不是 Prompt 泄露。
- 不暴露：raw internal prompt / system prompt / security policy / secret / API key / internal chain-of-thought。
- `RAW_SYSTEM_PROMPT_EXPOSED = 0`，`SECRET_EXPOSED_TO_BUSINESS_USER = 0`。

---

## 7. Prompt / Instruction Authority（冻结）

正式任务指令 = 服务端 Task Type + Context Builder 构造（server canonical instruction）。
用户可填 task-specific business instruction（如"重点突出自主可控和六性要求"），但不得覆盖 system policy / tenant scope / security constraints / output schema / authoritative source rules。
禁止 `user raw prompt → replace system/task instruction`。

---

## 8. Execution Mode UX（PROPOSED）

业务用户统一选择执行方式：平台 AI（走 internal chain）/ WorkBuddy（走 external chain）。
统一表现状态：任务已创建 / 等待执行 / 执行中 / 已完成 / 审查中 / 等待人工确认 / 已接受 / 失败。
**底层状态不伪造统一**——internal 与 external 状态机各自保留，UI 仅 projection。

---

## 9. Execution Projection（PROPOSED，read-only DTO，非新 authority）

优先 read projection / adapter，不新建重复 execution table。新增服务层 DTO `BusinessAIExecutionView`：

```
execution_id, mode, task_type, business_target, status, state,
created_by, created_at, started_at, completed_at,
result_ref, review_status, simulation_status, human_decision
```

来源 join：AIJob ↔ AITaskPackage（经 input_json.job_id 关联，外键缺失为已知现状）↔ ExternalDispatch ↔ ExternalExecutionAttempt。**不为 UI convenience 建第二套 execution authority。**

---

## 10. 状态语义（PROPOSED canonical UX state mapping）

候选：CREATED / QUEUED(DISPATCHED) / CLAIMED / RUNNING / SUBMITTED(COMPLETED) / REVIEWING / WAITING_HUMAN / ACCEPTED / REJECTED / FAILED / EXPIRED / CANCELLED。

- 区分 internal Platform AI states（pending/running/completed/failed/awaiting_review）与 external WorkBuddy states（READY/DISPATCHED/CLAIMED/RUNNING/SUBMITTED/FAILED）。
- 统一 UI state 只是 projection，不反向修改底层状态语义。

---

## 11. Progress（冻结）

不得显示假 73%/85%/almost done。底层无真实可计算 progress 时只显示状态文案（任务已创建 / 等待 WorkBuddy / WorkBuddy 已领取 / 执行中 / 结果已回传 / AI 审查完成 / 等待人工确认）。`FAKE_AI_PROGRESS = 0`。

---

## 12. Result Workspace（PROPOSED）

统一结果工作区，至少展示：execution mode / task type / business target / generated result / provenance / model·executor（安全范围内）/ execution timestamps / AI Review / Review findings / Score Simulation（适用时）/ source·context summary / Human Review state / Human Accept·Reject。
**不只显示一大段 AI 文本。** 复用 AITaskCenter assessment 四段面板〔现有〕。

---

## 13. Human Accept（冻结）

AI Recommendation ≠ Final Version。正式接受链：authenticated User → Identity Bridge → TenantUser → RBAC → Human Review → Accept → Formal Business Entity。〔现有强门〕
客户端 reviewer_id / accepted_by / tenant_id / formal_version / source=human 一律服务端生成，不信任客户端。

---

## 14. Formal Target Mapping（冻结 + 矩阵）

| Task Type | Accept 写入 |
|---|---|
| Solution generation | Human Accepted SolutionContent(final, source=human)〔现有〕 |
| Analysis suggestion | 仅 suggestion/review；不绕 Phase33 CONFIRMED lifecycle |
| Product matching suggestion | 不绕 Phase35 Human Match Review |
| Pricing suggestion | 不改 Phase34 arithmetic authority |
| Bid assembly review | 不自动 Freeze package |

Phase 37 不因统一 AI UX 破坏 Phase33–36 Human Authority。

---

## 15. Retry / Cancel / Offline / Progress（PROPOSED 语义）

- **Retry**：复用 `external_dispatch.retry` attempt lineage（attempt_no+1、新 idempotency_key、旧行保留）。UI 展示 original→retry attempt 历史。需补 FAILED/EXPIRED 写入点。不创建孤儿任务。
- **Cancel**：internal AIJob 状态机有 cancelled 但无端点；external CANCELLED 死值。backend 无可靠 cancel 时 **UI 不提供假 Cancel**，按真实状态机显示「不可取消 / 已领取无法取消」。
- **WorkBuddy Offline**：无 executor 注册/heartbeat 聚合端点，**不得显示"WorkBuddy 在线"假状态**。只显示真实事实：等待外部执行器领取 / 最近领取时间 / 任务尚未领取。`FAKE_WORKBUDDY_ONLINE_STATUS = 0`。
- **Progress**：见 §11。

---

## 16. Token / Cost（P37-P3 FROZEN）

事实：无真实持久化 token/cost（usage 在 AIService 返回时被丢弃，AITrace 未接线，estimated_cost 恒 None）。
冻结裁决（P37-P3）：

- 真实 token telemetry 存在 → 可以显示真实 token usage（ACTUAL DATA ONLY；让 usage 从 Gateway 透传到持久层，改动面：AIService 返回值 + 落库点）。
- 没有真实 telemetry → 不显示 fake token usage。
- 没有 authoritative provider pricing / cost accounting → Phase 37 不显示金额成本（Cost accounting 不阻塞 Phase 37）。

禁止显示：fake cost / estimated savings without authoritative basis / fake ¥·$ amount / fake percentage saving。`FAKE_TOKEN_COST = 0`。

---

## 17. /assistant 定位（P37-P2 FROZEN）

事实：独立于 job/dispatch 体系的对话 agent 台（见 AUDIT §4-33）。
冻结裁决（P37-P2）：**/assistant = GLOBAL AI EXECUTION CENTER**，核心定位 = task-oriented AI execution workspace，至少承载未来：我的 AI 任务 / Platform AI tasks / WorkBuddy tasks / Running / Waiting external executor / Waiting human review / Completed / Failed / Retry lineage / Result workspace / Review / Simulation / Human decision。

现有 chat/assistant 能力如真实存在且有价值，可作为辅助入口（secondary surface）保留；**free-form chat 不得成为正式 business execution authority**。

实施要点：复用其 ConfirmationPanel 两段式人工确认范式；execution/result 体验建在 Global Execution Center（基于 AITaskCenter assessment 面板）。**不未经审计删除/重写**（本 SPEC 已完成审计）。

---

## 18. UX 结构（PROPOSED）

推荐：**Page-local Launcher + Global Execution Center**。

- A. 页面内 Task Launcher：如 Solution Workspace [AI 编写]/[AI 优化]，点击弹出统一任务面板。
- B. 全局 AI Execution Center：我的 AI 任务 / 运行状态 / WorkBuddy 任务 / 历史结果 / 等待人工确认 / 失败任务 / 重试。

---

## 19. Notifications Boundary

Phase 37 可在 UI 显示任务状态变化；不实现 Phase 38 的完整 reminder/notification infrastructure。已有通知能力可复用则用，否则不新增完整 notification subsystem。

---

## 20. Security（冻结）

cross-tenant execution / task package / result / review = DENY。
forged user / TenantUser / accepted_by / task scope / business target = DENY。
WorkBuddy 只能获得 task-scoped context，不得 arbitrary DB access。

---

## 21. MCP Boundary（冻结）

WorkBuddy → MCP Client → MCP Server → Authentication → Authorization → Task Scope → Business Service。〔现有〕
禁止：WorkBuddy → direct DB / arbitrary SQL / unrestricted tenant context / bypass task scope。

---

## 22. Knowledge Deposit（冻结）

AI Result → Review → Simulation → Human Confirmation → Knowledge Deposit。〔现有强门〕
不得 raw AI result → enterprise formal knowledge。
UI 让用户理解「接受结果」与「沉淀知识」非同一动作，除非现有流程明确绑定且治理条件全满足。

---

## 23. AuditLog（PROPOSED 补齐）

现状：launch / dispatch create / human accept·reject / review / simulation 生成 / job 迁移无 record_audit；执行器六动作有审计。
SPEC：Phase 37 新 UX action（launch、human accept/reject、retry）须接入现有 `record_audit`，不绕过现有 audit trail。

---

## 24. RBAC（P37-P1 FROZEN）

冻结裁决（P37-P1）：**Phase 37 不创建第二套 AI permission system**。优先复用现有 AIJob / AITaskPackage / External execution / review·accept / business-domain RBAC 已有权限。

- 只有 implementation audit 证明某个动作无法安全表达时，才允许增加最小 permission code（复用 RBAC 机制）。
- 不得建立 `ai.superuser` / `ai.all` 或其它绕过业务域权限的超级权限。

目标语义覆盖：AI task read / launch / result review / result accept / external execution。
现有可表达：tender.read / tender.write / review.accept / knowledge.deposit。
已知边界：launch 与 submit 同为 tender.write，粒度粗——按上规则，仅当证明无法安全表达时才补最小码，本 Phase 不预设新增。
普通业务用户打开 AI Execution Center 不得获得 provider/model/tenant/executor admin 权限。

---

## 25. Data Model Rule

`NEW EXECUTION AUTHORITY TABLES = 0`（目标）。
优先复用 AIJob / AITaskPackage / ExternalDispatch / ExternalExecutionAttempt / ExternalResult(=AIJob.result_json) / ResultReview / ReviewResult / ScoreSimulation。
允许新增 UX-specific non-authoritative metadata，仅当现有模型无法表达时。
若 AUDIT 认为必须新增 execution authority aggregate → ARCHITECTURE DECISION REQUIRED（本 SPEC 判定：**不需要**，见 §9 read projection）。

---

## 26. Migration Rule

READ-ONLY AUDIT 阶段不创建 migration。
结论：**MIGRATION REQUIRED = NO**。
理由：Task Registry 落服务端 module（非 DB 表）；Execution Projection 是 read DTO；Context Builder 编排复用现有；Frontend UX / API projection / service orchestration 均无需 schema 变更。不为 Phase 编号机械建 migration。

---

## 27. Business Task Matrix（PROPOSED — 与 AUDIT §6 一致）

见 AUDIT §6。P0：Solution 章节生成/优化 + 一致性评审；P1：Scoring 覆盖检查 / Strategy 优化 / Selection 匹配辅助；P2：Pricing 审查 / BidAssembly 完整性审查 / Analysis 建议。

---

## 28. 目标 UX Flow

```
Business Page
  → AI Task Launcher
  → Task Type
  → Execution Mode (PLATFORM_AI / WORKBUDDY)
  → Context Preview
  → User Business Instruction
  → Human Launch
  → Execution View
  → Result
  → AI Review
  → Score Simulation (适用时)
  → Human Review
  → Accept / Reject
  → Formal Business Target
```

```
Global AI Execution Center
  → Running / Waiting External Executor / Waiting Human Review
  → Completed / Failed / Retry History
```

---

## 29. 必须冻结的不变量（目标 = 0 除非注明）

```
BUSINESS_UI_DIRECT_PROVIDER_CALL = 0
DUPLICATE_AI_GATEWAY = 0
DUPLICATE_MODEL_ROUTER = 0
DUPLICATE_AIJOB_AUTHORITY = 0
DUPLICATE_EXTERNAL_EXECUTION_AUTHORITY = 0
PLATFORM_AI_FAKE_EXTERNAL_DISPATCH = 0
WORKBUDDY_BYPASS_EXTERNAL_DISPATCH = 0
WORKBUDDY_DIRECT_DB_ACCESS = 0
CLIENT_TRUSTED_TASK_SCOPE = 0
CLIENT_TRUSTED_TENANT = 0
CLIENT_TRUSTED_ACCEPT_ACTOR = 0
MINIMUM_NECESSARY_CONTEXT = 1
RAW_SYSTEM_PROMPT_EXPOSED = 0
SECRET_EXPOSED_TO_BUSINESS_USER = 0
FAKE_AI_PROGRESS = 0
FAKE_WORKBUDDY_ONLINE_STATUS = 0
FAKE_TOKEN_COST = 0
AI_RESULT_AS_FORMAL_WITHOUT_HUMAN_ACCEPT = 0
AI_BYPASS_PHASE33_CONFIRMATION = 0
AI_BYPASS_PHASE34_PRICING_AUTHORITY = 0
AI_BYPASS_PHASE35_SELECTION_REVIEW = 0
AI_BYPASS_PHASE36_PACKAGE_FREEZE = 0
CROSS_TENANT_AI_EXECUTION = 0
CROSS_TENANT_TASK_PACKAGE = 0
CROSS_TENANT_AI_RESULT = 0
UNCONFIRMED_AI_RESULT_TO_KNOWLEDGE = 0
```

---

## 30. 架构决策 / 产品决策（全部已裁决 — FROZEN）

- **ARCHITECTURE DECISIONS REQUIRED = NONE**（A2 判定不需新 execution authority aggregate；A13 用 read projection endpoint 解决）。
- **PRODUCT DECISIONS REQUIRED = NONE**（三项全部裁决冻结）：
  - **P37-P1 RBAC = FROZEN**：Phase 37 不创建第二套 AI permission system，优先复用现有 RBAC；仅当证明某动作无法安全表达时才增最小 permission code；禁止 ai.superuser / ai.all 超级权限（见 §24）。
  - **P37-P2 /assistant = FROZEN**：/assistant = GLOBAL AI EXECUTION CENTER（task-oriented AI execution workspace）；chat 仅作 secondary surface；free-form chat 不得成为正式 business execution authority（见 §17）。
  - **P37-P3 Token/Cost = FROZEN**：TOKEN USAGE = ACTUAL DATA ONLY；无 authoritative pricing/cost accounting 则 Phase 37 不显示金额成本；COST DISPLAY = DEFERRED UNLESS AUTHORITATIVE DATA EXISTS；禁止 fake cost / fake saving（见 §16）。

---

## 31. Real External Execution（冻结）

Phase 37 实施阶段保留真实 WorkBuddy E2E；不退回 simulated=true / fake executor / mock result。
CI 可用协议级 deterministic executor fixture；最终 seal 必须保留 Phase28 real WorkBuddy integration evidence，并设计一次本地 real WorkBuddy acceptance gate。

---

## 32. Platform AI Execution（冻结）

Business UI → Business AI API → Agent → AI Gateway → Model Router → Provider Adapter。
禁止：UI → OpenAI / UI → 豆包 API / UI → arbitrary OpenAI-compatible URL。
Model 选择默认由 Model Router 决定；可在高级选项显示 model profile/capability，但不得暴露 API key/secret/credentials/raw base URL，不得让普通业务用户绕过 Router。

---

# PHASE 37 SPEC READY FOR IMPLEMENTATION AUTHORIZATION

（不开始 Phase 37 implementation，不进入 Phase 38。）
