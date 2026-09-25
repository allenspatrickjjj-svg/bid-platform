# Phase 35 — Product Selection & Indicator Matching 只读审计报告

> 阶段状态：**PHASE 35 FROZEN SPEC**（审计事实层；推荐解决路径已与 Corrective Freeze A/B 同步，见 §5 同步说明）
> 接管目录：`D:\bid-platform\bid-platform`（ACTIVE_WRITER）
> 原始审计基线 HEAD：`7b4f10958f1260b38aba4db710065decd75bed79`（commit `92ea892` 落库）
> 冻结同步基线 HEAD：`92ea892a4635ad2de08a3822eeb5ab55ac31a513`
> 基线 MIGRATION HEAD：`135002`
> v1.1.0：RELEASED / IMMUTABLE（本报告不改任何契约）

---

## 0. 审计方法论与纪律

本审计**严格只读**，按真实调用链取证：

```
UI → API → Service → Model → DB → AI → RBAC → Audit → Tests → Browser E2E
```

- 不凭页面名称判定能力 `COMPLETE`；必须定位到真实 ORM 模型、真实端点、真实服务函数、真实测试断言。
- 对 Phase 34.8 已验证的快照/project_id 可空化结论直接复用（migration `135002`）。
- 所有结论标注 `COMPLETE / PARTIAL / SIMULATED_ONLY / PLACEHOLDER / MISSING / LEGACY`。
- 本阶段**未创建 migration、未改业务实现、未改导航、未触生产/云**。

---

## 1. 当前冻结基线（已核验）

| 项 | 值 |
|---|---|
| HEAD | `7b4f10958f1260b38aba4db710065decd75bed79` |
| REMOTE | origin/master MATCH |
| MIGRATION HEAD | `135002` |
| v1.1.0 | RELEASED / IMMUTABLE |
| Phase 31 / 32 / 33 / 34 | SEALED / ACCEPTED |
| Phase 35 | READ-ONLY AUDIT + SPEC AUTHORIZED；IMPLEMENTATION NOT YET AUTHORIZED |
| PRODUCTION / CLOUD | NOT AUTHORIZED |

---

## 2. 关键命名澄清（避免集成踩坑）

SPEC 层使用 `TenderAnalysisItem` / `TenderAnalysisEvidence`，但 ORM 实际类名不同：

| SPEC 命名 | 实际 ORM 类 | 位置 |
|---|---|---|
| TenderAnalysisItem | `AnalysisItem` | `backend/models.py:1694` |
| TenderAnalysisEvidence | `AnalysisEvidence` | `backend/models.py:1730` |
| TenderAnalysisVersion | `TenderAnalysisVersion` | `backend/models.py:1663` |
| TenderAnalysis | `TenderAnalysis` | `backend/models.py:1645` |

集成代码必须以 ORM 类名为准。

---

## 3. 逐项审计结果（32 项）

### 3.1 CanonicalProduct / CanonicalProductSpec（C2 轻量 canonical 产品主数据）
- **位置**：`backend/models.py:1554`（`CanonicalProduct`）、`backend/models.py:1574`（`CanonicalProductSpec`）。
- **字段（CanonicalProduct）**：`name`(NOT NULL)、`category`、`brand`、`model`、`manufacturer`、`status`(默认 active)、`created_by`、`created_at`。
- **字段（CanonicalProductSpec）**：`product_id`(NOT NULL)、`requirement_id`(FK `requirements.id`，**可空，注释明示"Phase 35 预留的显式关联点"**)、`spec_type`、`spec_name`、`requirement_value`、`our_value`、`match_status`。
- **结论**：基础主数据字段齐全（名称/品牌/型号/制造商/类目/状态）。**两大真实缺口**：
  1. 无 `evidence`/`source` 字段（证据概念仅在 `CanonicalEntityLink` 桥上，不挂产品）。
  2. 技术/功能/性能指标仅以 `spec_type` 枚举子表行表达，无结构化指标字典列。
- **状态**：模型 `COMPLETE`（基础）+ 指标结构化 `PARTIAL` + 证据 `MISSING`。
- 模型 docstring 明确："匹配/评分/选型智能归 Phase 35" → 智能匹配层**尚未实现**。

### 3.2 legacy Product / ProductSpec
- **位置**：`backend/models.py:239`（`Product`）、`backend/models.py:259`（`ProductSpec`）。
- **字段（Product）**：`project_id`、`name`、`category`、`brand`、`model`、`manufacturer`、`quantity`、`cost_price`、`bid_price`、`sourcing_status`、`compared_count`。无 `status`（生命周期）列、无 `evidence` 列。
- **字段（ProductSpec）**：`product_id`、`spec_type`(技术/功能/性能)、`spec_name`、`requirement_value`(招标要求)、`our_value`(我方参数)、`match_status`(满足/优于/需确认/偏差/不满足/暂无)。
- **状态**：`LEGACY`，完整可用，且为当前前端实际消费方。

### 3.3 产品 API 端点
- **Canonical**：`backend/routers/canonical.py:265-327` — `GET/POST /api/canonical/products`、`POST /api/canonical/products/{id}/specs`，RBAC 用 `product.write`（缺 principal/权限 → 403，fail-closed）。`created_by` 来自服务端会话，不取请求体。
- **Legacy**：`backend/routers/crud.py:136-211` 通用 CRUD（`product`/`spec` 实体）+ CSV import/export（`crud.py:304/355`）+ `require_legacy_write_for_entity(entity="product")` 的 409 写闸。
- **状态**：Canonical API `COMPLETE`（真实可写，但**前端未接线** = 孤儿端点）；Legacy API `LEGACY`（完整）。

### 3.4 前端 Product Center / 产品 UI
- **无 `ProductCenter` 页面**（`frontend/src/pages/` 无匹配，全局 grep 无结果）。
- 现有产品 UI 实为 `SourcingCenter.tsx`（真实 CRUD，走 legacy `api.create/update('product'|'spec')`）与 `SelectionCenter.tsx`（状态展示）。
- `frontend/src` 全局**无** `canonical/products` 调用封装（`api.js` 仅有 `listCanonicalTenders`）。
- **状态**：前端产品主数据 UI = `LEGACY`（100% 走 legacy）；canonical 产品 API 无前端消费者。

### 3.5 manufacturer / brand / model
- 三者在 `legacy Product` 与 `CanonicalProduct` 中均为**自由文本 String**，无 `Manufacturer`/`Brand`/`Model` 主数据表、无外键去重。
- **状态**：`COMPLETE`（字段存在被读写）但 `UNNORMALIZED`（无字典表）。

### 3.6 sourcing（寻源）
- **无独立 `backend/sourcing/` 模块**。寻源能力落在 `Product`(`sourcing_status`/`compared_count`) + 通用 CRUD + `SourcingCenter.tsx`。
- `SourcingCenter.tsx:54-118`：真实 CRUD + 基于真实 `specs.match_status` 计数计算的进度条（**非伪造评分**）。
- 无 `SourcingRecord` / `SourcingCandidate` 专用模型。
- **状态**：`COMPLETE`（真实 CRUD + 真实进度）/ `MISSING`（无候选/记录专用模型）/ `LEGACY`（前端域）。

### 3.7 selection（选型）
- **无独立 `backend/selection/` 模块**，无 `Selection`/`SelectionCenter` 后端实体/服务。
- `SelectionCenter.tsx:28-32`：**故意**将评分/理由恒展示"待评估"，由 `no-hardcoded-score.test.tsx` 守卫禁止伪造（已根除 Phase 29/31 的 `75 + compared_count*4` / `WEIGHTS` 假评分）。
- **状态**：前端 = `PLACEHOLDER`（评分）/ `COMPLETE`（状态展示）；后端选型概念 = `MISSING`。

### 3.8 SelectionCenter 页面
- 见 3.7。仅消费 `useDashboard(id).products` 的 `sourcing_status` 字符串状态；不调用任何 selection 评分后端。
- **状态**：`PLACEHOLDER`（评分部分）/ `COMPLETE`（状态展示）。

### 3.9 Product Center / Product UI
- 见 3.4。无独立 canonical 产品页面。

### 3.10 Requirement
- **位置**：`backend/models.py:775`（`Requirement`）：`tenant_id`、`tender_id`、`section_id`、`category`(technical/business/qualification)、`name`、`content`、`requirement_type`(must/should/optional)、`source_ref`。
- 代表"从招标文件章节抽取的评审/资格/技术/商务要求"，是 tender 级结构化抽取。**非**产品规格、非通用指标。
- **状态**：`COMPLETE`（作为招标要求模型）。

### 3.11 TenderAnalysisItem（= `AnalysisItem`，domain=TECHNICAL）
- **位置**：`backend/models.py:1694`。`domain` 取值 `BUSINESS/TECHNICAL/PRICE`（CHECK 约束 + 枚举 `ANALYSIS_ITEM_DOMAINS`，`models.py:1640/1699/1712`）。
- 仅含 `mandatory`/`risk`/`response_strategy`/`status`(PENDING_REVIEW|CONFIRMED|REJECTED)/`extraction_source`/`requirement`(文本)。
- **无**结构化指标/偏差/合规模段（满足度/偏差量）。
- **状态**：`COMPLETE`（作为分析条目）/ `MISSING`（条目级结构化指标/合规）。

### 3.12 TenderAnalysisEvidence（= `AnalysisEvidence`）
- **位置**：`backend/models.py:1730`。`analysis_item_id`(FK)、`document_id`、`section_id`、`page_ref`、`location_ref`、`excerpt`、`source_digest`、`source_version`、`extraction_source`(默认 HUMAN)、`source_job_id`。
- 唯一证据身份 = `source_digest + 位置`；`page_ref`/`location_ref` **仅 parser 真实提供时填，绝不编造**（`analysis_service.add_evidence`，`analysis_service.py:233-256`）。
- **状态**：`COMPLETE`（含"绝不编造"约束）。

### 3.13 score_items_v2 / BizScoreItem（规范评分权威）
- **位置**：`backend/models.py:806`（`ScoreCard`）、`backend/models.py:819-828`（`BizScoreItem`，表 `score_items_v2`）。
- 服务 `backend/scoring.py`：`weighted_score = Σ current_score × weight`。
- **状态**：`COMPLETE`。确认 **`selection_score_items` / `technical_score_engine` / `product_score_card` / 后端 `SelectionCenter` 全部不存在**（符合禁令）。

### 3.14 Evidence（评分系统）
- **位置**：`backend/models.py:848`（`Evidence`，属 `BizScoreItem.score_item_id`）：`title/content/source`，**无 page/digest/位置溯源**。
- 与 `AnalysisEvidence`（3.12）是两套独立证据概念。
- **状态**：`COMPLETE`（评分证据）/ `PARTIAL`（溯源弱于 AnalysisEvidence）。

### 3.15 Quote / QuoteItem（Phase 34）
- **位置**：`backend/models.py:1905`（`QuoteItem`）。`product_id`(FK `products.id`，可空)、`cost_basis_source`(PRODUCT/MANUAL/SNAPSHOT)、`cost_basis_digest`、`unit_cost`(创建时刻捕获冻结)。
- 报价计算权威 = `pricing_service`（Phase 34），选型不得复制。
- **状态**：`COMPLETE`（Phase 34 已封）。

### 3.16 ProductQuoteSnapshot（Phase 22-24，报价产品证据）
- **位置**：`backend/models.py:1428`。冻结 `product_id`、`product_name`、`brand`、`model`、`manufacturer`、`cost`、`quote`、`specs_json` + `quote_version_id`（Phase 34.8 加）、`quantity/unit/tax_*`。
- `project_id` 在 Phase 34.8 已改为**可空**（migration `135002`）。
- 这是"报价中产品历史可复现"的既有范式，Phase 35 选品快照应直接复用其 freeze-snapshot 模式。
- **状态**：`COMPLETE`。

### 3.17 SubmissionSnapshot（Phase 22-24，提交快照）
- **位置**：`backend/models.py:1411`。`project_id`(Phase 34.8 已可空)、`quote_version_id`(Phase 34.4 additive 可空)、`payload_json`、`digest`、`submitted_by`、`submitted_at`。
- **状态**：`COMPLETE`。

### 3.18 Solution
- **位置**：`backend/models.py:1052`（`Solution` 体系）。与选型的直接模型外键**缺失**；仅工作流级串联（`workflow_runtime.py:497-506` 将 `select` 阶段输出喂给 `quote` 阶段）。
- **状态**：`PARTIAL`（工作流串联，无直接选型→方案绑定）。

### 3.19 Knowledge / RAG
- **模块**：`backend/rag.py`、`backend/legacy_rag.py`（源索引含 `Product`）、`backend/rag_augmentation.py`。
- `KnowledgeDocument`（`models.py:562`）：`source_type`(含 `legacy_product`)、`source_id`、`content_hash`、`source_digest`。`KnowledgeChunk`（`models.py:599`）：`content/embedding/metadata_json`，**无 page/location**。
- 引用溯源仅到 chunk 级（`rag_augmentation.py:35-41` `CitationSource`）。
- **状态**：`PARTIAL`（document+source_type+source_id+content_hash 级；page/location 仅 AnalysisEvidence 提供）。

### 3.20 AI product matching / recommendation
- `backend/ai/agent/bid_tools.py:28-33` 工具白名单仅 4 个：`bid.project.lookup`、`bid.product.search`（仅关键词检索授权产品，**非匹配引擎**）、`bid.cost.calculate`（委托 `pricing_service`）、`bid.task.create`。
- 全仓无任何自动确认 `COMPLIANT` / 自动创建最终选型的代码；Agent 写工具 `final=False`，须经人工 `AgentConfirmation` 消费。
- `ProductSpec.match_status` 仅静态种子（`seed.py:60-67`）与 API 入参 `body.get("match_status") or "未评估"`（`routers/canonical.py:323`），**无 AI 例程计算/写入**。
- **状态**：`SIMULATED_ONLY`（仅检索+确定性测算）/ 安全（无自动确认、无自动选型）。

### 3.21 manufacturer / brand / model
- 见 3.5。

### 3.22 technical indicators / 3.23 performance indicators / 3.24 functional indicators
- 仅存在于 `ProductSpec.spec_type`(技术/功能/性能) 与 `CanonicalProductSpec.spec_type`，为自由文本 `spec_name/requirement_value/our_value` 行；**无独立指标字典表、无结构化比较运算符/单位/偏差量字段**。
- **状态**：`MISSING`（结构化指标模型）/ `LEGACY`（legacy 行表表达）。

### 3.25 deviation / compliance
- 仅 legacy `ProductSpec.match_status`(满足/优于/需确认/偏差/不满足/暂无) 语义承载偏差/合规；Phase 33 `AnalysisItem` 无合规建模。
- **状态**：`MISSING`（Phase 33/Phase 35 域的结构化合规/偏差）/ `LEGACY`（ProductSpec 模式，未接入 Phase 33）。

### 3.26 candidate comparison / 3.27 sourcing records / 3.28 product confirmation / 3.29 product cost references
- **全部 MISSING**：无 `SourcingRecord`/`SourcingCandidate`/`ProductConfirmation`/`CandidateComparison` 专用模型或端点。
- 唯一 `Confirmation` 模型是 `AgentConfirmation`（`models.py:108`，属 Agent 工具人工确认，与产品选型无关）。
- 工作流 `bid.stage.select`（`workflow_runtime.py:394-414`）仅对调用方传入的带 `score` 候选做确定性 Top-N（不捏造分数）。
- 产品成本引用 = legacy `Product.cost_price`/`bid_price` + Phase 34 `QuoteItem.unit_cost` 冻结。
- **状态**：`MISSING`（候选/记录/确认专用模型）/ `PARTIAL`（成本联动）。

### 3.30 tenant / RBAC
- `backend/rbac.py:60-91` `SYSTEM_PERMISSIONS`：存在 `product.write`；**缺失** `product.read`（产品列表读 `routers/canonical.py:266` 仅 `require_legacy_tenant`，无 `has_permission` 校验）；**缺失** 全部 `selection.read/write/review/confirm`。
- 隔离模式：legacy 实体继承 `LegacyTenantOwned` → ORM 自动 `with_loader_criteria` 过滤 + `before_flush` 跨租户写拒绝；canonical/Phase 实体靠显式 `tenant_id ==` 过滤（新增 Selection 实体须继承 `LegacyTenantOwned` 或全程显式过滤）。
- **状态**：`PARTIAL`（product.read + selection.* 缺失；canonical 隔离靠显式）。

### 3.31 audit
- `AuditLog`（`models.py:1349`：`tenant_id/user_id/project_id/entity_type/entity_id/action/detail/created_at`）。
- 写入点仅 `observability.record_audit` 与 `mcp_tools._audit`（external_execution）；**确认/选型/锁定等关键动作未自动进 AuditLog**（`agent_confirmation.py`、`scoring.py`、`analysis.py` 的 confirm/lock 均未写）。
- **状态**：`PARTIAL`（模型存在，关键业务动作未接线）。

### 3.32 existing tests / Browser E2E
- 后端：RBAC/ScoreCard/Canonical/Cutover/RAG/AI 测试 `COMPLETE`；**产品/选型/selection 专项测试 MISSING**（product 仅作配角）。
- 前端 Vitest：`no-hardcoded-score.test.tsx`（守卫 SelectionCenter 无伪造评分）`COMPLETE`。
- Browser E2E：`sourcing-closed-loop.spec.ts`（真实闭环，断言评分恒为"待评估"）`COMPLETE`；**SelectionCenter 专项 E2E MISSING**。

---

## 4. 能力矩阵总表（Capability Matrix）

| # | Capability | Current UI | Current API | Service | Model/Table | Tenant Ownership | RBAC | Audit | AI | Tests | Browser E2E | Status | Reusable? | Canonical/Legacy | Phase 35 Action |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Canonical Product master | 无 | `/api/canonical/products` | canonical.py | `CanonicalProduct` | canonical (tenant_id) | product.write | 写时 _audit | 无写入 | test_phase32_canonical | MISSING | COMPLETE(后端)/SIMULATED(UI) | 是 | Canonical | 复用 + 扩展 evidence/spec |
| 2 | Canonical Product Spec | 无 | `/api/canonical/products/{id}/specs` | canonical.py | `CanonicalProductSpec` | canonical | product.write | 写时 _audit | 无写入 | test_phase32_canonical | MISSING | COMPLETE(后端) | 是 | Canonical | 复用 + requirement_id 接入 |
| 3 | Legacy Product | SourcingCenter | `/api/crud/product` | crud.py | `Product` | legacy | require_write | 无 | 无 | 间接 | sourcing-closed-loop | LEGACY | 兼容读 | Legacy | 保留读兼容 |
| 4 | Legacy ProductSpec | SourcingCenter | `/api/crud/spec` | crud.py | `ProductSpec` | legacy | require_write | 无 | 无 | 间接 | sourcing-closed-loop | LEGACY | 兼容读 | Legacy | 保留读兼容 |
| 5 | Sourcing | SourcingCenter | crud product/spec | crud.py | Product(+spec) | legacy | require_write | 无 | 无 | — | sourcing-closed-loop | COMPLETE(CRUD)/MISSING(记录模型) | 部分 | Legacy | 建 SourcingCandidate 显式关系 |
| 6 | Selection | SelectionCenter | 无后端 | 无 | 无 | — | 无 | 无 | 无 | — | MISSING | PLACEHOLDER(COMPLETE状态) | 否 | — | 建 Selection 域 |
| 7 | Product Center UI | 无 | 无 | 无 | — | — | — | — | — | — | — | MISSING | 否 | — | 新建 Selection Workspace |
| 8 | Requirement | (分析抽取) | Requirement API | — | `Requirement` | canonical | — | 无 | 无 | — | — | COMPLETE(模型) | 是 | Canonical | 复用为 SelectionRequirement 源 |
| 9 | Technical AnalysisItem | AnalysisCenter | analysis API | analysis_service | `AnalysisItem` | canonical | analysis.* | 无 | AI 草稿 | test_phase33 | phase33 E2E | COMPLETE(条目) | 是 | Canonical | 上游不可变（Correction A）；SelectionRequirement.source_analysis_item_id 引用，不反向加 requirement_id |
| 10 | AnalysisEvidence | AnalysisCenter | analysis API | analysis_service | `AnalysisEvidence` | canonical | analysis.* | 无 | 抽取 | test_phase33 | phase33 E2E | COMPLETE | 是 | Canonical | 复用为 Match Evidence 范式 |
| 11 | ScoreCard | ScoringWorkspace | scoring API | scoring.py | `ScoreCard`/`BizScoreItem` | canonical | — | 无 | 推荐≠事实 | test_scoring | scoring E2E | COMPLETE | 是 | Canonical | 只读关联，不新建评分模型 |
| 12 | Evidence(评分) | ScoringWorkspace | scoring API | scoring.py | `Evidence` | canonical | — | 无 | 无 | test_scoring | — | COMPLETE | 是 | Canonical | 不复制 |
| 13 | Quote/QuoteItem | PricingWorkspace | pricing API | pricing_service | `Quote`/`QuoteItem` | canonical | quote.* | snapshot | 无 | test_phase34 | phase34 E2E | COMPLETE | 是 | Canonical | 选品→QuoteItem 引用快照 |
| 14 | ProductQuoteSnapshot | (报价快照) | pricing snapshot | quote_service | `ProductQuoteSnapshot` | canonical | quote.snapshot | 写时 | 无 | test_phase34 | — | COMPLETE | 是 | Canonical | 复用 freeze 范式 |
| 15 | SubmissionSnapshot | (提交快照) | pricing snapshot | quote_service | `SubmissionSnapshot` | canonical | quote.snapshot | 写时 | 无 | test_phase34 | — | COMPLETE | 是 | Canonical | 复用 |
| 16 | Solution | SolutionWorkspace | solution API | — | `Solution` | canonical | solution.write | 无 | 无 | — | — | PARTIAL | 是 | Canonical | 工作流串联 |
| 17 | Knowledge/RAG | Knowledge UI | knowledge API | rag*.py | `KnowledgeDocument`/`Chunk` | canonical | knowledge.deposit | 无 | 检索 | test_rag | — | PARTIAL(溯源弱) | 是 | Canonical | 复用为 spec source |
| 18 | AI product matching | 无 | bid.product.search(检索) | bid_tools | — | — | tool_authorizer | 无 | 仅检索 | test_bid_agent_tools | — | SIMULATED_ONLY | 否(仅检索) | — | 建匹配服务(建议≠确认) |
| 19 | manufacturer/brand/model | SourcingCenter | canonical/legacy | canonical.py/crud | 自由文本 | — | product.write | 无 | 无 | — | — | UNNORMALIZED | 否 | 两者 | 建议字典表(可选) |
| 20 | technical/perf/func indicator | SourcingCenter(legacy) | canonical/legacy spec | — | spec_type 行 | — | product.write | 无 | 无 | — | — | MISSING(结构化) | 否 | Legacy/Canonical | 建 Match(值/单位/运算符) |
| 21 | deviation/compliance | ProductSpec.match_status | 入参 | 无 | 自由文本 | — | 无 | 无 | 无 | — | — | MISSING(结构化) | 否 | Legacy | 建 Match.compliance_status |
| 22 | candidate comparison | 无 | 无 | 无 | 无 | — | 无 | 无 | 无 | — | — | MISSING | 否 | — | 建 SelectionCandidate |
| 23 | sourcing records | 无 | 无 | 无 | 无 | — | 无 | 无 | 无 | — | — | MISSING | 否 | — | 建 SourcingCandidate |
| 24 | product confirmation | SelectionCenter(状态) | 无 | 无 | 无 | — | 无 | 无 | 无 | — | — | MISSING(确认动作) | 否 | — | 建 SelectionDecision |
| 25 | product cost ref | SourcingCenter/Quote | crud/pricing | pricing_service | Product.cost/QuoteItem | 两者 | — | 无 | 无 | test_phase34 | — | PARTIAL | 是 | 两者 | 复用冻结成本 |
| 26 | tenant isolation | 全站 | require_legacy_tenant | legacy_tenant_access | 守卫 | legacy 自动/canonical 显式 | — | 无 | 无 | test_rbac | rbac E2E | COMPLETE(legacy)/PARTIAL(canonical) | 是 | 两者 | Selection 须继承 LegacyTenantOwned |
| 27 | RBAC | 全站 | rbac API | rbac.py | SYSTEM_PERMISSIONS | — | — | 无 | 无 | test_rbac | rbac E2E | PARTIAL(product.read/selection.* 缺) | 是 | — | 补 selection.* 权限点 |
| 28 | audit | 无显式 | audit API | observability | AuditLog | — | — | — | 无 | — | — | PARTIAL(选型未接线) | 是 | — | 选型/确认动作进 AuditLog |
| 29 | tests | — | — | — | — | — | — | — | — | test_phase32/33/34/rbac/scoring | sourcing/phase33/34 E2E | COMPLETE(已有)/MISSING(产品选型) | 是 | — | 补 Phase 35 测试 |
| 30 | Browser E2E | — | — | — | — | — | — | — | — | — | sourcing/phase33/34/rbac/scoring | COMPLETE(已有)/MISSING(selection) | 是 | — | 补 selection E2E |
| 31 | Navigation convergence | Sidebar | navConvergence.ts | — | — | — | — | — | — | nav-convergence.test | nav-convergence E2E | NOT_YET_REPLACEABLE(/sourcing /selection /knowledge) | 是 | Legacy | 真实替代后再收敛 |
| 32 | Legacy cutover | — | canonical_cutover.py | canonical_cutover | DOMAINS/CRUD_ENTITY_DOMAIN | — | — | 无 | 无 | test_phase32/33/34_cutover | — | COMPLETE(product)/MISSING(selection) | 是 | — | 加 selection 域+409 闸 |

---

## 5. 关键缺口汇总（决定 Phase 35 实施范围，经 Corrective Freeze 同步）

> **Corrective Freeze 同步说明**：本审计报告事实无误，但 SPEC 在冻结期对两处推荐解决方案做了方向性修正，AUDIT 仅在"建议解决路径"层面对齐，不改动既有事实描述：
> - **Correction A**：不再建议在 `AnalysisItem` 增加 `requirement_id` 列（保留 Phase 33 上游不可变）；下游选型改用 `SelectionRequirement.source_analysis_item_id` 引用上游。事实"AnalysisItem 无 requirement_id FK"仍成立。
> - **Correction B**：不再建议在 `CanonicalProductSpec` 增加项目级 match/compliance/required_value 等字段；匹配/合规只落在独立 `ProductRequirementMatch`。事实"CanonicalProductSpec 仅有产品固有规格字段"仍成立。

1. **Canonical Product 证据字段缺失**：`CanonicalProduct`/`CanonicalProductSpec` 无 `evidence`/`source` 列 → SPEC 建议仅对 spec 做产品主数据自身的 additive 扩展（normalized_value / normalized_unit / source / evidence_digest / manufacturer_evidence_ref，须确有缺口），匹配/合规走独立 `ProductRequirementMatch`。
2. **结构化指标/偏差/合规缺失**：技术/功能/性能指标仅自由文本行；合规状态仅 legacy `match_status` 文本，无 UNKNOWN/COMPLIANT/PARTIAL/DEVIATION/NOT_COMPLIANT 枚举与偏差量 → 由 `ProductRequirementMatch.compliance_status` 承载。
3. **Requirement ↔ AnalysisItem 断链（Correction A 解决路径）**：`AnalysisItem.requirement` 仅为文本列，无 `requirement_id` FK（保留 Phase 33 上游不可变）；技术匹配的结构化回溯经 `SelectionRequirement.source_analysis_item_id` → `AnalysisItem` 实现，不反向修改上游表。
4. **Selection 业务域完全缺失**：无模型、无服务、无 API、无权限点、无审计接线、无测试/E2E。
5. **product.read 权限缺失** + 产品列表读未做 RBAC 校验。
6. **选型/确认/锁定关键动作未进 AuditLog**。
7. **canonical 隔离靠显式过滤**（非 ORM 自动守卫）→ 新增 Selection 实体须继承 `LegacyTenantOwned`。
8. **导航收敛条件未满足**：`/sourcing` `/selection` `/knowledge` 仍 `NOT_YET_REPLACEABLE`、普通用户可见；本阶段不得提前隐藏。

---

## 6. 结论

现有能力足以支撑 Phase 35 的**数据底座复用**（CanonicalProduct/CanonicalProductSpec/Requirement/TenderAnalysisVersion/CONFIRMED+TECHNICAL/AnalysisEvidence/ScoreCard/Quote/ProductQuoteSnapshot/SubmissionSnapshot 全部可复用），但**真正的选型业务域（Selection Service、匹配、合规、人工确认、候选、快照、审计、权限、E2E）尚未存在**，且 Canonical Product 缺证据字段、缺结构化指标/合规枚举。

本审计**不实施**任何改动。所有实施决策沉淀于同仓 `docs/phase-35-product-selection-indicator-matching-spec.md`。

**停止点：PHASE 35 SPEC READY FOR FREEZE**（未创建 migration、未改实现、未入 Phase 36）。
