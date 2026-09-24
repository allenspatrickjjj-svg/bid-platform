# Phase 34 Pricing & Quote Engine — Frozen Implementation Specification

Status: **SPEC READY FOR FREEZE**
Scope: schema / API / UI / security / test / migration design only. **本 SPEC 不含 migration、不含实现、不做破坏性清理。**

Baseline: `HEAD = 3dd1000ee39e9f0f3c2e02076005d6e18ab9a1e6`
Migration head: `134001`
Phase 33: **SEALED**（不重开）
`v1.1.0`: immutable
配套只读取证：`docs/phase-34-pricing-quote-engine-audit.md`

---

## 1. Target architecture

```text
BizProject / Tender            （既有聚合，不新建）
      ↓
Quote                          一个 (tenant_id, tender_id) 一个逻辑聚合
      ↓
QuoteVersion[]                 append-only（DRAFT → PENDING_REVIEW → LOCKED）
      └─ QuoteItem[]           BOQ 分项（数量/单位/成本基准/税率/折扣/定价模式）
            ↓
      calculation              服务端确定性引擎（唯一算术权威）
            ↓
Review / Adjustment            review_approve / review_reject
            ↓
Locked QuoteVersion            不可原地修改；改价须 supersede 新版本 + 重新锁定
            ↓
Submission Price Snapshot      SubmissionSnapshot + ProductQuoteSnapshot（可复算 digest）
```

红线：**不新建 Project / Tender / Product 聚合**（`Product` 只作只读成本基准源；`BizProject` 经 `Tender.biz_project_id` 可达；legacy `Project` 经既有 `canonical_entity_links` 桥可达，不新增 FK、不做 ID 相等推断）。

---

## 2. Aggregate ownership

| 决策 | 值 | 证据 / 理由 |
|---|---|---|
| Quote 归属 | `(tenant_id, tender_id)` 唯一 | 与 Phase 33 `TenderAnalysis`(`models.py:1632-1647`) 同构；PRICE 分析权威按 tender 组织；`Tender` 是 Phase 32 认定的 canonical 招标 |
| BizProject 可达性 | 经 `Tender.biz_project_id`（`models.py:723`），**不冗余列** | 避免双写与口径分裂 |
| legacy Project 可达性 | 经既有 `canonical_entity_links` 桥；**不新增 project_id FK** | Phase 32 红线：桥是唯一映射通道，禁止 guessed mapping |
| 成本基准源 | legacy `Product.cost_price / bid_price / quantity`（`models.py:248-250`），**只读引用** | 审计实证：`CanonicalProduct`(`models.py:1541-1555`) **无成本字段**；`Product` 是当前唯一真实成本数据所在。给 CanonicalProduct 补成本会复制出第二套产品成本，违反「不新建 Product 聚合」 |

---

## 3. Schema（additive，新增 4 张表；业务表数 80 → 84）

### 3.1 `quotes`

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | Integer PK | |
| `tenant_id` | Integer NOT NULL FK `tenants.id` | 隔离键 |
| `tender_id` | Integer NOT NULL FK `tenders.id` | 归属招标 |
| `currency` | String NOT NULL DEFAULT `'CNY'` | 币种 |
| `created_by` | String NOT NULL | 服务端身份 |
| `created_at` | String NOT NULL | |

`UniqueConstraint(tenant_id, tender_id, name="uq_quote_scope")`；`Index(ix_quote_tender, tenant_id, tender_id)`。

### 3.2 `quote_versions`（append-only）

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | Integer PK | |
| `tenant_id` | Integer NOT NULL FK `tenants.id` | |
| `quote_id` | Integer NOT NULL FK `quotes.id` | |
| `version_no` | Integer NOT NULL CHECK `>0` | 单调递增 |
| `status` | String NOT NULL CHECK `DRAFT,PENDING_REVIEW,LOCKED,REJECTED,SUPERSEDED` DEFAULT `DRAFT` | 生命周期 |
| `currency` | String NOT NULL DEFAULT `'CNY'` | |
| `tax_mode` | String NOT NULL CHECK `EXCLUSIVE,INCLUSIVE` DEFAULT `EXCLUSIVE` | 见 §6.2 |
| `default_tax_rate` | Numeric(9,6) NOT NULL DEFAULT `0` | 行级为空时继承 |
| `control_price` | Numeric(18,6) NULL | 控制价（显式覆盖） |
| `budget_ceiling` | Numeric(18,6) NULL | 预算上限；为空时回退 `Tender.budget` |
| `min_margin_pct` | Numeric(9,6) NULL | 最低毛利率阈值（告警） |
| `source_analysis_version_id` | Integer NULL FK `tender_analysis_versions.id` | **PRICE 分析 provenance（仅 CONFIRMED 可绑定）** |
| `source_analysis_status_snapshot` | String NULL | 绑定时刻的分析版本状态（审计留痕） |
| `analysis_superseded` | Boolean NOT NULL DEFAULT false | 绑定后该分析版本被取代的**告警标记**（不自动重绑） |
| `calculation_result_json` | Text NULL | 引擎输出（冻结快照） |
| `calculation_digest` | String NULL | 计算结果 digest |
| `calculation_rule_version` | String NULL | 规则版本（如 `quote-calc-1.0`） |
| `created_by` / `reviewed_by` / `locked_by` | String NULL | **全部服务端派生** |
| `created_at` / `reviewed_at` / `locked_at` / `superseded_at` | String NULL | |
| `note` | String NULL | 版本说明 |

约束：`UniqueConstraint(tenant_id, quote_id, version_no, name="uq_quote_version_no")`；`CheckConstraint(version_no > 0)`；`CheckConstraint(status IN (...))`；`Index(ix_quote_version_quote, tenant_id, quote_id)`。
服务层强制：**同一 quote 至多一个 `LOCKED` 版本**（对齐 Phase 33 `current_confirmed` 语义）。

### 3.3 `quote_items`

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | Integer PK | |
| `tenant_id` | Integer NOT NULL FK `tenants.id` | |
| `quote_version_id` | Integer NOT NULL FK `quote_versions.id` | |
| `line_no` | Integer NOT NULL | BOQ 行序 |
| `name` | String NOT NULL | 分项名称 |
| `unit` | String NOT NULL DEFAULT `'项'` | 单位（台/套/项…） |
| `quantity` | Numeric(18,6) NOT NULL DEFAULT 1 | 数量 |
| `product_id` | Integer NULL FK `products.id` | 成本基准源（legacy Product，只读引用） |
| `cost_basis_source` | String NOT NULL CHECK `PRODUCT,MANUAL,SNAPSHOT` DEFAULT `MANUAL` | 成本来源 |
| `unit_cost` | Numeric(18,6) NOT NULL | **创建时刻捕获的成本基准快照**（后续产品涨价不改历史） |
| `cost_basis_digest` | String NULL | 成本来源快照 digest |
| `tax_rate` | Numeric(9,6) NULL | 为空继承版本 `default_tax_rate` |
| `discount_rate` | Numeric(9,6) NOT NULL DEFAULT 0 | 折扣率 % |
| `discount_amount` | Numeric(18,6) NOT NULL DEFAULT 0 | 折扣额 |
| `adjustment_reason` | String NULL | 调价/调整说明 |
| `pricing_mode` | String NOT NULL CHECK `MANUAL,TARGET_MARGIN,MARKUP` DEFAULT `MANUAL` | 定价驱动方式 |
| `unit_bid_price` | Numeric(18,6) NULL | `MANUAL` 时为输入；其余模式由引擎算出 |
| `target_margin_pct` / `markup_pct` | Numeric(9,6) NULL | 对应模式的驱动参数 |
| `line_cost_excl_tax` | Numeric(18,6) NULL | 引擎输出 |
| `line_total_excl_tax` | Numeric(18,6) NULL | 引擎输出 |
| `line_discount_amount` | Numeric(18,6) NULL | 引擎输出 |
| `line_net_excl_tax` | Numeric(18,6) NULL | 引擎输出 |
| `line_tax_amount` | Numeric(18,6) NULL | 引擎输出 |
| `line_net_incl_tax` | Numeric(18,6) NULL | 引擎输出 |
| `margin_pct` / `markup_pct_result` | Numeric(9,6) NULL | 行级毛利/加成率（引擎输出） |
| `created_by` / `created_at` | String NOT NULL | |

约束：`CheckConstraint(cost_basis_source IN (...))`、`CheckConstraint(pricing_mode IN (...))`、`CheckConstraint(quantity > 0)`、`CheckConstraint(unit_cost >= 0)`；`Index(ix_quote_item_version, tenant_id, quote_version_id)`。

### 3.4 `quote_item_analysis_links`（PRICE 分析 provenance）

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | Integer PK | |
| `tenant_id` | Integer NOT NULL FK `tenants.id` | |
| `quote_item_id` | Integer NOT NULL FK `quote_items.id` | |
| `analysis_item_id` | Integer NOT NULL FK `analysis_items.id` | 仅可链接 `domain='PRICE'` 的条目 |
| `relation_type` | String NOT NULL DEFAULT `'prices'` | |
| `created_at` | String NOT NULL | |

约束：`UniqueConstraint(tenant_id, quote_item_id, analysis_item_id, name="uq_quote_item_analysis_pair")`；两个 tenant 索引。建模直接对齐 Phase 33 `AnalysisItemScoreLink`(`models.py:1748-1767`)。

### 3.5 既有表的 additive 扩展（**不删列、不改语义**）

| 表 | 新增列 | 说明 |
|---|---|---|
| `submission_snapshots` | `quote_version_id` Integer NULL FK `quote_versions.id` | 可空 → 存量行有效；提交快照关联锁定版本 |
| `product_quote_snapshots` | `quote_version_id` Integer NULL FK `quote_versions.id`；`quantity` Numeric(18,6) NULL；`unit` String NULL；`tax_rate` Numeric(9,6) NULL；`tax_amount` Numeric(18,6) NULL；`discount_amount` Numeric(18,6) NULL | 补齐「提交时点价格事实」的粒度缺口（审计 §3 #4：现无 quantity/unit/tax/currency） |

---

## 4. QuoteVersion lifecycle

```text
DRAFT ──submit──→ PENDING_REVIEW ──review(approve)──→ (可 lock)
  │                     │                                  │
  │                     └──review(reject)──→ REJECTED      └──lock──→ LOCKED ──supersede──→ SUPERSEDED
  └──bind-analysis / calculate / items 编辑（仅 DRAFT 与 PENDING_REVIEW）      │
                                                                              └──snapshot──→ SubmissionSnapshot
```

- 允许的迁移：`DRAFT→PENDING_REVIEW`、`PENDING_REVIEW→LOCKED`、`PENDING_REVIEW→REJECTED`、`LOCKED→SUPERSEDED`（仅当新版本锁定）。
- **禁止**：`LOCKED→(任意可编辑状态)`；`REJECTED→*`（须 supersede）；`SUPERSEDED→*`。
- `LOCKED` 版本的 items / 版本字段一律只读（写 → **409**）。
- 改价 = `POST /supersede` → 复制 items 生成新 `DRAFT`（**绝不原地修改源版本**）→ 重新 submit / review / **lock**。

---

## 5. Deterministic calculation engine

### 5.1 位置与权威

新增 `backend/quote_calculation.py`：**纯函数、无 DB、无 IO、无 AI、无随机数**。

- 唯一算术权威。所有金额/税率/毛利/折扣/合计只由它产出。
- `ai/agent/bid_tools.py:74-106` 的 `cost_calculate` 与 `workflow_runtime.py:435-475` 的 quote 阶段**下沉为对该引擎的委托**（消除审计 §2.5 的 4 处实现 / 2 套舍入语义分裂）。
- 前端**不得**自行汇总展示金额；只读服务端 `calculation_result_json`（替换 `CostCenter.tsx:53-55` 的浏览器内计算）。
- AI 只能**解释 / 推荐**定价策略（如建议毛利率），**AI 推荐 ≠ 计算价格、≠ 锁定报价**；AI 输出不得写入 `calculation_*` 字段。

### 5.2 输入 / 输出

- 输入：`currency`、`tax_mode`、`default_tax_rate`、`control_price`/`budget_ceiling`、`min_margin_pct`、items[]（quantity/unit_cost/tax_rate/discount_*/pricing_mode/*_pct/unit_bid_price）、`rule_version`。
- 输出：每行 `line_cost_excl_tax / line_total_excl_tax / line_discount_amount / line_net_excl_tax / line_tax_amount / line_net_incl_tax / margin_pct`；合计 `total_*`；`gross_profit / margin_pct / markup_pct`；`warnings[]`；`calculation_digest`。
- `calculation_digest = sha256(canonical_json(inputs + rule_version + outputs))`（`sort_keys=True`，对齐 `v11.py:64` 既有 digest 惯例）。

### 5.3 计算规则（有序，逐条可测）

1. 所有金额/比率经 `Decimal(str(v))` 解析；禁止 float 参与运算。
2. `line_cost_excl_tax = q2(quantity × unit_cost)`（成本基准视为不含税）。
3. 单价确定（`pricing_mode`）：
   - `MANUAL`：`unit_bid_price` 直接给定（语义由 `tax_mode` 决定，见 §6.2）；
   - `TARGET_MARGIN`：`unit_bid_price = q6(unit_cost / (1 − target_margin_pct/100))`（**margin on price**）；
   - `MARKUP`：`unit_bid_price = q6(unit_cost × (1 + markup_pct/100))`（**markup on cost**）。
   `pricing_mode` 三者互斥；参数缺失 → 400。
4. `line_total_excl_tax = q2(quantity × unit_bid_price)`（`INCLUSIVE` 时先按 §6.2 反算不含税单价）。
5. `line_discount_amount = q2(q2(line_total_excl_tax × discount_rate/100) + q2(discount_amount))`。
6. `line_net_excl_tax = q2(line_total_excl_tax − line_discount_amount)`。
7. 税额：`EXCLUSIVE` → `line_tax_amount = q2(line_net_excl_tax × tax_rate/100)`，`line_net_incl_tax = q2(line_net_excl_tax + line_tax_amount)`；`INCLUSIVE` → `line_tax_amount = q2(line_net_incl_tax − q6(line_net_incl_tax / (1 + tax_rate/100)))`，`line_net_excl_tax = q2(line_net_incl_tax − line_tax_amount)`。
8. **合计 = 已舍入行值求和后再舍入一次**（sum-of-rounded-lines，保证可复算，不做「先求和再舍入」）。
9. `gross_profit = q2(total_net_excl_tax − total_cost_excl_tax)`；`margin_pct = q2(gross_profit / total_net_excl_tax × 100)`（总额为 0 时 0）；`markup_pct = q2(gross_profit / total_cost_excl_tax × 100)`（成本为 0 时 0）。
10. 校验（硬性 400）：`quantity > 0`；`unit_cost ≥ 0`；`unit_bid_price ≥ 0`；`tax_rate ∈ [0,100)`；`discount_rate ∈ [0,100]`。
11. 告警（**默认 advisory，不阻断**）：超 `control_price`/`budget_ceiling`；低于 `min_margin_pct`；`gross_profit < 0`；单价偏离控制价超过阈值（异常价）。
12. `rule_version` 常量（初版 `quote-calc-1.0`）；规则变更必须升版本并同步更新 digest 口径。

### 5.4 舍入语义（唯一）

- 金额：`Decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)` —— **沿用仓库既有 `_money`/`_bid_money`（`bid_tools.py:36-37`、`workflow_runtime.py:323`）语义**，与既有断言（`test_bid_workflow_templates.py:345-355` → `23.36`、`test_bid_agent_tools.py:168-171` → `34.36`）一致。
- 中间比率：scale 6（`q6`）；展示/落库比率：scale 2。
- **明确废弃** `crud.py:61-72` `_recalc_cost` 的 Python `round()`（银行家舍入）。

---

## 6. Tax / margin / rounding / discount 语义

### 6.1 税

- `tax_rate` 行级可覆盖版本默认；`tax_mode` 版本级统一。
- 中国增值税语境下同时保留不含税与含税两套金额，**两者都落库**（`line_net_excl_tax` + `line_net_incl_tax`），避免事后反算歧义。

### 6.2 `tax_mode` 默认（**待确认决策 D-1**）

推荐默认 **`EXCLUSIVE`**（报价单价为不含税单价，税金另计）——与既有 `unit_cost`/`unit_price` 均为「单价」语义（审计 §2.5 B/C）最接近，且 `INCLUSIVE` 需要反算除法、引入额外舍入歧义。

### 6.3 margin vs markup（两者并存，语义互斥）

| 指标 | 公式 | 依据 |
|---|---|---|
| `margin_pct`（毛利率，**on price**） | `(price − cost) / price × 100` | 沿用既有 `gross_margin`(`crud.py:72`、`bid_tools.py:97-98`) |
| `markup_pct`（加成率，**on cost**） | `(price − cost) / cost × 100` | 新增；与 margin 明确区分，不得混用 |

`pricing_mode` 三选一强制互斥，落库记录用的是哪一种，杜绝「毛利率/加成率」口径混用。

### 6.4 discount

`discount_rate`（%）与 `discount_amount`（绝对值）可并存，按 §5.3-5 顺序先率后额、各自舍入；`adjustment_reason` 必填于手工调整（审计可追溯）。

### 6.5 currency

`currency` 为 Quote/QuoteVersion 级（默认 `CNY`），**不接受行级币种**（避免隐式汇率）。多币种为后续 Phase，本版引擎在 `currency != 'CNY'` 时仍按 scale=2 计算并告警。

---

## 7. PRICE Analysis provenance（Phase 33 集成）

### 7.1 唯一权威输入

**只有最新 `CONFIRMED` 的 PRICE AnalysisVersion 及其 `domain='PRICE'` 的 AnalysisItems 可成为正式定价输入。**

### 7.2 绑定规则

- `POST /quote-versions/{id}/bind-analysis`：`analysis_version.status` 必须为 `CONFIRMED`，且 `TenderAnalysis.tender_id == Quote.tender_id`（tenant-safe）；否则 **409**。
- 绑定写入 `source_analysis_version_id` + `source_analysis_status_snapshot='CONFIRMED'`，并可按条目建 `quote_item_analysis_links`（仅 `domain='PRICE'`）。
- 只读预览端点 `GET /api/pricing/tenders/{tender_id}/quote-preview?analysis_version_id=` **接受 DRAFT/PENDING_REVIEW**，但：仅返回预览计算结果，**绝不写 `source_analysis_version_id`、绝不写 `calculation_*` 权威字段** → 强制 `DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0`。
- 绑定后若该分析版本被 `SUPERSEDED`：置 `analysis_superseded=true`（**告警**），**不自动重绑、不修改已锁定版本**；重新绑定须显式人工操作并生成新 QuoteVersion。

### 7.3 不做的事

- 不修改 Phase 33 任何表/服务/路由；不新增评分模型（与 Phase 33「THIRD_SCORE_MODEL=0」红线一致）。
- **价格评分办法结构化（基准价/最低价公式）不在本 SPEC 授权范围**（见 §17 D-5）。

---

## 8. Product / cost provenance

- `QuoteItem.product_id` → legacy `products.id`（只读引用，不级联改产品）。
- `unit_cost` 在**行创建时刻捕获**并冻结；后续 `Product.cost_price` 变化**不回写历史版本**（历史可复算）。
- `cost_basis_source ∈ {PRODUCT, MANUAL, SNAPSHOT}` 明示来源；`cost_basis_digest` 记录当时产品/成本快照 digest（可得时填写，不可得时 NULL，**绝不编造**——沿用 Phase 33 evidence 纪律）。
- 不在 `CanonicalProduct` 上加成本字段（会复制第二套产品成本）。

---

## 9. Lock transaction

对齐 Phase 33 `analysis_service.confirm_version`(`analysis_service.py:301+`) 的实现范式：

1. 依赖：`require_legacy_tenant` + `require_password_current` + `_actor(db, user, tenant, "quote.lock")`（身份桥 fail closed + RBAC）。
2. `SELECT ... FOR UPDATE` 行锁 `QuoteVersion`。
3. `status` 必须为 `PENDING_REVIEW`（`DRAFT` 须先 submit）→ 否则 **409**。
4. 服务端重算：若 `calculation_digest` 与库中不一致 → **409**（禁止锁定陈旧/被篡改的计算结果）。
5. 若 `source_analysis_version_id` 非空：复核该分析版本仍为 `CONFIRMED` → 否则 **409**。
6. 置 `status=LOCKED`、`locked_by = _operator(db, user)`（**服务端派生**）、`locked_at`，冻结 `calculation_result_json` + `calculation_digest` + `calculation_rule_version`。
7. 同一事务内把该 quote 下既有 `LOCKED` 版本原子置 `SUPERSEDED`（对齐 Phase 33 原子 supersede）。
8. `record_audit(action='lock', entity_type='quote_version')`。
9. 单次 `commit()`。

`locked_by` / `reviewed_by` / `created_by` **永不取自请求体**。

---

## 10. Unlock / revision policy

- **没有 unlock**。锁定即终态（`LOCKED` 只能转 `SUPERSEDED`）。
- 锁定后需要改价 → `POST /quote-versions/{id}/supersede`：
  - 复制 items 生成新 `DRAFT`（源版本只读、不修改）；
  - 源 `LOCKED` → `SUPERSEDED`；
  - 新版本必须重走 submit → review → **lock**（**re-lock 强制**）；
  - 落审计 `action='supersede'`。
- 已 `LOCKED` 版本的任何 item/version 写 → **409**（`LOCKED_VERSION_MUTATION=0`）。

---

## 11. Submission snapshot

- 触发：`POST /api/pricing/quote-versions/{id}/snapshot`（权限 `quote.snapshot`）。
- 前置：版本必须 `LOCKED`；否则 **409**。
- 产物：
  1. `SubmissionSnapshot`（既有表 + `quote_version_id`）：`payload_json` 含锁定版本明细 + `calculation_result_json` + `calculation_digest` + 币种 + 税率口径；`digest = sha256(canonical_json)`（对齐 `v11.py:64`）；`submitted_by` 服务端派生；`snapshot_no` 递增。
  2. `ProductQuoteSnapshot` 行（既有表 + `quote_version_id`/`quantity`/`unit`/`tax_*`/`discount_amount`）：**提交时点价格事实**。
- **历史可复现**：后续产品成本或新报价版本变化**不得**改动已生成快照；可复算性由 `GET /quote-versions/{id}/snapshot/verify` 重算 digest 校验。
- **不变式强制**：不提供 snapshot 的 update/delete 端点；`SUBMISSION_SNAPSHOT_MUTATION=0` 由「端点缺失 + digest 校验」双重保证（而非仅靠无端点，审计 §8）。
- 与既有 `v11.py:51-66` submit 的关系：新 snapshot 写入器是**单写侧**（cutover 后），v11 submit 保留为兼容读/既有路径，**不得并行产出两份冲突快照**。

---

## 12. RBAC

在 `backend/rbac.py:60-84` `SYSTEM_PERMISSIONS` 追加 **5 个权限点**（对齐 Phase 33 分析域五点范式）：

| 权限点 | 含义 |
|---|---|
| `quote.read` | 查看报价版本/条目/计算结果/快照 |
| `quote.write` | 建版本、增删改条目、绑定分析、算价、提交评审、supersede |
| `quote.review` | 评审通过 / 驳回 |
| `quote.lock` | 锁定报价版本（**敏感写**） |
| `quote.snapshot` | 生成提交价格快照 |

- `platform_admin` **不自动获得**租户 `quote.lock`（与 Phase 33 `analysis.confirm` 注释一致：系统级角色不参与租户授权）。
- 权限校验一律走 `identity_bridge.resolve_principal` → `TenantUser` → `rbac.has_permission`（fail closed）。
- 现有 `require_write = require_role("manager")`（`auth.py:225`）是 legacy 角色串，**不作为**报价写授权依据。

---

## 13. AuditLog

复用 `observability.py:185-197` `record_audit`，沿用 Phase 33 `routers/analysis.py` 的 `_audit()` 范式：

| entity_type | action 集合 |
|---|---|
| `quote` | `create` |
| `quote_version` | `create`, `calculate`, `bind_analysis`, `submit`, `review_approve`, `review_reject`, `lock`, `supersede`, `snapshot` |
| `quote_item` | `create`, `edit`, `delete` |
| `quote_snapshot` | `create`, `verify` |

`detail` 记录 `version_no / status / digest / rule_version`（≤500 字符）。审计覆盖**当前为零**的报价/成本写路径（审计 §5.5）。

---

## 14. Tenant isolation

- 4 张新表全部携带 `tenant_id` + FK `tenants.id`。
- 路由挂载 `require_legacy_tenant`（会话绑定 → ORM 会话守卫生效）+ `require_password_current`，对齐 Phase 33 `routers/analysis.py`（**对照组合规**；反例为 `crud.py:216` `upsert_cost`，见 §16.3）。
- 服务层 tenant-safe FK 校验：`analysis_item_id` / `product_id` / `quote_item_id` 逐一复核 `tenant_id`（对齐 `_check_score_item_tenant`）。
- 跨租户一律 **404**（不泄漏存在性）；权限不足 **403**；生命周期冲突 **409**；参数非法 **400**（复用 `_map_error`）。
- 绑定分析时额外校验 `TenderAnalysis.tender_id == Quote.tender_id`（跨招标绑定 → 409/404）。

---

## 15. API

Phase 31 冻结的 `/api/pricing/*`（`phase-31-...md:226`）与 Phase 33 的资源范围约定（`/api/tenders/{id}/analysis/*`）合并为：**`/api/pricing/tenders/{tender_id}/...` + `/api/pricing/quote-versions/{id}/...`**。

| Method | Path | Permission | 语义 |
|---|---|---|---|
| POST | `/api/pricing/tenders/{tender_id}/quote` | quote.write | 确保/创建 Quote 聚合 |
| GET | `/api/pricing/tenders/{tender_id}/quote` | quote.read | 摘要 + 当前 LOCKED 版本 |
| POST | `/api/pricing/tenders/{tender_id}/quote-versions` | quote.write | 建 DRAFT 版本 |
| GET | `/api/pricing/tenders/{tender_id}/quote-versions` | quote.read | append-only 历史 |
| GET | `/api/pricing/tenders/{tender_id}/quote-preview?analysis_version_id=` | quote.read | **只读预览**（可传 DRAFT/REVIEW，绝不落权威字段） |
| GET | `/api/pricing/quote-versions/{id}` | quote.read | 版本详情（items + 计算结果 + provenance） |
| POST | `/api/pricing/quote-versions/{id}/items` | quote.write | 增行 |
| PATCH | `/api/pricing/quote-items/{item_id}` | quote.write | 改行（LOCKED/REJECTED/SUPERSEDED → 409） |
| DELETE | `/api/pricing/quote-items/{item_id}` | quote.write | 删行（同上） |
| POST | `/api/pricing/quote-versions/{id}/bind-analysis` | quote.write | 绑定 **CONFIRMED** PRICE 分析版本 |
| POST | `/api/pricing/quote-versions/{id}/calculate` | quote.write | 服务端重算并持久化结果/digest |
| POST | `/api/pricing/quote-versions/{id}/submit` | quote.write | DRAFT → PENDING_REVIEW |
| POST | `/api/pricing/quote-versions/{id}/review` | quote.review | approve / reject |
| POST | `/api/pricing/quote-versions/{id}/lock` | quote.lock | 锁定（§9） |
| POST | `/api/pricing/quote-versions/{id}/supersede` | quote.write | 生成后继 DRAFT |
| POST | `/api/pricing/quote-versions/{id}/snapshot` | quote.snapshot | 生成提交价格快照（§11） |
| GET | `/api/pricing/quote-versions/{id}/snapshot/verify` | quote.read | digest 复算校验 |

所有写响应的 actor 字段由服务端派生；请求体中出现的 `locked_by` / `reviewed_by` / `created_by` / `tenant_id` 权威一律忽略。

---

## 16. UI、兼容与迁移

### 16.1 UI

- 新增 **`/pricing`** 独立页（Phase 31 冻结：脱离 AnalysisCenter 共享视图）：版本列表 / BOQ 分项表 / 计算结果与告警面板 / **PRICE 分析 provenance 徽标（版本 vN · CONFIRMED / 已取代告警）** / 锁定动作 / 快照历史与校验。
- 金额展示**一律读服务端 `calculation_result_json`**，删除浏览器内汇总（替换 `CostCenter.tsx:53-55`）。
- `/cost`（CostCenter）保留为 legacy 成本台账；cutover 后转只读（按钮禁用 + 只读提示），**页面与路由不删**（Phase 32 非破坏性纪律）。
- `navConvergence.ts:139-149` 的 `/cost` 条目在 cutover 生效时由 `NOT_YET_REPLACEABLE` 改为 `REPLACED`（`canonicalRoute='/pricing'`）——**本 SPEC 阶段不改代码**。

### 16.2 Migration

- 新增 `backend/alembic/versions/135001_quote_engine.py`，`down_revision="134001"`；仅建 4 张新表 + 2 张既有表的 additive 列（可空）；`downgrade` 只删自己建的对象。
- 业务表数 **80 → 84**；同步更新 `backend/pg_smoke.py`（7 处 `80`）与 `backend/tests/test_alembic_migration.py`（9 处 `80`）。
- **保留 Phase 40 债务说明**：绝对表数断言脆弱，后续以结构/相对断言替换（沿用 Phase 33 的做法与措辞）。

### 16.3 兼容（Cutover）

| 项 | 处置 |
|---|---|
| `CostQuote` / `_recalc_cost` | cutover 前继续供读/兼容；`quote` 域 **ON** 后零新写，CostCenter 只读 |
| `PUT /projects/{id}/cost` (`crud.py:216`) | **补齐当前缺失的门禁**：`require_legacy_tenant` + `require_legacy_write_for_entity(db, session_tenant, "cost")` + 租户过滤（审计 §5.3 缺口）→ ON 后返回 **409 LEGACY_WRITE_DISABLED** |
| cutover 域 | 新增一等域 **`quote`**；把 `cost` 由当前错挂的 `result` 重映射到 `quote`（审计 §5.4） |
| `v11` quote-snapshot 端点 | **保留**（`ProductQuoteSnapshot` 被复用/扩展）；cutover 后由 §11 的单写侧产出，禁止并行双写 |
| 存量行 | `quote_version_id` 可空 → 历史 `submission_snapshots` / `product_quote_snapshots` 行继续有效 |

### 16.4 Rollout / Rollback

- **Rollout**：① additive migration（不改存量数据）→ ② 端点上线（cutover OFF 时惰性）→ ③ 按租户置 `quote` 域 ON → ④ legacy 成本写转只读。
- **Rollback**：置 `quote` 域 OFF 即恢复 legacy 写（**无数据丢失**，legacy 表未被改动）；必要时 `alembic downgrade 134001` 仅删 4 张新表与新增列。
- **任一方向都不做破坏性清理、不删 legacy 表/行。**

---

## 17. Decisions（仓库证据无法裁决的业务语义）

| ID | 决策点 | 推荐默认 | 影响 |
|---|---|---|---|
| D-1 | `tax_mode` 默认 `EXCLUSIVE` vs `INCLUSIVE` | **EXCLUSIVE** | 决定 `unit_bid_price` 语义与税额算法（§6.2） |
| D-2 | 金额列类型 `Numeric(18,6)`（偏离仓库既有 Float） | **Numeric** | 确定性引擎需要十进制精度；仅作用于新表，不动 legacy |
| D-3 | `min_margin_pct` / 预算超限 / 异常价：硬阻断 vs 告警 | **告警（advisory）**，租户可选 `enforce` | 决定是否阻断 lock |
| D-4 | cutover 域：新增 `quote` 并把 `cost` 从 `result` 重映射 | **是** | 决定「legacy 只读」能否强制执行 |
| D-5 | 价格评分办法结构化（基准价/最低价公式） | **不在本 Phase**（拆后续 Phase） | Phase 31 §Phase 34 列了该项，但与「不建第三评分模型」红线冲突；本 Phase 只产出可被评分域消费的锁定总价/明细 + digest |

---

## 18. Invariants（设计目标）

| Invariant | 强制机制 |
|---|---|
| `QUOTE_DUAL_WRITE = 0` | 一等 `quote` cutover 域 + `upsert_cost` 写闸；ON 后 `cost_quotes` 零新写；Quote 引擎永不写 `CostQuote` |
| `CLIENT_TRUSTED_LOCK_ACTOR = 0` | `locked_by/reviewed_by/created_by` 服务端派生；请求体同名键忽略 |
| `CROSS_TENANT_QUOTE_ACCESS = 0` | 全表 `tenant_id` + 会话绑定 + 服务层 tenant-safe FK + 跨租户 404 |
| `LOCKED_VERSION_MUTATION = 0` | 状态机 + 写路径 409 + 改价走 supersede |
| `DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT = 0` | 绑定校验 `status=='CONFIRMED'`；DRAFT/REVIEW 仅走只读预览端点 |
| `AI_AS_ARITHMETIC_AUTHORITY = 0` | 唯一引擎 `quote_calculation.py`；AI 工具与工作流委托调用；AI 输出不写 `calculation_*` |
| `SUBMISSION_SNAPSHOT_MUTATION = 0` | 无 update/delete 端点 + digest 复算校验 |

---

## 19. Tests（后端）

新增 `backend/tests/test_phase34_quote.py`：

| 测试类 | 覆盖 |
|---|---|
| `TestDeterministicEngine` | 同输入同 digest；ROUND_HALF_UP（`0.005→0.01`）；sum-of-rounded-lines；EXCLUSIVE/INCLUSIVE 税额；margin vs markup 互斥；折扣率+额叠加；多币种 scale |
| `TestAiNotArithmeticAuthority` | `bid.cost.calculate` 与工作流 quote 阶段委托同一引擎（digest 一致）；AI 结果不得写 `calculation_*` |
| `TestDraftAnalysisDenied` | 绑定 DRAFT/PENDING_REVIEW → 409；预览端点不落 `source_analysis_version_id` |
| `TestConfirmedAnalysisBindingPass` | CONFIRMED 绑定成功 + item 级链接 + 分析被取代后仅置告警不重绑 |
| `TestLock` | 非 PENDING_REVIEW → 409；digest 不一致 → 409；LOCKED 写 → 409；原子 supersede 旧 LOCKED |
| `TestForgedActor` | 客户端 `locked_by` 被忽略；缺 `quote.lock` → 403；未绑定身份主体 → 403 |
| `TestCrossTenant` | quote / version / item / snapshot / bind-analysis 跨租户 → 404 |
| `TestSnapshot` | 非 LOCKED 拒绝；快照后改产品成本不改变快照；digest 复算校验通过；无 update 端点 |
| `TestNoDualWrite` | cutover ON 后 `upsert_cost` → 409；`cost_quotes` 零新写 |

新增 `backend/tests/test_phase34_calculation_compat.py`：引擎抽取后既有断言仍成立（`test_bid_workflow_templates.py:345-355` 的 `23.36`、`test_bid_agent_tools.py:168-171` 的 `34.36`/`70.02`/`106.67`/`36.65`）。

补齐审计 §6 暴露的缺口：`backend/tests/test_v11_execution.py`（artifacts/decision/submit/result/quote-snapshots 的租户与 actor 断言）——**Phase 31 曾要求「v11 端点 ≥ 后端测试覆盖」，当前为零**。

---

## 20. Browser E2E

新增 `frontend/tests-e2e/phase34-quote-lock.spec.ts`（真实治理链 → member 持 `quote.*` → 建招标 → 建报价版本 → 加 BOQ 行 → 绑定 CONFIRMED PRICE 分析 → 算价 → submit → review approve → lock → snapshot → verify）：

1. AI/草稿分析绑定被拒（DRAFT 分析 → 锁定前绑定失败，UI 明示）；
2. 人工路线全流程成功，锁定后 `v1 · LOCKED` 徽标可见；
3. 锁定版本编辑被拒（UI 无编辑入口/点击后错误提示）；
4. 改价生成 `v2 DRAFT` 且 `v1` 变 `SUPERSEDED`，v2 需重新锁定；
5. 快照生成后 digest 校验通过，改产品成本不改快照；
6. 跨租户访问 `/pricing` 对应报价 → 404/空态（不泄漏）；
7. 无 `quote.lock` 的用户锁定按钮不可达/被拒。

扩展既有 `frontend/tests-e2e/pricing.spec.ts`：新增步骤断言金额来自服务端计算结果（而非前端重算），并断言 cutover 后 `/cost` 只读。

---

## 21. Explicit reuse / extend / bridge / retire 判定

| 既有结构 | 判定 |
|---|---|
| `CostQuote` (`cost_quotes`) | **RETIRE（转 read-only，不删表）**——Phase 32 §1.8 与 SPEC §36 已冻结；`quote` 域 ON 后零新写 |
| `Product.cost_price / bid_price / quantity` | **REUSED（只读成本基准源）**——当前唯一真实成本数据 |
| `ProductQuoteSnapshot` (Phase 24) | **REUSED + EXTENDED**——升级为版本链的价格事实（`quote_version_id`/`quantity`/`unit`/`tax_*`/`discount`）；沿用 Phase 31「不动既有契约」 |
| `SubmissionSnapshot` (Phase 24) | **REUSED + EXTENDED**——加 `quote_version_id`；沿用 `digest` 与 `payload_json` 可复算范式 |
| `BidDecision` (Phase 23) | **REUSED（范式）**——沿用「前置闸门 + append-only supersede 链」 |
| `SubmissionEvidence` (Phase 23) | **REUSED（读）**——结果金额 canonical 读源；双轨治理归 Phase 40 |
| `BidResult.bid_amount` (legacy) | **RETIRE（read-only，Phase 40）**——本 Phase 不动 |
| `Tender.budget` | **REUSED**——作为 `budget_ceiling` 默认来源；legacy `Project.budget` 仅兼容读 |
| `CanonicalProduct` | **NOT USED（本 Phase）**——无成本字段；补字段会复制第二套产品成本 |
| `TenderAnalysisVersion` / `AnalysisItem(PRICE)` (Phase 33) | **BRIDGED（新增只读链接，不改 Phase 33）**——`quote_versions.source_analysis_version_id` + `quote_item_analysis_links` |
| 计算点 B/C（`bid_tools` / `workflow_runtime` Decimal 引擎） | **EXTRACTED**——语义保留、位置上沉为共享引擎 |
| 计算点 A（`crud._recalc_cost` float round） | **RETIRE（写侧）**——语义废弃，仅留兼容读 |
| 计算点 D（`CostCenter.tsx` 前端汇总） | **RETIRE**——改读服务端结果 |
| legacy `Project` ↔ canonical `Tender` | **BRIDGED（经既有 `canonical_entity_links`）**——不新增 project_id FK、不做 ID 相等推断 |

---

## 22. Non-authorizations（本 SPEC 明确不授权）

- 不产生 migration、不改代码、不做破坏性清理、不删 legacy 表/路由/页面。
- 不新建 Project / Tender / Product 聚合；不改 Phase 33 任何已封对象；不修改 `v1.1.0`。
- 不进入 Phase 35；不触碰生产/云。
- 不实现价格评分办法（评分域）、不接竞争报价 AI（Phase 31 non-goal）。
