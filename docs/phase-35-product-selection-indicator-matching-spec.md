# Phase 35 — Product Selection & Indicator Matching 规格说明书（FROZEN SPEC）

> 阶段状态：**PHASE 35 FROZEN SPEC**（冻结后作为实施契约，禁止再自行修改架构方向）
> 接管目录：`D:\bid-platform\bid-platform`（ACTIVE_WRITER）
> 基线 HEAD：`92ea892a4635ad2de08a3822eeb5ab55ac31a513`
> 基线 MIGRATION HEAD：`135002`
> v1.1.0：RELEASED / IMMUTABLE（任何 additive 扩展不得破坏既有契约，DESTROY=0）
> 冻结原则：本 SPEC 经 Corrective Freeze（Correction A–D + 合规/强制/快照/报价/A1–A7 裁决）后定稿；实施期只可落地，不得反向修改已冻结方向。

---

## 0. 目标与边界

**目标**：建立真实的 `Product Selection & Indicator Matching` 业务闭环：

```
Confirmed TECHNICAL Analysis
→ Technical Requirement / Indicator
→ Candidate Products
→ Brand / Model / Manufacturer
→ Product Specification Evidence
→ Requirement Matching
→ Compliance / Deviation
→ Cost / Risk Context
→ Explainable Evaluation
→ Human Selection
→ Selected Product Snapshot
→ downstream Quote / Solution / Bid Submission
```

**边界（红线）**：
- 不重新设计 Pricing Engine（Phase 34 权威不变）。
- 不创建第三套评分模型（ScoreCard/BizScoreItem 仍是唯一规范评分权威）。
- 不新建第三套 Product master（复用 CanonicalProduct / CanonicalProductSpec）。
- 不自动创建 legacy Product、不 dual-write、不猜测 legacy/canonical 对应关系、不按相同 numeric ID 推断、不按名称自动映射历史产品。
- AI Recommendation ≠ Human Selection；AI suggestion ≠ Confirmed Compliance Fact。
- **不得反向修改 Phase 33 confirmed AnalysisItem 来表达下游 Selection 关系**（见 Correction A）。
- **不得把 Selection 状态写回 Product master**（见 Correction B）。

---

## 0.1 CORRECTIVE FREEZE LOG（本次冻结修正记录）

| 标识 | 决议 | 拒绝项 |
|---|---|---|
| **A** | `SelectionRequirement.source_analysis_item_id` 表达下游选型对上游分析的引用；`TenderAnalysisItem` 保持不可变上游事实 | 拒绝在 `AnalysisItem` 增加 `requirement_id` 列来反向表达下游 Selection 关系 |
| **B** | `CanonicalProductSpec` 只描述"产品本身具有什么指标"；匹配/合规只落在 `ProductRequirementMatch` | 拒绝在 `CanonicalProductSpec` 增加任何项目特有的 `match_status`/`compliance_status`/`required_value`/`deviation`/`selection_score`/`project-specific risk`/`tender-specific matching result` |
| **C** | Human Confirmation 两级模型：LEVEL1 单条 match review，LEVEL2 整版 version confirm；AI 只产出 `suggested_*`，`compliance_status` 只能经可信 Human Review / deterministic verified path 形成 | 拒绝 AI 建议直接成为正式 `compliance_status`；拒绝信任客户端 `reviewed_by`/`confirmed_by`/`selected_by`/`tenant` |
| **D** | `SelectedProductSnapshot` 独立持久化且不可变（UPDATE=DELETE=DENY），不依赖 live Product/ProductSpec | 拒绝仅用 live 产品主数据承载历史选型证据 |

新增冻结（来自指令 §5–§9）：合规枚举（§6）、Requirement Enforcement 强制规则（§6.1）、Selected Product Snapshot 字段清单（§7）、Phase 34 Quote 集成（§14）、A1–A7 正式裁决（§9）。

---

## 1. Aggregate ownership（聚合所有权）

- **产品主数据聚合所有权** = `CanonicalProduct` + `CanonicalProductSpec`（C2，canonical）。legacy `Product`/`ProductSpec` 仅保留**兼容读**，不得成为新业务写权威。
- **选型聚合所有权** = 新建 canonical `Selection` 域（`ProductSelection` / `ProductSelectionVersion` / `SelectionRequirement` / `SelectionCandidate` / `ProductRequirementMatch` / `SelectionDecision` / `SelectedProductSnapshot`），全部归属 `Selection` 聚合，租户拥有（建议继承 `LegacyTenantOwned` 以获得 ORM 自动隔离）。
- **写权威切换**：沿用 Phase 32 模式，`canonical_cutover` 的 `DOMAINS` 增加 `"selection"`；legacy 写闸 `require_legacy_write_for_entity("selection")` 在切到 canonical 后返回 `409 LEGACY_WRITE_DISABLED`。
- 不得为"遗留 selection"建写闸——遗留 selection 后端概念不存在，无 legacy 写可切；新 Selection 域直接 canonical 写。

## 2. Canonical Product ownership（Correction B 冻结）

- `CanonicalProduct`（name/brand/model/manufacturer/category/status）已足够表达**基础主数据** → 不新建第三套 Product master。
- `CanonicalProductSpec` **只描述产品本身具有什么指标**（`product_id`、`spec_type`、`spec_name`、`our_value`、`unit`），**不得承载任何项目特有的匹配/合规状态**。
- **明确禁止**在 `CanonicalProductSpec` 增加以下项目级字段：
  - `match_status`、`compliance_status`、`required_value`、`deviation`、`selection_score`、`project-specific risk`、`tender-specific matching result`
- **允许**对 `CanonicalProductSpec` 做 additive extension 的字段，**只能是产品主数据本身的通用事实**，例如：
  - `normalized_value`、`normalized_unit`、`source`/`provenance`、`evidence_digest`、`manufacturer_evidence_ref`
  - 前提：现有字段确实不足表达产品自身指标归一化/溯源需求。
- 匹配语义、合规语义一律落在独立实体 `ProductRequirementMatch`（见 §5/§A3），**绝不写回 Product master**。
- 冻结：`Tender Requirement ≠ Product Specification ≠ Requirement Match`，`PRODUCT_MASTER_PROJECT_MATCH_COUPLING = 0`。

## 3. Product specification model（产品规格模型）

- 复用 `CanonicalProductSpec` 作为"产品实际具有什么能力"的载体：纯客观事实，不含合规判定。
- 每条规格可挂 `evidence_digest` / `source` / `manufacturer_evidence_ref`（满足 §15 溯源），但**不得**在 spec 行上写项目匹配结论。

## 4. Technical requirement model（招标技术要求模型，Correction A 冻结）

- **不复制** `AnalysisItem`；复用 Phase 33 `Requirement` 作为"招标方要求什么"的载体。
- **上游不可变**：Phase 33 `TenderAnalysisItem`（`AnalysisItem`）属于**上游不可变招标分析事实**。**禁止**为 Phase 35 反向修改 `AnalysisItem` 增加 `requirement_id` 等下游 Selection 关系列。`UPSTREAM_ANALYSIS_MUTATED_BY_SELECTION = 0`。
- **下游引用方向（冻结）**：
  ```
  TenderAnalysisItem           (上游，不可变)
        ↓  SelectionRequirement.source_analysis_item_id  (FK/引用)
  SelectionRequirement
  ```
  `SelectionRequirement` 保存：
  - `source_analysis_item_id`（immutable 上游条目标识）
  - normalized requirement（需求文本/摘要）
  - `required_value`、`unit`、`operator`
  - mandatory / enforcement semantics（`HARD` / `WARNING`）
  - `provenance`（指向来源 AnalysisVersion / Requirement）
- 这样即使以后新的 `AnalysisVersion` 成为 authoritative，旧 `SelectionVersion` 仍可通过 immutable `source_analysis_item_id` 复现当时的选型依据。
- 仅 `latest CONFIRMED TenderAnalysisVersion` 且 `domain=TECHNICAL` 的条目可成为正式匹配输入；DRAFT/REVIEWING 仅 preview（见 §15）。

## 5. Indicator matching model（指标匹配模型）

**核心区分**：招标要求 ≠ 产品指标；匹配 = 产品能力是否满足招标要求。

实体 `ProductRequirementMatch`（独立，非 spec 子表，便于 1:N/N:M 与审计，见 §A3）：

| 字段 | 含义 |
|---|---|
| `tenant_id` | 租户（隔离） |
| `selection_version_id` | 所属选型版本 |
| `requirement_id` | 招标要求（FK `Requirement`） |
| `candidate_id` | 候选产品（FK `SelectionCandidate` ↔ `CanonicalProduct`） |
| `product_spec_id` | 产品规格（FK `CanonicalProductSpec` 或内联快照） |
| `source_analysis_item_id` | 上游 AnalysisItem 引用（Correction A） |
| `required_value` | 招标要求值 |
| `actual_value` | 产品实际值 |
| `unit` | 单位 |
| `comparison_operator` | ≥/≤/=/∈/range 等（适用时） |
| `compliance_status` | 见 §6 枚举（**正式状态，仅经 Human Review / deterministic verified path 形成**） |
| `deviation` | 偏差量/说明 |
| `risk` | 风险说明 |
| `evidence_ref` | 证据溯源（source_digest/page/location） |
| `evaluation_method` | 评估方法（deterministic / ai-assisted） |
| `ai_suggestion` | AI 建议（`suggested_status` / `suggested_reason` / `suggested_mapping` / `confidence`），**≠ 事实** |
| `human_decision` | 人工判定（server-derived，LEVEL1 review） |

- 匹配必须能回答："为什么满足 / 为什么不满足 / 差多少 / 依据是什么" → 不得只存 `score=85` 或 `match=true`。
- 缺失产品指标 → 不得自动判满足（`MISSING_SPEC_AS_COMPLIANT=0`）。
- AI 无法判断 → 保持 `UNKNOWN` / pending review（`UNKNOWN_AS_COMPLIANT=0`）。

## 6. Compliance / Deviation semantics（合规 / 偏差语义，冻结）

正式状态枚举：

```
UNKNOWN        # 信息不足 / AI 无法判断 → 必须保持，不得自动等于 COMPLIANT
COMPLIANT      # 满足
PARTIAL        # 部分满足（有偏差但可接受，须 human 判定）
DEVIATION      # 存在偏离（业务风险/警告）
NOT_COMPLIANT  # 不满足
```

- 禁止：`UNKNOWN` 自动 = `COMPLIANT`；缺失产品指标自动 = 满足。
- `AI suggestion` 不得直接成为正式 `compliance_status`：`AI_CONFIRMED_COMPLIANCE = 0`。
- 正式 `compliance_status` 只能通过可信 **Human Review**（LEVEL1）或 **deterministic verified path** 形成。

### 6.1 Requirement Enforcement（强制规则，冻结）

`SelectionRequirement` 必须表达 enforcement：

```
HARD      # 硬性技术要求，违反即阻断
WARNING   # 警告，违反须形成明确 risk/deviation evidence 但可继续
```

来源必须能够追溯到：`latest CONFIRMED TECHNICAL Analysis`。

正式 `ProductSelectionVersion` confirm 时按以下矩阵裁决：

| enforcement | compliance | 结论 |
|---|---|---|
| HARD | COMPLIANT | PASS（eligible） |
| HARD | UNKNOWN | **BLOCK** |
| HARD | PARTIAL | **BLOCK** |
| HARD | DEVIATION | **BLOCK** |
| HARD | NOT_COMPLIANT | **BLOCK** |
| WARNING | COMPLIANT | eligible |
| WARNING | UNKNOWN | 可继续，但须形成明确 uncertainty evidence |
| WARNING | PARTIAL / DEVIATION / NOT_COMPLIANT | 可继续，但须形成明确 risk/deviation evidence |

- 不提供"忽略 mandatory technical blocker"的普通 bypass。
- HARD 违反（UNKNOWN/PARTIAL/DEVIATION/NOT_COMPLIANT）必须阻止版本 confirm。

## 7. Candidate model（候选模型）

- `SelectionCandidate`：引用 `canonical_product_id`（FK `CanonicalProduct`）+ 候选来源（`sourcing`/`manual`/`ai_recommendation`）+ 候选快照（品牌/型号/制造商/规格摘要冻结）。
- 显式关系：`SourcingCandidate`（寻源发现） → `SelectionCandidate`（进入选型评估）。寻源与选型不混为单一 aggregate（§16）。
- 候选不复制 CanonicalProduct 全量；评审时按需拉取规格 + 冻结快照进 `ProductRequirementMatch`/`SelectedProductSnapshot`。

## 8. Selection lifecycle（选型生命周期）

```
working version (DRAFT)
  → REVIEWING
  → CONFIRMED / SELECTED
  → SUPERSEDED
```

- 遵循 Phase 33/34 已验证模式：`working ≠ authoritative`。
- 正式选型确认（CONFIRMED/SELECTED）后**不得原地修改**（`CONFIRMED_SELECTION_IN_PLACE_MUTATION=0`）。
- 需求/型号/参数变化 → 创建新版本 → 重新匹配 → 重新 Human Selection；旧证据保留（append-only 版本）。

## 9. Versioning（版本化）

- `ProductSelection`（一个逻辑选型工作区，per tender） → `ProductSelectionVersion[]`（DRAFT/REVIEWING/CONFIRMED/SUPERSEDED）。
- 仅 `CONFIRMED` 版本可作权威选型证据；锁定事务对齐 Phase 33/34（`require_legacy_tenant` + 服务端派生 actor + 行锁 + digest 复核 + 原子 supersede）。
- 权威选型 = 当前 `CONFIRMED` 版本（**绝不取 latest**）。`AUTHORITATIVE_SELECTION_GAP = 0`。

## 10. Human confirmation（人工确认，Correction C 两级模型）

身份链：`authenticated User` → `Identity Bridge` → `TenantUser` → `RBAC` → `server-derived reviewer`。

**两级模型（正式冻结）**：

- **LEVEL 1 — ProductRequirementMatch human review**：
  - 每条 `ProductRequirementMatch` 可经 Human Review 形成正式 `compliance_status` + `human_decision`（含 `reviewed_by` server-derived、`reviewed_at`、理由）。
  - AI 可写 `ai_suggestion`（`suggested_status` / `suggested_reason` / `suggested_mapping` / `confidence`），但**不等于** `compliance_status`。
- **LEVEL 2 — ProductSelectionVersion human confirmation**：
  - 整版 `ProductSelectionVersion` confirm：须先完成 required match review（LEVEL1），再按 §6.1 强制矩阵裁决。
  - 记录 `confirmed_by` server-derived、`confirmed_at`、决策理由、`selected_by` server-derived。

**信任边界**：
- 不信任客户端：`reviewed_by` / `confirmed_by` / `selected_by` / `tenant` authority 一律服务端派生。
- `CLIENT_TRUSTED_SELECTION_ACTOR = 0`：构造请求体传入上述字段 → 服务端忽略，记录 server-derived principal。

## 11. AI boundary（AI 边界）

AI 可：提取产品参数、标准化参数、建议 requirement/spec 对应、识别可能满足/偏离、生成比较说明、生成风险提示、推荐候选产品、产出 `ai_suggestion`（`suggested_status` / `suggested_reason` / `suggested_mapping` / `confidence`）。

AI 不可：自动成为 authoritative product specification、自动确认 `COMPLIANT`、自动完成 Human Selection、自动修改 confirmed tender requirement、自动形成正式 `Selected Product Snapshot`、直接写正式 `compliance_status`。

冻结：`AI_CONFIRMED_COMPLIANCE=0`、`AI_HUMAN_SELECTION=0`。

## 12. Evidence / Provenance（证据 / 溯源）

- 产品规格/匹配必须可追溯：`spec source`（manufacturer doc / uploaded evidence / canonical product spec source / analysis evidence / knowledge source / manual / AI extraction provenance）、`source_digest`、`page`/`location`（仅真实提供时填，绝不编造，复用 `AnalysisEvidence` 约束）。
- 匹配必须能回答"为什么认定此型号满足此招标技术要求"；无法回答 → 不能成为 confirmed compliance fact。

## 13. Phase 33 integration（与 Phase 33 集成，Correction A 冻结）

- 正式输入仅来自 `latest CONFIRMED TenderAnalysisVersion`，且 `domain=TECHNICAL`（服务端过滤，新增 service 层 `confirmed_technical_items` 约束，不得依赖前端过滤作为安全/业务边界）。
- `SelectionRequirement.source_analysis_item_id` → `AnalysisItem`（上游不可变引用）。
- DRAFT/REVIEWING 分析条目仅 preview，不得成为正式匹配依据/Human Selection 权威要求。
- **不复制 AnalysisItem 数据**；不修改 `AnalysisItem` 列。

## 14. Phase 34 integration（与 Phase 34 集成，A6 冻结）

- 不重新设计 Pricing Engine；正式报价仍由 `pricing_service` 负责（Selection Service 不得计算 tax/quote total/margin/markup/discount/final bid price）。
- `Selected Product` → cost/procurement context → `QuoteItem`：
  - 新增可空 `QuoteItem.selected_product_snapshot_id`（FK `SelectedProductSnapshot`），与既有 `product_id`(legacy, 兼容读) 并存；历史 `product_id` 行不重写（DESTROY=0）。
  - 历史报价复现的正式产品依据 = `SelectedProductSnapshot`，而非 live `CanonicalProduct`。
- `QUOTE_PRICING_AUTHORITY_DUPLICATED = 0`：Selection Service 不复制报价计算。

## 15. ScoreCard relationship（与 ScoreCard 关系）

- 不创建 `selection_score_items` / `technical_score_engine` / `product_score_card`（已核验三者不存在）。
- Product Selection 可**只读关联** `AnalysisItem` / `Requirement` / `BizScoreItem` 用于 technical coverage / risk / explainability。
- 严禁把任意加权总分冒充招标评分（`THIRD_SCORE_MODEL=0`）。

## 16. Sourcing relationship（与寻源关系）

- Sourcing（发现候选品牌/型号/厂家/供应商）与 Selection（判定满足并正式选用）显式分离。
- 显式关系：`SourcingCandidate` → `SelectionCandidate`；不混为单一 aggregate。
- 若当前 sourcing 没有独立 candidate model，不强制重构整个 sourcing domain，只建立最小必要显式 provenance。

## 17. RBAC（权限点）

新增权限点（最小权限原则，沿用 `rbac.SYSTEM_PERMISSIONS`）：

```
product.read        # 补齐（当前缺失）—— 产品列表读须 has_permission 校验
selection.read
selection.write
selection.review
selection.confirm
```

- `platform_admin` 不自动获租户 `selection.confirm`（对齐 Phase 34 经验）。
- 权限校验接线范式：`_actor()` + `_operator()` + `_map_error()`（复用 `routers/pricing.py` / `routers/canonical.py` 已验证范式）。
- 跨租户访问一律 DENY（`CROSS_TENANT_PRODUCT_LINK=0` / `CROSS_TENANT_REQUIREMENT_LINK=0` / `CROSS_TENANT_SELECTION=0`）。

## 18. Audit（审计）

- 正式选型/确认/复核动作必须进 `AuditLog`（append-only）：`entity_type='selection'/'selection_version'/'selection_decision'/'selection_match'`，记录 `action`(create_version/submit/review/confirm/lock)、`principal`（server-derived）、`detail`（版本/候选/匹配态/理由）。

## 19. Tenant isolation（租户隔离）

- 新增 Selection 聚合实体**建议继承 `LegacyTenantOwned`** → 自动获得 `with_loader_criteria` 读过滤 + `before_flush` 跨租户写拒绝。
- forged tenant（请求体 tenant authority）/ forged selected_by → DENY（`CLIENT_TRUSTED_SELECTION_ACTOR=0`）。

## 20. API contracts（API 契约，草案）

```
GET  /api/selections?tender_id=            # 列选型工作区（selection.read）
POST /api/selections                        # 建工作区（selection.write）
POST /api/selections/{id}/versions          # 建版本 DRAFT（selection.write）
GET  /api/selections/{id}/versions/{vid}    # 读版本含 requirements/candidates/matches
POST /api/selections/{id}/versions/{vid}/candidates   # 加候选（selection.write）
POST /api/selections/{id}/versions/{vid}/matches      # 建/更新匹配（selection.write；AI 建议仅写 ai_suggestion）
POST /api/selections/{id}/versions/{vid}/matches/{mid}/review  # LEVEL1 review（selection.review）
POST /api/selections/{id}/versions/{vid}/submit       # → REVIEWING
POST /api/selections/{id}/versions/{vid}/confirm      # → CONFIRMED/SELECTED（selection.confirm；锁定事务 + 快照）
GET  /api/selections/{id}/versions/{vid}/snapshot/verify?snapshot_id=
```

- 所有写端点挂 `require_legacy_tenant` + RBAC 权限点；`created_by/confirmed_by/reviewed_by/selected_by` 服务端派生。
- legacy `product`/`spec` 写保持 409 写闸（切后），无 selection legacy 写（新域直接 canonical）。

## 21. UI workspace（前端工作区）

- 新建 `SelectionWorkspace.tsx`（路由 `/selection-workspace`），替代 legacy `SelectionCenter.tsx` 的占位。
- 页面**零算术/零伪造评分**：仅展示 mandatory compliance / deviation count / risk count / evidence completeness / cost context（explainable comparison），不合成"总分"（`HARDCODED_SELECTION_SCORE=0`）。
- 候选对比、匹配矩阵（requirement × candidate 的 compliance 表）、证据面板、Human Selection 确认框（须 `window.prompt` 真实输入操作者，对齐 Phase 14 红线）。
- 前端展示服务端结果，禁止自己计算 authoritative compliance。

## 22. Migration strategy（迁移策略）

实施期预计 1 个 additive migration（down_revision=`135002`，编号 `136001_product_selection`）：

- 新建 7 张表：`product_selections` / `product_selection_versions` / `selection_requirements` / `selection_candidates` / `product_requirement_matches` / `selection_decisions` / `selected_product_snapshots`。
- **禁止** `analysis_items` 增加 `requirement_id` 列（Correction A）。
- **禁止** `canonical_product_specs` 增加任何项目级 match/compliance 字段（Correction B）；仅允许产品主数据自身的通用 additive 字段（如 `normalized_value`/`normalized_unit`/`source`/`evidence_digest`/`manufacturer_evidence_ref`，且须确有缺口）。
- `quote_items` additive `selected_product_snapshot_id` FK（可空）。
- 全部幂等、append-only、downgrade 仅删本批对象。
- 不得为满足数量机械建表；若真实 schema 证明某表可安全复用已有 canonical entity，优先复用。

## 23. Legacy compatibility（遗留兼容）

- legacy `Product`/`ProductSpec` 保留读（SourcingCenter 兼容读）；不删表、不删端点、不自动迁移历史产品。
- `Requirement` 只读复用；`AnalysisItem` **仅作上游不可变引用**，不增列。
- `ProductQuoteSnapshot` / `SubmissionSnapshot` 只读复用（freeze 范式）。
- 不得 guessed bridge / dual-write（`CANONICAL_PRODUCT_WRITE_AUTHORITY=1` / `PRODUCT_DUAL_WRITE=0`）。

## 24. Cutover（切换）

- `canonical_cutover.DOMAINS` 增加 `"selection"`；`CRUD_ENTITY_DOMAIN` 增加 `"selection": "selection"`。
- 因无 legacy selection 后端写，selection 域直接 canonical 写，无需 409 拦截遗留写；但保留 `require_legacy_write_for_entity("selection")` 钩子以备未来 legacy 化。
- 切换标志/域、409、deep-link 政策、admin diagnostic、rollback 沿用 Phase 32 范式。

## 25. Rollback（回滚）

- 每个 additive migration 有对称 downgrade（删本批表/列，恢复 NOT NULL 等）。
- 选型版本 append-only：回滚=新建 SUPERSEDED 版本，不物理删除 CONFIRMED 证据。
- 切换回 legacy：将 `selection` 域 `is_enabled=False` 即恢复 legacy 写（无 legacy 写则无影响，纯 defense-in-depth）。

## 26. Tests（测试）

- 后端：`test_phase35_selection.py`（生命周期/版本/锁定/权威版本）、`test_phase35_matching.py`（匹配/合规枚举/UNKNOWN 不判满足/缺失指标不判满足/mandatory blocker）、`test_phase35_cutover.py`（selection 域 + 409 钩子 + 零双写）、`test_phase35_rbac.py`（selection.* 权限 + 跨租户拒绝 + forged actor 拒绝）。
- 复用 Phase 33/34 断言范式（deterministic engine、digest、server-derived actor）。

## 27. Security tests（安全测试）

- `CLIENT_TRUSTED_SELECTION_ACTOR=0`：构造请求体 `confirmed_by`/`tenant_id` → 服务端忽略，记录 server-derived principal。
- `CROSS_TENANT_PRODUCT_LINK=0` / `CROSS_TENANT_REQUIREMENT_LINK=0` / `CROSS_TENANT_SELECTION=0`：跨租户 version/candidate/match 访问 → 404/403。
- `AI_CONFIRMED_COMPLIANCE=0`：ai_suggestion 写入不自动改 compliance_status。
- `AI_HUMAN_SELECTION=0`：无 human 确认 → 不选成 CONFIRMED。
- `UNKNOWN_AS_COMPLIANT=0` / `MISSING_SPEC_AS_COMPLIANT=0`：断言枚举边界。
- `CONFIRMED_SELECTION_IN_PLACE_MUTATION=0`：CONFIRMED 版本 PUT 改值 → 409/400。
- `GUESSED_LEGACY_PRODUCT_MAPPING=0`：按同名/numeric ID 推断关系 → 拒绝。
- `THIRD_SCORE_MODEL=0` / `HARDCODED_SELECTION_SCORE=0`：断言无 selection_score_items/technical_score_engine/product_score_card，且 SelectionWorkspace 无伪造评分。

## 28. Browser E2E

- `phase35-selection-lifecycle.spec.ts`：普通用户走完整 DRAFT→REVIEWING→CONFIRMED 闭环；确认后版本只读；新需求→新版本；selected snapshot 可复算。
- `phase35-matching-compliance.spec.ts`：mandatory requirement NOT_COMPLIANT → blocker；缺失指标保持 UNKNOWN；AI 建议不自动 COMPLIANT。
- `phase35-nav-convergence.spec.ts`（若实施收敛）：普通用户 `/selection-workspace` 可见、`/selection` 隐藏；admin `/selection` 保留；deep-link 可达。
- 复用 Phase 34 E2E 隔离模型（globalSetup per-spec backend）。

## 29. Navigation convergence criteria（导航收敛标准）

- **收敛前置条件（须真实证明，不是计划）**：canonical Selection Workspace 前端已落地 + 为 SPEC 指定写权威 + 覆盖 legacy `/selection` `/sourcing` `/knowledge` 的核心能力。
- 收敛前：`/sourcing` `/selection` `/knowledge` 维持 `NOT_YET_REPLACEABLE`、普通用户可见（**本阶段不得提前隐藏**）。
- 收敛时：将 `/selection` `/sourcing` `/knowledge` 改 `REPLACED`（`canonicalRoute` 指向新 Workspace），普通用户隐藏 legacy、admin 保留 diagnostic + deep-link。
- 严禁 NO DUPLICATED BUSINESS ENTRY 被破坏（普通用户侧边栏无 legacy/canonical 双入口）。

---

## A. 架构问题回答（A1–A7，正式裁决）

### A1. CanonicalProduct / CanonicalProductSpec 是否足够？
**足够作为基础主数据**，不新建第三套 Product master。决策：复用 CanonicalProduct/CanonicalProductSpec；结构化"匹配/合规"不塞进 spec 表，而用独立 `ProductRequirementMatch`（避免污染产品固有规格）。spec 表可保持纯"产品实际能力"，匹配语义外置。**Phase 35 新增 selection-owned child models 表达项目上下文匹配**（见 §2 Correction B）。

### A2. ProductSelection 是否采用 one workspace → append-only versions？
**是**。采用 `ProductSelection`（per tender 逻辑工作区）→ `ProductSelectionVersion[]`（DRAFT/REVIEWING/CONFIRMED/SUPERSEDED），对齐 Phase 33/34 已验证模式；权威 = 当前 CONFIRMED 版本，绝不取 latest。`AUTHORITATIVE_SELECTION_GAP = 0`。

### A3. Requirement ↔ ProductSpec 关系形态？
**通过独立实体 `ProductRequirementMatch` 表达**（推荐），支持 N:M（一条要求可比对多个候选的多个规格，一个候选可对应多条要求）。**不要**把 match 状态写入 Requirement 或 ProductSpec（`PRODUCT_MASTER_PROJECT_MATCH_COUPLING = 0`）。

### A4. 正式 compliance 的 Human Confirmation 粒度？
**两级模型（Correction C）**：LEVEL1 = 每条 `ProductRequirementMatch` 的 human review（形成正式 `compliance_status`）；LEVEL2 = 整版 `ProductSelectionVersion` 的 final confirmation（须先完成 required match review）。正式 SelectionVersion confirm 前必须完成所需 match review。

### A5. Selected Product Snapshot 是否独立持久化？
**是，独立持久化且不可变（Correction D）**。`SelectedProductSnapshot` 至少冻结：canonical_product_id、product name、brand、model、manufacturer、relevant specifications、confirmed requirement matches、compliance/deviation state、evidence/provenance、source digests where available、selection version、selected_by server-derived TenantUser、selected_at、snapshot digest。Snapshot 创建后 UPDATE=DELETE=DENY。历史产品主数据以后变化不得改变历史 SelectedProductSnapshot。

### A6. Phase 34 QuoteItem 如何引用 selected product 保证历史复现？
**新增可空 `QuoteItem.selected_product_snapshot_id`**（FK `SelectedProductSnapshot`），与既有 `product_id`(legacy 兼容读) 并存。报价时捕获并冻结快照；即使后续 CanonicalProduct 资料变化，`SelectedProductSnapshot` 行不变 → 历史报价/提交快照可复现（DESTROY=0，不重写旧 `product_id` 行）。`QUOTE_PRICING_AUTHORITY_DUPLICATED = 0`。

### A7. Legacy Product/ProductSpec/Sourcing/Selection 最终 cutover 路径？
- `product` 域：Phase 32 已就绪（`DOMAINS` 含 `product`，409 写闸已接）。cutover = 切 `product` 域启用 → legacy `Product`/`ProductSpec` 写 409，读保留。
- `sourcing`/`selection`/`knowledge`：当前 `NOT_YET_REPLACEABLE`。最终路径 = Phase 35 落地 canonical Selection Workspace 后，将其在 `navConvergence.ts` 标 `REPLACED`；后端 `selection` 域直接 canonical（无 legacy selection 写可切），`product` 域沿用既有 409 钩子。
- **禁止**：guessed mapping、numeric-ID inference、name-based auto mapping、dual-write、implicit legacy Product creation。

---

## B. 设计目标不变量（最终可证，整合 §29）

```
CANONICAL_PRODUCT_WRITE_AUTHORITY = 1   # CanonicalProduct/CanonicalProductSpec 为产品主数据写权威
PRODUCT_DUAL_WRITE = 0                  # 无独立 cost/quote/selection 双写产品
UPSTREAM_ANALYSIS_MUTATED_BY_SELECTION = 0  # 禁止反向修改 Phase33 AnalysisItem
PRODUCT_MASTER_PROJECT_MATCH_COUPLING = 0  # 匹配/合规状态不写回 Product master

AI_CONFIRMED_COMPLIANCE = 0             # AI 建议不自动成为 CONFIRMED 合规事实
AI_HUMAN_SELECTION = 0                  # AI 推荐 ≠ 人工选型确认

UNKNOWN_AS_COMPLIANT = 0                # UNKNOWN 不得自动等于 COMPLIANT
MISSING_SPEC_AS_COMPLIANT = 0           # 缺失产品指标不得自动判满足

CLIENT_TRUSTED_SELECTION_ACTOR = 0      # 不信任请求体 selected_by/confirmed_by/tenant

CROSS_TENANT_PRODUCT_LINK = 0           # 跨租户产品关联拒绝
CROSS_TENANT_REQUIREMENT_LINK = 0       # 跨租户要求关联拒绝
CROSS_TENANT_SELECTION = 0              # 跨租户选型拒绝

THIRD_SCORE_MODEL = 0                   # 不建第三套评分模型
HARDCODED_SELECTION_SCORE = 0           # 不引入伪造/写死选型评分

CONFIRMED_SELECTION_IN_PLACE_MUTATION = 0  # CONFIRMED 版本不得原地修改
AUTHORITATIVE_SELECTION_GAP = 0         # 权威选型 = 当前 CONFIRMED，绝不 latest

GUESSED_LEGACY_PRODUCT_MAPPING = 0      # 不猜测 legacy/canonical 对应

SELECTED_PRODUCT_SNAPSHOT_MUTATION = 0  # 快照创建后不可变

QUOTE_PRICING_AUTHORITY_DUPLICATED = 0  # Selection 不复制报价计算
```

---

## C. 架构决策 / 产品决策

- **ARCHITECTURE DECISION REQUIRED**：无。A1–A7 + Correction A–D 均可由现有架构与业务目标直接决定（已在 SPEC 给出推荐）。
- **PRODUCT DECISION REQUIRED**：无强制上报项。若业务方要求"是否引入 Manufacturer/Brand/Model 主数据字典表去重"，建议单列 Phase，不在 Phase 35 强制（当前自由文本已满足基础能力）。

---

## D. 停止点

本 SPEC 完成后进入 **PHASE 35 FROZEN SPEC**（冻结后作为实施契约）。实施期按 35.1–35.7 切片自主落地，最终停于 **PHASE 35 READY TO SEAL**，不进入 Phase 36、不修改/recreate v1.1.0、不触生产/云、不执行生产 DB migration、不发布生产镜像、不改生产 secrets/DNS。
