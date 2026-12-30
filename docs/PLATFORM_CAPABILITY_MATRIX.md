# PLATFORM_CAPABILITY_MATRIX

> 18 模块 × 7 维能力矩阵。**判定规则**：只有取得对应证据才升级状态，不因"页面存在"或"接口存在"推断可用。
> 采集时间 2026-12-04 · HEAD `f41e77c` · 方法：静态解析 + 真实 Chromium 渲染冒烟
> 原始数据：`.tmp/platform-audit/{audit,backend_routes,page_api}.json`

## 状态定义

| 状态 | 判定标准 |
|---|---|
| PLANNED | 无代码 |
| CODED | 有页面或服务代码，但无入口/无接口 |
| API_READY | 后端路由存在 |
| UI_CONNECTED | 页面存在且真实调用后端（非 Mock） |
| INTEGRATION_TESTED | 有自动化测试覆盖该链路 |
| BROWSER_VERIFIED | 真实 Chromium 完成**业务闭环**（提交/持久化/刷新恢复） |
| PARTIAL / BLOCKED / NOT_RUN / FAIL | 按字面 |

## 矩阵

| # | 模块 | 路由 | 页面 | 后端 | 前端 | 项目上下文 | 浏览器（本轮） | 主要缺口 |
|---|---|---|---|---|---|---|---|---|
| 1 | AI 总览 | `/` | Home | API_READY | UI_CONNECTED | 否 | 渲染 PASS | 无 |
| 2 | 项目中心 | `/projects` `/bid-projects` `/project/:id` `/projects/:pid/workspace` | ProjectCenter / BidProjectCenter / ProjectDashboard / ProjectWorkspace | API_READY | UI_CONNECTED | **是** | 渲染 PASS | 工作台 13 分区中仍有 2 区为"未接入"占位 |
| 3 | 数据驾驶舱 | `/bid-dashboard` `/analytics` | BidDashboard / AnalyticsCenter | PARTIAL | **已接真实接口** | 否 | 渲染 PASS（含空/错态） | 中标指标无数据源，显示「—」 |
| 4 | 决策中枢 | `/projects/:pid/commander` `/workflow` | CommanderWorkspace / WorkflowDesigner | API_READY | UI_CONNECTED | 部分 | 渲染 PASS | Commander 定位为只读投影 |
| 5 | 智能投标 | `/assistant` `/ai-tasks` | Assistant / AITaskCenter | API_READY | UI_CONNECTED | 否 | 渲染 PASS | 写工具需人工确认（设计如此） |
| 6 | 招标文件分析 | `/biddoc` `/bid-intel` `/analysis/{business,technical,price}` | BidDocAnalysis / BidDocIntel / AnalysisCenter | API_READY | UI_CONNECTED | 部分 | 渲染 PASS | 分析页按招标选择，非项目维度 |
| 7 | 评分策略 | `/score-cards` `/scores` `/tender-strategies` `/strategy` | ScoringWorkspace / ScoreCenter / StrategyWorkspace / StrategyCenter | API_READY | UI_CONNECTED | 是（Score/StrategyCenter） | 渲染 PASS | — |
| 8 | 方案编制 | `/solution-workspace` `/proposal-generation` `/proposal` `/schemes` `/projects/:pid/proposal-center` | SolutionWorkspace / ProposalGenerationWorkbench / TechnicalProposal / SchemeCenter / ProposalCenter | API_READY | **已接真实接口** | 是 | 渲染 PASS（空态） | ProposalCenter 已由其它会话接入 `/api/proposal-generation/plans`；无计划数据时为空态 |
| 9 | 审查与质控 | `/quality-dashboard` `/quality-alerts` `/governance` | QualityDashboard / QualityAlerts / Governance | API_READY | UI_CONNECTED | 否 | 渲染 PASS（503 → 未包含态 + 重试） | 功能关闭时按设计返回 503 |
| 10 | 成本报价 | `/cost` `/pricing` `/price-eval` `/projects/:pid/pricing-center` | CostCenter / PricingWorkspace / PriceEvaluation / PricingCenter | API_READY | **已接真实接口** | 是 | 渲染 PASS + 写入/算价/刷新恢复 | REPAIR-02 完成：真实版本/分项/算价，三板块未接入显式标注 |
| 11 | 产品主数据 | `/knowledge` `/selection-workspace` | KnowledgeBase / SelectionWorkspace | API_READY | UI_CONNECTED | 部分 | 渲染 PASS | — |
| 12 | 产品寻源 | `/sourcing` `/selection` | SourcingCenter / **SelectionCenter** | API_READY | **静态页** | 是 | 渲染 PASS | SelectionCenter 82 行、0 state/0 取数 |
| 13 | 知识库 | `/settings/bid-knowledge-center` | BidKnowledgeCenter | API_READY | UI_CONNECTED | 否 | 渲染 PASS | — |
| 14 | 模板库 | `/templates` `/templates/builtin` | TemplateWorkspace / TemplatesCenter | API_READY | UI_CONNECTED | 否 | 渲染 PASS（两页均可达） | 已拆分为两个独立路由 |
| 15 | 投标结果 | `/results` | ResultsCenter | PARTIAL | **静态页** | 否 | 渲染 PASS | 有 state/effect 但 0 取数调用 |
| 16 | 工作台 | `/workbench/:pid` `/projects/:pid/workspace` | ScoringWorkbench / ProjectWorkspace | API_READY | UI_CONNECTED | **是** | 渲染 PASS | — |
| 17 | AI 执行中心 | `/ai-tasks` `/settings/bid-ai-center` `/settings/bid-agent-collaboration` `/projects/:pid/bid-agent-center` | AITaskCenter / **BidAICenter（Mock）** / BidAgentCollaboration / BidAgentCenter（已接 `/api/bid-agents/*`） | API_READY | **部分 Mock** | 部分 | 渲染 PASS | BidAICenter 仍 `loadMockData`；BidAgentCenter 已接真接口但仍有死按钮 |
| 18 | 系统管理 | `/users` `/platform` `/observability` `/export` `/external-dispatch` `/project-mapping` | Users / PlatformConsole / Observability / ExportCenter / ExternalDispatchCenter / ProjectMapping | API_READY | UI_CONNECTED | 否 | 渲染 PASS | — |

## 汇总

- 路由：App.jsx 有 64 个 `<Route>` 标签，解析出 63 条 path；`/templates` 重复一次 → **唯一路径 62 个**
- 页面文件 65 个（含 2 个 test），真实页面 63 个；其中真实调用后端 **57 个**，无取数 6 个
- 交互控件 404 个；**60 个既无 onClick 也无 href**
- `api.js` 方法 387 个；**51 个全前端无调用**
- 含 Mock 数据页面 5 个：BidDashboard、PricingCenter、ProposalCenter、BidAICenter、BidAgentCenter
- 使用统一项目上下文页面 13 个（列表见 `page_api.json` 同名扫描结果）
- 后端路由 558 条，分布在 67 个 router

## 判定说明（防误读）

- "渲染 PASS"仅表示路由可达、无未捕获 JS 异常、页面有内容；**不等于业务闭环通过**。
- 本轮未执行 18 模块的端到端提交/持久化/刷新恢复，相关维度一律不标 `BROWSER_VERIFIED`。
- `UI_CONNECTED` 依据是页面代码中真实调用 `api.*`，不代表该接口返回结构与页面消费完全一致。


## 2026-12-05 可观测性安全补充（REPAIR-39）

| 能力 | 状态 | 证据 |
|---|---|---|
| 结构化日志白名单 | PASS | SAFE_EXTRA_FIELDS 14 字段；未知 extra 不序列化 |
| 凭据脱敏 | PASS | Bearer/sk-/password 均 `[REDACTED]` |
| 内部异常脱敏 | PASS（修复） | 6 处 500 detail=str(e) → 统一安全 500 |
| Traces / Metrics / Alerts / Audits | PASS | 真实 API 5 端点 200，无敏感词 |
| 项目/租户隔离 | PASS | 服务端双校验，负向用例 404 |


## 2026-12-05 REPAIR-40 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| AI 任务全链路追溯 | PASS | `/api/jobs/{id}/chain`，真实 FK JOIN，跨租户 404 |
| 任务详情链路展示 | PASS | Chromium 2558 chars，无 5xx |


## 2026-12-06 REPAIR-41 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| 20 模块入口→API 连通 | PASS | Chromium 抓包：0 JS 异常、0 非 2xx |
| 驾驶舱风险信号展示 | PASS（本轮补齐） | 9 项事实值，null 显示 — |
| 后端能力无入口 | PARTIAL | 已知 1 项已修；OpenAPI 反向映射未做 |


## 2026-12-06 REPAIR-42 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| 统一错误契约 | PASS | 9 类状态码，真实 API 4 类实测 |
| 422 字段级错误 | PASS | `field_errors[query.limit]` |
| 500 脱敏 | PASS | 注入 DSN/SQL，敏感词 0 |
| 前端超时与重试语义 | PASS | 30s AbortController + retryable |
| 全量路径反向映射 | NOT_RUN | 485 条仅 41 条确认为使用 |


## 2026-12-06 REPAIR-43 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| Provider 配置/掩码 | PASS | `sk-t…7890`，原始 key 不返回 |
| Provider 停用门禁 | PASS（本轮补齐 run 侧） | preview/run 均 400 |
| 任务确认门禁 | PASS | 未 confirmed → 400 |
| 失败与重复发送 | PASS | failed 状态 + 二次 run 拒绝 |
| 外部 Provider 实调 | NOT_RUN | 遵守不外发业务资料 |


## 2026-12-06 REPAIR-44 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| 统一项目上下文 | PASS | 路由>store，无回退首项目 |
| 顶栏切换联动 | PASS（修复） | AI 任务页 5→2 条随切换 |
| 刷新恢复 | PASS | projectId=20 + 2 条任务 |
| 直接 URL 覆盖 | PASS | store 同步为 12 |


## 2026-12-06 REPAIR-45 补充
| 能力 | 状态 | 证据 |
|---|---|---|
| 服务端租户/角色授权 | PASS | 9 用例矩阵 |
| 跨租户浏览器拒绝 | PASS | 404 + 无数据 |
| 越权写 | PASS（被拒） | memberA 建项目 403 |


## 2026-12-06 REPAIR-47A-14~17 补充（异常契约与映射收口）

| 能力 | 状态 | 证据 |
|---|---|---|
| 500 不回显内部异常 | **PASS（全仓收口）** | AST 普查 29 处 `500 + str(exc)` → 余 1 处且为常量（`safe_errors.PUBLIC_INTERNAL_ERROR`）；含自检的静态守卫防回潮 |
| 授权拒绝不落 500 | **PASS** | 7 个 router 委托 `domain_error`；三条独立分支（rbac / identity_bridge / 内置 `PermissionError`）；18113 实机 403×7 |
| `HTTPException` 业务语义不被覆盖 | **PASS** | `got is original` 断言 ×7×4 状态码（400/403/404/409）；实机 403 文案未被改写 |
| 同名不同源异常不混判 | **PASS** | `proposal_generation_orchestrator.PermissionDeniedError` 仍 500，`rbac.PermissionDeniedError` 403（互不继承，有断言） |
| `retryable` 语义 | **PASS（分级）** | `RETRYABLE={429,502,503,504}`；5xx/429 恒下发显式布尔；前端缺字段即视为可重试的坑已封堵 |
| 错误映射实现唯一性 | **PASS（守卫）** | 手写三段式映射器全集恒等于 allowlist（1 条，附不可委托理由）；僵尸条目会被反向检测 |
| 质量整改业务码保留 | **PASS** | `SQLAlchemyError→503 QUALITY_REMEDIATION_STORAGE_UNAVAILABLE`、未知→500 `QUALITY_GOVERNANCE_ERROR`，仅插授权前置 |
| 知识资产审批时间落库 | **PASS（修复）** | `approved_at` 由恒 NULL → 与 `approved_by` 成对落库 |
| 资产类型契约确定性 | **PASS（修复）** | 类型能力先于存在性判定，4 组合结果一致（不支持/未知恒 400） |
| 前端构建 | PASS（本轮零前端改动） | `tsc --noEmit` exit=0；`vite build` exit=0（仓外 outDir） |
| 未知异常 → 400 回显 | **缺口（未修）** | `routers/agent_execution.py:787` `400 + str(e)`，属信息泄露路径，另立任务 |

## 2026-12-07 REPAIR-47A-21/22 补充（失败可观测性与状态机契约）

| 能力 | 状态 | 证据 |
|---|---|---|
| 审计写入失败可观测 | **PASS** | `import_intel._audit` / `scoring_workbench._audit` 由 `pass` 改为 `logger.error(event=audit.write_failed, error_code=类名)`；静态守卫禁止任何 `_audit` 失败分支只剩 `pass`（HEAD 抓红 2 处 → 工作树 0） |
| 审计失败不泄露内部细节 | **PASS** | 日志只含代码内常量（`entity_type`/`action`）与异常类名；`detail`（sha/项目号）与异常原文（SQL/DSN/路径）有断言排除 |
| 审计失败不阻断业务（策略保留） | **PASS（保留意图）** | 仍不抛出：调用点之前 service 已 commit，抛错会让已成功的写返回 5xx、客户端重试产生重复数据 |
| 审计覆盖守卫的盲区 | **已标注（静态）** | `test_phase42_audit_coverage` 全为 AST 断言，只能证明审计调用写在代码里；运行时是否真的写入需靠新增的失败日志观测 |
| 状态迁移文档契约 | **PASS（受检）** | `_DOCUMENTED_TRANSITIONS`（原 `_ALLOWED_TRANSITIONS`）补全 `CONFIRMED→SUPERSEDED` / `LOCKED→SUPERSEDED`；测试断言集合与逐条登记表**相等**且每条迁移在源码可取证件 |
| 状态机常量不得被误当策略 | **PASS（守卫）** | 断言该常量不在任何函数体内被 `Load`；一旦有人接线即变红，逼其同步更新契约与实现 |
| 迁移目标合法性 | **PASS** | 目标状态必须在 `ANALYSIS_VERSION_STATUSES` / `QUOTE_VERSION_STATUSES` 枚举内 |
| 前端构建 | PASS（本轮零前端改动） | 47A-21/22 均纯 `backend/` 改动，`tsc` / `vite build` 无需执行 |

## 2026-12-07 REPAIR-47A-23 补充（审计写入与业务事务一致性）

| 能力 | 状态 | 证据 |
|---|---|---|
| 审计与业务同一次提交（milestones） | **PASS** | `routers/milestones.py` 9 个写端点：`_audit` 前移到 `db.commit()` 之前，`record_audit(commit=True)` 即这次提交；服务层 `milestone_service` 0 处 `db.commit()`（`db.flush()` × 5） |
| 审计与业务同一次提交（logistics） | **PASS** | `routers/logistics.py` 3 个写端点（create/confirm/cancel）；`submission_service` 0 处 commit（`flush()` × 3） |
| 审计与业务同一次提交（inquiries） | **PASS** | `routers/inquiries.py` 7 个写端点（create/update/draft/send/reply/close/cancel）；`inquiry_service` 0 处 commit（`flush()` × 7），且无 smtp/requests/httpx/open 外部 I/O |
| 审计失败 ⇒ 业务回滚（失败关闭） | **PASS** | 故障注入：审计写抛 `OperationalError`（模拟审计库不可用）→ HTTP 500 且 `project_milestones=0`、`audit_logs=0`；**独立 psycopg2 连接**复核，不是只看状态码 |
| 成功路径不重复、不丢失审计 | **PASS** | 成功 → 业务 1 行 + 审计 1 行且 `entity_id` 对上；连续 3 次 → 业务 3 行、审计 3 行、`entity_id` 集合与业务 id 集合**完全相等** |
| 重试不产生重复写入 | **PASS** | 审计持续失败时连发 2 次均为 500 且业务 0 行；恢复后重发 → 仅 1 行 |
| 禁止「先提交后审计」扩散 | **PASS（守卫）** | AST 守卫扫描 `routers/*.py`：同一函数内 `_audit` 之前出现提交调用即红；`milestones`/`logistics`/`inquiries` 三模块专项断言必须为 0；余 26 站点登记在 allowlist（新增条目必须写理由） |
| 余 33 站点的事务一致性 | **缺口（有 ADR，未修）** | `docs/adr-phase-47a-23-audit-transaction.md`：selection(8)/pricing(3)/canonical(4) 因服务层内部 commit 无法路由侧修复；v11(6) 需插 `flush` + 移 `refresh`；biddoc(1)/agent_confirmation(4)/platform_executor(3) 有外部副作用。门禁 `REPAIR-47A-24` = NEEDS_APPROVAL |
| PostgreSQL 真实数据核对 | **PASS** | PG 16.15（隔离库 `r47a23`，每例前 `DROP SCHEMA public CASCADE` 重建）**19 例全绿 200.8s**：milestones 5 + inquiries 3 + logistics 3 个 DB 故障注入场景；另用独立 psycopg2 连接 `select count(*)` 复核业务表与审计表，`entity_id` 集合与业务 id 集合相等 |

## 2026-12-07 REPAIR-47A-28 补充（审计事务守卫扩面）

| 能力 | 状态 | 证据 |
|---|---|---|
| 守卫覆盖 `agent_confirmation` 的 4 个审计站点 | **PASS** | `execute_confirmed` L318/L325/L332、`consume_workflow_confirmation` L483；R1 在范围内命中**恰好 7**（4+3），逐行号登记在 `APPROVED`，未登记即红 |
| 守卫覆盖 `platform_executor` 的 3 个审计站点 | **PASS** | `execute_dispatch_platform` L146/L173/L178；L173/L178 另命中 R3（`committing_calls=job.set_job_result,job.transition_job`） |
| 守卫识别「审计与业务提交的相对顺序」 | **PASS** | R1 逐个审计点比较（非取函数首个审计点），否则 `execute_dispatch_platform` 的 L173/L178 会整段漏检（已实证修复） |
| 守卫识别服务层内部提交 | **PASS** | R3 按 `from X import f` 解析到 `backend/<X>.py` 并检查函数体提交；`job.set_job_result` 命中、`rbac.has_permission` 不误报（精度用例） |
| 守卫识别静默吞审计异常 | **PASS** | R2：`except` 体只剩 `pass`/`...` 即命中；真实模块注入得到 `[('_audit', 119)]`；日志型处理器不误报 |
| 守卫识别权限异常降级 500 | **PASS** | R4：位置参数 + `status_code=500` 关键字 + `HTTP_500_...` 名字形态均命中；映射 403 不命中。范围内当前 0 命中（规则在岗防未来引入） |
| 未批准模式不得自动放行 | **PASS** | `test_no_unregistered_findings`（未登记即红）+ `test_registry_is_not_stale`（改好必须删登记）双向闭合，allowlist 无法悄悄膨胀 |
| 与 47A-23 守卫互为交叉验证 | **PASS** | 两套**独立实现**扫描 `routers/*.py` 必须结果完全一致；47A-23 专项 19/19 全绿（未退化） |
| 7 站点的事务一致性 | **缺口（D 类，待 `REPAIR-47A-25`）** | 外部副作用（`execute_tool` / `svc.generate` 模型计费）已发生，业务已提交 → 审计失败无法回滚，只能补偿；本任务**只登记不实施** |
| 本任务数据库证据边界 | 不适用 | 纯 AST 静态分析，**零数据库行为**；未新增/未复活任何 SQLite 或 PG 事务结论 |

## 2026-12-07 REPAIR-47A-29 补充（`knowledge_traceability` 五处审计原子性）

| 能力 | 状态 | 证据 |
|---|---|---|
| 业务写入与审计写入**同一次提交** | **PASS** | 五处统一 `record_audit(..., commit=False)` + 末尾单次 `db.commit()`；`git diff --numstat` = 36/19，仅动 `knowledge_traceability.py` |
| 数据库生成 ID 供审计外键使用 | **PASS** | `create_knowledge_trace` 的 `db.flush()`（L192）发 INSERT 取自增主键、**不结束事务**；审计 `entity_id=trace.id` 指向真实行。SQLite 与 PG 双后端断言 `audit_logs.entity_id == knowledge_traces.id` |
| 审计失败 → 业务回滚 | **PASS（5/5 后端 × 2）** | 五处逐一注入审计写失败（`record_audit` 抛异常）：SQLite 与 PG 各 5 例，均断言行数**零增长**、`audit_logs` 零增长 |
| 业务失败 → 审计不独立落库 | **PASS（5/5 后端 × 2）** | 五处逐一注入业务前置失败（状态不满足 / 非 ACCEPTED / 不存在）：审计不产生任何行，且不吞异常返回成功 |
| 提交失败 → 无部分成功 | **PASS（5/5 后端 × 2）** | 注入 `db.commit()` 抛异常：业务与审计**同时消失**，`count()==0`（create）或行状态未变（update 等） |
| 重复请求不产生非预期重复行 | **PASS** | 重复 create 被业务层拒绝且表内仅 1 行；审计失败后重试成功且**只有 1 行业务**（PG 侧 `id=2` 证明回滚真实发生、sequence 不回退） |
| 守卫识别 `record_audit`（不止 `_audit`） | **PASS** | `AUDIT_ENTRY_NAMES = ("_audit", "record_audit")`；`knowledge_traceability` 五站点纳入 `scan_tree` 范围 |
| 守卫识别「审计助手自行提交」 | **PASS** | 新增 R5 `self_committing_audit_entries`：`record_audit`/`audit_write` 未传 `commit=False` 且同函数另有 `db.commit()` 即命中；当前模块 0 命中 |
| 守卫对 HEAD 原版确实抓红 | **PASS** | 同一 HEAD 代码跑守卫：R1=**5** / R5=**5** / `scan_tree`=**10**（184/250/289/319/360，与历史定位完全一致）；修复后 0/0/0 —— **不是靠 allowlist 变绿** |
| 负向控制三项真实抓红 | **PASS** | ①`db.commit()` 移回审计前 → R1 命中 `create_knowledge_trace`；②删 `commit=False`（改独立提交）→ R5 命中；③审计异常处静默吞错 → R2 命中。注入用代码锚点 + `assert mutated != text` |
| 嵌套函数不重复命中 | **PASS** | `test_nested_functions_do_not_duplicate_findings`：内层函数命中只归属内层，`_dedupe` 后无重复条目 |
| PostgreSQL 真实事务语义 | **PASS** | PG **16.15**，一次性库 `r47a29`，模块级重建 schema + 函数级 `TRUNCATE ... RESTART IDENTITY CASCADE`；**31/31 全绿 / 407.459s** |
| 独立连接核对最终状态 | **PASS** | 另开 psycopg2 连接读库（非应用 Session）：`knowledge_traces=1(id=2)`、`audit_logs=1(action=knowledge_trace.create, entity_id=2)` |
| 相关回归未退化 | **PASS（1 已知红）** | **342 / 1 失败 / 0 错误 / 0 skip / 86.7s**；唯一红 = `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（`apply_review` 被他会话未提交删除，HEAD 仍在）。**未改 `ai.py`、未改测试消除红灯** |
| 五处的生产可观测性 | **不适用（诚实边界）** | 五处函数**当前无生产调用方**（全仓 `grep` 仅 tests 调用）→ 本轮证明的是服务层事务语义，**不等于 5 个写端点已修好** |
| 语义等价性 | **PASS** | 状态机（PENDING 才能 approve/reject、仅 ACCEPTED 可 link、version 递增）全部原样；`reject` 仅把 `detail` 计算前移到审计之前，取值不变 |
| 未引入禁止形态 | **PASS** | 无独立审计 Session、无双写、无补偿队列、无 outbox；未改人工确认机制；未开放 Phase 10.4；`47A-24/25/26` 审批状态未变 |

## 2026-12-08 REPAIR-47A-30B 补充（`projects.py` 开标结果审计跨平面 + 原子性）

| 能力项 | 状态 | 证据 |
|---|---|---|
| 审计 canonical 归属正确（有显式映射） | **PASS** | 端到端 S3：`audit_logs.project_id=2`（本租户 canonical），**≠** legacy `1`、**≠** 他租户同号 `1`；SQLite 与 PG 读数一致 |
| 无映射时安全降级（不猜映射） | **PASS** | 端到端 S1：`project_id IS NULL` + `detail` 首位 `legacy_project_id=1`；桥表 0 行时本地 6 个项目全走此路径 |
| 跨平面错挂根除 | **PASS** | 负向控制 `test_legacy_passthrough_would_be_caught`：把助手换回"legacy id 透传"，审计 `project_id` 正好等于他租户同号行 → 证明断言非恒真 |
| 跨租户映射拒绝 | **PASS** | 500 + 业务 0 行 + 审计 0 行（SQLite/PG 同）；日志 `error_code=AuditProjectMappingError` |
| 映射目标缺失拒绝 | **PASS** | 指向 `biz_project=99999` → 500 + 零写入 |
| 映射歧义拒绝 | **PASS** | 注入两条链 → 助手抛 `AuditProjectMappingError` 且 200→500 零写入；真实桥通道对重复/跨租户另有 `LinkConflictError`/`LinkTenancyError`（歧义在正常数据下不可达的佐证） |
| 审计失败 → 业务回滚 | **PASS** | create 500 且业务 0 行；delete 500 且记录仍在、无删除审计 |
| 审计**已 flush 后**失败 → 两侧都不落库 | **PASS** | `test_failure_after_audit_is_flushed_persists_nothing`：调真实 helper 后再抛错，独立连接读到 0/0 |
| 业务失败 → 审计不落库 | **PASS** | 真实外键违例（`tender_id=999999`）→ 500、审计 0；并附**归因自证**（同数据手插必抛 `IntegrityError`） |
| 单次提交（R5 归零） | **PASS** | R5 **2 → 0**（原 `create:543`、`delete:579`）；R1/R2/R3 均 0 |
| 原有语义保持 | **PASS** | 名称空 400、记录不存在 404、跨租户记录 404、重复 POST 生成第二条、重复 DELETE 二次 404 |
| 双后端一致 | **PASS** | SQLite **19/19**（341.582s）+ PG **16.15** **19/19**（432.668s），均 0/0/0、exit 0 |
| 独立连接核对最终状态 | **PASS** | 全部断言走 sqlite3 直连 / psycopg2 独立连接；终态孤儿引用 0、跨租户引用 0 |
| 回归未退化 | **PASS** | **104 / 0 / 0 / 0 / exit 0 / 394.990s**；另 75 例审计基础设施仅 1 已知红（`ai.py::apply_review`，他会话 WIP，未触碰） |
| 降级路径的可聚合性 | **PARTIAL（刻意取舍）** | `project_id IS NULL` 时按项目聚合审计会漏，归属只存于 `detail`。这是"不猜映射"的代价，已在报告 §16 显式登记 |
| 500 的业务错误码契约 | **NOT DONE** | 仅 `api_errors` 日志带 `error_code`，响应体未细化；需另行授权 |
| 并发 / PG 行锁语义 | **NOT VERIFIED** | 未测并发删除同一记录；本轮结论仅覆盖单请求事务边界 |
| 全量 `pytest` | **NOT RUN** | 全量约 50 分钟且含已知红；只跑受影响集合 + 双后端专项，**不以局部全绿宣称全量通过** |

## REPAIR-47A-31 审计写入覆盖率与守卫有效性（2026-12-09）

| 能力项 | 状态 | 证据 / 说明 |
|---|---|---|
| 审计写入入口可枚举 | **PASS** | 全仓 **48** 个入口、**322** 个调用点，纯 AST 普查可复现 |
| 入口识别完整性 | **PASS（本轮修复）** | `AUDIT_ENTRY_NAMES_EXTENDED` 覆盖 13 个原不可见入口名；新增用例双向断言 |
| 属性形式调用可见 | **PASS（本轮修复）** | `self._audit(...)` 等 66 处从 100% 漏检变为可见 |
| 审计是否真的落库可检测 | **PASS（本轮新增）** | R7 检出 2 处空实现：`_log_checkpoint_to_audit`（`pass`）、`AgentAuditCenter.record_event`（只写内存） |
| 未登记入口的「业务先提交」可检测 | **PASS（本轮新增）** | R6 命中 14 处：crud 8 + proposal_generation 2（C 类真实缺陷）、auth 4（D 类设计决策） |
| 审计与业务同事务的整体覆盖率 | **PARTIAL** | A 44 / B 14 / C 23 / D 32 / U **209**；**U 占 64.9%，未定性不可视为安全** |
| 跨租户 / 跨项目归属静态校验 | **NOT IMPLEMENTED** | 无规则；只有 `routers/projects` 在运行期做 canonical 解析（47A-30B） |
| 审计写入的运行期断言 | **NOT DONE** | 静态守卫无法证明「审计行真的进了库」，需 e2e 断言，未在本轮范围 |
| 空审计实现的业务修复 | **NOT DONE** | 已登记 `REPAIR-47A-32` |
| 路由审计助手默认自提交（30 个） | **NOT DONE** | 已登记 `REPAIR-47A-34`；「审计先提交、业务后提交」原子性仍不成立 |

## REPAIR-47A-32 审计事件持久化（2026-12-10）

| 能力项 | 状态 | 证据 / 说明 |
|---|---|---|
| Agent 审计事件真实落库 | **PASS（本轮修复）** | `record_event` → `ai_execution_events`；SQLite 22/22、PG16 17/17 |
| 审计读路径反映真实库 | **PASS（本轮修复）** | `get_execution_audit` / `get_agent_audit` / `get_audit_statistics` 全部查库；内存缓冲已删除 |
| 审计不可篡改可验证 | **PASS（本轮修复）** | `verify_append_only` 逐行复算 sha256；篡改 `details_json` 后返回 False（SQLite + PG 均实测） |
| 检查点创建可审计 | **PASS（本轮修复）** | `CHECKPOINT_SAVED` 事件，`event_id=<checkpoint_id>-saved`，`execution_id` 落列 |
| 审计写入失败不静默 | **PASS** | `commit=True` rollback+raise；`commit=False` 直接上抛；无效租户被外键拒绝 |
| 重复审计记录防护 | **PASS** | `event_id` 唯一约束，重复插入 `IntegrityError`（SQLite + PG） |
| 检查点本体持久化 | **PASS（本轮修复）** | `save/load/list/delete` 全部真实读写 `execution_checkpoints`；SQLite 31/31、PG16 16/16 |
| Agent 审计写入点覆盖 | **NOT DONE** | 端点已读真实库，但生产路径无 `record_event` 调用。已登记 `REPAIR-47A-36` |
| 审计与业务同事务整体覆盖 | **PARTIAL** | 47A-31 口径不变：A 44 / B 14 / C 23 / D 32 / U 209；`REPAIR-47A-33/34` 仍 READY |

## REPAIR-47A-35 检查点本体持久化（2026-12-11）

| 能力项 | 状态 | 证据 / 说明 |
|---|---|---|
| 检查点保存真实落库 | **PASS（本轮修复）** | `save_checkpoint` → `execution_checkpoints`；SQLite 31/31、PG16 16/16 |
| 检查点加载反映真实数据 | **PASS（本轮修复）** | 无记录如实返回 `None`（旧实现返回节点全空的伪检查点） |
| 检查点列表真实查询 | **PASS（本轮修复）** | 按 `id` 升序，与库内行逐一比对一致 |
| 检查点删除真实生效 | **PASS（本轮修复）** | 返回 `True/False` 反映是否删到行；跨租户删除返回 `False` 且不删 |
| 检查点与审计同事务 | **PASS** | 检查点行 + `CHECKPOINT_SAVED` 同事务；审计失败整体回滚（0 行检查点 / 0 事件） |
| 租户隔离 | **PASS** | 读/列表/删除全部经 `_tenant_rows()`；同 `execution_id` 在两租户互不干扰 |
| 并发/多版本 | **PASS** | 同一 `execution_id` 允许多条，「最新」按自增 `id` 倒序；两会话并存不覆盖 |
| 迁移可逆与幂等 | **PASS** | `144034` upgrade/downgrade 往返 + 表已存在时不炸；head 144033 → 144034 |
| Agent 审计写入点覆盖 | **NOT DONE** | 仍待 `REPAIR-47A-36` |
| 审计与业务同事务整体覆盖 | **PARTIAL** | 47A-31 口径不变：A 44 / B 14 / C 23 / D 32 / U 209；`REPAIR-47A-33/34` 仍 READY |
## REPAIR-47A-37 迁移 144029 幂等性（2026-12-11）**COMPLETED**

| 能力项 | 状态 | 证据 / 说明 |
|---|---|---|
| 144029 upgrade 幂等 | **PASS（SQLite + PG16）** | 表不存在才建、表存在核验必要列、索引不存在才建；S1–S4/S9/S10 + G1/G4/G6 |
| 144029 downgrade 幂等 | **PASS（SQLite + PG16）** | 索引/表存在才删，缺失静默；可重复执行；S5 |
| 结构不兼容明确失败 | **PASS（SQLite + PG16）** | 缺列 / 索引列不匹配均抛 `RuntimeError`，不静默放行；S9/S10 + G8/G9 |
| 旧库 legacy 路径 | **PASS（SQLite + PG16）** | `init_db()` → `stamped` / `144034` / `biz=162`；S8 + A/B 7/7；PG G1–G5 |
| 既有数据保全 | **PASS（SQLite + PG16）** | 预建 1 行 → 迁移后逐列一致；S6 + G10（retro 1→1、finding 2→2） |
| 迁移链结构稳定 | **PASS** | 单 head `144034`、`144029→144030`、83 文件；PG 终态 163 表（业务 162） |
| 仓库回归 | **PASS** | 53 / 0 failures / 0 errors / 0 skipped / exit 0（修复前 1 failure）；`-W error` 复跑同样 53/0/0/0 |
| 144030–144034 幂等性 | **PARTIAL** | 144032/33/34 幂等；144031 upgrade、144030/144031 downgrade 有缺陷 → 47A-38/47A-39 = NEEDS_APPROVAL |
| PostgreSQL 16 验收 | **PASS 13/13** | `m1a2-pg` PostgreSQL 16.15、独立 schema `r47a37f_*`；缺索引补建、缺列失败、索引列不匹配失败、schema 清理全过 |
| public schema 零污染 | **PASS** | 表 162→162、名→OID 一致、revision 144033→144033、`retrospectives` 11→11、`findings` 19→19 |

## REPAIR-47A-38 / 47A-39 迁移幂等扩展（2026-12-13）**VERIFYING（PG16 待补）**

| 能力项 | 状态 | 证据 / 说明 |
|---|---|---|
| 144031 upgrade 索引幂等 | **PASS（SQLite）** | 索引不存在才建；已存在则核验列+顺序+唯一性，不符 `RuntimeError`；S38-2/3/4a/4b |
| 144031 部分状态收敛 | **PASS（SQLite）** | 仅 1/4 列且无索引 → 自动补齐 3 列 + 建索引；S38-5 |
| 144031 downgrade 幂等 | **PASS（SQLite）** | 索引存在才删（先核验定义），列按存在性逐个删；S38-6/7/8 |
| 144031 回填语义 | **PASS（SQLite 结构层）** | 只填 `*_id IS NULL`、不按 id 猜、不覆盖已有来源；S38-9（PG 回填 SQL 待 PG 验收） |
| 144030 upgrade 约束幂等 | **PASS（SQLite）** | 约束存在才跳、列核验；缺失补建；S39-1/2 |
| 144030 约束结构核验 | **PASS（SQLite）** | 同名约束列不匹配 → `RuntimeError`；S39-3 |
| 144030 downgrade 幂等 | **PASS（SQLite）** | 约束/列存在才删，重复降级不报错；S39-4/5/6 |
| 144030/31 部分状态 | **PASS（SQLite）** | 缺列 + 无约束时 downgrade/upgrade 均不中断；S39-7 |
| 既有业务数据保全 | **PASS（SQLite）** | 案例溯源 7/5/9 与 AI 归属 5/9/manual 均未被改写；S39-8 / S38-9 |
| 迁移链结构稳定 | **PASS** | 单 head `144034`、83 文件；两迁移 `revision`/`down_revision` 未变 |
| 仓库联合回归 | **PASS** | 75 / 0 failures / 0 errors / 0 skipped / 572.018 s / exit 0（CI 同款参数） |
| PostgreSQL 16 验收 | **UNVERIFIED** | Docker Desktop 未运行（`docker info` 连接失败、0 进程）；独立 schema 与 public 快照均未执行 |
| 生产部署 | **NOT DEPLOYED** | 代码未 stage/commit/push，未构建镜像，未部署 |

## 2026-12-13 复核修正：12-04 矩阵三项缺口已过期

> 触发：发布基线盘点（8.3）要求「不开展全仓审计」，只复核本矩阵已登记的缺口。
> 方法：跨行感知统计（`api\s*\.\s*\w+\(` 与 `fetch(` 均计入），修正单行正则 `\bapi\.\w+` 的假阴性。

| 模块 | 12-04 记录 | 2026-12-13 实测 | 修正后状态 |
|---|---|---|---|
| #15 投标结果 `ResultsCenter` | 静态页、0 取数调用 | `api.getResults()` 真实取数 + `error` 态 + 筛选 | **UI_CONNECTED** |
| #17 `BidAICenter` | 仍 `loadMockData`，部分 Mock | mock 常量全删；接 `/api/bid-knowledge/cases`、`/failures`；「AI 推荐」tab 显式 `not-implemented` | **UI_CONNECTED**（推荐维度诚实未接入） |
| #12 `SelectionCenter` | 82 行、0 state / 0 取数 | 146 行、`useState`×2、1 处取数 | **PARTIAL**（仍薄） |

全局重算（同一方法）：

| 指标 | 12-04 记录 | 2026-12-13 实测 |
|---|---|---|
| 真实页面 | 63 | 63（不含 2 个 test） |
| 零取数页面 | 6 | **0** |
| 含真实 mock 页面 | 5 | **0** |
| `api.js` 方法 | 387 | 402 |
| 全前端无调用方法 | 51 | 50 |
| `App.jsx` Route 标签 | 64（`/templates` 重复）→ 唯一 path 62 | **Route 63 / 唯一 63 / 页面文件 63 / 引用 63 / 孤儿页面 0** |
| 后端路由条数 | 558 条 / 67 router | **558 条 / 68 router**（`routers/*.py` 装饰器 554 + `main.py` 内联 4：health/liveness/readiness/spa_fallback —— 与 558 交叉验证一致） |

> 路由重复问题（`/templates` 两次）已修复，页面与路由现为严格 1:1 闭合。

**仍然成立的结论**：`BROWSER_VERIFIED` 维度全平台 `NOT_RUN`（除 REPAIR-02 成本报价单点）。
「渲染 PASS / UI_CONNECTED」不等于业务闭环，本次复核**未**提升任何模块的浏览器维度。

## 2026-12-13 C3-ARTIFACT-ROOT-01：制品下载能力的状态修正

| 维度 | 修正前 | 修正后 | 证据 |
|---|---|---|---|
| 制品存取（后端） | 按 HEAD 构建即 **全租户下载 409** | 代码/配置层缺陷已消除，本地与真实 overlay 加载均验证 | 24 例新增测试；32/32 历史制品只读回读；负向控制 `ValidationError` |
| 制品存取（部署） | 未验证 | **UNVERIFIED（仍未验证）** | Docker 不可用，容器内 200 未取到 |

**口径提醒**：本次仅修正「制品存储根解析」这一条能力链路，
**不代表**制品下载在浏览器维度、部署维度已闭环 —— `BROWSER_VERIFIED` 仍全平台 `NOT_RUN`。
