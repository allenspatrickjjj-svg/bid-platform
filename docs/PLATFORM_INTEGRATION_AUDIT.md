# PLATFORM_INTEGRATION_AUDIT

> 全平台交互与链路审计明细。所有条目由脚本从源码解析，可复算：`.tmp/platform-audit/audit.py`。
> 采集：2026-12-04 · HEAD `f41e77c`

## 1. 规模与总体数字

| 指标 | 数值 |
|---|---|
| 前端页面文件 | 65（含 2 个 test） |
| 路由 | 63 条定义 / 62 个唯一路径 |
| 交互控件（button/a/Link） | 404 |
| 无 onClick 且无 href 的控件 | 60 |
| api.js 方法 | 387 |
| 全前端无调用的 api 方法 | 51 |
| 后端路由 | 558 |
| 使用统一项目上下文的页面 | 13 |

## 2. 无动作控件（A 类：按钮存在但没有任何事件/跳转）

| 页面 | 数量 |
|---|---|
| `BidAgentCenter.jsx` | 23 |
| `ProposalCenter.jsx` | 11 |
| `PricingCenter.jsx` | 10 |
| `BidAICenter.jsx` | 8 |
| `DocumentsCenter.tsx` | 5 |
| `Assistant.tsx` | 1 |
| `ForceChangePassword.tsx` | 1 |
| `LoginPage.tsx` | 1 |

明细（页面 / 标签 / 用户可见文字）：

```
Assistant.tsx              <button> (无文字)
BidAICenter.jsx            <button> 筛选
BidAICenter.jsx            <button> 刷新推荐
BidAICenter.jsx            <button> (无文字)
BidAICenter.jsx            <button> (无文字)
BidAICenter.jsx            <button> 新增案例
BidAICenter.jsx            <button> 新增案例
BidAICenter.jsx            <button> 筛选
BidAICenter.jsx            <button> 新增推荐
BidAgentCenter.jsx         <button> 注册 Agent
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> 筛选
BidAgentCenter.jsx         <button> 新建任务
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> 刷新
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> 处理风险
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> 批量审核
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> (无文字)
BidAgentCenter.jsx         <button> 刷新
BidAgentCenter.jsx         <button> 筛选
BidAgentCenter.jsx         <button> 新建任务
DocumentsCenter.tsx        <button> (无文字)
DocumentsCenter.tsx        <button> 当前：
DocumentsCenter.tsx        <button> (无文字)
DocumentsCenter.tsx        <button> (无文字)
DocumentsCenter.tsx        <button> (无文字)
ForceChangePassword.tsx    <button> 提交中…
LoginPage.tsx              <button> 登录中…
PricingCenter.jsx          <button> 筛选
PricingCenter.jsx          <button> 新增报价项
PricingCenter.jsx          <button> (无文字)
PricingCenter.jsx          <button> (无文字)
PricingCenter.jsx          <button> (无文字)
PricingCenter.jsx          <button> 筛选
PricingCenter.jsx          <button> 新建模型
PricingCenter.jsx          <button> (无文字)
PricingCenter.jsx          <button> (无文字)
PricingCenter.jsx          <button> (无文字)
ProposalCenter.jsx         <button> 筛选
ProposalCenter.jsx         <button> 新建任务
ProposalCenter.jsx         <button> (无文字)
ProposalCenter.jsx         <button> (无文字)
ProposalCenter.jsx         <button> (无文字)
ProposalCenter.jsx         <button> 刷新
ProposalCenter.jsx         <button> 配置
ProposalCenter.jsx         <button> 已连接
ProposalCenter.jsx         <button> 未连接
ProposalCenter.jsx         <button> Mock 模式
ProposalCenter.jsx         <button> 连接中
```

## 3. 使用 Mock / 静态数据的页面（F 类）

| 页面 | 证据 |
|---|---|
| `BidDashboard.jsx` | 注释 `// Simple mock data`，无 api 调用 |
| `PricingCenter.jsx` | `mockPricingData` / `mockCostModels` 数组，15 处 mock 引用，0 api 调用 |
| `ProposalCenter.jsx` | 8 处 mock 引用，11 个按钮 0 个 onClick |
| `BidAICenter.jsx` | `loadMockData()` + `mockRecommendations`，8 个按钮无事件 |
| `BidAgentCenter.jsx` | 含 mock 数据，28 按钮仅 5 个 onClick，3 处 api 调用 |
| `SelectionCenter.tsx` | 82 行、0 useState / 0 useEffect / 0 取数，纯静态页 |

## 4. 无前端调用的 API（E 类：API 存在但前端未使用）

共 51 个。以下为清单（方法 → 路径）：

| # | api 方法 | 路径 |
|---|---|---|
| 1 | `addSelectionRequirement` | `/api/selection-versions/${versionId}/requirements` |
| 2 | `applyAnalysis` | `/api/projects/${projectId}/tasks/batch` |
| 3 | `batchTasks` | `/api/projects/${projectId}/tasks/batch` |
| 4 | `bindQuoteAnalysis` | `/api/pricing/quote-versions/${versionId}/bind-analysis` |
| 5 | `confirmAnalysisVersion` | `/api/analysis-versions/${versionId}/confirm` |
| 6 | `createAnalysisVersion` | `/api/tenders/${tenderId}/analysis/versions` |
| 7 | `createQuoteVersion` | `/api/pricing/tenders/${tenderId}/quote-versions` |
| 8 | `editAnalysisItem` | `/api/analysis-items/${itemId}` |
| 9 | `ensureQuote` | `/api/pricing/tenders/${tenderId}/quote` |
| 10 | `getApprovedVersion` | `/api/strategies/${id}/approved-version?tenant_id=${tenantId}` |
| 11 | `getAuthoritativeVersion` | `/api/selections/${selectionId}/confirmed?tenant_id=${tenantId}` |
| 12 | `getBidProject` | `/api/projects/${id}` |
| 13 | `getDocHistory` | `/api/agents/${encodeURIComponent(agentId)}/tools` |
| 14 | `getEnterprise` | `/api/enterprises/${id}` |
| 15 | `getExecutionTimeline` | `/api/ai/audit/${executionId}/timeline?tenant_id=${tenantId}` |
| 16 | `getFallbackHistory` | `/api/ai/audit/history/fallbacks?tenant_id=${tenantId}&limit=${limit}` |
| 17 | `getHumanApprovalHistory` | `/api/ai/audit/history/human-approvals?tenant_id=${tenantId}&limit=${limit}` |
| 18 | `getProviderHistory` | `/api/ai/audit/history/providers?tenant_id=${tenantId}&limit=${limit}` |
| 19 | `getResults` | `/api/knowledge/products?q=${encodeURIComponent(q)}` |
| 20 | `getScoreCard` | `/api/score-cards/${id}?tenant_id=${tenantId}` |
| 21 | `getSecurityEvents` | `/api/ai/audit/history/security?tenant_id=${tenantId}&limit=${limit}` |
| 22 | `getSelectionSnapshot` | `/api/selected-snapshots/${snapshotId}?tenant_id=${tenantId}` |
| 23 | `getSolution` | `/api/solutions/${id}?tenant_id=${tenantId}` |
| 24 | `getStrategy` | `/api/strategies/${id}?tenant_id=${tenantId}` |
| 25 | `getTender` | `/api/tenders/${id}` |
| 26 | `getTrace` | `/api/traces/${traceId}?tenant_id=${tenantId}` |
| 27 | `inqUpdateLetter` | `/api/inquiry-letters/${id}` |
| 28 | `linkAnalysisScore` | `/api/analysis-items/${itemId}/score-links` |
| 29 | `linkAnalysisStrategy` | `/api/analysis-items/${itemId}/strategy-links` |
| 30 | `linkQuoteItemSnapshot` | `/api/quote-items/${quoteItemId}/link-snapshot` |
| 31 | `listAuditEvents` | `/api/ai/audit/events?tenant_id=${tenantId}${qs ? ` |
| 32 | `listSolutionVersions` | `/api/solutions/${id}/versions?tenant_id=${tenantId}` |
| 33 | `matchAiAssist` | `/api/matches/ai-assist` |
| 34 | `msCreateMilestone` | `/api/milestones/${id}` |
| 35 | `pgGetSectionTask` | `/api/proposal-generation/section-tasks/${stId}` |
| 36 | `previewQuoteFromAnalysis` | `/api/pricing/tenders/${tenderId}/quote-preview?analysis_version_id=${analysisVer` |
| 37 | `priceMethods` | `/api/price-eval/projects/${projectId}/quotes` |
| 38 | `processJob` | `/api/jobs/${jobId}/process` |
| 39 | `projectSolutionDetail` | `/api/projects/${projectId}/solutions/${solutionId}` |
| 40 | `put` | `/api/score-cards/${cardId}/completeness` |
| 41 | `qualityAlerts` | `/api/quality/alerts?${qs}` |
| 42 | `qualitySubmitCheck` | `/api/quality/tasks/${taskId}/submit-check` |
| 43 | `saveCost` | `/api/projects/${projectId}/cost` |
| 44 | `sourcingCandidates` | `/api/sourcing/projects/${projectId}/candidates` |
| 45 | `submitAnalysisVersion` | `/api/analysis-versions/${versionId}/submit` |
| 46 | `supersedeAnalysisVersion` | `/api/analysis-versions/${versionId}/supersede` |
| 47 | `templateUpload` | `Bearer ${token}` |
| 48 | `upsertDeliveryItem` | `/api/delivery/packages/${id}/items` |
| 49 | `verifyQuoteSnapshot` | `/api/pricing/quote-versions/${versionId}/snapshot/verify?snapshot_id=${snapshotI` |
| 50 | `verifySelectionSnapshot` | `/api/selected-snapshots/${snapshotId}/verify?tenant_id=${tenantId}` |
| 51 | `workbenchTaskVersions` | `/api/workbench/tasks/${taskId}/versions` |

## 5. 重复实现与旧接口（M 类）

- `applyAnalysis` 与 `batchTasks` 指向同一路径 `/api/projects/{pid}/tasks/batch`，重复定义。
- `getSolution`(`/api/solutions/{id}`) 与 `projectSolutionDetail`(`/api/projects/{pid}/solutions/{sid}`) 并存；后者为项目级正确口径，前者仍保留租户级。
- `/templates` 在 `App.jsx` 定义两次（283 行 `TemplateWorkspace`、335 行 `TemplatesCenter`），后者永不渲染。

## 6. 前端无入口的后端能力（G 类抽样）

后端 558 条路由无法逐条与前端对齐，本轮抽取与业务主线相关的未接入项：

- `/api/analysis-items/{id}` 系列（PATCH / score-links / strategy-links）：仅 `api.js` 定义，页面无调用 → 分析条目的人工确认链路在 UI 上未接通。
- `/api/analysis-versions/{id}/confirm|submit|supersede`：同上。
- `/api/solutions/{id}/versions`：方案版本历史无页面入口。
- `/api/projects/{pid}/solutions/{sid}`：COMPAT-03 新增，UI 尚未使用（详情能力已在后端就绪）。

## 7. 运行时（Chromium 冒烟，25 条路由）

- 全部路由返回 200，页面均渲染出内容（最短 604 字符）。
- 未捕获 JS 异常：**0**。
- 5xx：**1**，为 `/quality-alerts` 调用 `/api/quality/alerts` 得到 503（功能闸门，符合预期）。
- 但该页未处理 503，界面停留在「加载中…」，属 **I 类静默失败**。

## 8. 结论

已开发未接入 / 未闭环的高优先项：
1. 5 个页面使用 Mock 或静态数据（R-01）
2. 60 个控件无任何动作（R-02）
3. `/templates` 死路由（R-03）
4. `/quality-alerts` 503 未处理（R-04）
5. 51 个 api 方法无调用，其中分析确认/方案版本属业务主线（R-05）

## 9. REPAIR-01 处置结果（2026-12-04）

| 原编号 | 问题 | 处置 | 证据 |
|---|---|---|---|
| R-03 | `/templates` 重复路由 | **FIXED**：拆为 `/templates` 与 `/templates/builtin` | 浏览器点击导航跳转 `/templates/builtin` |
| R-04 | `/quality-alerts` 503 永久加载 | **FIXED**：状态机 + 未包含提示 + 重试；改用 api 封装（原先读错租户 key） | 11/11 浏览器验收通过 |
| R-01（部分） | BidDashboard 使用硬编码数据 | **FIXED**：改接 `/api/projects` + `/api/tenders`，假中标率改为「—」 | 页面不再出现假项目名 |
| R-01（其余 4 页） | PricingCenter / ProposalCenter / BidAICenter / BidAgentCenter | **PLANNED**：后端能力已核（见 disposition 文档），未接线 | `CONTROL_DISPOSITION_REPAIR01.md` |
| R-02 | 60 个无动作控件 | 按页处置：4 个 FALSE_POSITIVE，其余 PLANNED | 同上 |
| R-05 | 51 个无调用 API | 1 个已接线（qualityAlerts），余 50 个分类保留 | `API_DISPOSITION_REPAIR01.md` |

## 10. 审计更正（2026-12-04 17:30）

**更正：关键词计数曾把注释与枚举当成 Mock 数据，导致误判。**

| 页面 | 原判定 | 复核后真实状态 | 依据 |
|---|---|---|---|
| ProposalCenter | "8 处 mock、11 按钮 0 事件" | **mock 已移除**（命中项为注释与 `workbuddyStatus='mock'` 枚举）；真实调用 `/api/proposal-generation/plans` | 源码第 38/64 行为注释；浏览器实测 200 |
| BidAgentCenter | "含 mock、23 死按钮" | **已接真实接口**（`/api/bid-agents/tasks` + `/providers`）；死按钮问题仍存在 | 浏览器实测 200 |
| BidAICenter | Mock | **仍然 Mock**（`loadMockData` + `mockRecommendations`） | 源码实测 |
| PricingCenter | Mock | 本轮已重写接入真实接口 | REPAIR-02 |
| BidDashboard | Mock | REPAIR-01 已接真实接口 | REPAIR-01 |

教训：**"mock" 关键词命中 ≠ 使用 Mock 数据**，后续审计必须检查数据是否来自 `api.*`/`fetch`，而不是数关键字。

---

# REPAIR-41 — 全平台入口与后端能力一致性审计（2026-12-06）

## 1. 方法与证据

1. 启动真实 API（隔离开发库 `bid`，迁移 144031），导出 OpenAPI：**485 个路径**。
2. Chromium 逐模块打开 20 个页面，捕获**每个页面实际发出的 /api/ 请求**、JS 异常与非 2xx。

## 2. 逐模块矩阵（入口 → 服务 → 存储）

| # | 模块 | 页面路由 | 真实 API 调用 | 后端 | 项目/租户范围 | 结论 |
|---|---|---|---|---|---|---|
| 1 | 首页总指挥台 | `/` | 4 | `/api/home` | 租户 | A |
| 2 | 作战指挥台 | `/bid-dashboard` | 4 | `/api/workbench/*` | 租户+项目 | A |
| 3 | 项目驾驶舱 | `/project/:id` | 7 | `/api/projects/{id}/dashboard` | 项目（服务端过滤） | A（本轮补风险信号） |
| 4 | 项目工作台 | `/projects/:id/workspace` | 4 | `/api/projects/{id}/context` 等 | 项目 | A |
| 5 | 招标管理 | `/tenders` | 7 | `/api/tenants/{t}/tenders` | 租户 | A |
| 6 | 智能导入 | `/biddoc` | 6 | `/api/import/*` | 租户（提交时建项） | A |
| 7 | 技术分析 | `/analysis/technical` | 6 | `/api/tenders/{id}/analysis*` | 招标 | A |
| 8 | 方案编制 | `/proposal-generation` | 5 | `/api/proposal-generation/*` | 租户 | A（生成需 Provider 配置） |
| 9 | 报价中心 | `/pricing` | 10 | `/api/pricing/*` | 招标 | A |
| 10 | 流程编排 | `/workflow` | 6 | `/api/workflow/*` | 租户 | A（仅试运行，持久化 ADR-A） |
| 11 | 投标智能助手 | `/assistant` | 6 | `/api/assistant/*` | 租户 | A |
| 12 | AI 任务确收 | `/ai-tasks` | 7 | `/api/tenants/{t}/jobs`、`/api/jobs/{id}/chain` | 租户+项目 | A |
| 13 | 飞轮复盘 | `/retrospective` | 8 | `/api/retrospectives`、`/api/cases` | 租户+项目 | A |
| 14 | 交付成果包 | `/delivery` | 5 | `/api/delivery/packages` | 项目 | A |
| 15 | 可观测性 | `/observability` | 8 | traces/metrics/alerts/audits | 租户 | A |
| 16 | 治理中心 | `/platform` | 5 | `/api/governance/*` | 租户 | A（首 grant 需 ADR-C） |
| 17 | AI Provider | `/ai-providers` | 5 | `/api/ai-providers` | 租户 | A |
| 18 | AI 平台配置 | `/settings/bid-ai-center` | 5 | 同 17 + 知识资产 | 租户 | A/B（推荐能力 F） |
| 19 | 案例与知识 | `/settings/bid-knowledge-center` | 5 | `/api/bid-knowledge/*` | 租户 | A |
| 20 | 选型中心 | `/selection` | 6 | `/api/selections` | 招标 | A |

**结果：20/20 页面真实发起 API 请求，0 JS 异常，0 非 2xx。**

## 3. 分类结论

| 类别 | 数量 | 说明 |
|---|---|---|
| A 完整 | 18 | 入口 → API → 服务 → 表 均通 |
| B 后端有、前端缺 | 1 → **已修** | 驾驶舱 `risk_signals`（后端早已返回，UI 只写"未建模"） |
| C 前端有、后端缺 | 0 | 未发现调用未注册端点的入口 |
| D 两端都不完整 | 0 | 本轮未发现 |
| E 需架构决策 | 3 | 流程持久化（ADR-A）、治理员初始化（ADR-C）、风险等级（ADR-G） |
| F 规划中（已显式标注） | 3 | AI 推荐、WorkBuddy 健康探测、知识资产写接口 |

## 4. Mock / 占位核实

`grep` 命中 `mock/未接入/尚未接入` 的 10 个页面逐一确认：
均为**已移除 Mock 后的诚实占位**（注释说明 + 空态 + disabled 按钮带 title），
没有发现以 Mock 数据冒充业务结果、也没有发现假成功提示。

## 5. 本轮修复

| 问题 | 级别 | 修复 | 证据 |
|---|---|---|---|
| 驾驶舱不展示风险信号 | P1（B 类） | `ProjectDashboard` 增「风险信号（事实值，非等级）」区块，null 显示 `—` | Chromium：9 项信号渲染，无 NaN/undefined |

## 6. 未验证 / 不冒充

- 每个模块的**全部写按钮**未逐一执行（本轮抽验渲染 + 既有闭环证据），标 PARTIAL。
- "后端能力无前端入口"只做了已知项核对，未做 OpenAPI 全量反向映射（485 路径），标 NOT_RUN。

---

# REPAIR-42 — API 契约与错误状态统一（2026-12-06）

## 1. 契约现状与实施

新增 `backend/api_errors.py` 并注册到 `main.py`：

| 状态 | error_code | 说明 |
|---|---|---|
| 400 | BAD_REQUEST | 参数/业务错误 |
| 401 | UNAUTHORIZED | 未认证（detail 保留，前端仍跳登录） |
| 403 | FORBIDDEN | 无权限 |
| 404 | NOT_FOUND | 不存在或隔离隐藏 |
| 409 | CONFLICT / 业务码 | 保留业务语义（如 `DUPLICATE_PROJECT_CODE`） |
| 422 | VALIDATION_ERROR | 附 `field_errors[{field,message,type}]` |
| 429 | RATE_LIMITED | `retryable=true` |
| 500 | INTERNAL_ERROR | 固定文案「服务暂时不可用」，不含异常串 |
| 503 | DB_POOL_TIMEOUT / SERVICE_UNAVAILABLE | `retryable=true` + `Retry-After` |

响应体：`{detail(兼容), message, error_code, field_errors?, retryable?}`；
**成功响应结构完全未改**（`test_success_shape_unchanged`）。

## 2. 真实 API 实测

| 场景 | 结果 |
|---|---|
| 未登录 | 401 `UNAUTHORIZED` |
| 不存在项目 | 404 `NOT_FOUND` |
| `limit=abc` | 422 `VALIDATION_ERROR` + `field_errors[query.limit]` |
| 重复项目编号 | 409 `DUPLICATE_PROJECT_CODE` |
| 内部异常（注入 DSN/SQL） | 500 `INTERNAL_ERROR`，敏感词 0 命中 |

## 3. 前端统一处理

`api.js`：
- 30s 超时（`AbortController`），超时/网络失败 → `status=0`、`retryable=true`；
- 状态码 → 中文提示映射（400/401/403/404/409/422/429/500/503/0）；
- 错误对象携带 `status / errorCode / retryable / fieldErrors / hint`；
- 兼容既有 `err.message` 文本与 401 跳登录行为。

## 4. 浏览器回归

20 个模块路由：**render_pass=20/20，JS 异常 0，非 2xx 0**；已观测前端真实使用端点 **41** 个。

## 5. OpenAPI 反向盘点（口径修正）

- 后端注册路径：**485**
- 本轮 20 个页面实际调用：**41**（A 类，已确认使用）
- 其余 444 条：**未分类**（可能属内部调用/外部集成/规划/遗留），
  **未删除任何接口**，也未据"无前端调用"下结论。

> 修正 REPAIR-41 口径：模块数 20、问题数（B 类）1、ADR 门禁 3 是三个不同维度，
> 不能相加或互相替代。

## 6. 未验证

- 全量 485 路径逐条反向映射（B/C/D/E 分类）→ **NOT_RUN**
- 429 限流：当前未配置限流中间件，契约已支持但无真实触发路径 → **未验证**


## REPAIR-47A 补充
- 端点全表：`docs/API_DISPOSITION_REPAIR47A.md`（559 行，含模块/权限/模型/测试/风险/分类）。
- **未**把 U 强改为 B/D；B/D 结论仍需人工逐条判定。
