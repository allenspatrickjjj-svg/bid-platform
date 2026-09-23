# Phase 32.1 — Entity Mapping Matrix (READ-ONLY)

> 架构冻结：**Legacy = read compatibility；Canonical = single future write authority；NO dual-write；NO guessed mapping；NO ID-equality inference；NO third Project·Tender aggregate。**
> 本文件是 Phase 32 SPEC 的事实底稿，纯 READ-ONLY inventory，不含任何迁移/删除/写切换/导航切换/批量改写。
> 事实来源：`backend/models.py`、`backend/legacy_tenant_*.py`、`backend/identity_*.py`、`backend/legacy_rag.py`、`backend/enterprise.py`、`backend/routers/*`、`backend/main.py`、`frontend/src/pages/*`、`frontend/src/api.js`。全部带 file:line。

---

## 0. 基础设施事实

- **`LegacyTenantOwned` mixin**（`models.py:186-188`）：为每张 legacy 业务表注入**真实列** `tenant_id INTEGER NOT NULL`，带 **FK→canonical `tenants.id`** + 索引。legacy 业务行的租户归属 = 该真实列（非成员间接）。成员间接（`legacy_user_memberships`）只用于 User↔Tenant 身份选择。
- **canonical 租户链接**：无 `TenantScoped` mixin；canonical 实体逐表显式 `tenant_id = Column(Integer, FK→tenants.id, NOT NULL)`。
- **legacy 读守卫**：`legacy_tenant_access.py` `install_guards()`（`models.py:1466-1467` 注册后执行）——`do_orm_execute`(47-58) 对 SELECT 自动 `with_loader_criteria` 按 tenant 过滤、非 SELECT 抛 `LegacyTenantDenied`；`before_flush`(60-118) 校验父链 tenant + 自动赋值 + tenant_id 不可变。`PARENTS` 层级表（`legacy_tenant_migration.py:6-17`）：projects 为根，score_items/products/product_specs/bid_tasks/inquiries/scheme_modules/cost_quotes/bid_results/bid_documents 均经父链归 projects。
- **HTTP 租户解析**：`legacy_tenant_http.py` `require_legacy_tenant`(45-54)，`X-Tenant-ID` 仅作选择项，服务端 `tenant_ids_for_user` 为唯一可信源，fail-closed。`main.py:175-178` `LEGACY_ROUTERS = [home,projects,biddoc,results,stats,knowledge,crud,ai,search]` 全部经此。
- **路由挂载**：`main.py:15-17,165-178` 27 个 router 全挂载；legacy 组（crud/projects/ai/biddoc）与 canonical 组（bidops/workspace/scorestrategy/v11）**同时挂载、同时受保护**，无下线/重定向层。

### 跨轨 FK 全集（canonical ↔ legacy，仅 7 处，方向全为 canonical→legacy）

| # | 位置 | 关系 |
|---|---|---|
| 1 | `models.py:57-61` | `LegacyUserMembership` 复合 FK `(tenant_user_id,tenant_id)→(tenant_users.id,tenant_users.tenant_id)`（桥→canonical TenantUser） |
| 2 | `models.py:1368` | `BidDocumentArtifact.project_id → projects.id` |
| 3 | `models.py:1384` | `BidDecision.project_id → projects.id` |
| 4 | `models.py:1396` | `SubmissionEvidence.project_id → projects.id` |
| 5 | `models.py:1414` | `SubmissionSnapshot.project_id → projects.id` |
| 6 | `models.py:1428` | `ProductQuoteSnapshot.project_id → projects.id` |
| 7 | `models.py:1430` | `ProductQuoteSnapshot.product_id → products.id` |

软引用（非 FK）：`KnowledgeDocument.source_type/source_id`（`models.py:579-580`，UQ `uq_knowledge_document_legacy_source` 564-565）记 legacy 源主键；`SubmissionEvidence.snapshot_id`(1397)、`ReviewResult.source_job_id`(1184) 无 FK。
**反向（legacy→canonical 业务 FK）：除 LegacyUserMembership 系列外 = 无。** score_items/product_specs/bid_tasks/inquiries/scheme_modules/cost_quotes/bid_results/bid_documents 八表既无 canonical FK 指向、也不指向 canonical。

### 现有数据桥（legacy↔canonical）

| 桥 | 位置 | 作用 |
|---|---|---|
| legacy→Tenant 归属迁移 | `legacy_tenant_migration.py:39-142` | 按 PARENTS+resource_ownership 推导 tenant_id 回填；补 membership。不改结构 |
| **legacy→知识库索引（唯一业务数据桥）** | `legacy_rag.py:184-265` `sync_legacy_sources`；HTTP `knowledge.py:31-49` | 把 BidDocument(54-66)/SchemeModule(68-80)/Product+ProductSpec(82-115) **文本索引**进 canonical KnowledgeDocument/Chunk（source_type=legacy_*）。**只覆盖 4 表，方向 legacy→KB，是文本索引非行映射** |
| 身份桥 User↔TenantUser | `identity_bridge.py:49-100`(只读)/`identity_binding.py:155-269`(写 tenant_user_id) | 显式绑定 `legacy_user_memberships.tenant_user_id`；User.id≠TenantUser.id 禁猜 |
| V1.1 执行面 | `routers/v11.py` 全部端点 | 经 `_project`(20-25) 在 legacy Project 上校验 tenant，再读写 canonical 执行表（跨轨 FK #2-#7） |
| governance 成员管理 | `governance.py:73-160` | 建/删 LegacyUserMembership；provision TenantUser 并绑定 |

**关键否定结论**：legacy ScoreItem/BidTask/Inquiry/CostQuote/BidResult/User/Project **行级数据无任何同步/映射代码**；唯一业务桥 legacy_rag 只覆盖 4 表且是文本索引。

---

## 1. Entity Mapping Matrix

图例：Relationship = 跨轨关系；Current/Future Writer = 写方；Mapping Key = 潜在安全映射键；Conflict = 归属/语义冲突；Unmapped = 未桥接数据量；Retirement = 退役路径。**Future Writer 均为 SPEC 建议，未实施。**

### 1.1 Project（表 `projects`，`models.py:191-218`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `Project`（projects；name/tenderer/agency/budget/deadline/open_time/stage/status/risk_level/owner/completion/estimated_score/days_left…） |
| Canonical Entity | `BizProject`（biz_projects `models.py:672-690`）+ 下挂 `Tender`（tenders `models.py:717-736`，含 budget/bid_deadline/open_time） |
| Relationship | canonical→legacy：被 BidDocumentArtifact/BidDecision/SubmissionEvidence/SubmissionSnapshot/ProductQuoteSnapshot 引用（跨轨 FK #2-#6）。legacy→canonical：无 |
| Existing FK | legacy 内部：projects 为 PARENTS 根；跨轨：被 5 张执行表引用 |
| Existing Data | 真实业务项目（legacy 轨主载体）；seed 种子 |
| Current Writer | `crud.py` create/patch/delete(132-199)、upsert_result 同步 status(234-235)、`_sync_project`(88-101)、seed |
| Future Writer | **BizProject + Tender（canonical，A2 决策）**；legacy Project → read-only |
| Mapping Key | **UNRESOLVED**——BizProject 无 code↔project_code 权威映射列；两轨各自独立主键，禁 ID 相等推断 |
| Conflict | **双项目语义**：legacy Project 聚合「项目+评分+产品+任务+问询+方案+成本+结果」单表多责；canonical 拆为 BizProject（项目壳）+Tender（招标）。**1 legacy Project ↔ 1 BizProject + N Tender？还是 1:1:1？** 需 SPEC 定 |
| Unmapped Count | **全部**（legacy_rag 不索引 Project 行；v11 仅执行表挂 project_id，无 BizProject 映射） |
| Retirement Path | 桥接读收敛（dashboard/分析读 canonical）→ legacy Project 只读兼容 → 后续 Phase 评估迁移下线（不删表） |

### 1.2 ScoreItem（表 `score_items`，`models.py:221-235`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `ScoreItem`（category/name/requirement/max_score/target_score/current_score/strategy/status） |
| Canonical Entity | `BizScoreItem`（score_items_v2 `models.py:822-844`，含 weight/requirement_id FK/evidence_note）+ 父 `ScoreCard`（`models.py:805-819`） |
| Relationship | **无跨轨 FK**（score_items 与 score_items_v2 是两张独立表，互无引用） |
| Existing FK | legacy：project_id→projects.id(225)；canonical BizScoreItem：score_card_id/requirement_id |
| Existing Data | 真实评分项（AnalysisCenter/ScoreCenter/StrategyCenter 消费） |
| Current Writer | `crud.py` entity=score(132-199)、apply_analysis(363-375)、seed |
| Future Writer | **ScoreCard + BizScoreItem（canonical）**；legacy ScoreItem → read-only |
| Mapping Key | **UNRESOLVED**——score_items 无 requirement_id（BizScoreItem 有 FK→requirements）；legacy requirement 是自由文本，canonical 是结构化 Requirement 行 |
| Conflict | legacy requirement=文本 vs canonical requirement=FK 行；legacy 无 weight/evidence。AnalysisCenter 读 score_items，ScoringWorkspace 读 score_items_v2，**读侧分裂** |
| Unmapped Count | **全部**（legacy_rag 不索引 score_items） |
| Retirement Path | SPEC 定 score_items→score_items_v2 映射（需先建 Project↔BizProject 桥）；AnalysisCenter 改读 canonical；legacy 只读 |

### 1.3 Product（表 `products`，`models.py:238-255`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `Product`（name/category/brand/model/manufacturer/quantity/cost_price/bid_price/sourcing_status/compared_count） |
| Canonical Entity | **无独立 canonical Product 业务表**——仅 `ProductQuoteSnapshot`（`models.py:1424-1438`，报价快照，FK→products.id）引用 legacy Product |
| Relationship | canonical→legacy：`ProductQuoteSnapshot.product_id→products.id`（跨轨 FK #7） |
| Existing FK | legacy：project_id→projects.id(242)；跨轨：被 ProductQuoteSnapshot 引用 |
| Existing Data | 真实产品（SourcingCenter/CostCenter/SelectionCenter 消费） |
| Current Writer | `crud.py` entity=product(132-199)、import_products(275-323)、seed |
| Future Writer | **SPEC 待定**——canonical 无产品主数据表；是否新建 canonical Product 域（A2 决策倾向新建）或保留 legacy Product 为产品主数据（read+write 均在 legacy）？ |
| Mapping Key | ProductQuoteSnapshot.product_id 已是最接近的映射，但仅快照非主数据映射 |
| Conflict | **canonical 产品主数据缺位**；compared_count 是死字段（`crud.py:315` 恒 0）；SourcingCenter/SelectionCenter 依赖 legacy Product+ProductSpec |
| Unmapped Count | 部分（legacy_rag 索引 Product+ProductSpec 文本进 KB；但无行级 canonical 产品表） |
| Retirement Path | SPEC 决策：新建 canonical Product 域 or 保留 legacy 产品轨；compared_count 清理或接真实对比 |

### 1.4 ProductSpec（表 `product_specs`，`models.py:258-269`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `ProductSpec`（spec_type/spec_name/requirement_value/our_value/match_status） |
| Canonical Entity | 无直接对应——canonical 有 `Requirement`（`models.py:774-788`，结构化招标要求）与 `SolutionRequirementMapping`（`models.py:1103-1118`） |
| Relationship | **无跨轨 FK** |
| Existing FK | legacy：product_id→products.id(262) |
| Existing Data | 真实指标核对（SourcingCenter 消费） |
| Current Writer | `crud.py` entity=spec(132-199，写后触发 _recalc_cost 95-96)、seed |
| Future Writer | SPEC 待定——ProductSpec.requirement_value 应挂 canonical Requirement（Phase 35 Selection 评分前置） |
| Mapping Key | **UNRESOLVED**——requirement_value 是自由文本（`models.py:265`），与 Requirement 行无 FK；Phase 35 需 ProductSpec.requirement_id |
| Conflict | 「我方指标 vs 招标指标」的人工 match_status 与 canonical Requirement 无关联；指标匹配（product_match）占位 |
| Unmapped Count | 部分（随 Product 被 legacy_rag 文本化 `legacy_rag.py:86-101`，source_id 记 product 非 spec） |
| Retirement Path | 随 Product 域决策；Phase 35 建 requirement_id FK |

### 1.5 BidTask（表 `bid_tasks`，`models.py:272-282`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `BidTask`（name/assignee/deadline/status） |
| Canonical Entity | 无对应——canonical 无任务/待办实体（AIJob 是 AI 任务非投标任务；BidTask 是投标工作项） |
| Relationship | **无跨轨 FK** |
| Existing FK | legacy：project_id→projects.id(276) |
| Existing Data | 真实任务（ProjectDashboard/Home KPI 消费） |
| Current Writer | `crud.py` entity=task(132-199)、apply_analysis(382-390)、batch_add_tasks(399-413)、seed |
| Future Writer | SPEC 待定——canonical 是否新建投标任务域，或并入 BizProject/ProjectMember 体系，或保留 legacy |
| Mapping Key | **UNRESOLVED**（无桥） |
| Conflict | 投标任务在 canonical 无承载；提醒/时间控制（Phase 38）需挂靠 |
| Unmapped Count | **全部** |
| Retirement Path | SPEC 决策任务域归属 |

### 1.6 Inquiry（表 `inquiries`，`models.py:285-296`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `Inquiry`（source/question/understanding/suggested/status） |
| Canonical Entity | 无对应——canonical 无问询实体 |
| Relationship | **无跨轨 FK** |
| Existing FK | legacy：project_id→projects.id(289) |
| Existing Data | 真实问询（InquiryCenter 消费） |
| Current Writer | `crud.py` entity=inquiry(132-199)、seed |
| Future Writer | SPEC 待定——Phase 39 问询函产品化需 canonical 问询域（AI 起草+落库+发函跟踪） |
| Mapping Key | **UNRESOLVED**（无桥） |
| Conflict | 问询函生成=前端拼接不落库（`InquiryCenter.tsx:49-67`）；canonical 无问询表 |
| Unmapped Count | **全部** |
| Retirement Path | Phase 39 新建 canonical 问询域；legacy 只读 |

### 1.7 SchemeModule（表 `scheme_modules`，`models.py:299-308`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `SchemeModule`（name/category/progress） |
| Canonical Entity | `Solution`（`models.py:1051-1068`）+ SolutionChapter/Section/Content/Version（`models.py:1071-1156`） |
| Relationship | **无跨轨 FK**（scheme_modules 与 solutions 独立） |
| Existing FK | legacy：project_id→projects.id(303)；canonical Solution：tender_id/strategy_id |
| Existing Data | 真实方案模块（SchemeCenter 消费） |
| Current Writer | `crud.py` entity=scheme(132-199)、seed |
| Future Writer | **Solution 体系（canonical）**；legacy SchemeModule → read-only |
| Mapping Key | **UNRESOLVED**——SchemeModule 是扁平模块（name/category/progress），Solution 是章节树+版本；粒度不同 |
| Conflict | 扁平模块 vs 章节树+内容版本；SchemeCenter（legacy rewrite `/api/ai/rewrite`）vs SolutionWorkspace（canonical solutions）双套方案编制 |
| Unmapped Count | 部分（legacy_rag 索引 scheme_modules 文本 `legacy_rag.py:68-80`） |
| Retirement Path | SchemeCenter 收敛到 SolutionWorkspace；legacy 只读；首页「方案未完成」KPI 需读 canonical Solution 进度 |

### 1.8 CostQuote（表 `cost_quotes`，`models.py:311-321`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `CostQuote`（estimated_cost/current_quote/gross_profit/gross_margin） |
| Canonical Entity | `ProductQuoteSnapshot`（`models.py:1424-1438`）+ Phase 34 拟建 QuoteVersion/QuoteLineItem |
| Relationship | **无跨轨 FK**（cost_quotes 独立） |
| Existing FK | legacy：project_id→projects.id(315)；canonical ProductQuoteSnapshot：project_id/product_id/snapshot_id |
| Existing Data | 真实成本汇总（dashboard "cost"） |
| Current Writer | `crud.py` `_recalc_cost`(57-68)、upsert_cost(204-217)、seed |
| Future Writer | **Phase 34 QuoteVersion/QuoteLineItem（canonical）**；legacy CostQuote → read-only |
| Mapping Key | **UNRESOLVED**——CostQuote 是单项目单行汇总（uselist=False），QuoteVersion 是多版本分项 |
| Conflict | 单值汇总 vs 版本化分项报价；税费/控制价/锁定在 legacy CostQuote 全缺 |
| Unmapped Count | **全部** |
| Retirement Path | Phase 34 定价引擎收敛；legacy 只读 |

### 1.9 BidResult（表 `bid_results`，`models.py:324-337`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `BidResult`（result/rank/bid_amount/purchase_unit/agency/score/reason） |
| Canonical Entity | `SubmissionEvidence`（`models.py:1392-1407`，含 result/rank/bid_amount/award_amount/evidence_type） |
| Relationship | **无跨轨 FK**（bid_results 独立；SubmissionEvidence 是跨轨 FK #4 挂 projects） |
| Existing FK | legacy：project_id→projects.id(328)；canonical SubmissionEvidence：project_id→projects.id(1396) |
| Existing Data | 真实结果（ResultsCenter/AnalyticsCenter/Home 消费） |
| Current Writer | `crud.py` upsert_result(220-238)、seed |
| Future Writer | **SubmissionEvidence（canonical）**；legacy BidResult → read-only |
| Mapping Key | **UNRESOLVED**——两者都挂 legacy projects.id 但行级无对应；**结果双轨分裂**：ResultsCenter/stats 读 BidResult，DocumentsCenter 录 SubmissionEvidence，统计口径分裂 |
| Conflict | 双结果源不同步；SubmissionEvidence 有 award_amount/evidence_type/snapshot_id，BidResult 无 |
| Unmapped Count | **全部** |
| Retirement Path | 结果口径统一（Phase 40）：统计读 canonical SubmissionEvidence；BidResult 只读 |

### 1.10 BidDocument（表 `bid_documents`，`models.py:340-351`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `BidDocument`（filename/file_type/status/uploaded_at/engine/content/parsed_json） |
| Canonical Entity | `TenderDocument`（`models.py:739-754`）+ `BidDocumentArtifact`（`models.py:1364-1377`） |
| Relationship | **无跨轨 FK**（bid_documents 独立；BidDocumentArtifact 是跨轨 FK #2 挂 projects 但独立表） |
| Existing FK | legacy：project_id NULL→projects.id(344)；canonical TenderDocument：tender_id；BidDocumentArtifact：project_id/solution_id |
| Existing Data | 真实招标文件（BidDocAnalysis 消费；legacy_rag 索引） |
| Current Writer | `biddoc.py` analyze(299-309)。**无 PATCH/DELETE** |
| Future Writer | **TenderDocument + BidDocumentArtifact（canonical）**；legacy BidDocument → read-only |
| Mapping Key | **UNRESOLVED**——BidDocument 是「上传+解析产物」单表；canonical 拆 TenderDocument（招标文件）vs BidDocumentArtifact（投标产出物），语义不同 |
| Conflict | 招标文件（输入）vs 投标文档（输出）在 legacy 混于 BidDocument；canonical 已分 |
| Unmapped Count | 部分（legacy_rag 索引 `legacy_rag.py:54-66`；resource_ownership "document"→bid_documents） |
| Retirement Path | 招标文件收敛 TenderCenter/TenderDocument；legacy 只读 |

### 1.11 User + LegacyUserMembership（表 `users` `models.py:26-43` / `legacy_user_memberships` `models.py:47-77`）

| 维度 | 值 |
|---|---|
| Legacy Entity | `User`（HTTP 会话身份，username/role/password_hash）+ `LegacyUserMembership`（User↔Tenant 桥） |
| Canonical Entity | `TenantUser`（tenant_users `models.py:396-417`，RBAC 主体） |
| Relationship | **身份桥已建**：`LegacyUserMembership.tenant_user_id` 复合 FK→tenant_users（跨轨 FK #1）；`identity_bridge.py` 只读解析；User.id≠TenantUser.id 禁猜 |
| Existing FK | LegacyUserMembership：user_id→users.id、tenant_id→tenants.id、复合 FK→tenant_users |
| Existing Data | 真实用户+成员关系 |
| Current Writer | `auth.py` users CRUD(130-198)；`legacy_tenant_access.py:66-68` 自动 membership；`governance.py:86,116,134`；`identity_binding.py:197-199,246-248` 绑定 |
| Future Writer | **保留双身份平面**——User=HTTP 会话、TenantUser=RBAC，桥已 SEALED（Phase 9.3/10.4 决策）；**不收敛**（非业务实体，身份体系） |
| Mapping Key | **已解决**——`legacy_user_memberships.tenant_user_id` 显式绑定列 |
| Conflict | 无（桥已建） |
| Unmapped Count | 部分（未绑定 tenant_user_id 的 membership；治理 bootstrap 流程覆盖） |
| Retirement Path | **不退役**——双身份平面为既定架构，桥维持。本实体不在 Phase 32 业务收敛范围 |

---

## 2. Matrix 汇总（关键判定）

| Legacy Entity | Canonical 对应 | 桥现状 | 映射键 | UNRESOLVED? |
|---|---|---|---|---|
| Project | BizProject+Tender | 仅执行表挂 project_id | 无权威映射列 | **是**（1:N 语义） |
| ScoreItem | ScoreCard+BizScoreItem | 无 | 无 | **是**（requirement 文本 vs FK） |
| Product | （canonical 产品主数据缺位） | ProductQuoteSnapshot.product_id | 快照非主数据 | **是**（canonical 缺产品域） |
| ProductSpec | Requirement/Mapping | 无 | requirement_value 文本无 FK | **是** |
| BidTask | （canonical 无任务域） | 无 | 无 | **是**（canonical 缺任务域） |
| Inquiry | （canonical 无问询域） | 无 | 无 | **是**（canonical 缺问询域） |
| SchemeModule | Solution 体系 | 无 | 粒度不同（扁平 vs 章节树） | **是** |
| CostQuote | ProductQuoteSnapshot/QuoteVersion | 无 | 单值 vs 版本链 | **是** |
| BidResult | SubmissionEvidence | 同挂 projects.id 但行级无对应 | 无 | **是**（结果双轨） |
| BidDocument | TenderDocument+Artifact | legacy_rag 文本索引 | 输入 vs 输出语义不同 | **是** |
| User/Membership | TenantUser | **身份桥已建** | tenant_user_id 显式绑定 | **否（已解决，不收敛）** |

**结论**：11 个 legacy 业务实体中，**仅 User/Membership 身份桥已解决**（且属身份体系、不在业务收敛范围）；其余 **10 个业务实体的行级映射键全部 UNRESOLVED**。这些 UNRESOLVED 均属「需 SPEC 定义映射策略」而非「仓库事实无法解决的归属冲突」——即可在 Phase 32 SPEC 中通过定义桥接数据模型（显式映射列/桥表）解决，**不构成 ARCHITECTURE DECISION REQUIRED**。

唯一需在 SPEC 中显式裁决（但可由仓库事实支撑推荐、无需上报）的语义点：
- legacy Project（单表多责聚合）↔ canonical BizProject+Tender（拆分）的 **1:N 拆分语义**。
- canonical 缺位的三个域（Product 主数据 / 投标任务 / 问询）= 新建域 vs 保留 legacy 轨。

---

## 3. 下一步

基于本 Matrix 提出 **Phase 32 SPEC**（canonical ownership / bridge data model / read compatibility / write cutover / navigation cutover / rollback / migration strategy / tenant boundary / RBAC / audit / tests / E2E）。SPEC 冻结前不实施任何 migration。
