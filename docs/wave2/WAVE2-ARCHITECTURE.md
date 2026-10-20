# WAVE2 架构文档 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-ARCH-001
> **配套文档**：WAVE2-PRD.md（需求锚点）→ 本文 → WAVE2-DATA-MODEL.md / WAVE2-API-DESIGN.md / WAVE2-AI-GATEWAY-MCP-DESIGN.md / WAVE2-DEVELOPMENT-ROADMAP.md
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`，branch = `master`
> **文档性质**：DESIGN ONLY。禁 implementation / migration / commit / push / tag / deployment。唯一允许写入：`docs/wave2/`。

---

## 0. 铁律（前置）

| # | 铁律 | 架构落点 |
|---|------|----------|
| R1 | TENANT ISOLATION = ABSOLUTE | 服务端会话推导租户；客户端 tenant_id 仅选择项 |
| R2 | RBAC FAIL-CLOSED | TenantUser 主键权限解析；失败即拒绝 |
| R3 | CANONICAL AUTHORITY = SINGLE | BizProject/Tender/Solution 唯一权威；legacy 只读投影 |
| R4 | AI GATEWAY ABSTRACTION = MANDATORY | 一切 LLM 调用经 DefaultAIGateway；禁直连 / 禁硬编码模型 |
| R5 | MCP BOUNDARY = PRESERVED | 外部智能体仅经 MCP 工具面 |
| R6 | HUMAN GATE = PRESERVED | AI = Recommendation；Final 必须真人 |
| R7 | NO FAKE SUCCESS | 验收以机械证据为准 |
| R8 | SECRETS = HOST ENV ONLY | api_key_ref = env:/vault: |
| R9 | AUTHORIZATION BEFORE ACTION | 每阶段显式授权；禁代替决策 |
| R10 | WRITE SCOPE = docs/wave2/ ONLY | 本任务纯文档 |

---

## 1. 架构目标与原则

### 1.1 WAVE2 架构目标
1. **可验收性（Acceptability）**：让外部智能体集成从「契约就绪」变为「机械证据可验收」——架构必须天然产生可审计痕迹（wire log / attempt 状态机 / audit）。
2. **可配置性（Configurability）**：provider / 路由 / capability 全部配置化（`packages/config/`），代码零硬编码模型。
3. **可信性（Trustworthiness）**：AI 输出永远带 provenance（Recommendation / citation / human gate），禁假权威。
4. **稳定性（Stability）**：WAVE1 已封版栈（AI Gateway / Adapter / MCP transport / canonical V11）零重构，WAVE2 只做配置、验收与外围增强。

### 1.2 设计原则（继承 WAVE1）
- **Business-Agnostic AI Runtime**：AI Gateway 不含业务逻辑、不存会话状态、不读 Secret、不发网络调用（网络仅在 Adapter Transport 内）。
- **Fail-Closed Everywhere**：身份 / 租户 / 权限 / 数据源 / AI capability 解析失败一律拒绝或诚实降级。
- **Single Authority**：每类数据一个权威，其他皆为投影或引用。
- **Append-Only Evolution**：迁移只增不改；实体演进用新版本字段，不破坏旧读。
- **Evidence over Narrative**：每个验收声明必须挂机械证据。

---

## 2. 分层架构总览

### 2.1 逻辑分层（文字图）

```
┌────────────────────────────────────────────────────────────────────┐
│ L7  外部智能体层（External Agents）                                  │
│     WorkBuddy Desktop · Doubao Agent · 第三方 MCP Client             │
│     交互方式：MCP tools/call（经 auth_provider 认证）                  │
├────────────────────────────────────────────────────────────────────┤
│ L6  前端层（Frontend，Vite + React18 + RR6）                          │
│     ~40 页面 · api.js（统一 fetch 边界）· commanderContract.ts        │
│     不持有租户权威；只消费服务端解析后的业务范围                        │
├────────────────────────────────────────────────────────────────────┤
│ L5  API 层（FastAPI Routers，backend/routers/）                       │
│     canonical v11（10 端点，服务端租户+项目解析）                      │
│     business routers（analysis / scorestrategy / pricing / ...）      │
│     external_dispatch（8 端点生命周期）· flywheel（知识）               │
│     auth / rbac / identity_binding / governance / ops / traces        │
├────────────────────────────────────────────────────────────────────┤
│ L4  MCP 工具层（backend/mcp_transport.py + mcp_tools.py）              │
│     initialize → tools/list → tools/call                              │
│     工具 = 数据获取（scope 内）+ submit_result + update_job_status     │
│     auth_provider 可注入；凭证 → 身份解析（fail-closed）                │
├────────────────────────────────────────────────────────────────────┤
│ L3  AI Runtime 层（backend/ai/，Business-Agnostic）                    │
│     DefaultAIGateway → ProviderRegistry / ModelRegistry / Router      │
│     → ProviderAdapterRuntime → Adapter（openai_compat）→ Transport    │
│     SecretResolver（env:）· Model Router（能力→模型，配置驱动）         │
├────────────────────────────────────────────────────────────────────┤
│ L2  领域服务层（Domain Services，backend/ 根扁平模块）                  │
│     tenant 解析 · biz project 解析 · scoring · strategy · assembly ... │
├────────────────────────────────────────────────────────────────────┤
│ L1  数据层（SQLAlchemy，backend/models.py，60+ 实体）                   │
│     dev = SQLite · CI/prod = PostgreSQL（DATABASE_URL）               │
│     Alembic append-only 迁移                                          │
├────────────────────────────────────────────────────────────────────┤
│ L0  配置层（packages/config/，代码零硬编码）                            │
│     providers.json · models.json · routing.json（api_key_ref=env:）   │
└────────────────────────────────────────────────────────────────────┘
```

### 2.2 层间依赖规则
- 依赖方向自上而下（L7→L0），禁止反向与跨层直连：
  - L7 禁直连 L5 内部 API（必须经 L4 MCP）。
  - L6 禁直连 L3 / L0（必须经 L5）。
  - L5 业务路由禁直连 L0 provider 配置（必须经 L3 Gateway）。
  - L3 禁依赖 L2 / L1（business-agnostic）。
  - L2 禁依赖 L4 / L3 之外的一切（经 Gateway 调 AI）。

---

## 3. 组件清单与职责（WAVE2 视角）

### 3.1 后端组件

| 组件 | 路径 | WAVE1 状态 | WAVE2 动作 |
|------|------|-----------|-----------|
| DefaultAIGateway | `backend/ai/gateway.py` | SEALED | 不改码；补验收证据 |
| AI Protocols | `backend/ai/protocols.py` | SEALED | 不改码 |
| ProviderRegistry | `backend/ai/provider_registry.py` | SEALED | 配置驱动启用 starsea/volcark |
| ModelRegistry | `backend/ai/model_registry.py` | SEALED | 配置驱动 |
| Model Router | `backend/ai/router.py` | SEALED | routing.json 能力→模型映射补全 |
| AI Service | `backend/ai/service.py` | SEALED | 不改码 |
| Adapters | `backend/ai/adapters/` | SEALED | 不改码；真实调用验收 |
| MCP Transport | `backend/mcp_transport.py` | 契约就绪 | RG-03 真实客户端验收 |
| MCP Tools | `backend/mcp_tools.py` | 契约就绪 | 验收 + 审计补强 |
| Canonical V11 | `backend/routers/v11.py` | SEALED | 不改码 |
| External Dispatch | `backend/routers/external_dispatch.py` | 契约就绪 | 验收 + 审计补强 |
| Flywheel | `backend/routers/flywheel.py` | 已上线 | 闭环强化（溯源字段） |
| Identity Bridge | `backend/identity_bridge.py` | 已上线 | 幂等 + fail-closed 测试证明 |
| RBAC | `backend/rbac.py` | 已上线 | 不改码；碰撞防护测试 |
| AI Metrics/Observability | `backend/ai_metrics.py` / `ai_observability.py` | 已上线 | 补 provider 维度 |
| Frontend ~40 pages | `frontend/src/pages/` | 已上线 | 诚实空态 + 引用展示 |

### 3.2 配置组件

| 配置 | 路径 | 内容 | WAVE2 动作 |
|------|------|------|-----------|
| providers.json | `packages/config/providers.json` | provider 列表（adapter/base_url/capabilities/api_key_ref） | 启用 starsea（主）+ volcark（备）条目 |
| models.json | `packages/config/models.json` | 模型清单（provider 关系 / 能力 / 状态） | 登记 deepseek-v4-flash 族 + 方舟模型 |
| routing.json | `packages/config/routing.json` | 能力→模型 + 执行模式 | 补 analysis.suggest 等能力路由 |
| schema | `packages/config/schema/` | JSON Schema 校验 | 不变 |

---

## 4. 关键架构决策（ADR-W2 系列）

### ADR-W2-001：WAVE2 不做 AI 栈重构，只做配置与验收
- **背景**：WAVE1 AI Gateway/Adapter 栈已封版且边界规则硬（防 SSRF / Secret 隔离 / adapter 分派）。
- **决策**：WAVE2 禁改 `backend/ai/` 源码；只经 `packages/config/` 启用真实 provider / 模型 / 路由，并以 RG-03 验收。
- **备选**：重构 Gateway 支持 streaming/retry —— **拒绝**（稳定性优先，非目标）。
- **后果**：WAVE2 风险集中在配置正确性与外部环境，不在核心 Runtime。

### ADR-W2-002：外部执行器接入唯一入口 = MCP 工具面
- **决策**：WorkBuddy / Doubao / 第三方只经 `mcp_transport` 的 tools/call 交互；禁开放内部 HTTP API；禁客户端信任租户。
- **后果**：验收面收敛到 MCP wire log；安全边界清晰。

### ADR-W2-003：双通道路由 = 配置级切换，非代码级
- **决策**：starsea 主 / volcark 备的切换经 routing.json + providers.json enabled 标志；业务代码不感知通道。
- **后果**：通道故障切换不改码；验收可分别对两通道出具证据。

### ADR-W2-004：AI 能力启用 = capability 配置化，禁 per-call 绕过
- **决策**：analysis.suggest 等能力从「诚实 fail-closed」转为「configured」的唯一路径 = providers/models/routing 三配置 + Gateway 校验；禁业务代码临时特判。
- **后果**：能力状态可查询、可审计、可回退（配置回滚即 fail-closed 恢复）。

### ADR-W2-005：知识飞轮强化 = 溯源字段追加，禁第二检索权威
- **决策**：WAVE2 知识增强只在既有 RAG 权威上追加溯源（source tender / solution / attempt id）与引用展示；禁新建向量库 / 检索服务。
- **后果**：pgvector 升级列为 PENDING 待裁（PRD P4），默认不升级。

### ADR-W2-006：E2E 身份动态化 = fixture 化，禁测试直指定 user_id
- **决策**：BLOCKER-2 修复经动态身份 fixture（User→IdentityBinding→TenantUser→Role→Resource 自建链），禁在 spec 中硬编码 user_id / tenant_id。
- **后果**：测试与种子数据解耦；跨 spec 隔离更稳。

### ADR-W2-007：WAVE2 文档先行（R1），实施后置（R2）
- **决策**：R1 只产出 6+1 份文档；R2 实施轮须 Controller 显式授权后开启。
- **后果**：与 WAVE1 节奏一致；避免未授权实施。

---

## 5. 集成拓扑（外部智能体 ↔ 平台）

### 5.1 主集成路径（RG-03 目标拓扑）

```
WorkBuddy Desktop (MCP Client)
   │  initialize → tools/list → tools/call（带凭证）
   ▼
MCP Transport (backend/mcp_transport.py)
   │  auth_provider(credential) → 身份 (fail-closed)
   ▼
MCP Tools (mcp_tools.py)
   ├─ get_executor_contract ──→ 契约（身份/lease/工具/生命周期）
   ├─ get_task_package ───────→ 授权任务包（scope 内）
   ├─ get_project_context ────→ 项目上下文（tenant+project 解析）
   ├─ get_score_items / get_strategy / get_products / get_indicators
   ├─ get_knowledge_context ──→ 最小权限知识上下文（allowed_document_ids）
   ├─ submit_result ──────────→ Recommendation（非 Final）
   └─ update_job_status ──────→ 状态机迁移
   ▼
外部派发路由 (external_dispatch.py)：create/list/claim/heartbeat/submit/process/deposit-knowledge/retry
   ▼
领域服务 + 数据层（tenant-scoped）
   ▼
知识飞轮 (flywheel.py)：deposit-knowledge → KnowledgeDocument/Chunk（带溯源）
```

### 5.2 AI 调用路径（平台内）

```
业务路由（analysis/scorestrategy/...）
   ▼ AIRequest（provider_id/model_id 显式，或能力经 Router 解析）
DefaultAIGateway ── 校验（请求/Provider/Model/关系/状态/Capability）
   ▼
ProviderAdapterRuntime ── 按 Provider.adapter 分派（openai_compat）
   ▼
OpenAICompatibleAdapter ── payload 组装（base_url 仅来自 Provider）
   ▼
HttpxTransport ── Authorization header（SecretResolver: env:）
   ▼
Provider（starsea 主 / volcark 备）──→ AIResponse 规范化（禁 prompt/Secret 落日志）
```

### 5.3 双通道拓扑

```
routing.json: capability → model_id
providers.json: starsea(enabled, adapter=openai_compat, base_url=starseaapi.com/v1, api_key_ref=env:STARSEA_API_KEY)
               volcark(enabled=false 默认或 true, base_url=ark.cn-beijing.volces.com/api/plan/v3, api_key_ref=env:VOLCARK_API_KEY)
```

---

## 6. 数据流（主链路，WAVE2 验收路径）

### 6.1 外部执行链路（happy path）
1. 执行器 `initialize` → capability negotiation。
2. `tools/list` 获取工具面。
3. `get_executor_contract` 获取注册契约。
4. 平台侧 create dispatch（或执行器经 claim 领取）。
5. `get_task_package` / `get_project_context` / `get_score_items` 获取 scope 内数据。
6. `get_knowledge_context` 获取最小权限知识。
7. `heartbeat` 保活（lease 续期）。
8. `submit_result` 提交 Recommendation（job_id + result）。
9. `process` 处理提交（状态机迁移）。
10. `deposit-knowledge` 将 accepted attempt 入库（带溯源）。
11. 异常 → `retry`（新 attempt 关联原 dispatch）。

### 6.2 平台 AI 链路（happy path）
1. 用户在分析中心触发 AI 建议（capability = analysis.suggest）。
2. 业务路由构造 AIRequest（或经 Model Router 按 capability 解析）。
3. Gateway 校验 → Adapter → Transport → starsea（主）。
4. AIResponse 规范化返回（Recommendation）。
5. 前端明示「AI 建议 ≠ 正式分析」，人工确认后才进正式态（human gate）。
6. 全程 ai_metrics / traces 留痕（provider/model/成败/duration，禁 prompt/Secret）。

### 6.3 失败路径（fail-closed 语义）
| 失败点 | 语义 | 表现 |
|--------|------|------|
| MCP 凭证无效 | FAIL CLOSED | 工具调用拒绝；wire log 记拒绝 |
| 跨租户资源访问 | FAIL CLOSED | 404（不泄露存在性） |
| provider 密钥未注入 | FAIL CLOSED | capability 诚实 UNAVAILABLE；禁 mock 成功 |
| provider 网络故障 | DEGRADED | 诚实降级提示；可切备用通道 |
| AI 建议未确认 | 保持 draft | 禁自动进正式态 |
| 外部 attempt 失败 | 可 retry | 新 attempt 关联原 dispatch；审计不丢 |

---

## 7. 安全边界与信任模型

### 7.1 信任域
| 域 | 成员 | 信任级别 |
|----|------|----------|
| T0 平台核心 | Gateway / Adapter / Registries / 数据层 | 完全信任（代码即边界） |
| T1 平台服务 | FastAPI 路由 / MCP tools | 信任（经 auth 解析） |
| T2 前端 | React SPA | **不信任**（客户端 tenant_id/task_type/actor 仅选择项） |
| T3 外部执行器 | WorkBuddy / Doubao / 第三方 | **最小信任**（仅工具面 + scope 内 + human gate） |

### 7.2 边界规则
- T2→T1：所有请求经服务端会话 / 凭证解析；客户端身份字段仅作选择项。
- T3→T1：仅 MCP tools/call；工具输出 scope 裁剪（allowed_document_ids 等）；submit_result 恒为 Recommendation。
- T1→T0：业务代码只依赖 Gateway 协议接口，禁 import 具体 Adapter / 禁拼 URL / 禁读 Secret。
- T0 内：Authorization header 仅存在于 Transport 调用栈；日志禁 prompt / Secret / 完整 payload。

### 7.3 攻击面与防护（WAVE2 验收重点）
| 攻击面 | 防护 | 验收证据 |
|--------|------|----------|
| SSRF（AIRequest 指定 URL） | base_url 仅来自 Provider 实体 | 单测：畸形 AIRequest 拒绝 |
| 密钥泄露 | SecretResolver env:；日志脱敏 | 静态扫描 + 日志审计 |
| 越权（legacy User.id 碰撞 TenantUser 主键） | identity bridge 显式解析 + has_permission TenantUser 主键 | 碰撞场景测试 |
| 跨租户读取 | _tenant/_project 服务端解析 + 404 | 跨租户 E2E |
| 外部执行器越 scope | 工具 scope 裁剪 + attempt 状态机 | wire log + 状态机证据 |
| Human gate 绕过 | submit_result ≠ Final；确认入口强制 | E2E 人工确认用例 |

---

## 8. 可观测性设计（WAVE2 增强）

| 维度 | WAVE1 已有 | WAVE2 增强 |
|------|-----------|-----------|
| AI 指标 | ai_metrics（成败/duration） | 补 provider / model / capability 维度 |
| 追踪 | traces / AITrace | 外部 attempt 链路关联（dispatch→attempt→deposit） |
| 审计 | AuditLog / GovernanceEvent | AI 调用 / 外部 attempt / 人工确认 / 配置变更全覆盖 |
| 诚实状态 | AVAILABLE/EMPTY/DEGRADED/UNAVAILABLE | capability 状态可查询（含 fail-closed 原因） |

**原则**：可观测数据禁含 prompt 全文 / Secret / 完整业务 payload；只记 id / 状态 / 维度 / 计数 / 时长。

---

## 9. 部署拓扑（不变 + 验收环境）

### 9.1 既有拓扑（不变）
- dev：本地 SQLite + uvicorn（端口 18080）。
- CI/生产：PostgreSQL（DATABASE_URL）+ Docker Compose（容器 8000）。
- 前端：Vite 构建产物，E2E 跑 dist。

### 9.2 WAVE2 验收环境（RG-03）
```
[外部执行器 WorkBuddy Desktop] --MCP--> [平台 backend（uvicorn, 独立临时 SQLite）]
                                          │
                                          ├─ starsea（主，env: STARSEA_API_KEY）
                                          └─ volcark（备，env: VOLCARK_API_KEY）
```
- 验收环境独立临时库，禁碰真实库；DB safety proof 前置（仅测试库 + 无竞争 pytest）。
- 密钥仅 host env 注入；验收日志脱敏。

---

## 10. 演进策略（WAVE1 → WAVE2 迁移路径）

| 步骤 | 动作 | 授权 |
|------|------|------|
| S1 | R1 架构文档验收（本文档套件） | Controller accept |
| S2 | R2 开启：能力域 A（外部集成验收）优先 | Controller authorize |
| S3 | 能力域 B（AI 配置启用） | Controller authorize |
| S4 | 能力域 C（知识飞轮闭环） | Controller authorize |
| S5 | 能力域 D（身份治理 / BLOCKER-2） | Controller authorize |
| S6 | 能力域 E（产品缺口 + 全门禁） | Controller authorize |
| S7 | V1.4.0 封印决策（VERSION bump + tag + push） | Controller 显式授权 |

**原则**：每步独立授权、独立验收、独立 commit；禁跨 TASK 混提交；禁未授权 bump/tag/push。

---

## 11. 已明确 vs 待定

### 11.1 已明确（CONFIRMED）
- 分层拓扑（§2）、组件清单（§3）、ADR-W2-001..007（§4）、集成拓扑（§5）、信任模型（§7）。
- WAVE1 封版栈零重构（AI Gateway / Adapter / MCP / V11）。
- 双通道配置化（starsea 主 / volcark 备）。

### 11.2 待定（PENDING）+ 默认推荐
| # | 待定项 | 默认推荐 | 关联 |
|---|--------|----------|------|
| P1 | R2 实施轮授权时点 | R1 验收后立即开 A 域 | PRD P1 |
| P2 | volcark 默认 enabled 状态 | 默认 enabled=true（备用即就绪），主通道优先由 routing 决定 | ADR-W2-003 |
| P3 | 外部执行器验收客户端 | WorkBuddy Desktop 优先 | PRD P3 |
| P4 | pgvector 升级 | 不升级 | ADR-W2-005 |
| P5 | WAVE2 是否新增表 | 默认不新增；如溯源字段不足，用 append-only 迁移追加字段并报批 | R3 |

---

## 12. HARD STOP

- 本文档不授权任何实现 / 迁移 / 提交 / 推送 / 标记 / 部署。
- 架构决策 ADR-W2-001..007 = **PROPOSED**，待 Architecture Controller 逐条 accept/reject。

**WAVE2_ARCHITECTURE_STATUS = DRAFTED（pending Architecture Controller review）**
