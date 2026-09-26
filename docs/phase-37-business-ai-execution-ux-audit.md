# PHASE 37 — BUSINESS-USER AI EXECUTION UX · READ-ONLY AUDIT

权威代码：`D:\bid-platform\bid-platform` ｜ 审计基线 HEAD：**6c7e4b1**（Phase 36 SEALED）
范围：只读取证。本文件只记录真实仓库事实，不含任何 proposal。

---

## 0. 基线
| 项 | 值 |
|---|---|
| CURRENT MASTER / GOVERNANCE HEAD | 6c7e4b1 |
| PHASE 36 FROZEN SPEC | 1f1ea41 |
| PHASE 36 IMPLEMENTATION HEAD | 87f7a7e |
| MIGRATION HEAD | 137001 |
| WORKTREE | CLEAN |
| v1.1.0 | RELEASED / IMMUTABLE |
| Phase 31–36 | SEALED |
| Phase 37 | READ-ONLY AUDIT + SPEC AUTHORIZED（implementation NOT authorized） |

---

## 1. 冻结架构复用面（不得重建）

现有冻结链继续成立，审计证实其真实存在：

```
Business → Agent → AI Gateway → Model Router → Provider Registry
  → Model Registry → Provider/Model Adapter → External Model
```

```
External AI: Platform → AI Task Package → WorkBuddy → MCP → Authorized Context
  → External Execution → submit_result → AI Review → Score Simulation
  → Human Review → Accept
```

证据位置见 §3 各项。

---

## 2. 执行架构分离事实（PLATFORM_AI vs WORKBUDDY）

- **PLATFORM_AI**：`ai/service.py:93 AIService.generate` → `ai/router.py:122` → `ai/gateway.py:153` → `adapters/openai_compat.py:117`（真实 httpx）。
- **WORKBUDDY**：`routers/external_dispatch.py`（Task Package→Dispatch→Attempt）+ `mcp_tools.py:289-459`（WorkBuddy 生命周期工具）。
- 二者**代码零交叉**：AIService 不经过 ExternalDispatch；ExternalDispatch 不经过 Model Adapter。审计未发现 fake ExternalDispatch 或 WorkBuddy→internal adapter 的混淆。

---

## 3. 后端逐项取证（路径:行号 + 判定）

判定枚举：COMPLETE / PARTIAL / BACKEND_COMPLETE_UX_MISSING / SIMULATED_ONLY / PLACEHOLDER / MISSING / LEGACY

| # | 能力 | 关键证据 | 判定 |
|---|---|---|---|
| 1 | AI Gateway | `ai/gateway.py:107` DefaultAIGateway；`generate()` L153；七步校验 L182-232；`_normalize` L236 不伪造 usage/cost | COMPLETE |
| 2 | Model Router | `ai/router.py:122 route()`；7 过滤 L283-323；fallback 链只生成不执行 L222-233；策略源 `packages/config/routing.json`（6 capability + fallback_chain） | COMPLETE（无 fallback 执行/Retry） |
| 3 | Provider/Model Registry | `ai/provider_registry.py:18`、`ai/model_registry.py:24`（内存、引用校验、删除保护）；`ai/config_loader.py:74/115/156`（JSON Schema 校验） | COMPLETE |
| 4 | Provider 配置 | `packages/config/providers.json`（12 provider，仅 deepseek L143 + starsea L288 enabled=true，均 `adapter: openai_compat`）；env 切换 `AI_PROVIDERS_FILE` 等（service.py:367-376） | COMPLETE |
| 5 | Provider adapters | `adapters/openai_compat.py:54`（真实 httpx POST L117-123、429/4xx/5xx 结构化、usage 映射 L272-285）；transport L44 不泄露 URL/payload；secrets `EnvSecretResolver`（仅 env:） | PARTIAL（openai_compat 真实；doubao/anthropic/gemini/lingxi/relay/custom 枚举存在但无实现，运行时 `AdapterUnavailableError` gateway.py:83） |
| 6 | Agent | `ai/agent/runtime.py:45 execute()`→`AIService.generate`；registry.py:22；HTTP `routers/agents.py`（tools/tasks/chat/confirmations/executions，chat 经 `agent_console.py:164` → `generate_with_fallback("agent_bid_plan")`） | COMPLETE |
| 7 | Context Gateway | `ai/context/entities.py:128 ContextPackage`（七域；KnowledgeContext 带 allowed_document_ids+chunks L101-121）；`context/runtime.py:27 build/merge` | COMPLETE |
| 8 | RAG | `rag.py`（KB/Document/Chunk、Permission Filter 强制 allowed_document_ids）；`vector_store.py`；`rag_augmentation.py:141 retrieve_authorized_context`（过滤+围栏+cite 校验） | COMPLETE |
| 9 | TaskPackage 上下文构建 | `task_package.py:74 build_allowed_context`（敏感键黑名单 L61、未批准策略拒注入 L118-122、最小授权引用 L86）；`_check_no_sensitive` L61 | COMPLETE |
| 10 | AIJob | `models.py:629`；状态机 `job.py:53-70`（pending/running/completed/failed/cancelled/awaiting_review）；HTTP `routers/jobs.py` | COMPLETE（无 retry/lease/idempotency） |
| 11 | AITaskPackage | `models.py:1294`；`task_package.py:154 create`（敏感检查+租户校验）；`get_scoped_task_package` L222 跨租户拒 | COMPLETE（无 idempotency 字段） |
| 12 | ExternalDispatch | `models.py:1453`；`external_dispatch.py:56 create`（attempt1=DISPATCHED） | COMPLETE |
| 13 | ExternalExecutionAttempt | `models.py:1462`（attempt_no/lease_expires_at/heartbeat_at/idempotency_key/submission_digest）；状态枚举 `external_dispatch.py:12`（READY/DISPATCHED/CLAIMED/RUNNING/SUBMITTED/FAILED/EXPIRED/CANCELLED；EXPIRED、CANCELLED 无写入路径=死值） | COMPLETE |
| 14 | claim/lease/heartbeat | `external_dispatch.py:80 claim`（lease 冲突 409、lease 过期回收 L95-96）；`:101 heartbeat`（CLAIMED→RUNNING+续约 TTL=10min L40） | COMPLETE |
| 15 | submit_result | `mcp_tools.py:397 submit_dispatch_result`；`external_dispatch.py:115 submit`（digest 幂等 L120-123、job→AWAITING_REVIEW L131-134） | COMPLETE |
| 16 | ExternalResult | **无独立表**；结果落 `AIJob.result_json`（external_dispatch.py:134）；溯源 `submission_digest` + `ReviewResult.source_result_digest`（models.py:1186） | COMPLETE（无独立表） |
| 17 | MCP server | `mcp_transport.py:291 McpServer`（JSON-RPC stdio、initialize/tools/list/tools/call）；双通道认证：token L440 + launcher L136（进程边界信任、tenant/user/task 服务端声明）；工具层 `mcp_tools.py:111`（19 工具、TOOL_PERMISSIONS L87-108、tenant 强制比对） | COMPLETE（弱点：`_default_auth_provider` user_id=None 时 `_require_permission` 跳过 RBAC，mcp_tools.py:137-141） |
| 18 | WorkBuddy executor/launcher | `workbuddy.py:66 run()`（不持 DB、只经 MCP dispatch）；Phase28 工具链 `mcp_tools.py:289-459`（executor 恒 "WorkBuddy" L54、每步 `_audit`）；launcher 认证 `mcp_transport.py:136-177` + `tests/test_mcp_launcher_auth.py` | BACKEND_COMPLETE_UX_MISSING（控制/数据面 API 全；真实 claim→run 循环在仓库外 WorkBuddy Desktop） |
| 19 | AI Review | `models.py:1175 ReviewResult` + `:1195 ReviewIssue`；`review.py:153 analyze_solution`（11 维 deterministic 规则）；`ai_review` L414（AIService 失败降级规则 simulated L441-445） | COMPLETE（规则）/ SIMULATED_ONLY（AI 评审） |
| 20 | Score Simulation | `models.py:1229 ScoreSimulation`（execution_mode default simulated）；`simulation.py:190 simulate_scores`（加权+扣减+区间；与最终分无绑定）；rescore `workspace.py:333` | SIMULATED_ONLY |
| 21 | Human Review/Accept | `result_pipeline.py:217 human_review`：principal 服务端会话→`_resolve_human_principal` L80→`identity_bridge.require_principal`→`rbac.assert_permission("review.accept")`；reviewed_by 服务端推导 L104、客户端被覆盖 L234；幂等仅 awaiting_review L244；accept 需 digest+review+simulation 齐备 L252-270 | COMPLETE（强 Human Gate） |
| 22 | SolutionContent final | `solution.py:195`（ai_draft/human_edit/final）；`write_content` L228 final 且 source≠human → VersionError；accept 写 final `result_pipeline.py:275-291`（source=human） | COMPLETE |
| 23 | Knowledge Deposit | `external_dispatch.py:152 deposit_accepted`（先 accept+final、幂等）；`flywheel.py:305 deposit_accepted_final`（五重 gate + (tenant,solution,final_version) 去重 + digest 冲突拒）；RBAC `knowledge.deposit` | COMPLETE（强 Knowledge Gate） |
| 24 | audit/event | `observability.py:185 record_audit`；执行器六动作有审计（mcp_tools.py:351/363/405/431/449/458）；**launch/dispatch create/human accept/reject/review/simulation/job 迁移无 record_audit**；`trace_ai_call`/`observed_generate`（ai_observability.py:40）生产未接线 | PARTIAL |
| 25 | retry | `external_dispatch.py:172 retry`（仅 FAILED/EXPIRED、attempt_no+1、新 idempotency_key、同 dispatch_id 保留全部历史=lineage 完整）；**FAILED 无写入路径**；internal AIJob 无 retry（failed 终态） | PARTIAL |
| 26 | lease/claim/idempotency | 见 #13/#14；idempotency_key + submission_digest 幂等重放 | COMPLETE |
| 27 | cancel | AIJob 状态机有 cancelled（job.py:64）但**无 HTTP 端点**；External CANCELLED 死值无路径 | PARTIAL→MISSING |
| 28 | tenant isolation | 服务层强制 tenant（job.py:130、result_pipeline `_assert_job_tenant` L114、task_package L222、external_dispatch 全端点 filter_by）；HTTP `require_legacy_tenant`；MCP tenant 比对 | COMPLETE |
| 29 | Identity Bridge | `identity_bridge.py:88 require_principal`（LegacyUserMembership.tenant_user_id 显式绑定，User.id≠TenantUser.id） | COMPLETE |
| 30 | RBAC | `rbac.py:60-102`；AI 链相关：`review.accept`/`knowledge.deposit`/`tender.read`/`tender.write`；**无 ai.*/external_* 专用码** | PARTIAL（粒度粗：launch 与 submit 同为 tender.write） |
| 31 | token/cost | 协议层真实解析 `openai_compat.py:272-285`→Usage；**estimated_cost 恒 None L294**；持久层 `AITrace.token_usage` 唯一写入是启发式估算且生产未接线；AIService.generate 返回 dict 丢弃 usage | PARTIAL（无真实持久化 token/cost） |
| 32 | WorkBuddy availability | 可读 `attempt.lease_expires_at/heartbeat_at/executor`（models.py:1469-1471）；`get_dispatch_status.lease_expired`；**无 executor 注册表/last-seen 聚合/availability 端点** | PARTIAL（无法可靠判定在线） |

---

## 4. 前端逐项取证（路径:行号 + 判定）

| # | 项 | 证据 | 判定 |
|---|---|---|---|
| 33 | /assistant | `pages/Assistant.tsx`；路由 `App.jsx:200`、导航 `App.jsx:51`（驾驶舱组）。渲染：对话面板+工具目录+`ConfirmationPanel`（写工具签发-单次执行两段式）+ToolAudit。调 `/api/agents/bid-assistant/*`（tools/tasks/chat/confirmations/executions）。**与 /api/jobs/*、/api/external-dispatch 零代码关联** | COMPLETE（chat assistant + 写工具人工确认面板）；**非** task launcher/execution center/result center |
| 34 | AnalysisCenter（技术分析） | `AnalysisCenter.tsx:113-206` 只读展示，**无任何 AI 按钮** | BACKEND_COMPLETE_UX_MISSING |
| 35 | ScoringWorkspace（评分） | 无 AI 生成按钮；「评分」靠 `window.prompt` 人工写 AI 推荐分（`:87`） | UX_MISSING |
| 36 | StrategyWorkspace（策略） | 「从评分项生成 SWOT」`generateSwotFromScoreCard`、「从企业能力生成优势」（均**确定性规则非 LLM**） | COMPLETE（非 LLM） |
| 37 | SolutionWorkspace（方案） | 「运行评审」→ `POST /api/solutions/{id}/review`（**硬编码 execution_mode:'simulated'** `:150-154`）；「运行模拟」→ `/simulate`（带"非最终评分"提示）；**无章节 AI 生成/优化按钮**（只有手动新增+人工标 ai_draft） | 评审/模拟 COMPLETE（simulated）；章节生成 MISSING |
| 38 | SelectionWorkspace（选型） | 无 AI 按钮；match 表"AI 建议"列仅显示"有/—"（不显示内容） | BACKEND_COMPLETE_UX_MISSING |
| 39 | PricingWorkspace（定价） | 无 AI 按钮（人工评审/锁定/快照） | MISSING |
| 40 | BidAssemblyWorkspace（组装） | 无 AI 按钮（运行校验/提交复核/冻结 DOCX） | MISSING |
| 41 | 任务状态 UI | `AITaskCenter.tsx`（/ai-tasks，状态过滤 tab、STATUS_LABEL）；`ExternalDispatchCenter.tsx`（/external-dispatch，attempt 生命周期可视化）。**全仓无轮询**（0 命中 setInterval/polling），刷新靠手动 `reload()`；**无 fake 百分比进度** | PARTIAL |
| 42 | 执行结果 UI | AITaskCenter `getJobAssessment` 面板（result+review+simulation+accept 四段结构化，ready_for_accept 门控） | COMPLETE（AITaskCenter）；Assistant 仅 JSON blob=PARTIAL |
| 43 | Review/Simulation UI | SolutionWorkspace issues 列表+StatCard 分数+"非最终分"提示 `:264-266` | COMPLETE |
| 44 | Provider/Model 配置 UI | `AISettingsModal`（components.jsx:281-390，面向所有登录用户，单一全局：provider 预设/模型/Base URL/API Key/测试连接）；`PlatformConsole.tsx`（/platform adminOnly，编辑 providers/models/routing）。**无 per-task model 选择** | COMPLETE（配置）；业务用户发起时不可选 model |
| 45 | frontend API clients | `api.js`：agents/jobs/review/simulate/external-dispatch/traces/platform 全套。**无 taskpackage/claim/heartbeat/submit-dispatch-result 客户端方法**；**无 create AIJob 方法** | PARTIAL |
| 46 | 导航 | `App.jsx:46-93` 五组；AI 入口三孤岛：`/assistant`（驾驶舱）、`/ai-tasks`（作战域「AI 任务确收」）、`/external-dispatch`（**导航外孤儿路由** `App.jsx:221`）。`navConvergence.ts` 13 条 legacy 映射已生效 | PARTIAL（入口孤岛未收敛） |
| 47 | token/cost 展示 | `Observability.tsx`（Token/成本 StatCard、按 model/provider 聚合、trace 列）真实后端字段 | COMPLETE（observability）；per-job 不可见 |
| 48 | Browser E2E | assistant-smoke/forward（真实 HTTP+fail-closed）；ai-task-assessment（**fixture 非真实执行器**，头注释明示）；solution（simulated 真实后端）；external-dispatch-ui（仅页面可达） | PARTIAL |
| 49 | Phase28 real WorkBuddy 证据 | e2e 目录**无 Phase28 spec**；运行时 `ExternalDispatchCenter.tsx:44-89` 靠后端 `attempts.executor==='WorkBuddy'` 且 SUBMITTED 点亮"REAL WORKBUDDY E2E = VERIFIED"（simulated=false） | 真实验收=运行时后端状态自查，无桌面 WorkBuddy 自动化 spec |

---

## 5. 架构问题事实答案（A1–A18）

- **A1**（AIJob/TaskPackage/Dispatch 能否支撑统一 UX）：骨架可用但不能直接支撑。缺口：① 无统一 Execution 视图模型（AIJob↔TaskPackage 靠 input_json.job_id 字符串关联，无外键；↔Dispatch↔Attempt 无聚合查询）；② internal AIService 同步调用不产生持久执行记录（observed_generate 未接线）→ 双模态无统一轨迹；③ 无"从业务对象一键发起"的 launch 编排端点；④ cancel/retry UX 后端动作缺失；⑤ availability 无法判断；⑥ token/cost 无真实数据。
- **A2**（是否需新持久 execution aggregate）：倾向 **NO**——现有三实体+状态机+attempt lineage+digest 幂等已构成完整 external 链；缺的是 read projection/编排，非新 authority。
- **A3**（统一 UX + 架构分离）：UI 统一抽象 Execution Mode（PLATFORM_AI/WORKBUDDY），底层仍分别走 AIService 与 ExternalDispatch；不得互伪造。
- **A4**（Task Registry 落点）：服务端受控；现有无 registry，需新增（见 SPEC）。
- **A5**（Context Builder 复用）：ContextPackage 七域容器 + `task_package.build_allowed_context`（授权快照+敏感黑名单+批准策略门槛）+ RAG `retrieve_authorized_context`。缺：把"业务对象→授权解析→RAG→ContextPackage/TaskPackage 落库"串成一次调用的编排器。
- **A6**（Context Preview）：可展示授权类别（tender/analysis/score/strategy/product/knowledge/solution）+ 轻量摘要；不得暴露 raw system prompt/security internals/secret。
- **A7**（/assistant 定位）：独立于 job/dispatch 体系的对话式 agent 台（tools/chat/confirmations/executions）。复用其 ConfirmationPanel 两段式；execution/result 体验建在 AITaskCenter assessment 面板代价更小。
- **A8**（哪些页面应有 AI Launcher）：见 §6 矩阵；事实：现仅 Solution/Strategy（确定性）有入口。
- **A9/A10**（Task Type 支持 Platform AI / WorkBuddy）：见 §6 矩阵（SPEC 定）。
- **A11**（允许 Human Accept 写正式实体）：仅 Solution（final source=human，已有强门）。Analysis/Pricing/Selection/BidAssembly 结果只能 advisory。
- **A12**（只能 advisory 不可 formalize）：Analysis（不绕 Phase33 CONFIRMED）、Pricing（不绕 Phase34 算术权威）、Selection（不绕 Phase35 Human Match Review）、BidAssembly（不自动 Freeze）。
- **A13**（是否需新 backend projection endpoint）：是——统一 Execution Center 需要 join 三实体的只读 projection（见 SPEC，非新 authority）。
- **A14**（Retry 映射）：复用 `external_dispatch.retry` attempt lineage；需补 FAILED/EXPIRED 写入点。
- **A15**（WorkBuddy availability）：不能可靠判断；最多用 AuditLog heartbeat 最新时间戳作弱信号。
- **A16**（token/cost）：无真实持久化数据；需让 usage 从 Gateway 透传到持久层。
- **A17**（migration）：见 SPEC 结论。
- **A18**（legacy AI UX nav convergence）：legacy 页（/schemes、/strategy）导航收敛已完成（navConvergence REPLACED+隐藏）；未收敛的是三个 AI 入口孤岛（assistant/ai-tasks/external-dispatch）+ canonical SolutionWorkspace 缺章节 AI 生成能力。

---

## 6. Business Task Matrix（事实基线 + Phase37 建议）

| Task Type | Domain | Entry Point | Platform AI | WorkBuddy | Required Inputs | Formal Target | Human Accept | Priority |
|---|---|---|---|---|---|---|---|---|
| 章节生成/优化 | Solution | SolutionWorkspace | 支持（routing module_rewrite） | 支持 | CONFIRMED Analysis+ScoreCard+approved Strategy+solution outline | SolutionContent(final,human) | 是 | P0 |
| 一致性/完整性评审 | Solution | SolutionWorkspace | 已有(simulated) | 支持 | solution content+review dims | advisory（不直接写） | 否（仅参考） | P0 |
| 评分覆盖检查 | Scoring | ScoringWorkspace | 支持 | 支持 | ScoreCard+CONFIRMED Analysis | advisory | 否 | P1 |
| 策略优化建议 | Strategy | StrategyWorkspace | 支持（strategy_suggest） | 支持 | ScoreCard+能力+CONFIRMED Analysis | advisory（不绕批准） | 否 | P1 |
| 参数匹配辅助 | Selection | SelectionWorkspace | 支持（product_match） | 支持 | CONFIRMED 需求+候选产品 | advisory（不绕 Phase35 Human Match Review） | 否 | P1 |
| 报价审查建议 | Pricing | PricingWorkspace | 支持 | 支持 | LOCKED Quote+Analysis | advisory（不绕 Phase34 算术权威） | 否 | P2 |
| 组装完整性审查 | BidAssembly | BidAssemblyWorkspace | 支持 | 支持 | manifest+绑定的权威来源 | advisory（不自动 Freeze） | 否 | P2 |
| 招标分析建议 | Analysis | AnalysisCenter | 支持 | 支持 | tender document | advisory（不绕 Phase33 CONFIRMED lifecycle） | 否 | P2 |

> 未实现能力一律不标 COMPLETE。Formal Target 仅 Solution 允许写正式实体，其余均 advisory。

---

## 7. 红线事实复核
- AI 评审/模拟均带 execution_mode=simulated 标注与"非最终分"提示：已落实。
- final 强制 source=human、未批准策略不进 AI 上下文、accept 需 digest+review+simulation 齐备：已落实。
- 客户端 reviewer_id/accepted_by/tenant_id 均被服务端覆盖：已落实。
- WorkBuddy 仅经 MCP、禁 direct DB：机制已落实（mcp_tools 工具层 + launcher 进程边界）。

---

## 8. PRODUCT DECISIONS（已裁决 — 见 SPEC §30，FROZEN）

本 AUDIT 维持 ACCEPTED；以下三项 product decision 已由架构方裁决并冻结，正文见 SPEC：

- **P37-P1 RBAC = FROZEN**：不建第二套 AI permission system，复用现有 RBAC；仅证明无法安全表达时增最小码；禁止 ai.superuser / ai.all。
- **P37-P2 /assistant = FROZEN**：/assistant = GLOBAL AI EXECUTION CENTER（task-oriented）；chat 仅 secondary surface，不作正式 execution authority。
- **P37-P3 Token/Cost = FROZEN**：TOKEN USAGE = ACTUAL DATA ONLY；无 authoritative pricing 则不显示金额成本；禁止 fake cost / fake saving。

> AUDIT 的事实判定（§4 能力清单 / §5 A1-A18 / §6 Task Matrix / §7 红线）不因以上裁决改变；裁决仅冻结 SPEC 的目标态语义。
