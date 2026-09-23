# Phase 32 — Canonical Business Domain Convergence SPEC (DRAFT for FREEZE)

> 依据：`docs/phase-32-entity-mapping-matrix.md`（READ-ONLY inventory）。
> 架构冻结：Legacy = read compatibility；Canonical = single future write authority；
> **NO dual-write；NO guessed mapping；NO ID-equality inference；NO third Project·Tender aggregate。**
> 本 SPEC 未冻结前：**不实施任何 migration / table deletion / legacy write removal / navigation deletion / bulk data rewrite。**

---

## 0. 范围与目标

把「legacy Project 轨」与「canonical 作战轨」之间断裂的业务读口径收敛到 canonical 单一事实源，为 Phase 33（分析三域）/34（定价）/35（Selection 评分）提供 canonical 数据基座。**本 Phase 只做「桥接 + 读收敛 + canonical 写权威建立」，不做数据迁移下线。**

Non-goals（明确排除）：不删除任何 legacy 表/页面；不做 legacy→canonical 批量数据迁移（bulk rewrite）；不改变 v1.1.0；不动生产；不实现分析/定价/选型的业务深度（属 Phase 33-35）。

---

## 1. Canonical Ownership（写权威归属）

| 业务域 | Canonical Owner（future write authority） | Legacy（read compatibility） | 说明 |
|---|---|---|---|
| 项目壳 | `BizProject` | `Project`（read-only） | 项目身份/归属 |
| 招标 | `Tender`(+TenderDocument/Section/Requirement) | `BidDocument`（read-only） | 招标文件输入 |
| 评分 | `ScoreCard`+`BizScoreItem` | `ScoreItem`（read-only） | 评分标准拆解 |
| 方案 | `Solution` 体系 | `SchemeModule`（read-only） | 方案编制 |
| 策略 | `TenderStrategy` 体系 | （legacy 无独立策略表，StrategyCenter 读 ScoreItem） | — |
| 结果 | `SubmissionEvidence` | `BidResult`（read-only） | 投标结果 |
| 报价/成本 | `ProductQuoteSnapshot`（Phase 34 升 QuoteVersion） | `CostQuote`（read-only） | 报价台账 |
| 执行/快照 | BidDecision/BidDocumentArtifact/SubmissionSnapshot（已 canonical，V1.1） | — | 已 canonical |
| **产品主数据** | **新建 canonical `Product` 域（A2 决策）** | `Product`/`ProductSpec`（read-only） | canonical 缺位，需新建 |
| **投标任务** | **新建 canonical 投标任务域** | `BidTask`（read-only） | canonical 缺位 |
| **问询** | **新建 canonical 问询域** | `Inquiry`（read-only） | canonical 缺位 |
| 身份 | User(HTTP 会话)+TenantUser(RBAC)，身份桥已 SEALED | — | 不收敛（非业务实体） |

**写权威原则**：每个业务域在任一时刻只有一个 write authority。canonical 建立后，对应 legacy 实体仅 read compatibility，不再有新写入路径（旧写端点保留但前端导航不再指向；后端在 cutover 后挂 deprecation 拦截）。**NO dual-write**：任何一行数据只由 canonical 或 legacy 之一写入，绝不双写。

---

## 2. Bridge Data Model（桥接数据模型，append-only，NO guessed mapping）

新增**显式映射桥表**承载 legacy↔canonical 行级关联（不猜、不靠 ID 相等、不批量改写）。所有桥表均带 `tenant_id FK→tenants.id` + 审计列 + append-only，migration 为 Alembic append-only。

### 2.1 `canonical_entity_links`（统一显式桥表，推荐）

| 列 | 类型 | 说明 |
|---|---|---|
| id | Integer PK | |
| tenant_id | Integer FK→tenants.id NOT NULL | 租户隔离 |
| legacy_type | String NOT NULL | 'project'/'score_item'/'product'/'scheme_module'/'bid_result'/... |
| legacy_id | Integer NOT NULL | legacy 行主键（仅引用，非 FK 以保留 legacy 只读可拆） |
| canonical_type | String NOT NULL | 'biz_project'/'tender'/'score_card'/'solution'/'submission_evidence'/'product'/... |
| canonical_id | Integer NOT NULL | canonical 行主键 |
| link_source | String NOT NULL | 'manual'/'migration'/'derived'（**禁止 'guessed'**） |
| created_by | String NOT NULL | 服务端身份 |
| created_at | String | |

约束：`UNIQUE(legacy_type, legacy_id, canonical_type)`（一个 legacy 行对一类 canonical 仅一条权威链）+ `INDEX(tenant_id, canonical_type, canonical_id)`。
**映射键 = 此桥表显式行**，由「人工确认（manual）/受控迁移（migration）/规则派生（derived，规则须可解释且写入派生依据）」产生，**绝不靠 ID 相等或名称模糊匹配（NO guessed mapping）**。

### 2.2 域专属桥（如需更强约束）
- `Project`：`canonical_entity_links` 记 `legacy project → canonical biz_project` 与 `legacy project → canonical tender`（1 legacy Project 可拆 1 BizProject + 1 主 Tender；**不建 third aggregate**，Tender 即招标事实）。
- `ScoreItem`：legacy score_item → canonical biz_score_item（经 requirement 桥，见 Phase 33）。
- 其余域随 Phase 33-35 各自 SPEC 细化（本 Phase 只建桥表骨架 + 项目/招标/结果三域的桥接，其余域仅规划不建桥）。

---

## 3. Read Compatibility（读兼容）

- **legacy 读守卫保持不变**（`legacy_tenant_access.py` with_loader_criteria + fail-closed）。
- **新增 canonical 统一读聚合**：dashboard/首页/分析改读 canonical（BizProject/Tender/ScoreCard/Solution/SubmissionEvidence），经 `canonical_entity_links` 把尚未 cutover 的 legacy 行**读投影**进 canonical 视图（read-time join，不写）。
- **过渡原则**：legacy 页（ProjectCenter/ScoreCenter/SchemeCenter/ResultsCenter/CostCenter/AnalysisCenter/SourcingCenter/SelectionCenter/InquiryCenter）保持可用、数据不变（read compatibility）；canonical 页（BidProjectCenter/TenderCenter/ScoringWorkspace/SolutionWorkspace）为新的读权威。
- **读收敛优先级**：先「项目/招标/结果」三域读收敛（dashboard/首页/结果统计），再随 Phase 33-35 收敛评分/方案/产品。

---

## 4. Write Cutover（写切换）

- **分域、显式、可回退**。每个域一个 cutover 开关（配置驱动，`packages/config` 或 feature flag 表），默认 OFF（legacy 写权威），cutover 后 ON（canonical 写权威）。
- **切写顺序**：① 项目/招标（BizProject/Tender 已是 canonical，仅需关 legacy Project 写）→ ② 结果（SubmissionEvidence 已 canonical）→ ③ 产品主数据（新建 canonical Product 域后）→ ④ 任务/问询（新建域后）。评分/方案/成本随 Phase 33-35。
- **legacy 写端点处理**：cutover ON 后，对应 legacy 写端点（`crud.py` entity=project/result/product/...）返回 `410 Gone` + 指向 canonical 端点（read 端点保持 200）。**不删端点**（保留回退）。
- **新建 canonical 域**：Product/投标任务/问询 三个 canonical 缺位域，各自新建表 + 写端点（A2 决策），建立后才切写。

---

## 5. Navigation Cutover（导航切换，P1 决策）

- 侧边栏分「投标作战域（canonical）」与「投标业务（legacy）」两组**保持可见**（P1 决策：不立即隐藏）。
- 每个完成 write+read cutover 的域，其 legacy 侧边栏入口加「已迁移至 canonical」徽标/跳转提示，引导用户到 canonical 页；**不删导航**。
- `App.jsx:45` 项目驾驶舱写死 `/project/1`、badge `'12'`/`'3'` 等静态项随首页补全（Phase 31 P0）一并改真实数据。
- ExternalDispatchCenter 孤儿页补侧边栏入口（属 Phase 37，本 Phase 仅记录）。

---

## 6. Rollback（回退）

- 桥表 `canonical_entity_links` 为 append-only，删除桥行即解除映射（不影响 legacy/canonical 本体）。
- feature flag cutover 开关可逐域回退（ON→OFF 恢复 legacy 写权威）。
- 无 table deletion、无 bulk rewrite → **任何时刻可无损回退到 legacy 单轨读**。
- migration 为 Alembic append-only，`downgrade()` 仅 drop 新增桥表/列，不触碰既有表。

---

## 7. Migration Strategy（迁移策略）

- **本 Phase 仅建桥表骨架 + 必要的 canonical 缺位列**（append-only Alembic migration），**不做行级数据迁移**。
- **NO bulk data rewrite**：不批量把 legacy 行复制进 canonical。
- 桥行（`canonical_entity_links`）的初始填充仅限：① 人工确认（用户在 UI 显式关联）；② 规则派生（规则写入派生依据 `link_source='derived'` + 依据 detail，可解释）；③ 后续受控迁移 Phase（另立）。**本 Phase 不自动批量建桥行**（NO guessed mapping）。
- migration 幂等（inspect 守卫，对齐 `104c001`/`132001` 既有范式）。

---

## 8. Tenant Boundary（租户边界）

- 桥表/canonical 新域均带 `tenant_id FK→tenants.id NOT NULL` + 索引。
- canonical 读走 canonical tenant 解析（`resolve_tenant_for_user` fail-closed，`legacy_tenant_http.py:22-42`）；legacy 读走 legacy 守卫。桥读聚合须**同时满足两侧租户**（legacy 行 tenant == canonical 行 tenant == 当前租户），跨租户桥行在建桥时校验拒绝。
- 建桥行（manual/derived）服务端校验 legacy 与 canonical 行 tenant 一致，不一致拒绝（fail-closed）。

---

## 9. RBAC

- 新建 canonical 域写端点 + 建桥端点：登录 + tenant 成员 + 对应权限点。
- **新增权限点**（SPEC 建议，Phase 40 统一收口 assert）：`bridge.manage`（建/解桥）、`product.write`（canonical 产品域）、`task.write`、`inquiry.write`。
- 建桥（manual）属敏感写，挂 `require_principal`（身份桥）+ 权限点 + 服务端身份（created_by 不取请求体）。
- legacy 写端点 410 拦截不受 RBAC 变更影响（保持现状登录+manager）。

---

## 10. Audit

- 建桥/解桥/写切over 全部写 `AuditLog`（`models.py:1348`，entity_type='canonical_entity_link'/feature_flag，action='link'/'unlink'/'cutover'）。
- 本 Phase 顺带把「建桥」这一新写路径接入 `record_audit`（`observability.py:188`）——作为 AuditLog 横切收口（Phase 40）的先导示范。
- 每域 cutover 事件记录操作者/时间/前后状态。

---

## 11. Tests

- 后端：桥表 CRUD + 租户一致校验（跨租户建桥拒绝）+ cutover 开关行为（OFF=legacy 写、ON=canonical 写+legacy 410）+ 读聚合（canonical 视图含 legacy 投影）+ migration 幂等（沿用 `tmp_engine`/StaticPool 隔离范式）。
- 契约：NO dual-write 守卫测试（同一行不会同时被 legacy+canonical 写）；NO ID-equality 守卫（建桥不依赖 ID 相等）。
- 沿用既有测试隔离铁律（内存 SQLite+StaticPool+monkeypatch，局部引擎变量 `tmp_engine`）。

---

## 12. E2E

- 建桥闭环：canonical 页建 BizProject/Tender → 人工关联 legacy Project（桥）→ dashboard/首页 canonical 读收敛可见同一份数据。
- 写切换闭环：cutover ON 后 canonical 创建项目生效、legacy 写端点 410、legacy 页只读可见。
- 回退闭环：cutover OFF 恢复 legacy 写。
- 沿用 per-spec 独立 backend 隔离（`isolated.ts`）；E2E 跑 `frontend/dist`，改前端先 `vite build`。

---

## 13. 实施切片（建议，不跨 TASK）

| Slice | 内容 | 依赖 |
|---|---|---|
| 32.1 | Entity Mapping Matrix（本批，已完成） | — |
| 32.2 | `canonical_entity_links` 桥表 migration（骨架，append-only）+ 桥 CRUD/租户校验/审计 + 测试 | 32.1 |
| 32.3 | 项目/招标读收敛（dashboard/首页读 canonical + legacy 投影）+ 结果口径读收敛 + E2E | 32.2 |
| 32.4 | 项目/招标/结果 write cutover（feature flag + legacy 410）+ 回退 + E2E | 32.3 |
| 32.5 | canonical Product/投标任务/问询 三缺位域 数据模型 + 写端点（A2，仅建模+端点，业务深度在后续 Phase） | 32.2 |

---

## 14. 待 FREEZE 确认点（非阻塞，可在实施中以仓库事实裁决）

1. **Project 1:N 拆分语义**：1 legacy Project ↔ 1 BizProject + 1 主 Tender（推荐，不建 third aggregate），还是允许 1 BizProject + N Tender？推荐前者（一个投标项目对应一份招标文件）。
2. **canonical Product 域**：新建独立 canonical Product 主数据表（推荐，对齐 A2），ProductSpec 挂 canonical Requirement（为 Phase 35 铺路）。
3. **投标任务/问询**：新建轻量 canonical 域（推荐）vs 并入 BizProject 体系？推荐独立轻量表（对齐 A2，便于 Phase 38 时间控制挂 milestone）。

以上 3 点均可由仓库事实支撑推荐，**不构成 ARCHITECTURE DECISION REQUIRED**。若在实施 Slice 32.5 时发现某 legacy 实体（尤其 BidTask/Inquiry/CostQuote）存在仓库事实无法解决的归属冲突，届时再上报。

---

## PHASE 32 SPEC READY

本 SPEC 待你 FREEZE。冻结后按 Slice 32.2 → 32.5 实施（migration 仅在 SPEC 冻结后进行）。
