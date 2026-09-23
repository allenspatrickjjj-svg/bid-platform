# Phase 31 — V1.2 Product Planning & Gap Discovery (READ-ONLY)

> 基线：RELEASE = `v1.1.0`（annotated → `be6b6b7`）；POST-RELEASE MASTER = `7b2bdcc`。
> 本阶段严格 READ-ONLY：不改代码 / 不建 migration / 不改数据库 / 不动 v1.1.0 tag / 不启动实现。
> 仅产出 V1.2 能力盘点、优先级与 Phase 提案。PRODUCTION DEPLOYMENT = NOT AUTHORIZED；CLOUD MIGRATION = DEFERRED。

---

## 0. 基线核对（真实 Git / 文档）

| 项 | 值 | 核验 |
|---|---|---|
| HEAD | `7b2bdcc7395311d205653362fbbe0bdb1edba9a4` | `git rev-parse HEAD` |
| REMOTE master | `7b2bdcc…`（与 HEAD 一致） | `git ls-remote origin master` |
| WORKTREE | clean | `git status --short`（空） |
| VERSION | `1.1.0` | `cat VERSION` |
| tag v1.1.0 | 本地 deref → `be6b6b76959c16cd88394b6c3c4770c1ad21531c`；远程 annotated `d7cafe7…` | `git rev-list -n1 v1.1.0` / `git ls-remote --tags origin v1.1.0` |
| v1.1.0 INTEGRITY | ✅ tag 精确指向 release commit；version 四件套一致（VERSION/package/main.py/CHANGELOG [1.1.0]） | verify_release 契约 |

文档已读：PROJECT_CONTEXT / docs/roadmap / docs/PROJECT_STATUS / WORK_HANDOFF / CHANGELOG / docs/WORK_AUTONOMY。
**注**：指令点名的 `docs/AUTONOMOUS_ENGINEERING_PROTOCOL.md` **不存在**；现存为 `docs/WORK_AUTONOMY.md`（已读，同等效力）。

---

## 1. V1.2 产品能力盘点（按业务闭环判，不按页面存在判）

判定维度：BUSINESS CLOSED LOOP / REAL DATA / REAL API / REAL DATABASE / REAL USER ACTION / REAL AUDIT / TENANT SAFE / TESTED。
九层：UI / API / Service / DB / Audit / RBAC / AI / Test / E2E。**缺任一层 ≠ COMPLETE。**

### 全局结构事实（贯穿所有模块）

1. **双轨 schema 并存且未打通**（最大结构性断链）：
   legacy 轨（`Project/ScoreItem/Product/ProductSpec/BidTask/Inquiry/SchemeModule/CostQuote/BidResult/BidDocument`，`models.py:186-363`，`LegacyTenantOwned` 混入）被 ProjectCenter/ScoreCenter/AnalysisCenter/SourcingCenter/SelectionCenter/CostCenter/InquiryCenter/ResultsCenter/SchemeCenter/StrategyCenter/BidDocAnalysis 消费；
   作战轨（`Tenant/BizProject/Tender/ScoreCard/BizScoreItem/TenderStrategy/Solution/ReviewResult/ScoreSimulation/ResultReview/BidDecision/SubmissionSnapshot`，`models.py:366+`）被 BidProjectCenter/TenderCenter/ScoringWorkspace/StrategyWorkspace/SolutionWorkspace/DocumentsCenter 消费。
   **两轨同名业务域（项目/评分/招标/方案/策略/结果）在同库并存、无外键、无数据桥**——同一租户在新旧界面看到的数据互不相同（`models.py:651,673` 官方注释「并存不混用」）。真实用户按 1→24 顺序操作时在「招标作战中心」与「评审与评分中心」之间断链。
2. **AuditLog 覆盖≈0**：`AuditLog`（`models.py:1348`）+ `record_audit`（`observability.py:188`）存在，但业务路由无人调用，全仓仅 `mcp_tools.py:273` 写审计。
3. **RBAC 名存实亡**：11 个权限点（`rbac.py:60-74`）只有 2 处 `assert_permission`（`flywheel.py:162` knowledge.deposit、`workspace.py:414` review.accept）；其余业务写靠 `require_role("manager")` 三档粗角色（`auth.py:225`）。无 decision/submit/result/sourcing/inquiry 权限点。
4. **v11 执行域全线无测试**：bid_document_artifacts / bid_decisions / submission_snapshots / submission_evidence / product_quote_snapshots 五表对应 `routers/v11.py` 无后端测试、无 E2E。
5. **前端写操作硬编码 `tenant_id: 1`**（`api.js` 14 处：L184-240），读操作走 `defaultTenant()`（`api.js:8`）——读写租户口径不一致，多租户下写恒定落租户 1。

### 模块分类（24 闭环阶段）

| # | 阶段 | CURRENT STATUS | 关键缺口（file:line） |
|---|---|---|---|
| 1 | 项目机会 | PARTIAL | 作战项目档案真实（BidProjectCenter/bidops/enterprise）；但「商机线索捕获/公告订阅」无；Audit✗ RBAC△ AI✗ |
| 2 | Bid/No-Bid | PARTIAL | 表+API真实（`bid_decisions` `v11.py:39-49`），UI 仅 DocumentsCenter 内嵌；decided_by 取自请求体（`v11.py:42`）未绑服务端身份；Service✗ Audit✗ RBAC✗ AI✗ Test✗ E2E✗ |
| 3 | 招标文件导入 | COMPLETE- | TenderCenter/BidDocAnalysis/biddoc+docparse/RAG 引用真实；Audit✗ RBAC△ |
| 4 | 商务分析 | PLACEHOLDER+ | AnalysisCenter cat=商务 = score_items 分类只读投影（`AnalysisCenter.tsx:43-64`）；无条款结构化/引用原文持久化/人工确认；Service✗ Audit✗ Test△ E2E✗ |
| 5 | 技术分析 | PLACEHOLDER+ | 同 #4 cat=技术 |
| 6 | 价格分析 | PLACEHOLDER+ | `/analysis/price` 读 category=价格 评分项，与报价/成本无关；测算在 `crud.py:57-68 _recalc_cost`；AI✗ Service✗ |
| 7 | 评分标准拆解 | COMPLETE- | ScoringWorkspace+ScoreCenter 双套；scoring.py 加权引擎真实；Audit✗ RBAC△（无 score.write 权限点） |
| 8 | 风险/疑问 | PARTIAL | Project.risk_level + Home 雷达 ✓；SWOT Risk 表 ✓；inquiries 表+CRUD ✓；但 risk_review AI 占位（routing.json:68 零调用方）；风险双轨（Project.risk_level vs Risk 表）不统一 |
| 9 | 问询函 | PLACEHOLDER | inquiries CRUD 真实，但**问询函生成 = 前端字符串拼接**（`InquiryCenter.tsx:49-67 genLetter()`，硬编码"2026年9月"），不调后端/AI、不落库、无发函跟踪；TemplatesCenter 问询函模板静态（`TemplatesCenter.tsx:10-19`） |
| 10 | 投标策略 | COMPLETE- | StrategyWorkspace+StrategyCenter；strategy.py 452 行+版本审批流真实；Audit✗ RBAC△ |
| 11 | 产品寻源 | PARTIAL | SourcingCenter spec 核对+状态推进真实；product_match AI 占位（routing.json:54 零调用方）；Service✗ Audit✗ |
| 12 | 指标匹配 | PLACEHOLDER+ | `capability.py` 实为企业资质非指标匹配；真正匹配 = `ProductSpec.match_status` 人工枚举（`SourcingCenter.tsx`）；**requirement↔spec 无自动比对、无 mapping 表**；product_match 占位 |
| 13 | 产品选型 | PARTIAL | 页面真实渲染但评分=「待评估」占位（`SelectionCenter.tsx:27-30` 源码自承）；综合评分/选型依据/产品风险/权重 全缺；Service✗ DB△ Audit✗ AI✗ |
| 14 | 成本/报价 | COMPLETE- | CostCenter 台账+CSV+`_recalc_cost`+quote-snapshot 真实；AI✗ Audit✗；quote-snapshot 无测试 |
| 15 | 技术方案 | COMPLETE- | SolutionWorkspace+SchemeCenter；solution.py 六表+final 仅 human（`solution.py:216-229`）；Audit✗ RBAC△ |
| 16 | AI Review | COMPLETE- | review.py 468 行 10 维；UI 嵌入式；Audit✗ RBAC△ |
| 17 | Score Simulation | COMPLETE- | simulation.py+score_simulations；明示"非最终评分"；Audit✗ |
| 18 | Human Final | COMPLETE- | 红线最严：workspace.py:414 `assert_permission review.accept`+require_principal；solution.py AI 不得产 final；ResultReview 即审计但非 AuditLog |
| 19 | 投标文件组装 | PLACEHOLDER | BidDocumentArtifact 仅"登记 content_ref 字符串"（`v11.py:36`）；**无组装引擎/模板渲染/DOCX·PDF 导出/目录生成**；TemplatesCenter 整页静态+假按钮（`TemplatesCenter.tsx:10-19,38-41`） |
| 20 | 打印/封装/递交/异地开标 | **MISSING（整体）** | 业务代码零命中（grep 打印/封装/递交/异地开标/密封=0）；仅 `open_time` 字段；`v11.py:51 /submit` 是内部留档非对外递交；标书离开系统后无产品承载 |
| 21 | 投标结果 | COMPLETE- | ResultsCenter+results.py+v11 result evidence；但 BidResult vs SubmissionEvidence 双轨互不同步；Audit✗ |
| 22 | 中标/排名/金额统计 | COMPLETE- | AnalyticsCenter+stats.py 真实聚合；但标题"AI 决策"为标题党（无 AI 调用）；结果双轨致统计口径分裂 |
| 23 | 项目复盘 | COMPLETE- | RetrospectiveCenter+flywheel 编排；Audit△ RBAC△ |
| 24 | Knowledge Deposit | COMPLETE- | 红线最严：flywheel.py:160-162 `require_principal`+`assert_permission knowledge.deposit`；幂等 `uq_kb_accepted_final`；Audit△ |

**结论：无任一阶段九层全齐。** 最完整 = 18/24（仅差 AuditLog）；最断 = **20（全缺）/ 9 / 19 / 12 / 13**，及贯穿全程的双轨断裂。

---

## 2. V1.1 已知延期项深审（A/B/C）

### A. AnalysisCenter 深化
- 事实：40 行纯静态只读卡片页，同组件按 cat 复用三次（`App.jsx:188-190`），唯一数据源 = dashboard 按 `category` 过滤的 score_items（`AnalysisCenter.tsx:43,47`）。商务/技术/价格**不是三个独立能力**，是同一份 score_items 的三个过滤视图。
- 链路核查：招标文件→解析存在（biddoc.py:231）；解析→分类评分项存在；但**条款结构化（商务/技术/价格独立领域对象）缺失**、**引用原文落库丢失**（`crud.py:362-373` 不存 citation）、**人工确认缺失**（ScoreItem 无 confirmed 字段）。Risk/TenderStrategy 域模型存在但与 legacy score_items **无关联键**。
- 只读限制 = 页面无任何写操作/按钮/表单（69 行仅读 dashboard）。
- GAP：条款结构化 + 引用原文持久化 + 条款级风险/策略挂接 + 人工确认 四层全缺；E2E 0 覆盖 `/analysis/*`。

### B. Price Analysis 独立化
- 逐项：产品成本/投标单价/毛利/预算 = 真实 DB（`models.py:249,250,199,728`）；**招标控制价缺失**（仅示例文本 `biddoc.py:52`）；**报价结构/分项报价缺失**（无 BOQ 模型）；**税费完全缺失**（grep 0）；**竞争报价策略与价格零关联**（`TenderStrategy.competitive_strategy` `models.py:884` 不连报价）；**报价版本 PARTIAL**（ProductQuoteSnapshot 快照式无 version_no/lock）；**报价锁定缺失**；**提交快照真实**（`SubmissionSnapshot` sha256 digest `v11.py:63-66`）。
- 结论：当前是「台账+快照存证」非「价格分析」。CostCenter 与 v11 quote-snapshot 是两条互不引用链；v11 端点 0 后端测试。

### C. SelectionCenter 真实评分
- 现状：评分=「待评估」（`SelectionCenter.tsx:30,57`），理由=状态派生文案，守卫测试防伪造（`no-hardcoded-score.test.tsx`）。
- 真实评分输入核查：产品/品牌/型号/厂家/我方指标(ProductSpec)/人工符合判定(match_status)/成本 = 真实；但**招标指标 requirement_value 是手抄文本、无 FK 挂 Requirement**（`models.py:265`）；**产品级风险无模型**；**综合评分/选型依据/权重无模型**；`compared_count` 是死字段（`crud.py:315` 恒 0）。
- GAP：缺 ProductSpec→Requirement 关联 + 产品风险模型 + ProductSelectionScore/SelectionDecision 持久化 + 规则化评分服务 + 选型依据自动生成。

---

## 3. 首页 / 项目驾驶舱（真实数据核验）

12 问：**5 真实 / 2 口径部分 / 5 缺失**。

| 真实 | 部分（口径） | 缺失 |
|---|---|---|
| 项目总数、快截止(7天)、有风险、中标金额、中标率 | 待审批（用 BidTask 充数，口径不符）、本年度中标数（stats 有但不按年度、不在首页） | 方案未完成、评分点未覆盖、产品未定型、报价未锁定、AI 任务执行中 |

残留静态/伪造（V1.1 清理后仍有）：
- `Home.tsx:96` **硬编码「开标 6 个」**（静态文案）。
- `home.py:23` `month_bids: len(projects)` 口径错误（全部项目当本月）。
- `home.py:55` `recent = []` 最近使用恒空。
- `home.py:40` AI 建议卡 = 模板拼接非 LLM。
- `App.jsx:61,74` 侧边栏 badge 写死 `'12'`/`'3'`；`App.jsx:45` 项目驾驶舱入口写死 `/project/1`。

---

## 4. AI / WorkBuddy V1.2 产品化（UX 层，协议不重审）

| UX 缺口 | 事实 |
|---|---|
| **GAP-1.1（致命）** 任务包无产品化创建入口 | `create_dispatch` 要求已存在 task_id（`external_dispatch.py:61-62`），但 `create_task_package()`（`task_package.py:154`）无 HTTP/UI 入口，仅 workflow 副作用产生；业务用户无从获得 task_id |
| GAP-1.2 Dispatch 表单是开发者级裸字段 | `ExternalDispatchCenter.tsx:92-99` 手输 task_id + requested_by（默认 `'human'`），无下拉/项目上下文/目标描述 |
| GAP-1.3 WorkBuddy 连接 = 100% 手工 | `docs/MCP-WORKBUDDY-SETUP.md:31-122` 手编 `~/.workbuddy/mcp.json`+64位 token+launcher env+重启；产品内无连接器管理/状态/一键安装 |
| GAP-1.4 模型/provider 配置 = 文件操作 | `packages/config/*.json` 无管理 UI |
| GAP-1.5 无实时性/无执行日志 | 两页 useEffect 仅手动刷新；Attempt 只有状态标签无日志流 |
| GAP-1.6 无平台内置 executor 兜底 | 页面写死 executor=WorkBuddy（`ExternalDispatchCenter.tsx:71`）；不装 WorkBuddy 任务永远停 DISPATCHED |
| 孤儿页面 | ExternalDispatchCenter 有 Route（`App.jsx:202`）但侧边栏 MODULES 无入口 |

Review/Simulation/Human Accept 面已完整可用（assessment 门控 + Human Accept）。

---

## 5. 项目执行与时间控制（不实现，只评优先级）

已存在：`Project.deadline/open_time/days_left`（`models.py:200,201,210`）、`Tender.bid_deadline/open_time`（`models.py:729,730`）、`BidTask.deadline`（`models.py:279`）、12 阶段 Stepper（无时间）。
**完全缺失（11/14）**：开标地点字段、文件定稿时间、打印时间、封装时间、出发时间、交通方式、异地住宿、到达安全余量、远程开标准备、CA·UKey、电子投标上传回执、最终递交确认。
**提醒/通知 = 零基础设施**（无 Reminder/Notification 表/服务/通道；`alerting.py:63` 仅面向 AI 指标）。

---

## 6. Legacy / Duplicate Cleanup（只报告，不删除）

- **mock/hardcoded/static**：LoginPage DEMO_ACCOUNTS+`123456`（`LoginPage.tsx:6-10`/`seed.py:163,227`）；demo_flywheel 启动注入演示业务（`demo_flywheel.py:45-48`）；biddoc `SAMPLE_DOC` 内置示例招标文件（`biddoc.py:27-41`）；ai.py `_fake_rewrite` simulated 兜底（`ai.py:171-172`）；tender_ops `_deferred_placeholder` 以 `ok:True` 冒充成功（`tender_ops.py:170-183`）；App.jsx badge `'12'`/`'3'` + `/project/1`；api.js 14 处 `tenant_id:1`；WorkflowDesigner `wf-demo`；Home `recent=[]`+模板建议。
- **TODO/FIXME**：全仓 0 命中（缺口以中文「V1.2 候选」注释形式存在）。
- **deprecated 未收口**：`llm.py` 仍被 3 处引用（`ai.py:15`/`biddoc.py:19`/`agent_console.py:169`）作 legacy 回退通道；`ai/service.py:266-319` 三级桥含 legacy。
- **双轨并行（同侧边栏两套入口）**：方案 SchemeCenter↔SolutionWorkspace；评分 ScoreCenter↔ScoringWorkspace；策略 StrategyCenter↔StrategyWorkspace；招标 BidDocAnalysis+AnalysisCenter↔TenderCenter；项目 ProjectCenter+ProjectDashboard↔BidProjectCenter。后端 crud/projects/ai/biddoc 与 bidops/workspace/scorestrategy/v11 全同时挂载（`main.py:165,175-178`）。
- **孤儿页面**：ExternalDispatchCenter（路由可达、侧边栏不可达）。

---

## 7. V1.2 Capability Matrix

| MODULE | CURRENT STATUS | USER VALUE | UI | API | Service | DB | RBAC | AUDIT | AI | TEST | E2E | GAP | RECOMMENDED V1.2 ACTION |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 商务/技术/价格分析 | PLACEHOLDER+ | 高 | △ | △ | ✗ | △ | ✗ | ✗ | △ | △ | ✗ | 条款结构化/引用/确认/独立服务 | P0：三独立分析域+引用原文+人工确认 |
| Price Analysis 独立 | PARTIAL | 高 | △ | △ | △ | △ | △ | △ | ✗ | △ | △ | 控制价/分项/税费/版本/锁定/评分办法 | P0：定价引擎+报价版本链+锁定 |
| Selection 真实评分 | PARTIAL | 高 | △ | △ | ✗ | △ | △ | ✗ | ✗ | △ | △ | spec↔requirement/评分模型/依据/风险 | P0：规则化可解释评分+SelectionDecision |
| 投标文件组装 | PLACEHOLDER | 高 | △ | △ | ✗ | △ | ✗ | ✗ | ✗ | ✗ | ✗ | 组装引擎/模板渲染/导出 | P0：组装+DOCX/PDF 导出 |
| 打印/封装/递交/开标 | **MISSING** | 高 | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | 整体缺失 | P1：递交/物流里程碑域 |
| AI Task 创建/派发 UX | PARTIAL | 高 | △ | ✗ | △ | ✓ | △ | △ | △ | ✗ | ✗ | 任务包创建入口/executor 选择/连接器 UI | P0：创建向导+一键 dispatch+连接器管理 |
| 首页驾驶舱 | PARTIAL | 高 | △ | △ | △ | ✓ | △ | ✗ | △ | △ | ✗ | 6 类聚合缺失+静态文案+口径错 | P0：补聚合+去静态 |
| 项目时间控制/提醒 | MISSING | 中 | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | Milestone/Reminder 零基础设施 | P1：里程碑+提醒 |
| 问询函 | PLACEHOLDER | 中 | △ | ✗ | ✗ | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | 生成=前端拼接不落库 | P1：AI 起草+落库+发函跟踪 |
| 指标匹配 AI | PLACEHOLDER+ | 中 | △ | ✗ | ✗ | △ | ✗ | ✗ | ✗ | ✗ | △ | product_match 零调用/无自动比对 | P1：requirement↔spec 自动比对 |
| 双轨合一 | LEGACY/DUPLICATED | 高 | ✗ | ✗ | ✗ | ✗ | — | — | — | — | — | legacy↔作战域无数据桥 | P0/P1：数据桥或迁移收敛 |
| AuditLog 横切 | PARTIAL | 中 | — | — | △ | ✓ | — | ✗ | — | — | — | record_audit 无人调用 | P1：业务写全量审计 |
| RBAC 权限点 | PARTIAL | 中 | — | — | ✓ | ✓ | △ | — | — | ✓ | △ | 11 点仅 2 assert；关键动作无权限 | P1：关键动作权限点+身份绑定 |
| 结果双轨 | DUPLICATED | 中 | ✓ | ✓ | ✗ | ✓ | ✗ | ✗ | ✗ | △ | △ | BidResult↔SubmissionEvidence 不同步 | P1：结果口径统一 |

（✓实质存在 △部分/占位 ✗缺失 —无该层）

---

## 8. 优先级归并（不按开发难度降级）

- **P0 — 阻断真实投标业务闭环**：
  1. 双轨合一（legacy↔作战域数据桥/迁移）—— 贯穿全程断链，最高业务阻断。
  2. AnalysisCenter 三独立分析域（条款结构化+引用原文+人工确认）。
  3. Price Analysis 独立化（控制价/分项/税费/报价版本/锁定/价格评分办法）。
  4. SelectionCenter 真实可解释评分（spec↔requirement+评分模型+依据）。
  5. 投标文件组装（组装引擎+模板渲染+导出）。
  6. AI Task 创建/派发 UX（任务包创建入口+一键 dispatch+连接器管理）。
  7. 首页驾驶舱补全（6 类聚合+去静态文案+口径修正）。

- **P1 — 明显影响业务效率**：
  8. 项目时间控制 + 提醒/通知基础设施（Milestone+Reminder）。
  9. 递交/封装/开标物流域（阶段 20，依赖里程碑域）。
  10. 问询函 AI 起草+落库+发函跟踪。
  11. 指标匹配自动比对（product_match 接线）。
  12. AuditLog 业务写全量覆盖。
  13. RBAC 关键动作权限点+服务端身份绑定（decided_by/submitted_by）。
  14. 结果双轨口径统一。

- **P2 — 产品深化**：TemplatesCenter 真实模板库；AnalyticsCenter 真 AI 决策；平台内置 executor 兜底；执行状态轮询/日志流；llm.py deprecated 收口。

- **P3 — Future**：生产部署/云迁移（已 DEFERRED）、多 executor 注册表生态、供应商库、商机公告订阅。

---

## 9. V1.2 Phase Proposal（不开始实现）

> 每个 Phase 给 Goal/Scope/Non-goals/Data model/API/UI/AI/Security/Acceptance/Dependencies。不凑数人为拆分。

### Phase 32 — 投标业务单轨化（legacy↔作战域数据桥与读收敛）〔P0〕
- **Goal**：消除双轨断链，使用户在作战域建的 Tender/ScoreCard/Solution 能驱动分析与评分，业务数据单一事实源。
- **Scope**：建立 legacy Project↔BizProject、legacy ScoreItem↔BizScoreItem、ProductSpec↔Requirement 的显式关联/迁移桥；统一读口径（dashboard/分析/评分同源）；v11 端点补后端测试。
- **Non-goals**：不删除 legacy 表/页面（仅桥接+读收敛）；不改 v1.1.0 tag；不动生产。
- **Data model impact**：新增关联列/桥表 + Alembic migration（append-only）。
- **API impact**：读聚合端点统一；v11 测试补齐。
- **UI impact**：AnalysisCenter/ScoreCenter/SelectionCenter 改读作战域。
- **AI impact**：无（数据层）。
- **Security boundary**：桥接不放宽 tenant/RBAC；legacy tenant guard 与 v11 fail-closed 并存。
- **Acceptance**：同一租户在新旧界面读同一份业务数据；v11 端点 ≥ 后端测试覆盖；CI 全绿。
- **Dependencies**：无（V1.2 起点）。

### Phase 33 — 分析三域独立化 + 引用原文 + 人工确认（商务/技术/价格）〔P0〕
- **Goal**：把 AnalysisCenter 从 score_items 分类投影升级为三个独立分析能力（条款结构化→风险→响应策略→引用原文→人工确认）。
- **Scope**：商务/技术/价格独立领域模型（条款级，含 source_ref）；解析落库保留 citation；条款级人工确认+审计；分析服务层+专用端点。
- **Non-goals**：不接 AI 自动分析（先结构化）；不改评分引擎。
- **Data model impact**：新增三域条款表 + migration；复用 Requirement.source_ref（`models.py:786`）。
- **API impact**：新增 `/api/analysis/{commercial,technical,price}` 端点。
- **UI impact**：三页各自独立工作台（非共享投影）。
- **AI impact**：可选 biddoc 解析接线（保留引用）。
- **Security boundary**：条款确认带服务端身份+AuditLog；tenant fail-closed。
- **Acceptance**：每域条款可定位原文、可挂风险/策略、可人工确认留痕；E2E 覆盖 `/analysis/*` 三页。
- **Dependencies**：Phase 32（数据单轨）。

### Phase 34 — 定价引擎独立化（Price Analysis）〔P0〕
- **Goal**：从「台账+快照」升级为「价格分析」：控制价/分项/税费/报价版本/锁定/价格评分办法。
- **Scope**：Tender/Project control_price；QuoteLineItem（BOQ 分项）；税费参数；QuoteVersion（version_no+状态机+lock）；价格评分办法结构化（基准价/最低价公式）。
- **Non-goals**：不接竞争报价 AI（规则先行）；不动既有 quote-snapshot 契约（升级为版本链）。
- **Data model impact**：新增 QuoteVersion/QuoteLineItem/税费 + migration；ProductQuoteSnapshot 升级为版本链（对齐 TenderStrategyVersion append-only 范式 `models.py:1008-1028`）。
- **API impact**：`/api/pricing/*`（测算/版本/锁定）。
- **UI impact**：独立 `/pricing` 页（脱离 AnalysisCenter 共享视图）。
- **AI impact**：预留 pricing capability（不实现）。
- **Security boundary**：报价锁定=写权限+审计；tenant fail-closed。
- **Acceptance**：报价多版本可算毛利/税费、可锁定、提交快照关联版本；pricing e2e 扩展到快照/锁定段。
- **Dependencies**：Phase 32。

### Phase 35 — Selection 真实可解释评分 + 选型决策审计〔P0〕
- **Goal**：用真实数据+可解释规则产出综合评分与选型依据，替换「待评估」占位（不恢复 hardcoded）。
- **Scope**：ProductSpec→Requirement FK；产品级风险模型；ProductSelectionScore（指标符合率/成本/风险×权重+明细 JSON）；SelectionDecision（append-only，对齐 BidDecision）；规则化评分服务（无需 AI）。
- **Non-goals**：不接 AI 选型推荐；不动 SourcingCenter 写链。
- **Data model impact**：新增 ProductSelectionScore/SelectionDecision/产品风险 + migration；ProductSpec.requirement_id FK。
- **API impact**：`/api/selection/score` + decision 端点。
- **UI impact**：SelectionCenter 读侧接真实分数+依据；清理 compared_count 死字段或接多品牌对比。
- **AI impact**：预留 product_match（Phase 38 接线）。
- **Security boundary**：选型决策带服务端身份+审计；守卫测试扩展防伪造。
- **Acceptance**：评分由 specs match_status 真实派生可解释；选型依据落库；sourcing e2e 步骤5 断言真实分数。
- **Dependencies**：Phase 32（spec↔requirement 桥）。

### Phase 36 — 投标文件组装引擎 + 模板渲染导出〔P0〕
- **Goal**：把 BidDocumentArtifact 从「登记 content_ref」升级为真实组装：方案章节+商务+报价合并为一份标书并导出。
- **Scope**：组装引擎（章节+商务+报价+评分响应）；模板渲染；DOCX/PDF 导出；目录生成；final 组装端点；TemplatesCenter 真实模板库。
- **Non-goals**：不做排版美化 UI；不接电子签章（属 P1 递交域）。
- **Data model impact**：Artifact 增加 assembled payload/版本；模板表。
- **API impact**：`/api/bid-docs/assemble` + export 端点。
- **UI impact**：DocumentsCenter 组装动作+导出；TemplatesCenter 改真实数据。
- **AI impact**：可选 module_rewrite 润色（保留 human final）。
- **Security boundary**：导出带租户+审计；final 组装仅 human。
- **Acceptance**：可导出一份含方案/商务/报价的标书 DOCX/PDF；artifact 关联版本与 digest。
- **Dependencies**：Phase 33/34（分析/定价产物为组装输入）。

### Phase 37 — AI Task 创建/派发产品化 + 连接器管理〔P0〕
- **Goal**：让普通业务用户不碰 Python/DB/mcp.json 即可完成「创建 AI Task→选 executor→一键 dispatch→看状态→Review→Accept」。
- **Scope**：`POST /api/task-packages`（包装 `task_package.py:154`）；创建向导（选项目→目标→executor）；executor 选择器（platform AI/WorkBuddy）；连接器注册表+状态轮询+前端连接器面板；ExternalDispatchCenter 接入侧边栏；执行状态轮询/日志（复用 AITrace）。
- **Non-goals**：不重设计 Phase 28 协议；不做多 executor 生态（P3）。
- **Data model impact**：connector 注册表 + migration；attempt 事件/日志。
- **API impact**：task-packages 创建端点 + connector 状态端点。
- **UI impact**：AITaskCenter 创建向导；ExternalDispatchCenter 下拉+状态轮询+侧边栏入口。
- **AI impact**：platform executor 兜底（可选）。
- **Security boundary**：任务包创建走身份桥+RBAC+Task Scope；连接器不放宽 MCP 边界。
- **Acceptance**：业务用户在 UI 一步创建并 dispatch，实时看状态到 Human Accept，无需手输裸 task_id / 手编 mcp.json。
- **Dependencies**：无（独立于 32-36）。

### Phase 38 — 项目时间控制 + 提醒/通知基础设施〔P1〕
- **Goal**：建立 ProjectMilestone + Reminder，覆盖投标全过程时间节点与主动提醒。
- **Scope**：ProjectMilestone 表（定稿/打印/封装/出发/到达/上传/递交 + planned/actual + metadata[交通/住宿/CA-UKey/地点] + buffer_minutes）；倒排计划服务（deadline-余量链）；Reminder 表+定时扫描 job+站内通知面板；驾驶舱 Timeline 面板。
- **Non-goals**：不接外部邮件/短信通道（站内先行）；不做物流硬件。
- **Data model impact**：ProjectMilestone/Reminder + migration。
- **API impact**：milestone/reminder CRUD + 扫描触发。
- **UI impact**：驾驶舱 Timeline + 通知面板。
- **AI impact**：无。
- **Security boundary**：提醒按租户隔离。
- **Acceptance**：可由 bid_deadline 倒排各里程碑并主动提醒；计划 vs 实际可视。
- **Dependencies**：无（独立）。

### Phase 39 — 递交/封装/开标物流域 + 问询函 + 指标匹配接线〔P1〕
- **Goal**：补闭环阶段 20（递交/封装/异地开标）+ 问询函产品化 + product_match 接线。
- **Scope**：递交/封装/开标物流记录（复用里程碑域）；电子投标上传回执/最终递交确认；问询函 AI 起草+落库+发函/回函跟踪；requirement↔spec 自动比对（product_match 真实调用）。
- **Non-goals**：不对接真实电子招标平台 API（留接口）；不做 CA 硬件驱动。
- **Data model impact**：递交物流/问询函/比对结果表 + migration。
- **API impact**：logistics/inquiry/match 端点。
- **UI impact**：InquiryCenter 真实生成；SourcingCenter 自动比对。
- **AI impact**：inquiry 起草 + product_match 接线。
- **Security boundary**：发函/递交确认带身份+审计。
- **Acceptance**：递交全过程留痕；问询函落库可跟踪；指标自动比对出符合/偏离建议。
- **Dependencies**：Phase 38（里程碑域）；Phase 35（spec↔requirement）。

### Phase 40 — 横切治理收口（AuditLog 全覆盖 + RBAC 权限点 + 结果口径统一）〔P1〕
- **Goal**：补齐横切层——业务写全量审计、关键动作权限点+身份绑定、结果双轨统一。
- **Scope**：record_audit 接入全部业务写端点；decision/submit/result/sourcing/inquiry 权限点+服务端身份绑定（decided_by/submitted_by 不再取请求体）；BidResult↔SubmissionEvidence 口径统一；llm.py deprecated 收口。
- **Non-goals**：不改 RBAC 模型本身（只补 assert+权限点）。
- **Acceptance**：关键动作 100% 留痕+权限控制+身份绑定；结果统计单一口径。
- **Dependencies**：Phase 32-39 业务面稳定后收口。

---

## 10. 停止点

```
HEAD = 7b2bdcc7395311d205653362fbbe0bdb1edba9a4
REMOTE = 7b2bdcc7395311d205653362fbbe0bdb1edba9a4 (master, == HEAD)
WORKTREE = clean

V1.1.0 INTEGRITY = PASS（tag v1.1.0 → be6b6b7；version 四件套一致；远程 annotated d7cafe7）

COMPLETE = 0（九层全齐者无；最完整 18 Human Final / 24 Knowledge Deposit 仅差 AuditLog）
PARTIAL = 15
PLACEHOLDER = 5（商务/技术/价格分析三页、投标文件组装、问询函）
MISSING = 1（阶段20 打印/封装/递交/异地开标 整体）
LEGACY = 1 组（双轨并存：legacy Project 域 vs 作战域，含 5 对并行入口）

P0 = 7（双轨合一 / 分析三域 / 定价引擎 / Selection 评分 / 投标组装 / AI Task UX / 首页补全）
P1 = 7（时间控制+提醒 / 递交物流 / 问询函 / 指标匹配 / AuditLog / RBAC / 结果口径）
P2 = 5（真实模板库 / 真 AI 决策 / 平台 executor 兜底 / 状态轮询日志 / llm.py 收口）
P3 = 4（生产部署·云迁移 / 多 executor 生态 / 供应商库 / 商机订阅）

TOP PRODUCT GAPS =
  1. 双轨断裂：legacy↔作战域同库并存无数据桥，业务闭环中段断链（最高阻断）
  2. 分析/定价/选型三能力 = 投影/台账/占位，无结构化域模型与计算服务
  3. 投标文件「组装→打印→封装→递交→开标」整体无产品承载（阶段19-20）
  4. AI Task 业务用户不可自建/自派发（任务包无入口+WorkBuddy 纯手工）
  5. 首页 5/12 关键 KPI 缺失 + 残留静态文案
  6. 横切层：AuditLog≈0 覆盖、RBAC 名存实亡、时间/提醒零基础设施

V1.2 PROPOSED PHASES =
  Phase 32 单轨化(P0) → 33 分析三域(P0) → 34 定价引擎(P0) → 35 Selection评分(P0)
  → 36 投标组装(P0) → 37 AI Task UX(P0) → 38 时间控制+提醒(P1)
  → 39 递交物流+问询函+指标匹配(P1) → 40 横切治理收口(P1)

ARCHITECTURE DECISIONS REQUIRED =
  A1. 双轨合一策略：显式桥接（关联列/桥表）vs 数据迁移收敛（废弃 legacy 表）？
      —— 推荐：先桥接读收敛（低风险 append-only），迁移收敛另立 Phase 评估。
  A2. 分析/定价/选型是否新建独立 schema 域（对齐 TASK-013+ 业务域）还是扩展既有表？
  A3. 报价版本链是否复用 TenderStrategyVersion append-only 范式。
  A4. AI Task 平台内置 executor 是否引入（影响 dispatch 兜底语义）。

PRODUCT DECISIONS REQUIRED =
  P1. 双轨并存期间，侧边栏「投标业务」(旧) 与「投标作战域」(新) 是否对用户隐藏旧入口？
  P2. 阶段20（打印/封装/递交/异地开标）产品边界：做到「里程碑留痕+提醒」即可，
      还是要对接真实电子招标平台/CA？（前者 P1，后者 P3+外部授权）
  P3. AnalysisCenter 三域是否保留「评分项投影」只读视图作为过渡。
  P4. 首页 KPI 口径（待审批/本月投标）需产品确认定义。

RECOMMENDED FIRST IMPLEMENTATION PHASE = Phase 32（单轨化）—— 它是 33/34/35 的共同前置，
  且是最高业务阻断（双轨断链）；Phase 37（AI Task UX）与其独立，可并行启动。
```

**PRODUCT DECISION REQUIRED — V1.2 ROADMAP FREEZE**
不自动进入 Phase 32。等待你对上述 ARCHITECTURE / PRODUCT DECISIONS 的裁决。

---

## 11. ROADMAP DECISIONS APPROVED (2026-09-23) — Phase 31 FROZEN

用户已批准 Phase 31 roadmap 决策，Phase 31 封存，进入 Phase 32（Canonical Business Domain Convergence）。裁决记录（A1–A4 架构 / P1–P4 产品）：

| 编号 | 决策项 | 裁决 | 执行含义 |
|---|---|---|---|
| A1 | 双轨合一策略 | **桥接读收敛（append-only，低风险）优先** | Phase 32 先建显式桥（关联列/桥表）统一读口径，不删 legacy 表；数据迁移收敛另立 Phase 评估 |
| A2 | 分析/定价/选型 schema | **新建独立 canonical 域（对齐 TASK-013+ 业务域）** | 不扩展 legacy 表；canonical = single future write authority |
| A3 | 报价版本链 | **复用 TenderStrategyVersion append-only 范式** | QuoteVersion 对齐 `models.py:1008-1028` 不可变版本链 |
| A4 | 平台内置 executor | **引入（平台 AI executor 作 dispatch 兜底）** | ExternalDispatchCenter 不再写死 WorkBuddy；executor 选择器 |
| P1 | 侧边栏旧「投标业务」入口 | **双轨并存期保留可见，导航切换（navigation cutover）随 Phase 32 规划** | 不立即隐藏；cutover 在 SPEC 中定义 |
| P2 | 阶段20 产品边界 | **仅做「里程碑留痕+提醒」（P1）**；对接真实电子招标平台/CA 列 P3+外部授权 | 不接真实 CA/电子平台 API |
| P3 | AnalysisCenter 过渡 | **保留「评分项投影」只读视图作过渡**，直至三独立域就绪 | 过渡视图不删 |
| P4 | 首页 KPI 口径 | **待审批=awaiting_review 的 AIJob+未解决 Inquiry；本月投标=按 deadline 当月过滤** | 修正 `home.py:23` month_bids 口径 |

**Phase 32 架构冻结（用户下达）**：
- Legacy = read compatibility；Canonical = single future write authority
- **NO dual-write / NO guessed mapping / NO ID-equality inference / NO third Project·Tender aggregate**
- Phase 32 第一动作 = READ-ONLY inventory + Entity Mapping Matrix
- 在 Mapping Matrix 完成前：**NO migration / NO table deletion / NO legacy write removal / NO navigation deletion / NO bulk data rewrite**
- Phase 32 SPEC 冻结前不实施 migration；无法安全映射的 legacy entity 标记 UNRESOLVED，不猜测不自动迁移

**下一停止点**：PHASE 32 SPEC READY；仅当出现仓库事实无法解决的实体归属冲突才报 ARCHITECTURE DECISION REQUIRED。
