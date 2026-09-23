# Phase 32 — Canonical Business Domain Convergence SPEC

**STATUS：FROZEN（2026-09-23，含 ARCHITECTURE AMENDMENTS）**

> 依据：`docs/phase-32-entity-mapping-matrix.md`（READ-ONLY inventory）。
> 架构冻结：Legacy = read compatibility；Canonical = single future write authority；
> **NO dual-write；NO guessed mapping；NO ID-equality inference；NO third Project·Tender aggregate。**
> 迁移仅在 SPEC 冻结后实施（本 SPEC 已冻结 → 32.2–32.5 授权实施）。

---

## 0. 冻结修订记录（ARCHITECTURE AMENDMENTS）

| 编号 | 主题 | 裁决 | 规定 |
|---|---|---|---|
| C1 | Project → BizProject/Tender 拆分 | **REJECT automatic 1:1:1** | ① Project→BizProject = **explicit bridge**；② Project→Tender = **explicit bridge only when independently proven**；③ **preserve existing canonical BizProject/Tender cardinality**（`tenders.biz_project_id` 可为 NULL 且允许 1:N，不因桥接改写）；④ **no guessed mapping**；⑤ **no numeric-ID inference**；⑥ **no automatic Tender creation to satisfy bridge**（桥不等于创建实体） |
| C2 | canonical Product 域 | **APPROVED** | 轻量 canonical Product 域（products/product_specs canonical 版）；**matching / scoring / selection intelligence 归 Phase 35**，本 Phase 不实现 |
| C3 | canonical BidTask / Inquiry 域 | **APPROVED** | 轻量 canonical BidTask 与 Inquiry 域；**workflow depth 归 Phase 38/39**，本 Phase 不实现 |
| AM-1 | 桥唯一性 | **AMENDED** | `tenant_id` **参与桥唯一约束**：`UNIQUE(tenant_id, legacy_type, legacy_id, canonical_type)` |
| AM-2 | `link_source='derived'` | **AMENDED** | 必须 deterministic + **server-owned** + **auditable**：派生规则在服务侧注册表中白名单化（规则 ID 写入 `link_source_ref`），禁止客户端传入规则；派生结果可重放复算；建桥写审计 |
| AM-3 | legacy 写切换 | **AMENDED（可逆）** | cutover 后 legacy 写端点返回 **HTTP 409 + error code `LEGACY_WRITE_DISABLED`**（**不是 410**）。409 表达「可恢复的资源状态冲突」，回滚开关即恢复写；端点保留不删 |
| AM-4 | 双导航 | **AMENDED（过渡性）** | 双导航（canonical 组 + legacy 组）为**过渡态**；当某域 canonical 读覆盖 + 写切换完成后，**legacy 导航从普通用户隐藏**（不删页面、不删表、不删路由），管理员可见用于回退与对照 |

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
| **产品主数据** | **新建 canonical `CanonicalProduct`（C2 APPROVED）** | `Product`/`ProductSpec`（read-only） | 匹配/评分/选型智能**不在本 Phase**（Phase 35） |
| **投标任务** | **新建 canonical `CanonicalBidTask`（C3 APPROVED）** | `BidTask`（read-only） | 工作流深度**不在本 Phase**（Phase 38/39） |
| **问询** | **新建 canonical `CanonicalInquiry`（C3 APPROVED）** | `Inquiry`（read-only） | 工作流深度**不在本 Phase**（Phase 38/39） |
| 身份 | User(HTTP 会话)+TenantUser(RBAC)，身份桥已 SEALED | — | 不收敛（非业务实体） |

**写权威原则**：每个业务域在任一时刻只有一个 write authority。canonical 建立后，legacy 实体仅 read compatibility。**NO dual-write**：任何一行数据只由 canonical 或 legacy 之一写入，绝不双写。

**C1 裁决落地（Project 语义）**：
- `canonical_entity_links(legacy_type='project', canonical_type='biz_project')` = 项目身份桥，**必须显式建立**。
- `canonical_entity_links(legacy_type='project', canonical_type='tender')` **仅在 Tender 存在且被独立证明与该 legacy Project 对应时才建立**；不能被孤证推导、**不得为实现桥而自动创建 Tender**。
- canonical 侧 `BizProject`↔`Tender` 的既有基数（1:N，`biz_project_id` nullable）**原样保留**，本 Phase 不引入第三聚合、不改写 canonical 基数语义。

---

## 2. Bridge Data Model（桥接数据模型，append-only，NO guessed mapping）

### 2.1 `canonical_entity_links`（统一显式桥表）

| 列 | 类型 | 说明 |
|---|---|---|
| id | Integer PK | |
| tenant_id | Integer FK→tenants.id NOT NULL | 租户隔离；**参与唯一约束（AM-1）** |
| legacy_type | String NOT NULL | 'project'/'score_item'/'product'/'scheme_module'/'bid_result'/... |
| legacy_id | Integer NOT NULL | legacy 行主键（仅引用，非 FK 以保留 legacy 只读可拆） |
| canonical_type | String NOT NULL | 'biz_project'/'tender'/'score_card'/'solution'/'submission_evidence'/'product'/... |
| canonical_id | Integer NOT NULL | canonical 行主键 |
| link_source | String NOT NULL | `'proven'` / `'derived'` / `'manual'`（**禁止 'guessed'**；其余取值一律拒绝） |
| link_source_ref | String | **AM-2**：derived 时必须为服务侧注册规则 ID；manual 时为人工登记凭据号；proven 时为独立证据引用 |
| evidence | Text | 建立依据（为什么成立），derived 必填且可复算 |
| created_by | String NOT NULL | **服务端身份**（绝不取请求体） |
| created_at | String NOT NULL | |

约束（含修订）：
- **`UNIQUE(tenant_id, legacy_type, legacy_id, canonical_type)`（AM-1）**：同一租户下一个 legacy 行对一类 canonical 仅一条权威链 → duplicate conflicting link 由数据库与服务端双重拒绝。
- `INDEX(tenant_id, canonical_type, canonical_id)` 支持 canonical→legacy 反查。
- `CheckConstraint("link_source IN ('proven','derived','manual')")` + `CheckConstraint("link_source <> 'derived' OR (link_source_ref IS NOT NULL AND evidence IS NOT NULL)")`：derived 必须带规则 ID 与证据。

**映射键 = 此桥表显式行**，绝不靠 ID 相等或名称模糊匹配（NO guessed mapping）。

### 2.2 映射创建政策（每次历史映射前必过此判定）

| 判定 | 含义 | 允许动作 |
|---|---|---|
| **PROVEN** | 存在独立、可举证的对应关系证据（如 canonical 行明确记载来源 legacy 标识） | 建 `link_source='proven'` 显式桥 |
| **DETERMINISTIC** | 可由服务端注册的可复算规则从一侧唯一推出另一侧 | 建 `link_source='derived'` 桥 + 规则 ID + 证据 |
| **MANUAL** | 由人工/管理员显式确认建立 | 建 `link_source='manual'` 桥（须 `bridge.manage` + principal） |
| **UNKNOWN** | 无以上三者 | **保持 UNRESOLVED**：不建桥、不猜测、不自动迁移 |

**Never create a mapping merely to reduce the UNRESOLVED count.** 本 Phase 结束时 UNRESOLVED 行数如实上报，GUESSED LINKS = 0。

### 2.3 派生规则（AM-2）
- 规则在服务侧白名单注册表（`backend/canonical_bridge.py: DERIVED_RULES`）声明，键为规则 ID。
- 规则必须 deterministic：相同输入 → 相同输出；相同 corpus 重跑产生同一组桥行（幂等可复算）。
- 规则由服务端拥有、客户端不可传入、不可覆盖；执行的规则 ID、入参摘要、结果摘要写入 `link_source_ref`/`evidence` 并落 `AuditLog`。

---

## 3. Read Compatibility（读兼容）

- **legacy 读守卫保持不变**（`legacy_tenant_access.py` with_loader_criteria + fail-closed）。
- **canonical 统一读聚合**：经 `canonical_entity_links` 把已建立显式桥的 legacy 行**读投影**进 canonical 视图（read-time join，不写）。
- **未建桥的行不投影**：UNKNOWN 行不会出现在 canonical 视图中（如实缺失，不用猜测填充）。
- **读收敛优先级**：① 项目/招标（Project→BizProject/Tender 桥）→ ② 结果（Project→SubmissionEvidence 经 Tender/Evidence）→ ③ Phase 33-35 评分/方案/产品。

---

## 4. Write Cutover（写切换，**AM-3 可逆**）

- **分域、显式、可回退**。每域一个 cutover 开关（服务端配置 + DB 持久化），默认 OFF。
- **切写顺序**：① 项目/招标 → ② 结果 → ③ canonical Product → ④ BidTask/Inquiry。
- **legacy 写端点处理**：cutover ON 后对应 legacy 写端点返回 **HTTP 409 + body `{"detail": ..., "error_code": "LEGACY_WRITE_DISABLED"}`**（**非 410**），指向 canonical 端点；read 端点保持 200。
- **不删端点**（端点保留 = 回退通道），仅做写拦截。
- **回滚**：开关 OFF 立即恢复 legacy 写权威，无需 migration、无需数据修复（无双写即无脏数据）。

---

## 5. Navigation Cutover（导航切换，**AM-4 过渡性**）

- 阶段 A（本 Phase 实施期）：canonical 组与 legacy 组**双显**，legacy 入口带「canonical 覆盖进行中」标记。
- 阶段 B（某域 canonical 读覆盖 + 写切换完成后）：该域 legacy 侧边栏入口**对普通用户隐藏**（配置驱动 `legacyNavHiddenForDomain`），**保留页面、保留路由、保留表**；管理员/回退场景可通过开关恢复显示。
- 禁止「删除 legacy 页面/路由/表」作为收敛手段（DOT 硬红线：NO navigation deletion / NO table deletion）。

---

## 6. Rollback（回退）

- 桥表 append-only；删除桥行即解除映射（不影响本体）。撤销仅追加 `link_source` 撤销事件/新行，历史保留。
- feature flag cutover 逐域可回退（ON→OFF）。
- legacy 写返回 409（可逆语义），回滚后同一端点立即可写。
- 无 table deletion、无 bulk rewrite → 任何时刻可无损回退到 legacy 单轨。
- migration Alembic append-only，`downgrade()` 仅 drop 新增表，不触碰既有表。

---

## 7. Migration Strategy（迁移策略）

- **仅建桥表与新 canonical 轻量域表**（append-only Alembic，REV 链 132001 → 133001/133002）。
- **NO bulk data rewrite**：不批量把 legacy 行复制进 canonical。
- 桥行初始填充仅通过 2.2 的四判定；**本 Phase 不自动批量建桥行**。
- migration 幂等（inspect 守卫，对齐 `104c001`/`132001` 范式），SQLite `batch_alter_table` / PG 原生双分支。
- **DESTRUCTIVE CLEANUP = NOT PERFORMED**：不删表、不删列、不 drop legacy 数据。

---

## 8. Tenant Boundary（租户边界）

- 桥表与 canonical 新域均带 `tenant_id FK→tenants.id NOT NULL` + 索引。
- 建桥时服务端强制：**legacy 行 tenant == canonical 行 tenant == 当前会话租户**，任一不等则拒绝（cross-tenant bridge DENY）。
- 租户身份一律取自服务端会话（`X-Tenant-ID` 仅为**选择项**，必须落在该用户实际成员租户内）；请求体中的 tenant_id 不作为身份证明 → forged tenant DENY。
- 桥查询全部按会话租户过滤（fail closed）。

---

## 9. RBAC

- 新增权限点：`bridge.manage`（建/解桥）、`product.write`、`task.write`、`inquiry.write`（本 Phase 全部真实 assert，非纸面）。
- 建桥/解桥须：`bridge.manage` + **`require_principal`**（身份桥解析出的 TenantUser principal）+ 服务端agged identity；缺任一 → DENY。
- canonical 写端点：对应域 write 权限点 + 租户成员 + principal。
- legacy 写 409 拦截发生在 RBAC 通过之后（顺序：租户 → principal → 权限点 → cutover 拦截）。

---

## 10. Audit

- 建桥 / 解桥 / cutover / 回滚全部写 `AuditLog`（entity_type='canonical_entity_link' / 'canonical_cutover'，action='link'/'unlink'/'cutover'/'rollback'）。
- derived 桥记录规则 ID、入参摘要、结果摘要（可复算取证）。
- 操作者一律服务端身份，`created_by` 不取请求体。

---

## 11. Tests（含强制安全矩阵）

必须包含并通过以下 10 项：

| # | 场景 | 期望 |
|---|---|---|
| 1 | cross-tenant bridge | **DENY** |
| 2 | forged tenant | **DENY** |
| 3 | ID-equality inference | **DENY** |
| 4 | duplicate conflicting link | **DENY** |
| 5 | guessed/unsupported source | **DENY** |
| 6 | unauthorized bridge.manage | **DENY** |
| 7 | canonical write | **PASS** |
| 8 | legacy write after cutover | **409 LEGACY_WRITE_DISABLED** |
| 9 | flag rollback | **PASS** |
| 10 | no dual-write | **PASS** |

其余：桥 CRUD、读投影（已桥/未桥）、migration 幂等、tenant 一致性，沿用既有隔离铁律（内存 SQLite + StaticPool + monkeypatch，局部引擎变量必须叫 `tmp_engine`）。

---

## 12. E2E

- 建桥闭环：canonical 侧建 BizProject/Tender → 人工关联 legacy Project → canonical 读视图可见同一份数据。
- 写切换闭环：cutover ON 后 canonical 写生效、legacy 写 409、legacy 页只读可见。
- 回滚闭环：cutover OFF 恢复 legacy 写。
- 沿用 per-spec 独立 backend 隔离（`isolated.ts`）；E2E 跑 `frontend/dist`，改前端须先 `vite build`。

---

## 13. 实施切片

| Slice | 内容 | 状态 |
|---|---|---|
| 32.1 | Entity Mapping Matrix（READ-ONLY） | DONE |
| 32.2 | `canonical_entity_links` migration（133001）+ 桥 CRUD/租户校验/审计 + 安全矩阵 | 授权实施 |
| 32.3 | Project→BizProject/Tender 读收敛（含 UNKNOWN 不投影）+ 结果口径 | 授权实施 |
| 32.4 | write cutover feature flag + legacy 写 409 + 回滚 + 导航隐藏开关 | 授权实施 |
| 32.5 | 轻量 canonical Product / BidTask / Inquiry 域（C2/C3） | 授权实施 |

**停止条件**（仅以下情形中止并上报）：某历史实体出现真实语义归属冲突且无法安全保持 UNRESOLVED；或发生其他既有停止条件（生产/云变更需求、v1.1.0 被触碰）。普通工程缺陷自主修复，32.2–32.5 之间不为例行实现寻求批准。

---

## 14. 非目标（Non-goals）

不删除任何 legacy 表/页面/路由；不做 legacy→canonical 批量数据迁移；不实现 Phase 33（分析三域）/34（定价）/35（匹配评分选型）/38/39（任务问询工作流深度）的业务深度；不修改 v1.1.0；不动生产/云/镜像/secrets/DNS。

---

## PHASE 32 SPEC FROZEN WITH ARCHITECTURE AMENDMENTS

依据：C1 REJECT / C2 APPROVED / C3 APPROVED / AM-1~AM-4。
迁移与实施自 Slice 32.2 起授权；v1.1.0 与生产环境不触碰。
