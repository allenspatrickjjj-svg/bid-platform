# Phase 12.1 — Strategy Center Read-Only Discovery Report

> 日期：2026-09-13 ｜ 执行器：WorkBuddy ｜ 性质：**只读侦察**（禁业务实现 / 禁迁移 / 禁 schema 变更）
> 权威基线：HEAD `f336297`（V1.0-86 checkpoint），working tree clean，CI 四道门禁全绿。
> 依据：**真实代码**（models / services / routers / agents / 前端页面），非设计文档推演。

## 0. 命名校准（重要）

用户裁决：**Phase 12 = 策略中心深化（Strategy Center Deepening）**。
`docs/roadmap.md` 此前把 Phase 12 标注为「云端部署」（按约定不做云主机/CD/HTTPS）——
本报告以用户裁决为准，roadmap 已随本提交校准。内联样式收敛（V1.0-86 已确立范式）记为
**独立前端技术债（TD-11）挂起**，不占用 Phase 12 主线。

## 1. 现有策略数据模型（TASK-016 域，models.py:823-902）

| 模型 | 表 | 关键字段 | FK | Scope |
| --- | --- | --- | --- | --- |
| TenderStrategy | tender_strategies | name, summary, **competitive_strategy**(enum 5 值, 默认 balanced), status(draft/active/archived) | tender_id → tenders | tenant_id |
| Opportunity | opportunities | content, **source**(自由文本), score_item_id(可空) | strategy_id, score_item_id → score_items_v2 | tenant_id |
| Risk | risks | content, level(high/medium/low), mitigation, score_item_id(可空) | 同上 | tenant_id |
| Strength | strengths | content, score_item_id(可空) | 同上 | tenant_id |
| Weakness | weaknesses | content, score_item_id(可空) | 同上 | tenant_id |

- **无 version 字段/表、无 provenance 结构、无 approval 字段**；status 枚举存在但**无任何流转端点**。
- SWOT 与 Strategy 均**只有 create + read**（`routers/scorestrategy.py:211-312`），无 update/delete——
  现状是「只能追加、状态冻结」的半成品，既非 versioned 也非完整 mutable。
- competitive_strategy 枚举：`{aggressive, balanced, conservative, low_price, differentiation}`
  （strategy.py:51 服务层强校验）。

## 2. Strategy Capability Matrix（14 项）

图例：✅ REAL ／ ◑ PARTIAL ／ ❌ MISSING

| Capability | Backend | API | Frontend | AI Integration | Provenance | Human Control | Gap 判定 | 建议 Phase |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Opportunity | ✅ CRUD 服务层 | ✅ POST/GET | ✅ 新增+列表 | ❌ 无生成 | ◑ 仅 source 自由文本 | ✅ 人工录入 | AI 生成缺位 | 12.2 |
| Risk | ✅ 含 level/mitigation | ✅ | ✅ | ❌ | ❌ | ✅ 人工录入 | 同上 | 12.2 |
| Strength | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ 人工录入 | 同上 | 12.2/12.4 |
| Weakness | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ 人工录入 | 同上 | 12.2/12.4 |
| Competitive Strategy | ◑ 仅存储+枚举校验 | ◑ create 可传 | ◑ 标签展示 | ❌ **零消费**：不影响 solution/pricing/score targeting/risk tolerance | ❌ | ❌ status 不可流转 | 全链路死数据 | 12.5 |
| Score-driven Strategy | ◑ SWOT 有 score_item_id FK+同租户校验 | ✅ 入参可传 | ❌ **SWOT 表单无该输入** | ❌ 无自动回填 | ❌ | ◑ | **生产路径 FK 恒 NULL** | 12.3 |
| Capability Matching | ❌ Enterprise/Product 与策略域零连接 | ❌ | ❌ | ❌ | ❌ | ❌ | 无区分「事实能力 vs AI 推断」的任何机制 | 12.4 |
| Strategy Provenance | ❌ | ❌ | ❌ | ❌ | ❌ 无结构化来源/创建者/AI-vs-Human 标记 | — | 核心缺口 | **12.2** |
| Strategy Versioning | ❌（对照：Solution 域已有成熟范式 SolutionVersion/SolutionContent/ResultReview） | ❌ | ❌ | ❌ | — | ❌ | 可复用既有范式 | 12.5 |
| Strategy Approval | ❌ status 无流转端点；无 AI Recommendation ≠ Approved 语义 | ❌ | ❌ | ❌ | — | ❌ | 核心缺口（红线相关） | 12.5 |
| Strategy → Solution | ◑ solutions.strategy_id FK + create 校验存储 | ◑ | ❌ **createSolution 不传 strategy_id** | ❌ AI Draft/Human Edit/Version 全不读 strategy_id | ❌ | ❌ | Schema 有、管道无 → 实际 MISSING | **12.5** |
| Strategy → Agent | ◑ task_package 可携 strategy(仅 id/name/competitive_strategy 入 allowed_context)；MCP get_strategy 只读工具存在 | ◑ | ❌ | ❌ **生产代码 0 处传 strategy_id（仅测试）**；StrategyContext dataclass 仅测试填充 | ❌ | ◑ 沿用 Agent 全门禁 | 能力层有、接线层无 | 12.5 |
| Strategy → Review | ❌ review.py 0 引用；category 无 strategy 维度 | ❌ | ❌ | ❌ | ❌ | — | 无法评审「策略是否落实」 | 12.6 |
| Strategy → Score Simulation | ❌ simulation.py 0 引用；仅 Solution+ScoreItems+ReviewIssues | ❌ | ❌ | ❌ | ❌ | — | 无策略前/后预估、无策略贡献归因 | 12.6 |

## 3. 评分 → 策略（现状判定）

- **可追溯性**：Schema 层可（SWOT 四表 score_item_id FK，服务层 `_check_score_item` 同租户校验，
  strategy.py:97-104）——**但生产路径恒 NULL**：前端 StrategyWorkspace.tsx:85-91 的 SWOT 表单
  只有 content/source/level/mitigation 字段；无任何服务端自动回填。
- **高权重/失分驱动策略**：不存在。无任何代码按 weight/target-current gap 生成或建议 SWOT 条目。
- **legacy 域旁路**（V0.1，独立于 TASK-016 域）：`ScoreItem.strategy`（models.py:226，文本列）——
  StrategyCenter.tsx 调 `/api/ai/strategy` 展示推荐后 `api.update('score', …, { strategy: text })`
  人工保存。属**文本复制级**，且挂在 legacy `Project`/`score_items` 域，与新 TenderStrategy 域**零连接**。
- `/api/ai/strategy`（routers/ai.py:234-290）：一次性推荐 JSON，**不落库、不关联任何策略实体**；
  入参打分字段由客户端显式传入（legacy Project 域）。

## 4. 招标分析 → 策略：**完全没有连接**

- BidDocAnalysis → `applyAnalysis` 只产出 ScoreItems + BidTasks；不产 Opportunity/Risk/Strategy。
- tender.py 明示边界「不实现 Scoring/Strategy」；Requirement 提取（requirements 表）与策略域无 FK。
- 判定：真实关联 ❌、文本复制 ❌、AI recommendation ❌、连接 ❌。

## 5. 企业能力 → 策略：**MISSING**

- Enterprise / Product / ProductSpec 与策略域零 FK、零服务调用、零前端连接。
- Strength/Weakness 无 evidence 引用（scoring 域 Evidence 只挂 BizScoreItem）。
- 「事实能力 vs AI 推断」无任何区分机制（无 provenance 字段）——**未来引入 AI 生成 SWOT 前，
  必须先建立 provenance，否则违反「不得把 AI 推断作为企业事实」约束**。

## 6. Strategy → Solution / AI Task / Agent / Review / Simulation：一条真实链路都没有

- **Solution**：`solutions.strategy_id` FK 存在、`create_solution` 校验存储（solution.py:72-85）——
  但前端 createSolution 不传、AI Draft 管道（external execution → result_pipeline → SolutionContent）
  与章节/正文生成**不读** strategy_id。判定：**PARTIAL（schema）/ MISSING（管道）**。
- **AI Task Package**：`task_package.create_task_package(strategy_id=)` 会把
  `{id, name, competitive_strategy}` 写入 `allowed_context["strategy"]`（task_package.py:113-118）——
  **全仓调用点均为测试**，生产 0 处传 strategy_id。StrategyContext（ai/context/entities.py:81）
  定义完整但仅测试填充，context runtime 只透传不加载。
- **Agent**：4 个投标工具（project.lookup/product.search/cost.calculate/task.create）无 strategy；
  MCP `get_strategy` 只读工具存在（mcp_tools.py:160，permission=tender.read）——外部执行器理论可读，
  但无生产调用给它 strategy_id。
- **AI Review**：review.py 类目（requirement_coverage/score_coverage/parameter/consistency/missing/
  risk/prohibited/format/business）无 strategy 落实维度；review.py 全文 0 处 strategy。
- **Score Simulation**：simulation.py 基于「Solution 映射的 ScoreItems + ReviewIssues」计算
  expected/loss/risk/improvements；无策略执行前预估、执行后对比、策略贡献、风险损失归因。

## 7. 真实数据流（依代码，非理论）

```
Tender ──REAL──► Tender Analysis(BidDocAnalysis/tender.py)
  │                      │
  │                      REAL（applyAnalysis 产 ScoreItems/BidTasks）
  ▼                      ▼
Scoring(ScoreCard/BizScoreItem/Evidence) ◄── REAL ── Requirement(sections 提取)
  │
  │  PARTIAL（score_item_id FK 存在，生产恒 NULL；legacy 域文本级 REAL）
  ▼
Strategy(TenderStrategy/SWOT) ── MISSING ──► Enterprise/Product（能力匹配无连接）
  │
  │  PARTIAL（schema strategy_id 有；UI 不传、AI 不读）＝ 实际 MISSING
  ▼
Solution(Chapter/Section/Content/Version)
  │
  │  REAL（mapping FK → review coverage；review_id → simulation）
  ▼
AI Review(ReviewResult/Issue) ──REAL──► Score Simulation ──PARTIAL──► 复盘 Flywheel/知识沉淀
      ▲
      └── Strategy → Review/Simulation：MISSING（0 引用）
```

## 8. Gap 清单（按红线相关度排序）

1. **Provenance 全缺**（策略为何被提出：无来源类型/创建者/AI-vs-Human/证据链接）。
2. **Approval 语义缺**（Recommendation ≠ Approved 无法表达；status 无流转端点）。
3. **Versioning 缺**（对照 Solution 域成熟范式可直接复用）。
4. **Score-driven 断链**（FK 存在但生产恒 NULL；高权重/失分不驱动策略）。
5. **Strategy→Solution/Agent 断链**（schema 有、管道无；competitive_strategy 全链路零消费）。
6. **Review/Simulation 无策略维度**。
7. **Capability Matching 全缺**（引入 AI 前必须先立 provenance，防「AI 推断冒充企业事实」）。
8. **双域割裂**：legacy `score_items.strategy` 文本 vs TASK-016 TenderStrategy 域——需架构裁决
   （保留 legacy 文本为展示层，或迁入新域；**本阶段不改**）。

## 9. Phase 12 建议拆分（依真实 gap，非硬套名单）

| 子阶段 | 内容 | 关键依据 |
| --- | --- | --- |
| **12.2 Strategy Provenance / Evidence** | SWOT/Strategy 补 source_type（requirement/score_item/tender_analysis/capability/knowledge/ai/human）+ 创建者 + AI-vs-Human 标记；AI 生成 SWOT 草稿只产 Recommendation | Gap 1/7；红线前置（先于一切 AI 生成） |
| **12.3 Score-driven Strategy** | SWOT score_item_id 真实接线：前端选择器 + 高权重/失分项驱动的建议（仍为 Recommendation）；裁决 legacy 文本列归属 | Gap 4/8 |
| **12.4 Capability Matching** | Enterprise/Product/Indicator → Strength/Weakness 的证据化引用（复用 Evidence 模式），区分事实 vs AI 推断 | Gap 7 |
| **12.5 Strategy Versioning / Approval + → Solution/Agent 消费** | status 流转端点（draft→active 需人工确认）、version 快照（复用 SolutionVersion 范式）；createSolution 传 strategy_id + AI Draft context 注入 StrategyContext + task_package 生产接线 | Gap 2/3/5 |
| **12.6 Strategy Review / Effect Evaluation** | review 增「策略落实」类目；simulation 增策略前/后对比与贡献归因 | Gap 6 |

> 依赖关系：12.2 是 12.3/12.4 的前置（provenance 先行）；12.5 依赖 12.2 的 approval 语义
> （否则 AI 生成会绕过 Human Accept 红线）。**DB Migration：12.2 大概率需要**（新列 + 可能的
> 来源引用表）——具体 YES/NO 在 12.2 设计阶段判定，本阶段不动 schema。

## 10. Architecture Blocker 判定：**NO**

- 策略数据模型健全（tenant 隔离完整、FK 设计合理、服务层同租户校验完备），缺口全在
  **集成/接线/语义层**，无模型冲突，可在现有架构上演进。进入 12.2 无阻塞。
- 唯一需架构裁决项（非阻塞，12.3 时决策）：legacy `score_items.strategy` 文本列与
  TASK-016 域的关系。

## 11. Files Likely To Change（12.2+，供后续参考）/ Files Frozen

- **预计变更**：backend/strategy.py、models.py（+Alembic）、routers/scorestrategy.py、
  routers/workspace.py、task_package.py、review.py、simulation.py、ai/context/runtime.py、
  frontend StrategyWorkspace/SolutionWorkspace/ScoringWorkspace.tsx、api.js/api.d.ts 及对应 tests。
- **冻结（Phase 12 不得触碰语义）**：Tenant Isolation / RBAC / identity_bridge / identity_binding /
  AgentTool 门禁与 V1.0-84 可信确认机制（allowlist→身份→RBAC→Task Scope→确认→Schema）/
  AI Chain（Gateway/Router/Provider 抽象）/ MCP 安全边界 / AITaskPackage task scope /
  Knowledge Gate + RAG citation 校验 / Recommendation ≠ Final。
- 策略 AI 生成（12.2 起）**仅为 Recommendation**：不得借 Agent 通道偷取 WRITE authority；
  写入一律走服务层显式端点 + 人工确认。

## 12. 本阶段产出与纪律

- 本提交仅含 discovery 文档与 roadmap 校准（Phase 12 更名 + TD-11 内联样式技术债挂账），**零业务代码**。
- Local/CI：docs-only，随 CI 四道门禁复核。
