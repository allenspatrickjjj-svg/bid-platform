# WAVE2 数据模型文档 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-DATA-001
> **配套文档**：WAVE2-PRD.md → WAVE2-ARCHITECTURE.md → **本文** → WAVE2-API-DESIGN.md / WAVE2-AI-GATEWAY-MCP-DESIGN.md / WAVE2-DEVELOPMENT-ROADMAP.md
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`
> **文档性质**：DESIGN ONLY。禁 implementation / migration / commit / push / tag / deployment。唯一允许写入：`docs/wave2/`。

---

## 0. 铁律（前置）

| # | 铁律 | 数据模型落点 |
|---|------|--------------|
| R1 | TENANT ISOLATION = ABSOLUTE | 全部业务实体 tenant_id 非空 + 索引 |
| R2 | RBAC FAIL-CLOSED | 权限经 TenantUser 主键；桥不授权 |
| R3 | CANONICAL AUTHORITY = SINGLE | canonical_entity_links 显式映射；禁 guessed / 禁 ID 相等推断 / 禁双写 |
| R4 | AI GATEWAY ABSTRACTION | AI 实体（AIJob/AITaskPackage/AITrace）不直接依赖 provider 配置 |
| R5 | MCP BOUNDARY | 外部执行数据（ExternalDispatch/Attempt）仅平台权威 |
| R6 | HUMAN GATE | AgentConfirmation 状态表；Recommendation ≠ Final |
| R7 | NO FAKE SUCCESS | 溯源字段（evidence / submission_digest / idempotency_key）必备 |
| R8 | SECRETS = HOST ENV ONLY | 数据模型禁存明文密钥（仅 api_key_ref 引用名） |
| R9 | AUTHORIZATION BEFORE ACTION | 新表 / 迁移须报批 |
| R10 | WRITE SCOPE = docs/wave2/ ONLY | 本文纯设计 |

---

## 1. 数据建模原则

1. **单文件模型**：WAVE1 全部实体在 `backend/models.py`（60+ 实体），WAVE2 保持该形态，禁拆包重构。
2. **Append-Only 演进**：审计 / 事件 / 绑定类表只增不改不删（IdentityBindingEvent 范式：撤销 = 新增 revoke 事件）。
3. **软失效优先**：映射撤销用 `voided_at`/`voided_by`，行永不删除。
4. **显式映射**：legacy ↔ canonical 只经 `canonical_entity_links`，禁按名猜 / 禁 ID 相等推断 / 禁双写。
5. **幂等键**：外部执行类表必带 `idempotency_key`（重试安全）。
6. **证据字段**：derived 链接必须 `evidence` 可复算；外部提交必须 `submission_digest`。
7. **服务端身份**：`created_by` 等服务端身份字段绝不取请求体。

---

## 2. 现有实体清单（按域分组 — WAVE1 实测）

### 2.1 身份与租户平面（Identity & Tenancy）

| 实体 | 表名 | 关键字段 / 约束 | WAVE2 动作 |
|------|------|----------------|-----------|
| User | users | username unique；password_hash（pbkdf2）；must_change_password | 不变 |
| LegacyUserMembership | legacy_user_memberships | UNIQUE(user_id,tenant_id)；UNIQUE(tenant_user_id)；复合 FK (tenant_user_id,tenant_id)→tenant_users；CHECK role_code='member'（桥不授权） | 不变；补幂等测试 |
| IdentityBindingEvent | identity_binding_events | append-only；CHECK action IN ('bind','revoke')；无 tenant_user_id FK（审计存活） | 不变 |
| Tenant | tenants | 租户根 | 不变 |
| TenantUser | tenant_users | RBAC 主体 | 不变 |
| Membership | memberships | 租户用户归属 | 不变 |
| Role / Permission / RolePermission | roles / permissions / role_permissions | RBAC 三元 | 不变 |
| SystemRoleAssignment | system_role_assignments | 系统级角色 | 不变 |
| SessionToken | session_tokens | HTTP 会话 | 不变 |

**身份桥最高风险（永久）**：`permissions_of_user` 按 TenantUser 主键查，传 legacy `User.id` 会数字碰撞越权 → 桥必须显式，禁按名猜 / 禁等同 / 禁静默建 Membership。

### 2.2 治理平面（Governance）

| 实体 | 表名 | 说明 | WAVE2 动作 |
|------|------|------|-----------|
| TenantGovernanceGrant | tenant_governance_grants | 租户治理授权 | 不变 |
| GovernanceEvent | governance_events | 治理事件 | 覆盖配置变更 / 能力启用 |
| AuditLog | audit_logs | 审计日志 | 补 AI 调用 / 外部 attempt / 人工确认 |

### 2.3 Canonical 业务域（Canonical Authority）

| 实体 | 表名 | 说明 |
|------|------|------|
| BizProject | biz_projects | canonical 项目权威 |
| Tender / TenderDocument / TenderSection | tenders / tender_documents / tender_sections | 招标权威 |
| Requirement | requirements | 需求条目 |
| ScoreCard / BizScoreItem / Evidence | score_cards / biz_score_items / evidences | 评分权威 |
| TenderStrategy / TenderStrategyVersion | tender_strategies / tender_strategy_versions | 策略权威（版本化） |
| Opportunity / Risk / Strength / Weakness | opportunities / risks / strengths / weaknesses | SWOT |
| Enterprise / EnterpriseCapability | enterprises / enterprise_capabilities | 企业与能力 |
| ProjectMember | project_members | 项目成员 |

### 2.4 方案与评审域（Solution & Review）

| 实体 | 表名 | 说明 |
|------|------|------|
| Solution / SolutionChapter / SolutionSection / SolutionContent / SolutionVersion | solutions / ... | 方案树 + 版本 |
| SolutionRequirementMapping | solution_requirement_mappings | 方案↔需求映射 |
| ReviewResult / ReviewIssue | review_results / review_issues | 评审 |
| ScoreSimulation | score_simulations | 评分仿真（模拟分 ≠ 最终分） |
| ResultReview | result_reviews | 结果复核 |

### 2.5 AI 域（AI Runtime Data）

| 实体 | 表名 | 关键字段 | 说明 |
|------|------|----------|------|
| AIJob | ai_jobs | tenant_id + idempotency_key（部分唯一索引 uq_ai_jobs_tenant_idempotency_key WHERE idempotency_key IS NOT NULL） | AI 任务 |
| AITaskPackage | ai_task_packages | task_id（ExternalDispatch 引用） | 任务包 |
| AITrace | ai_traces | 调用留痕（禁 prompt/Secret） | 追踪 |
| AgentConfirmation / AgentConfirmationEvent | agent_confirmations / agent_confirmation_events | 写工具可信人工确认（Phase 9.4） | Human gate 凭据 |

### 2.6 组装与提交域（Assembly & Submission）

| 实体 | 表名 | 说明 |
|------|------|------|
| BidDocumentArtifact | bid_document_artifacts | 最终文档工件（封版） |
| BidDecision | bid_decisions | 投标决策 |
| SubmissionEvidence | submission_evidences | 提交证据 |
| SubmissionSnapshot | submission_snapshots | 提交快照 |
| ProductQuoteSnapshot | product_quote_snapshots | 产品报价快照 |

### 2.7 外部执行域（External Execution — RG-03 核心）

| 实体 | 表名 | 关键字段（实测） | 说明 |
|------|------|------------------|------|
| ExternalDispatch | external_dispatches | tenant_id, task_id→ai_task_packages.task_id, status(READY...), requested_by, created_at | 派发单 |
| ExternalExecutionAttempt | external_execution_attempts | dispatch_id, attempt_no, status, executor, lease_expires_at, heartbeat_at, **idempotency_key(非空)**, submission_digest, failure, created_at/updated_at | 执行尝试（lease + 心跳 + 摘要 + 失败原因） |

### 2.8 Canonical 收敛域（Convergence）

| 实体 | 表名 | 关键约束（实测） | 说明 |
|------|------|------------------|------|
| CanonicalEntityLink | canonical_entity_links | UNIQUE(tenant_id,legacy_type,legacy_id,canonical_type)；CHECK link_source IN ('proven','derived','manual')；derived 必填 evidence+ref；voided_at/voided_by 软失效 | legacy↔canonical 唯一显式映射 |
| CanonicalCutoverFlag | canonical_cutover_flags | 租户×域写切换；ON 时 legacy 写 409 | 可逆切换 |
| CanonicalProduct / CanonicalProductSpec / CanonicalBidTask / CanonicalInquiry | canonical_* | 轻量 canonical 域 | 主数据 + 状态 |

### 2.9 分析域（Analysis — Phase 33）

| 实体 | 表名 | 说明 |
|------|------|------|
| TenderAnalysis / TenderAnalysisVersion | tender_analyses / tender_analysis_versions | 分析权威 + 版本 |
| AnalysisItem / AnalysisEvidence / AnalysisItemScoreLink | analysis_items / analysis_evidences / analysis_item_score_links | 分析条目 / 证据 / 评分关联 |

### 2.10 知识域（Knowledge — RAG）

| 实体 | 表名 | 说明 |
|------|------|------|
| KnowledgeBase / KnowledgeDocument / KnowledgeChunk | knowledge_bases / knowledge_documents / knowledge_chunks | 知识库 + 文档 + 分块（租户隔离） |

### 2.11 Legacy 投影域（Legacy — 只读）

| 实体 | 表名 | 说明 |
|------|------|------|
| Project / ScoreItem / Product / ProductSpec / BidTask / Inquiry / SchemeModule / CostQuote / BidResult / BidDocument / ResourceOwnership | legacy 表 | 只读投影，禁双写 |

---

## 3. WAVE2 数据模型设计（新增 / 演进候选）

> **默认原则（P5）**：WAVE2 默认不新增表。以下为候选设计，须 Controller 逐项裁决；如批准，一律 append-only 迁移 + 报批。

### 3.1 候选 C-1：外部执行器注册（ExternalExecutor）— PENDING 裁决

| 字段 | 类型 | 说明 |
|------|------|------|
| id | Integer PK | |
| tenant_id | Integer FK | 租户隔离 |
| executor_key | String | 执行器唯一键（如 workbuddy-desktop:host） |
| display_name | String | 显示名 |
| auth_fingerprint | String | 凭证指纹（禁存明文凭证） |
| tool_scope | Text/JSON | 允许的工具白名单 |
| lease_ttl_seconds | Integer | 租约 TTL |
| status | String | ACTIVE / SUSPENDED / REVOKED |
| created_at / updated_at | String | |

**裁决点**：是否新增表 vs 复用 `ExternalDispatch.requested_by` + 配置化注册。**默认推荐：先用配置化注册（get_executor_contract 契约即注册），不新增表**；真实验收证据不足再报批。

### 3.2 候选 C-2：知识溯源字段追加 — PENDING 裁决

在 `KnowledgeDocument` / `KnowledgeChunk` 追加（append-only，可空，不破坏旧读）：
- `source_tender_id`（来源投标）
- `source_solution_id`（来源方案）
- `source_attempt_id`（来源外部 attempt → ExternalExecutionAttempt.id）
- `source_type`（'retrospective' / 'external_attempt' / 'manual'）
- `deposit_actor`（服务端身份）

**默认推荐：批准**（飞轮闭环的溯源是 C 域验收硬需求；纯追加字段，低风险）。

### 3.3 候选 C-3：AI 调用审计补强 — PENDING 裁决

在 `AITrace` 补（或经 metrics 维度，不增列）：
- `provider_id` / `model_id` / `capability`（provider 维度可观测，ADR-W2-008）
- `channel`（'starsea' / 'volcark'）
- `outcome`（'success' / 'fail_closed' / 'degraded'）

**默认推荐：优先经 ai_metrics 维度实现，不增 AITrace 列**；如指标存储不足再报批追加。

### 3.4 候选 C-4：Canonical 链接的 attempt 溯源 — PENDING 裁决

不新增表；经 `CanonicalEntityLink.link_source_ref` 引用 attempt（已有 manual/proven 凭据字段复用）。

**默认推荐：复用现有字段，不新增**。

---

## 4. 实体关系（关键链路）

### 4.1 身份链（RBAC 权威）
```
User ──1:1(UNIQUE tenant_user_id)──▶ LegacyUserMembership ──复合FK──▶ TenantUser
                                                              │
                                                              ▼
                                              Membership ──▶ Role ──▶ RolePermission ──▶ Permission
IdentityBindingEvent（append-only 审计，绑定/撤销全历史）
```
- 桥只证身份不授权；授权必经 `has_permission(db, tenant_id, tenant_user_id, code)`。

### 4.2 canonical 业务链
```
BizProject ──1:N──▶ Tender ──1:N──▶ TenderSection ──1:N──▶ Requirement
    │                  │
    │                  ▼
    │           ScoreCard ──1:N──▶ BizScoreItem
    │                  │
    │                  ▼
    │           TenderStrategy ──1:N──▶ TenderStrategyVersion
    │
    ▼
Solution ──1:N──▶ SolutionChapter ──1:N──▶ SolutionSection ──1:N──▶ SolutionContent
    │
    ▼
SolutionVersion ──▶ ReviewResult ──▶ ReviewIssue
BidProject ──▶ ScoreSimulation / ResultReview
BizProject ──▶ BidDecision ──▶ SubmissionEvidence / SubmissionSnapshot
BizProject ──▶ BidDocumentArtifact（final）
```

### 4.3 AI / 外部执行链（RG-03）
```
AITaskPackage ──1:N──▶ ExternalDispatch ──1:N──▶ ExternalExecutionAttempt
                                              │（accepted）
                                              ▼
                                    KnowledgeDocument / KnowledgeChunk（带 source_attempt_id）
AIJob ──▶ AITrace（调用留痕）
AgentConfirmation ──▶ AgentConfirmationEvent（human gate 凭据）
```

### 4.4 canonical 收敛链
```
legacy Project ──CanonicalEntityLink──▶ BizProject（link_source: proven/derived/manual）
CanonicalCutoverFlag（租户×域，ON=canonical 唯一写权威；legacy 写 409）
```

---

## 5. 租户隔离模型

| 规则 | 说明 |
|------|------|
| T1 | 全部业务实体 `tenant_id` 非空 FK → tenants.id |
| T2 | 查询必须 tenant-scoped（SQLAlchemy 租户 scoped 会话禁 Core 写：`query.update()`/bulk delete 被 `LegacyTenantDenied` 钩子拒绝并映射 404） |
| T3 | 写侧用 `with_for_update()` 行锁 + ORM 对象赋值 |
| T4 | canonical_entity_links 的租户内唯一约束保证「一条 legacy 行对一类 canonical 只有一条权威链」 |
| T5 | 跨租户访问 = 404（不泄露存在性） |

---

## 6. 迁移策略（Append-Only）

| 规则 | 说明 |
|------|------|
| M1 | Alembic 管迁移（V1.0-31 起）；dev SQLite、CI/生产 PG（DATABASE_URL） |
| M2 | 迁移只增不改：新表 / 新列（可空 + server_default）/ 新索引；禁 drop column / 禁破坏性 rename |
| M3 | 幂等守卫：`inspector.get_foreign_keys()` 键为 `constrained_columns`（非 column_names） |
| M4 | 新表必须同时进 models.py + 迁移 + 测试（干净 checkout 可建） |
| M5 | 迁移链必须线性无 orphan（单 head） |
| M6 | 每迁移 pre/post 验证（upgrade / downgrade cycle） |

---

## 7. 数据不变量（WAVE2 验收检查项）

| # | 不变量 | 验证方式 |
|---|--------|----------|
| I1 | 无业务实体缺 tenant_id | 静态扫描 models.py |
| I2 | canonical_entity_links 无 guessed 来源 | CHECK 约束 + 测试 |
| I3 | ExternalExecutionAttempt.idempotency_key 非空 + 唯一 | 约束 + 重试测试 |
| I4 | IdentityBindingEvent 只增不改 | append-only 测试 |
| I5 | AgentConfirmation 存在才允许写工具生效 | human gate E2E |
| I6 | 知识实体全部 tenant-scoped | 跨租户 404 测试 |
| I7 | 无明文密钥列 | 静态扫描（api_key_ref 仅引用名） |
| I8 | legacy 写在 cutover ON 时 409 | cutover 测试 |

---

## 8. 已明确 vs 待定

### 8.1 已明确（CONFIRMED）
- 实体全景（§2 十一域）、身份链 / 业务链 / AI 外部链 / 收敛链关系（§4）。
- 租户隔离五规则（§5）、append-only 迁移六规则（§6）。
- ExternalExecutionAttempt 已含 lease/heartbeat/idempotency/digest/failure（WAVE1 已就绪）。

### 8.2 待定（PENDING）+ 默认推荐
| # | 待定项 | 默认推荐 | 关联 |
|---|--------|----------|------|
| P1 | C-1 外部执行器注册表 | 不新增表；配置化注册先行 | ADR-W2-001 |
| P2 | C-2 知识溯源字段 | 批准追加（append-only 可空列） | 能力域 C |
| P3 | C-3 AI provider 维度 | 经 ai_metrics 维度，不增 AITrace 列 | 能力域 B |
| P4 | C-4 attempt 溯源 | 复用 CanonicalEntityLink.link_source_ref | R3 |
| P5 | WAVE2 新表总量 | 目标 = 0（字段追加优先） | PRD N/D |

---

## 9. HARD STOP

- 本文档不授权建表 / 迁移 / 任何 schema 变更。候选 C-1..C-4 均为 PROPOSED。
- 下一步（批准候选 / 调整不变量 / 开启 R2 数据实施）= Architecture Controller 决策。

**WAVE2_DATA_MODEL_STATUS = DRAFTED（pending Architecture Controller review）**
