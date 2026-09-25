# Phase 35 — Product Selection & Indicator Matching 规格说明书（SPEC）

> 阶段状态：**PHASE 35 SPEC READY FOR FREEZE**（本文件为实施前规格，不含实现）
> 接管目录：`D:\bid-platform\bid-platform`（ACTIVE_WRITER）
> 基线 HEAD：`7b4f10958f1260b38aba4db710065decd75bed79`
> 基线 MIGRATION HEAD：`135002`
> v1.1.0：RELEASED / IMMUTABLE（任何 additive 扩展不得破坏既有契约，DESTROY=0）
> 冻结原则：本 SPEC 仅定义"做什么/不做什么/约束"，不开始 Phase 35 实现、不创建 migration、不触碰生产/云。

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
- AI Recommendation ≠ Human Selection；AI Match ≠ Confirmed Compliance Fact。

---

## 1. Aggregate ownership（聚合所有权）

- **产品主数据聚合所有权** = `CanonicalProduct` + `CanonicalProductSpec`（C2，canonical）。legacy `Product`/`ProductSpec` 仅保留**兼容读**，不得成为新业务写权威。
- **选型聚合所有权** = 新建 canonical `Selection` 域（`ProductSelection` / `ProductSelectionVersion` / `SelectionRequirement` / `SelectionCandidate` / `ProductRequirementMatch` / `SelectionDecision` / `SelectedProductSnapshot`），全部归属 `Selection` 聚合，租户拥有（建议继承 `LegacyTenantOwned` 以获得 ORM 自动隔离）。
- **写权威切换**：沿用 Phase 32 模式，`canonical_cutover` 的 `DOMAINS` 增加 `"selection"`；legacy 写闸 `require_legacy_write_for_entity("selection")` 在切到 canonical 后返回 `409 LEGACY_WRITE_DISABLED`。
- 不得为"遗留 selection"建写闸——遗留 selection 后端概念不存在，无 legacy 写可切；新 Selection 域直接 canonical 写。

## 2. Canonical Product ownership

- `CanonicalProduct`（name/brand/model/manufacturer/category/status）已足够表达**基础主数据** → 不新建第三套 Product master。
- `CanonicalProductSpec` 已含 `requirement_id`（FK `requirements.id`，可空，Phase 35 预留关联点）→ 直接复用为"产品规格 ↔ 招标要求"的显式关联。
- **字段缺口（additive 扩展，非重建）**：
  - `CanonicalProductSpec` 增加结构化匹配字段：`required_value`、`actual_value`、`unit`、`comparison_operator`、`deviation`、`compliance_status`（枚举见 §6）、`evidence_ref`、`ai_recommendation`、`human_decision`、可选 `source_digest`。
  - 或保持 `CanonicalProductSpec` 为"产品固有规格"纯数据，将"匹配"表达独立到 `ProductRequirementMatch`（推荐，见 §5/§A3）。
- 不引入 `Manufacturer`/`Brand`/`Model` 主数据表（自由文本已够；若后续去重需求明确可单列 Phase，不在 Phase 35 强制）。

## 3. Product specification model（产品规格模型）

- 复用 `CanonicalProductSpec` 作为"产品实际具有什么能力"的载体：`product_id`、`spec_type`(技术/功能/性能)、`spec_name`、`our_value`、`unit`（新增）。
- 产品规格是**客观事实载体**，不含合规判定（合规在 §5 `ProductRequirementMatch`）。
- 每条规格可挂 `evidence_ref`（指向 `AnalysisEvidence` 或 `KnowledgeDocument` 的 source_digest / page / location），满足 §15 溯源。

## 4. Technical requirement model（招标技术要求模型）

- **不复制** `AnalysisItem`；复用 Phase 33 `Requirement` 作为"招标方要求什么"的载体，并显式接入 `AnalysisItem`：
  - `Requirement.requirement_type ∈ {must, should, optional}` 已存在；新增 `mandatory` 与 `AnalysisItem.mandatory` 对齐语义（must ⇒ mandatory）。
  - 建立 `AnalysisItem ↔ Requirement` 结构化链接：在 `AnalysisItem` 增加可空 `requirement_id` FK（additive），使技术匹配可回溯"哪条招标要求"。**禁止**按名称/文本猜测对应关系（GUESSED_LEGACY_PRODUCT_MAPPING=0 同原则适用）。
  - 仅 `latest CONFIRMED TenderAnalysisVersion` 且 `domain=TECHNICAL` 的条目可成为正式匹配输入；DRAFT/REVIEWING 仅 preview。
- `SelectionRequirement` 是 `Requirement` 在选型工作区的**投影/快照**（引用 `requirement_id` + 冻结 `required_value`/`unit`/`mandatory`），不复制 Requirement 数据。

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
| `required_value` | 招标要求值 |
| `actual_value` | 产品实际值 |
| `unit` | 单位 |
| `comparison_operator` | ≥/≤/=/∈/range 等（适用时） |
| `compliance_status` | 见 §6 枚举 |
| `deviation` | 偏差量/说明 |
| `risk` | 风险说明 |
| `evidence_ref` | 证据溯源（source_digest/page/location） |
| `evaluation_method` | 评估方法 |
| `ai_recommendation` | AI 建议（≠ 事实） |
| `human_decision` | 人工判定（server-derived） |

- 匹配必须能回答："为什么满足 / 为什么不满足 / 差多少 / 依据是什么" → 不得只存 `score=85` 或 `match=true`。
- 缺失产品指标 → 不得自动判满足（MISSING_SPEC_AS_COMPLIANT=0）。
- AI 无法判断 → 保持 `UNKNOWN` / pending review（UNKNOWN_AS_COMPLIANT=0）。

## 6. Compliance / Deviation semantics（合规 / 偏差语义）

冻结正式状态枚举：

```
UNKNOWN        # 信息不足 / AI 无法判断 → 必须保持，不得自动等于 COMPLIANT
COMPLIANT      # 满足
PARTIAL        # 部分满足（有偏差但可接受，须 human 判定）
DEVIATION      # 存在偏离（业务风险/警告）
NOT_COMPLIANT  # 不满足
```

- 禁止：`UNKNOWN` 自动 = `COMPLIANT`；缺失产品指标自动 = 满足。
- mandatory technical requirement 若 confirmed requirement 明确 `must/mandatory` 且候选 `NOT_COMPLIANT` → 形成明确 **hard technical blocker**（禁止带偏离继续选型，除非 human 显式 override 并留痕）。
- 区分 **hard technical blocker** vs **business risk/warning**：前者阻断选型提交，后者仅提示。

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
- 正式选型确认（CONFIRMED/SELECTED）后**不得原地修改**（CONFIRMED_SELECTION_IN_PLACE_MUTATION=0）。
- 需求/型号/参数变化 → 创建新版本 → 重新匹配 → 重新 Human Selection；旧证据保留（append-only 版本）。

## 9. Versioning（版本化）

- `ProductSelection`（一个逻辑选型工作区，per tender） → `ProductSelectionVersion[]`（DRAFT/REVIEWING/CONFIRMED/SUPERSEDED）。
- 仅 `CONFIRMED` 版本可作权威选型证据；锁定事务对齐 Phase 33/34（`require_legacy_tenant` + 服务端派生 actor + 行锁 + digest 复核 + 原子 supersede）。
- 权威选型 = 当前 `CONFIRMED` 版本（**绝不取 latest**）。

## 10. Human confirmation（人工确认）

身份链：authenticated `User` → Identity Bridge → `TenantUser` → RBAC → Human Selection。

- 正式选型动作记录：`server-derived TenantUser`、`selected_at`/`confirmed_at`、`selection_version_id`、`candidate_id`、`requirement_match_state`、`decision_rationale`、`source`/`provenance`。
- 不信任客户端：`selected_by`/`confirmed_by`/`reviewed_by`/`tenant_id` authority 一律服务端派生。
- 粒度：默认 **per selection version**（整版确认）；允许 **per candidate** 与 **per match** 的 human_decision 作为版本确认的支撑证据（见 §A4）。

## 11. AI boundary（AI 边界）

AI 可：提取产品参数、标准化参数、建议 requirement/spec 对应、识别可能满足/偏离、生成比较说明、生成风险提示、推荐候选产品。

AI 不可：自动成为 authoritative product specification、自动确认 COMPLIANT、自动完成 Human Selection、自动修改 confirmed tender requirement、自动形成正式 Selected Product Snapshot。

冻结：`AI_CONFIRMED_COMPLIANCE=0`、`AI_HUMAN_SELECTION=0`。

## 12. Evidence / Provenance（证据 / 溯源）

- 产品规格/匹配必须可追溯：`spec source`（manufacturer doc / uploaded evidence / knowledge source / manual / AI extraction）、`source_digest`、`page`/`location`（仅真实提供时填，绝不编造，复用 `AnalysisEvidence` 约束）。
- 匹配必须能回答"为什么认定此型号满足此招标技术要求"；无法回答 → 不能成为 confirmed compliance fact。

## 13. Phase 33 integration（与 Phase 33 集成）

- 正式输入仅来自 `latest CONFIRMED TenderAnalysisVersion`，且 `domain=TECHNICAL`（服务端过滤，建议新增 `?domain=TECHNICAL` 查询参数或在 service 层 `current_confirmed` 之上提供 `confirmed_technical_items`）。
- `AnalysisItem.domain=TECHNICAL` ↔ `Requirement` ↔ `ProductRequirementMatch` 结构化链接（见 §4）。
- DRAFT/REVIEWING 分析条目仅 preview，不得成为正式匹配依据/Human Selection 权威要求。
- 不复制 AnalysisItem 数据；选型引用其 `requirement_id` + 冻结值。

## 14. Phase 34 integration（与 Phase 34 集成）

- 不重新设计 Pricing Engine；正式报价仍由 `pricing_service` 负责。
- `Selected Product` → cost/procurement context → `QuoteItem`：定义明确 linkage/provenance，**不**把报价计算复制进 Selection Service。
- `QuoteItem` 引用选品快照（见 §A6）：新增可空 `selected_product_snapshot_id`（FK `SelectedProductSnapshot`），与既有 `product_id`(legacy, 兼容读) 并存；历史 `product_id` 行不重写（DESTROY=0）。

## 15. ScoreCard relationship（与 ScoreCard 关系）

- 不创建 `selection_score_items` / `technical_score_engine` / `product_score_card`（已核验三者不存在）。
- Product Selection 可**只读关联** `AnalysisItem` / `Requirement` / `BizScoreItem` 用于 technical coverage / risk / explainability。
- 严禁把任意加权总分冒充招标评分（THIRD_SCORE_MODEL=0）。

## 16. Sourcing relationship（与寻源关系）

- Sourcing（发现候选品牌/型号/厂家/供应商）与 Selection（判定满足并正式选用）显式分离。
- 显式关系：`SourcingCandidate` → `SelectionCandidate`；不混为单一 aggregate。
- 沿用 legacy `Product.sourcing_status`/`compared_count` 作为寻源进度展示兼容；新候选模型为 canonical。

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
- 跨租户访问一律 DENY（CROSS_TENANT_PRODUCT_LINK=0 / CROSS_TENANT_REQUIREMENT_LINK=0 / CROSS_TENANT_SELECTION=0）。

## 18. Audit（审计）

- 正式选型/确认/复核动作必须进 `AuditLog`（append-only）：`entity_type='selection'/'selection_version'/'selection_decision'`，记录 `action`(create_version/submit/review/confirm/lock)、`principal`（server-derived）、`detail`（版本/候选/匹配态/理由）。
- 补齐既有缺口：`agent_confirmation` / `scoring` / `analysis` 的 confirm/lock 是否进 AuditLog 不在 Phase 35 范围，但 Selection 必须接线。

## 19. Tenant isolation（租户隔离）

- 新增 Selection 聚合实体**建议继承 `LegacyTenantOwned`** → 自动获得 `with_loader_criteria` 读过滤 + `before_flush` 跨租户写拒绝。
- 若因聚合关系不便继承，则全程显式 `tenant_id ==` 过滤（对齐 `scoring.py` / `routers/canonical.py` 范式）。
- forged tenant（请求体 tenant authority）/ forged selected_by → DENY（CLIENT_TRUSTED_SELECTION_ACTOR=0）。

## 20. API contracts（API 契约，草案）

```
GET  /api/selections?tender_id=            # 列选型工作区（selection.read）
POST /api/selections                        # 建工作区（selection.write）
POST /api/selections/{id}/versions          # 建版本 DRAFT（selection.write）
GET  /api/selections/{id}/versions/{vid}    # 读版本含 requirements/candidates/matches
POST /api/selections/{id}/versions/{vid}/candidates   # 加候选（selection.write）
POST /api/selections/{id}/versions/{vid}/matches      # 建/更新匹配（selection.write；AI 建议仅写 ai_recommendation）
POST /api/selections/{id}/versions/{vid}/submit       # → REVIEWING
POST /api/selections/{id}/versions/{vid}/review       # → 复核（selection.review）
POST /api/selections/{id}/versions/{vid}/confirm      # → CONFIRMED/SELECTED（selection.confirm；锁定事务）
POST /api/selections/{id}/versions/{vid}/snapshot     # SelectedProductSnapshot（不可变、可复算）
GET  /api/selections/{id}/versions/{vid}/snapshot/verify?snapshot_id=
```

- 所有写端点挂 `require_legacy_tenant` + RBAC 权限点；`created_by/confirmed_by` 服务端派生。
- legacy `product`/`spec` 写保持 409 写闸（切后），无 selection legacy 写（新域直接 canonical）。

## 21. UI workspace（前端工作区）

- 新建 `SelectionWorkspace.tsx`（路由 `/selection-workspace` 或复用收敛后的 canonical 路由），替代 legacy `SelectionCenter.tsx` 的占位。
- 页面**零算术/零伪造评分**：仅展示 mandatory compliance / deviation count / risk count / evidence completeness / cost context（explainable comparison），不合成"总分"（HARDCODED_SELECTION_SCORE=0）。
- 若仓库无真实业务权重，显示"暂无评分 / 待评估"（复用 `no-hardcoded-score.test.tsx` 守卫）。
- 候选对比、匹配矩阵（requirement × candidate 的 compliance 表）、证据面板、Human Selection 确认框（须 `window.prompt` 真实输入操作者，对齐 Phase 14 红线）。

## 22. Migration strategy（迁移策略）

- **本 SPEC 冻结期不创建 migration**（指令禁止）。
- 实施期预计 1 个 additive migration（down_revision=`135002`）：
  - 新建 7 张表：`product_selections` / `product_selection_versions` / `selection_requirements` / `selection_candidates` / `product_requirement_matches` / `selection_decisions` / `selected_product_snapshots`。
  - `analysis_items` additive `requirement_id` FK（可空）。
  - `canonical_product_specs` additive 结构化匹配列（或保持纯规格，匹配走独立表——推荐后者）。
  - `quote_items` additive `selected_product_snapshot_id` FK（可空）。
  - 全部幂等、append-only、downgrade 仅删本批对象。

## 23. Legacy compatibility（遗留兼容）

- legacy `Product`/`ProductSpec` 保留读（SourcingCenter 兼容读）；不删表、不删端点、不自动迁移历史产品。
- `Requirement` 只读复用；`AnalysisItem` 仅 additive 加 `requirement_id`。
- `ProductQuoteSnapshot` / `SubmissionSnapshot` 只读复用（freeze 范式）。
- 不得 guessed bridge / dual-write（CANONICAL_PRODUCT_WRITE_AUTHORITY=1 / PRODUCT_DUAL_WRITE=0）。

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
- `AI_CONFIRMED_COMPLIANCE=0`：ai_recommendation 写入不自动改 compliance_status。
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
- 收敛前：`/sourcing` `/selection` `/knowledge` 维持 `NOT_YET_REPLACEABLE`、普通用户可见（**本阶段不得提前隐藏**，符合指令十八）。
- 收敛时：将 `/selection` `/sourcing` `/knowledge` 改 `REPLACED`（`canonicalRoute` 指向新 Workspace），普通用户隐藏 legacy、admin 保留 diagnostic + deep-link。
- 严禁 NO DUPLICATED BUSINESS ENTRY 被破坏（普通用户侧边栏无 legacy/canonical 双入口）。

---

## A. 架构问题回答（A1–A7）

### A1. CanonicalProduct / CanonicalProductSpec 是否足够？
**足够作为基础主数据**，不新建第三套 Product master。缺口：证据字段、结构化指标/合规枚举。
**决策**：复用 CanonicalProduct/CanonicalProductSpec；结构化"匹配/合规"不塞进 spec 表，而用独立 `ProductRequirementMatch`（避免污染产品固有规格）。spec 表可保持纯"产品实际能力"，匹配语义外置。无需新建 selection-owned 子 master。

### A2. ProductSelection 是否采用 one workspace → append-only versions？
**是**。采用 `ProductSelection`（per tender 逻辑工作区）→ `ProductSelectionVersion[]`（DRAFT/REVIEWING/CONFIRMED/SUPERSEDED），对齐 Phase 33/34 已验证模式；权威 = 当前 CONFIRMED 版本，绝不取 latest。

### A3. Requirement ↔ ProductSpec 关系形态？
**通过独立实体 `ProductRequirementMatch` 表达**（推荐），支持 N:M（一条要求可比对多个候选的多个规格，一个候选可对应多条要求）。`CanonicalProductSpec.requirement_id` 作为"产品规格固有归类"可选保留，但正式匹配关系以 `ProductRequirementMatch` 为准，避免 1:N/N:M 歧义。

### A4. 正式 compliance 的 Human Confirmation 粒度？
**per selection version 为权威确认单元**；per candidate 与 per match 的 `human_decision` 作为版本确认的支撑证据（每条 match 的 human_decision 汇总进版本确认理由）。实施可先做到 per-version 确认 + per-match human_decision 记录。

### A5. Selected Product Snapshot 是否独立持久化？
**是，独立持久化** `SelectedProductSnapshot`（复用 `ProductQuoteSnapshot` 的 freeze 范式）。冻结：canonical 产品数据摘要 + selection_version_id + 匹配结论摘要 + digest。CONFIRMED 版本即历史证据，但独立快照使"选型→报价"链路可脱离 Selection 生命周期独立复现（对齐 A6）。

### A6. Phase 34 QuoteItem 如何引用 selected product 保证历史复现？
**新增可空 `QuoteItem.selected_product_snapshot_id`**（FK `SelectedProductSnapshot`），与既有 `product_id`(legacy 兼容读) 并存。报价时捕获并冻结快照；即使后续 CanonicalProduct 资料变化，`SelectedProductSnapshot` 行不变 → 历史报价/提交快照可复现（DESTROY=0，不重写旧 `product_id` 行）。

### A7. Legacy Product/ProductSpec/Sourcing/Selection 最终 cutover 路径？
- `product` 域：Phase 32 已就绪（`DOMAINS` 含 `product`，409 写闸已接）。cutover = 切 `product` 域启用 → legacy `Product`/`ProductSpec` 写 409，读保留。
- `sourcing`/`selection`/`knowledge`：当前 `NOT_YET_REPLACEABLE`。最终路径 = Phase 35 落地 canonical Selection Workspace 后，将其在 `navConvergence.ts` 标 `REPLACED`；后端 `selection` 域直接 canonical（无 legacy selection 写可切），`product` 域沿用既有 409 钩子。
- **推荐**（仓库事实可直接决定）：legacy `Product`/`ProductSpec` 作为"兼容读"长期保留（不删、不自动迁移）；选型写权威 100% 落 CanonicalProduct + Selection 聚合。无 guessed bridge、无 dual-write。

---

## B. 设计目标不变量（最终可证）

```
CANONICAL_PRODUCT_WRITE_AUTHORITY = 1   # CanonicalProduct/CanonicalProductSpec 为产品主数据写权威
PRODUCT_DUAL_WRITE = 0                  # 无独立 cost/quote/selection 双写产品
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
GUESSED_LEGACY_PRODUCT_MAPPING = 0      # 不猜测 legacy/canonical 对应
```

---

## C. 架构决策 / 产品决策

- **ARCHITECTURE DECISION REQUIRED**：无。A1–A7 均可由现有架构与业务目标直接决定（已在 SPEC 给出推荐）。
- **PRODUCT DECISION REQUIRED**：无强制上报项。若业务方要求"是否引入 Manufacturer/Brand/Model 主数据字典表去重"，建议单列 Phase，不在 Phase 35 强制（当前自由文本已满足基础能力）。

---

## D. 停止点

本 SPEC 完成后停于：**PHASE 35 SPEC READY FOR FREEZE**。
- 不创建 migration（指令二十四）。
- 不实施 Phase 35（指令二十六）。
- 不进入 Phase 36。
- 不修改/recreate v1.1.0、不触生产/云、不执行生产 DB migration、不发布生产镜像、不改生产 secrets/DNS。
