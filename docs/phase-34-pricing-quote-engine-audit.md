# Phase 34 Pricing & Quote Engine — Read-only Audit

Status: **AUDIT COMPLETE / EVIDENCE RECORD**
Baseline: `HEAD = 3dd1000ee39e9f0f3c2e02076005d6e18ab9a1e6`
Migration head: `134001`
Phase 33: **SEALED**（不重开）
`v1.1.0`: immutable

本文件是**只读取证记录**，不是实现变更。本 Phase 未产生 migration、未改代码、未删表、未触碰生产/云。

## 1. Scope and method

按 UI → API → Service → Model → DB → Audit → RBAC → Tests → E2E 全链路追溯现有定价/报价/成本/价格能力，判定「可复用 / 扩展 / 桥接 / 退役」。

追溯范围（用户指定 + 仓库实证扩展）：

- `CostQuote`、`cost center`（`/cost`）、pricing / price analysis、product cost、budget
- tax、margin、discount、quote items、submission snapshots
- bid result / awarded amount、product snapshots
- Phase 22–24 quote/product snapshot 能力
- Phase 33 `PRICE` AnalysisItems

证据来源：`backend/models.py`、`backend/routers/*.py`、`backend/ai/agent/bid_tools.py`、`backend/workflow_runtime.py`、`backend/rbac.py`、`backend/observability.py`、`frontend/src/pages/*.tsx`、`frontend/src/api.js`、`frontend/tests-e2e/*.spec.ts`、`docs/phase-31|32|33*.md`。

---

## 2. Actual trace: UI → API → Service → Model → DB

### 2.1 成本与报价中心（`/cost`，legacy 主路径）

| 层 | 证据 |
|---|---|
| UI | `frontend/src/pages/CostCenter.tsx:41-155`；路由 `frontend/src/App.jsx:207`（`path="/cost"`） |
| 汇总计算 | **在浏览器内**：`CostCenter.tsx:53-55` — `totalCost = Σ(cost_price*quantity)`、`totalBid = Σ(bid_price*quantity)`、`margin = (totalBid-totalCost)/totalBid*100` |
| 写 API | `api.create/update('product', ...)` → `backend/routers/crud.py` 通用实体写（entity=product） |
| 联动重算 | `crud.py:61-72` `_recalc_cost(db, project)`；触发点 `crud.py:206-211` |
| 覆盖写 | `PUT /projects/{project_id}/cost` → `crud.py:216-229` `upsert_cost`（**允许客户端直接覆写四个计算字段**） |
| Model | `Product`（`models.py:238-255`：`quantity/cost_price/bid_price/sourcing_status/compared_count`）；`CostQuote`（`models.py:311-321`） |
| DB | `products`、`cost_quotes` |

### 2.2 报价快照 / 提交快照（Phase 22–24）

| 层 | 证据 |
|---|---|
| UI | `frontend/src/pages/DocumentsCenter.tsx:12-20`（artifacts / decision / snapshots / results / quote-snapshots 五路并发读） |
| API | `backend/routers/v11.py`：`/artifacts`(27-37)、`/decision`(39-49)、`/submit`(51-66)、`/snapshots`(68-70)、`/result`(72-81)、`/quote-snapshots`(83-93)，prefix `/api/v11` |
| 挂载 | `main.py:16,167`（`v11` 在 `PROTECTED`）；**不在** `LEGACY_ROUTERS`（`main.py:189`） |
| 租户 | `v11.py:12-18` `_tenant()` → `resolve_tenant_for_user`（校验成员关系），但**不调用 `bind_tenant`** → ORM 会话级租户守卫不生效，靠每条查询手写 `filter_by(tenant_id=tid)` |
| Model | `SubmissionSnapshot`（`models.py:1410-1421`）、`ProductQuoteSnapshot`（`models.py:1424-1438`）、`BidDecision`（1380-1390）、`SubmissionEvidence`（1392-1407）、`BidDocumentArtifact`（1364-1378） |
| DB | `submission_snapshots`、`product_quote_snapshots`、`bid_decisions`、`submission_evidences`、`bid_document_artifacts`；建于 migration `128001` |

### 2.3 结果金额（awarded amount）

- legacy：`BidResult.bid_amount`（`models.py:331`），写者 `crud.py:232-245` `upsert_result`（**有** `require_legacy_tenant` + `require_legacy_write_for_entity(db, session_tenant, "result")`）
- canonical：`SubmissionEvidence.bid_amount` / `award_amount`（`models.py:1401-1402`），写者 `v11.py:72-77`
- Phase 32 矩阵 §1.9 已判定「结果双轨分裂」，退役路径归 **Phase 40**（`docs/phase-32-entity-mapping-matrix.md:178-192`）

### 2.4 Phase 33 PRICE Analysis（权威定价输入的候选）

| 层 | 证据 |
|---|---|
| Model | `AnalysisItem.domain` CHECK 含 `PRICE`（`models.py:1686-1688`）；`TenderAnalysisVersion`（1650-1678）append-only；`TenderAnalysis`（1632-1647）`(tenant_id,tender_id)` 唯一 |
| 生命周期 | `DRAFT → PENDING_REVIEW → CONFIRMED`，`PENDING_REVIEW → REJECTED`，`CONFIRMED → SUPERSEDED`（`backend/analysis_service.py:30-43`） |
| 服务 | `analysis_service.py`：`create_draft_version`(172+，拒绝 `initial_status="CONFIRMED"`)、`confirm_version`(301+，`with_for_update()` 行锁 + 服务端 `confirmed_by`)、`supersede_version`(复制不原地改) |
| 路由 | `routers/analysis.py`：`_actor` / `_operator` / `_map_error` / `_audit` 范式 |
| 既有链接 | `AnalysisItemScoreLink`（`models.py:1748-1767`，→ `score_items_v2`）、`AnalysisItemStrategyLink`（1770-1782，→ `tender_strategies`）|
| **缺口** | **没有任何 analysis → quote/price 的链接表**；Phase 33 SPEC 已预留 future-safe hook：`docs/phase-33-structured-tender-analysis-spec.md:50` 允许在 canonical 域存在后引用 `quote_snapshot_id`，并明示「no Phase 34/35 tables are created here」 |
| UI | `/analysis/price` → `AnalysisCenter.tsx`（Phase 33.6 已改为读真实 PRICE 条目） |

### 2.5 AI 与工作流里的「报价计算」（现存三处实现）

| # | 位置 | 语义 | 是否持久化 | 舍入 |
|---|---|---|---|---|
| A | `crud.py:61-72` `_recalc_cost` | `Σ(cost_price*qty)`、`Σ(bid_price*qty)`、`gross_profit=quote-cost`、`gross_margin=(quote-cost)/quote*100` | **是** → `cost_quotes` | Python `round()`（**银行家舍入**，非 HALF_UP） |
| B | `ai/agent/bid_tools.py:36-37` `_money` + `74-106` `cost_calculate` | `quantity/unit_cost/unit_price` → `line_cost/line_quote` → `total_cost/total_quote/gross_profit/gross_margin`；`currency` 取 `ctx.arguments`（默认 `CNY`） | **否**（AI 工具返回值） | `Decimal.quantize(Decimal("0.01"), ROUND_HALF_UP)` |
| C | `workflow_runtime.py:323` `_bid_money` + `435-475` quote 阶段 | 同 B 语义；校验 `quantity>0`、`unit_cost/unit_price>=0`；`currency` 硬编码 `"CNY"`（474） | **否**（工作流节点输出） | 同上 ROUND_HALF_UP |
| D | `CostCenter.tsx:53-55` | 前端 JS float 汇总 | 否 | `toFixed(1)` 显示层 |

**结论：仓库存在 4 处报价计算实现、2 套互相冲突的舍入语义（A 的银行家舍入 vs B/C 的 ROUND_HALF_UP），没有唯一权威计算引擎。**

### 2.6 税率 / 折扣 / 控制价 / 最低毛利 / 异常价

全仓 grep（`tax_rate|tax_amount|discount|markup|rounding|control_price|min_margin|abnormal`）结果：**零命中**。

已存在的相关字段仅有：

- `Project.budget`（`models.py:199`，Float，注释「项目预算（万元）」）
- `Tender.budget`（`models.py:728`，Float，注释「预算（万元）」）
- 工作流输入校验 `budget` 非负（`workflow_runtime.py:344-351`）

**即：控制价只能由 `budget` 承载，且无 ceiling 校验、无最低毛利、无异常价告警。**

---

## 3. Entity / Capability Matrix

> 列含义：existing entity / purpose / writer / reader / tenant ownership / versioning / immutable? / current calculation semantics / reusable? / canonical-legacy status / proposed retirement path

| # | Existing entity | Purpose | Writer | Reader | Tenant ownership | Versioning | Immutable? | Current calculation semantics | Reusable? | Canonical/legacy status | Proposed retirement path |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `CostQuote` (`cost_quotes`, `models.py:311-321`) | 单项目单行成本/报价/毛利汇总 | `crud._recalc_cost`(61-72)、`crud.upsert_cost`(216-229)、`seed.py:104` | dashboard `cost`、CostCenter 统计卡 | `LegacyTenantOwned`，`project_id→projects`，`uselist=False`(218) | **无** | **否**（可原地覆写全部四字段，含 `gross_margin`） | A：float `round()`；`margin=(quote-cost)/quote` | **仅读侧可复用**（首页/看板历史口径） | **LEGACY**（Phase 32 §1.8 / SPEC §36 明确 canonical=ProductQuoteSnapshot+QuoteVersion；legacy→read-only） | Phase 34 定价收敛后转 **read-only**；补上 `cost` 域写闸（当前 `upsert_cost` 缺 `require_legacy_write_for_entity`，见 §5.3）；**不删表** |
| 2 | `Product` (`products`, `models.py:238-255`) | 投标产品清单：`quantity/cost_price/bid_price/sourcing_status/compared_count` | `crud` 通用实体写、`crud.importProducts` | CostCenter、SelectionCenter、dashboard | `LegacyTenantOwned`，`project_id→projects` | **无** | 否 | 成本/报价基础数据源（**唯一真实成本数据所在**） | **是**（作为 cost basis 源，只读引用） | **LEGACY**（C2 `CanonicalProduct` 是 canonical 主数据，但**无成本字段**，见 §4.1） | 保留为成本数据源；`compared_count` 死字段归 Phase 35；不复制出第二套产品成本 |
| 3 | `ProductSpec` (`product_specs`, `models.py:258-269`) | 产品参数与符合性 | `crud` 通用写 | SelectionCenter | `LegacyTenantOwned` | 无 | 否 | 无金额语义 | 否（Phase 35 域） | LEGACY（canonical 对应 `CanonicalProductSpec`） | Phase 35 |
| 4 | `ProductQuoteSnapshot` (`product_quote_snapshots`, `models.py:1424-1438`) | 提交时点产品级价格事实（name/brand/model/manufacturer/cost/quote/specs_json） | `v11.create_quote_snapshot`(83-88) | DocumentsCenter、submit payload | `tenant_id` + `project_id`（**`Base` 非 LegacyTenantOwned** → 不受 ORM 会话守卫，靠手写 filter） | **无版本**（无 `version_no`，仅 `id` 递增） | 实践中是（无 update 端点）但**非强制不变式** | 无计算：`cost`/`quote` 为客户端传入裸值；**无 quantity / unit / tax / currency / rounding** | **是 —— 扩展**（Phase 31 §Phase 34 明确「不动既有 quote-snapshot 契约（升级为版本链）」） | **CANONICAL（PARTIAL）**：Phase 24 建、Phase 32 承认为 canonical 目标，但字段粒度不足 | **REUSED + EXTENDED**：加 `quote_version_id`（可空，兼容存量）、`quantity`、`unit`、`tax_*`；作为**提交时点快照**，不是编辑模型 |
| 5 | `SubmissionSnapshot` (`submission_snapshots`, `models.py:1410-1421`) | 提交快照：`snapshot_no`/`payload_json`/`digest`(SHA-256)/`submitted_by`/`submitted_at` | `v11.submit`(51-66) | DocumentsCenter | `tenant_id` + `project_id`（`Base`） | `snapshot_no` 递增 | 实践中是（无 update 端点）；**`SUBMISSION_SNAPSHOT_MUTATION=0` 目前靠「无端点」而非强制不变式** | 无计算；digest = `sha256(json.dumps(sort_keys=True))` | **是 —— 扩展** | **CANONICAL**（Phase 24） | **REUSED + EXTENDED**：加 `quote_version_id`（可空）；payload 纳入 QuoteVersion 明细 + `calculation_digest`；保留 `digest` 可复算校验 |
| 6 | `BidDecision` (`bid_decisions`, `models.py:1380-1390`) | 投/不投决策（含 `supersedes_id` 链） | `v11.decide`(39-45) | DocumentsCenter | `tenant_id` + `project_id` | **append-only supersede 链** | 是 | 无金额 | 是（作为「提交前须有 bid 决策」的前置闸门范式） | CANONICAL（Phase 23） | 保持；Phase 34 复用其「前置闸门 + append-only」范式 |
| 7 | `SubmissionEvidence` (`submission_evidences`, `models.py:1392-1407`) | 中标结果证据：`result/rank/bid_amount/award_amount/recorded_by` | `v11.result`(72-77) | DocumentsCenter | `tenant_id` + `project_id` | 无 | 实践是 | 无计算（金额为登记值） | 是（结果金额 canonical 读源） | **CANONICAL**（Phase 32 §1.9） | 保持；结果双轨分裂归 **Phase 40**（不在本 Phase 修） |
| 8 | `BidResult` (`bid_results`, `models.py:324-337`) | legacy 结果：`result/rank/bid_amount/purchase_unit/agency/score/reason` | `crud.upsert_result`(232-245) | ResultsCenter、AnalyticsCenter、Home、stats | `LegacyTenantOwned`，`project_id` | 无 | 否 | 无计算 | 仅读侧 | **LEGACY** | Phase 40 统一结果口径后只读；本 Phase 不动 |
| 9 | `Project.budget` (`models.py:199`) / `Tender.budget` (`models.py:728`) | 预算（万元，Float） | legacy 项目写 / `bidops.create_tender`(`bidops.py:194`) | ai.py:156、results.py:21、workflow_runtime:344 | legacy / canonical 各自 | 无 | 否 | **无 ceiling 校验**（仅工作流校验非负） | **是**（作为 control price / budget ceiling 的现有承载） | 双轨（legacy Project 与 canonical Tender 各有一份） | 本 Phase 以 **`Tender.budget`（canonical）** 为 ceiling 默认来源；legacy `Project.budget` 仅兼容读 |
| 10 | `TenderAnalysisVersion` + `AnalysisItem(domain=PRICE)` (`models.py:1650-1714`) | 结构化分析版本与条目（PRICE 域） | `analysis_service` + `routers/analysis.py`；AI 经 `/api/biddoc/apply` 落 PENDING_REVIEW | `/analysis/price`（Phase 33.6）、本 Phase 定价输入 | `tenant_id` + `tender_id`（经 `TenderAnalysis`） | **append-only 版本链**（`uq_analysis_version_no`） | CONFIRMED 不可原地改（409） | 无金额计算 | **是**（权威定价输入的唯一候选） | **CANONICAL**（Phase 33 已封） | 保持不动；Phase 34 只**新增只读引用 + 显式 provenance 链接** |
| 11 | `AnalysisItemScoreLink` / `AnalysisItemStrategyLink` (`models.py:1748-1782`) | 分析条目 ↔ 评分项 / 策略的显式链接（unique pair + tenant-safe FK） | `routers/analysis.py:302+` | item_dict 输出 | `tenant_id` | 无 | 是（无 update） | 无 | **是 —— 作为范式模板**（Phase 34 的 quote provenance 链接照此建模） | CANONICAL（Phase 33） | 保持；新增 `quote_version`/`quote_item` ↔ analysis 的**平行**链接表 |
| 12 | `CanonicalProduct` / `CanonicalProductSpec` (`models.py:1541-1576`) | C2 canonical 产品主数据与规格 | `routers/canonical.py`（product.write） | canonical 读视图 | `tenant_id` | 无 | 否 | **无成本/价格字段**（name/category/brand/model/manufacturer/status 而已） | **否（对定价而言）** | CANONICAL（Phase 32 C2） | **不在本 Phase 加成本字段**（会复制出第二套产品成本，违反「不新建 Product 聚合」） |
| 13 | 计算点 A `crud._recalc_cost` | 项目成本汇总 | 自动联动 | CostQuote | 继承 legacy | — | — | float `round()`（银行家舍入） | **否（语义错误，须退役为只读兼容）** | LEGACY | 收敛到统一引擎；cutover 后不再作为写侧 |
| 14 | 计算点 B `bid_tools.cost_calculate` | AI 工具 `bid.cost.calculate` | Agent 运行时 | 工具返回（不落库） | Task Scope 约束 | — | — | Decimal ROUND_HALF_UP 0.01；currency 由 `ctx.arguments` 传入 | **语义可复用，位置不可复用**（在 AI 工具层 = AI 当算术权威的风险点） | PARTIAL | 抽取为共享确定性引擎；AI 工具改为**调用引擎**，不得自带算术 |
| 15 | 计算点 C `workflow_runtime` quote 阶段 | 工作流报价节点输出 | 工作流引擎 | 下游 draft/review 节点 | workflow 输入 | — | — | 同 B；currency 硬编码 CNY | **语义可复用** | PARTIAL | 同上，委托共享引擎 |
| 16 | 计算点 D `CostCenter.tsx:53-55` | 前端展示汇总 | 浏览器 | UI | — | — | — | JS float + `toFixed(1)` | **否** | LEGACY 展示 | 改为只读展示服务端 `calculation_result` |

---

## 4. Prior frozen decisions that bind Phase 34

这些是**已冻结的先前决定**，Phase 34 必须遵守，不得重新发明：

| 来源 | 冻结内容 |
|---|---|
| `docs/phase-31-v1.2-product-gap-discovery.md:221-231`（Phase 34，P0） | Goal：从「台账+快照」升级为「价格分析」：`control_price`；`QuoteLineItem`（BOQ 分项）；税费参数；`QuoteVersion`（version_no+状态机+lock）；价格评分办法结构化（基准价/最低价公式）。**Non-goals：不接竞争报价 AI（规则先行）；不动既有 quote-snapshot 契约（升级为版本链）**。Data model：新增 QuoteVersion/QuoteLineItem/税费 + migration；`ProductQuoteSnapshot` **升级为版本链**（对齐 `TenderStrategyVersion` append-only 范式 `models.py:1008-1028`）。API：`/api/pricing/*`。UI：**独立 `/pricing` 页（脱离 AnalysisCenter 共享视图）**。AI：预留 pricing capability（不实现）。Acceptance：多版本可算毛利/税费、可锁定、提交快照关联版本；pricing e2e 扩展到快照/锁定段 |
| `docs/phase-32-entity-mapping-matrix.md:162-176`（§1.8 CostQuote） | canonical 目标 = `ProductQuoteSnapshot` + **Phase 34 拟建 QuoteVersion/QuoteLineItem**；Mapping Key **UNRESOLVED**（单行汇总 vs 多版本分项）；Conflict：**税费/控制价/锁定在 legacy CostQuote 全缺**；Unmapped **全部**；Retirement：Phase 34 收敛，legacy 只读 |
| `docs/phase-32-canonical-domain-convergence-spec.md:36` | 报价/成本 canonical = `ProductQuoteSnapshot`（**Phase 34 升 QuoteVersion**）；legacy = `CostQuote`（**read-only**） |
| `frontend/src/navConvergence.ts:139-149` | `/cost`「成本与报价中心」domain=`cost`，`replacementStatus=NOT_YET_REPLACEABLE`，note：**「CostQuote → ProductQuoteSnapshot 归 Phase 34」** |
| `docs/phase-33-structured-tender-analysis-spec.md:50` | 33 的 future-safe hook 允许在 canonical 域存在后引用 `quote_snapshot_id`；并明示本 Phase 不建 34/35 表 |
| `docs/phase-33-structured-tender-analysis-audit.md:9` | 「Phase 34 (quote engine) and Phase 35 (product/indicator matching) are not started」 |

---

## 5. Security inventory

### 5.1 RBAC

`backend/rbac.py:60-84` `SYSTEM_PERMISSIONS` 现有 17 个权限点，**没有任何 `quote.*` / `cost.*` / `pricing.*` 权限点**。Phase 33 已确立的分析域五点范式（`analysis.read/edit/confirm/link_score/link_strategy`）是本 Phase 的建模模板。

### 5.2 身份与 actor

- `v11.py` 全路由仅 `require_password_current` + `resolve_tenant_for_user`，**无 RBAC 权限点校验**；`created_by`(36)、`decided_by`(44)、`submitted_by`(55,65)、`recorded_by`(75) **全部取自请求体** → 与 Phase 33 `CLIENT_TRUSTED_ACTOR=0` 红线冲突。
- `crud.upsert_cost` 用 `require_write`（`auth.py:225` = `require_role("manager")`，**legacy 角色字符串，非租户 RBAC 权限点**）。

### 5.3 租户隔离

| 端点 | 会话绑定 | ORM 会话守卫 | 显式 tenant 过滤 | 结论 |
|---|---|---|---|---|
| `PUT /projects/{id}/cost` (`crud.py:216`) | ❌ 无 `require_legacy_tenant` | ❌ 不生效 | ❌ `db.query(Project).filter(Project.id==...)` 无租户条件 | **缺口**：任意已认证写用户可改任意项目成本报价 |
| `PUT /projects/{id}/result` (`crud.py:232`) | ✅ | ✅ | ✅ + `require_legacy_write_for_entity(db, session_tenant, "result")` | 合规（对照组） |
| `/api/v11/*` (`v11.py`) | ❌（只 `resolve_tenant_for_user`，不 `bind_tenant`） | ❌（且 5 张表均为 `Base` 非 `LegacyTenantOwned`） | ✅ 每条查询手写 `filter_by(tenant_id=tid)` | 当前安全，但**依赖人工纪律**，无机制兜底 |
| `/api/analysis/*` (Phase 33) | ✅ | ✅ | ✅ + 服务层 tenant-safe FK 校验 | 合规（Phase 34 对齐目标） |

### 5.4 写切换（cutover）域

`backend/canonical_cutover.py:22-31` `DOMAINS = biz_project, tender, result, score_card, solution, product, bid_task, inquiry` —— **没有 `cost`，也没有 `quote`**。`ENTITY_DOMAIN` 把 `"cost"` 映射到 `"result"`（`canonical_cutover.py:44`），而 `navConvergence.ts:144` 用的是 `domain: 'cost'`。

**结论：`cost` 域在导航层存在、在 cutover 机制里不存在，且被错挂到 `result`。Phase 34 需要一个一等 `quote`（并厘清 `cost`）切换域，否则「legacy 只读」无法强制执行。**

### 5.5 AuditLog

`observability.py:185-197` `record_audit(db, tenant_id, *, user_id, project_id, entity_type, entity_id, action, detail)` 可用。Phase 33 已在 `routers/analysis.py` 建立 `_audit()` 范式（`action ∈ {create, edit, submit, confirm, reject, supersede, link}`）。**报价/成本路径当前零审计**（`crud.upsert_cost`、`v11` 全部未调用 `record_audit`）。

---

## 6. Tests / Browser E2E coverage

| 能力 | 后端单测 | Browser E2E | 判定 |
|---|---|---|---|
| CostCenter 产品 CRUD + 前端汇总 | 无专属 | `frontend/tests-e2e/pricing.spec.ts:22-101`（4 步：建项目 → 渲染 → 新增 → 编辑） | **仅覆盖展示层**，无版本/锁定/税费/快照 |
| `_recalc_cost` / CostQuote | 无 | 无 | **MISSING** |
| `/api/v11` artifacts/decision/submit/result/quote-snapshots | **零后端测试**（grep `v11|submission_snapshots|ProductQuoteSnapshot` 于 `backend/tests/` 无命中） | 无 | **MISSING**（Phase 31 曾要求「v11 端点 ≥ 后端测试覆盖」） |
| 工作流报价节点（计算点 C） | `backend/tests/test_bid_workflow_templates.py:345-355`（断言 `estimated_cost=205000.0`、`current_quote=267500.0`、`gross_profit=62500.0`、`gross_margin=23.36`） | 无 | PARTIAL（仅瞬态） |
| AI 工具报价（计算点 B） | `backend/tests/test_bid_agent_tools.py:168-171`（`70.02 / 106.67 / 36.65 / 34.36`） | 无 | PARTIAL（仅瞬态） |
| Phase 33 PRICE analysis → 价格视图 | `backend/tests/test_phase33_analysis.py`(16) + `test_phase33_cutover.py`(5) | `frontend/tests-e2e/phase33-analysis-views.spec.ts`（三域视图真实数据） | COMPLETE（Phase 33） |
| 报价锁定 / 版本 / 提交快照关联 | 无 | 无 | **MISSING（Phase 34 待建）** |

---

## 7. Actual gaps（Phase 34 必须填的洞）

1. **没有 Quote 聚合**：无 `Quote` / `QuoteVersion` / `QuoteItem`；`CostQuote` 是单行汇总，`ProductQuoteSnapshot` 是无版本的裸行。
2. **没有唯一权威计算引擎**：4 处实现、2 套舍入语义（§2.5）。
3. **税费/折扣/加成/币种/最小单位全部缺失**（§2.6）。
4. **没有锁定语义**：无 lock 状态、无 lock 事务、无「锁定后改价须新版本 + 重新锁定」。
5. **没有计算 provenance**：不记录用了哪套规则、哪些输入、得到什么 digest。
6. **PRICE Analysis → Quote 无 provenance**：Phase 33 只预留了 hook，链接表不存在。
7. **CLIENT_TRUSTED_LOCK_ACTOR 风险**：v11 与 `upsert_cost` 的 actor 全取请求体（§5.2）。
8. **租户隔离缺口**：`PUT /projects/{id}/cost` 无会话绑定无租户过滤（§5.3）。
9. **cutover 域缺失**：无 `quote` 域，`cost` 被错挂 `result`（§5.4）。
10. **零审计**：报价/成本写路径未落 AuditLog（§5.5）。
11. **测试缺口**：v11 全链路零后端测试；无锁定/版本 E2E（§6）。
12. **提交快照不变式非强制**：`SUBMISSION_SNAPSHOT_MUTATION=0` 靠「没有 update 端点」而非机制保证。

---

## 8. Invariant risk assessment（现状 → 目标）

| Invariant | 现状 | Phase 34 目标 |
|---|---|---|
| `QUOTE_DUAL_WRITE = 0` | ❌ 风险：cutover 后 legacy `CostQuote` 仍可被 `upsert_cost` 写（无写闸） | 加 `quote` 切换域 + `upsert_cost` 写闸；ON 后 `cost_quotes` 零新写 |
| `CLIENT_TRUSTED_LOCK_ACTOR = 0` | ❌ v11/`upsert_cost` actor 全取请求体 | 服务端派生（`_operator()` 范式） |
| `CROSS_TENANT_QUOTE_ACCESS = 0` | ❌ `upsert_cost` 无租户过滤 | 全表 `tenant_id` + 会话绑定 + 服务层 tenant-safe FK |
| `LOCKED_VERSION_MUTATION = 0` | N/A（无锁） | 状态机 + 409 + append-only supersede |
| `DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT = 0` | N/A（无绑定） | 绑定时校验 `status == CONFIRMED`；DRAFT/REVIEW 仅预览端点 |
| `AI_AS_ARITHMETIC_AUTHORITY = 0` | ❌ 最高危：唯一可用的 Decimal 引擎住在 AI 工具层（`bid_tools.cost_calculate`） | 引擎下沉为共享确定性服务；AI 只能调用、只能解释/推荐 |
| `SUBMISSION_SNAPSHOT_MUTATION = 0` | ⚠️ 靠无端点 | 端点层拒绝 + digest 可复算校验 |

---

## 9. Non-findings（明确不是本 Phase 的事）

- 结果双轨（`BidResult` vs `SubmissionEvidence`）→ **Phase 40**（`phase-32-entity-mapping-matrix.md:192`）
- 产品选型/指标匹配、`compared_count` 死字段 → **Phase 35**（`navConvergence.ts:115`、`phase-31:233-243`）
- `CanonicalProduct` 补成本字段 → 会复制第二套产品成本，违反「不新建 Product 聚合」，**不在本 Phase**
- 竞争报价 AI → Phase 31 已列为 non-goal
- 价格评分办法公式（基准价/最低价）的**评分**侧 → 属评分域；本 Phase 只做「定价」侧，不新增评分模型
