# WAVE2 产品需求文档（PRD）— TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-PRD-001
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`，branch = `master`
> **目标版本**：V1.4.0（WAVE2）
> **文档性质**：架构设计期产物（DESIGN ONLY）。**不含任何 implementation / migration / commit / push / tag / deployment 授权。**
> **唯一允许写入路径**：`docs/wave2/`

---

## 0. 铁律（IRON RULES — 开宗明义，前置，禁止埋没）

以下规则继承自 WAVE1 封版治理，WAVE2 全周期有效，任何任务、任何阶段不得违反：

| # | 铁律 | 违反后果 |
|---|------|----------|
| R1 | **TENANT ISOLATION = ABSOLUTE**：租户边界由服务端会话推导（`resolve_tenant_for_user`），客户端 `tenant_id` 仅作选择项，绝不作信任源 | 越权 = P0 安全事故 |
| R2 | **RBAC FAIL-CLOSED**：`has_permission(db, tenant_id, tenant_user_id, code)` 以 TenantUser 主键解析；解析失败 = 拒绝，绝不放行 | 越权 = P0 |
| R3 | **CANONICAL AUTHORITY = SINGLE**：BizProject / Tender / Solution 等 canonical 实体是唯一业务权威；legacy 实体只读投影，禁建第二权威 | 数据分裂 = P1 |
| R4 | **AI GATEWAY ABSTRACTION = MANDATORY**：一切 LLM 调用经 `backend/ai/gateway.py`（DefaultAIGateway）；业务代码禁直连 provider、禁硬编码 model | 架构违规 = P1 |
| R5 | **MCP BOUNDARY = PRESERVED**：外部智能体（WorkBuddy / Doubao / 第三方）只经 MCP 工具面交互，禁绕行 HTTP 内部 API、禁客户端信任 | 架构违规 = P1 |
| R6 | **HUMAN GATE = PRESERVED**：AI 输出 = Recommendation，绝非 Final；最终判定必须真人操作（approve / confirm / 输入操作者） | 假权威 = P0 |
| R7 | **NO FAKE SUCCESS**：禁以 exit code / 空输出 / 叙述性总结宣称成功；验收以机械证据（git hash、测试计数、CI job conclusion）为准 | 治理违规 = P0 |
| R8 | **SECRETS = HOST ENV ONLY**：`api_key_ref = env: / vault:`；禁明文密钥入库 / 入配置 / 入日志 / 入 commit | 泄露 = P0 |
| R9 | **AUTHORIZATION BEFORE ACTION**：每阶段（implement / commit / push / deploy）须 Architecture Controller 显式授权；禁代替用户或 Controller 决策，禁虚构「你选择了……」 | 治理违规 = P0（Phase 37.2.2 事件永久教训） |
| R10 | **WRITE SCOPE = docs/wave2/ ONLY**：本 R1 任务只写架构文档；禁碰 backend/ frontend/ infra/ migrations/ database；禁 commit / push / tag | 越界 = 任务失败 |

---

## 1. 文档目的与阅读顺序

### 1.1 目的
本文档定义 WAVE2（V1.4.0）的产品需求：从 WAVE1 的「业务闭环已通」迈向「AI 深度赋能 + 外部智能体真实集成 + 数据资产飞轮」，为架构 / 数据模型 / API / AI Gateway / 路线图五份配套文档提供需求锚点。

### 1.2 阅读顺序
```
WAVE2-PRD.md（本文）→ WAVE2-ARCHITECTURE.md → WAVE2-DATA-MODEL.md
→ WAVE2-API-DESIGN.md → WAVE2-AI-GATEWAY-MCP-DESIGN.md → WAVE2-DEVELOPMENT-ROADMAP.md
```

---

## 2. 术语表

| 术语 | 定义 |
|------|------|
| WAVE1 | V1.2.0 封版波次：canonical 域收敛 + 投标全链路 + 文档组装 + 外部派发契约 + Business AI Launcher |
| WAVE2 | V1.4.0 目标波次：AI 智能化深化 + 外部执行器真实集成验收 + 知识飞轮闭环强化 |
| SEALED | 经 Architecture Controller 显式验收封印的状态；SEALED 后只读 |
| Canonical Authority | canonical 实体（BizProject/Tender/Solution 等）作为唯一业务真相源 |
| AI Gateway | `backend/ai/` 统一 AI 调用 Runtime（business-agnostic、stateless、无 Secret、无网络） |
| Provider Adapter | 协议级适配器（openai_compat 等），按 `Provider.adapter` 分派，不按 provider_id |
| MCP | Model Context Protocol 服务器（`backend/mcp_transport.py` + `mcp_tools.py`） |
| External Executor | 外部 AI 执行器（WorkBuddy Desktop / Doubao Agent / 第三方），经 MCP 工具面受控交互 |
| Human Gate | 人工门禁：AI 建议必须经真人确认才成为正式结果 |
| Fail-Closed | 权限 / 身份 / 数据源解析失败一律拒绝或降级，绝不放行 |
| RG-03 | External AI / WorkBuddy / Doubao Integration Acceptance 验收子线 |

---

## 3. WAVE1 封版基线（已确认事实 — CONFIRMED）

以下事实经代码库实测确认，构成 WAVE2 需求的事实底座：

| # | 事实 | 证据 |
|---|------|------|
| F1 | VERSION = 1.2.0，WAVE1 已封版 | `VERSION` 文件 |
| F2 | HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`，branch = master，无 tracked 修改 | `git rev-parse HEAD` / `git status --short` |
| F3 | 数据模型 = 单文件 `backend/models.py`，60+ 实体，覆盖身份 / 治理 / canonical 业务 / 方案链 / AI / 组装 / 外部派发 / 收敛映射 / 分析 / 知识 / legacy | `grep "^class " backend/models.py` |
| F4 | AI 栈六件套齐全：gateway / protocols / provider_registry / model_registry / router / service + adapters（transport / secrets / openai_compat / runtime） | `ls backend/ai/` |
| F5 | Adapter 边界硬规则已落实：按 `Provider.adapter` 分派；base_url 仅来自 Provider（防 SSRF）；Authorization header 仅存在于 Transport 内部；Secret 仅经 SecretResolver（env: 唯一实现） | `backend/ai/adapters/*.py` |
| F6 | Provider 配置化：`packages/config/{providers,models,routing}.json` + schema + example；`api_key_ref = env: / vault:`，禁明文 | `packages/config/` |
| F7 | MCP 工具面已实现：initialize → capability negotiation → tools/list → tools/call；auth 经可注入 auth_provider；工具含 get_task_package / get_project_context / get_score_items / get_strategy / get_products / get_indicators / get_knowledge_context / submit_result / update_job_status / get_executor_contract 等 | `backend/mcp_transport.py` |
| F8 | Canonical V11 API = 10 端点，全部 `_tenant`（resolve_tenant_for_user）+ `_project`（require_biz_project）服务端解析，跨租户 404 fail-closed | `backend/routers/v11.py` |
| F9 | 外部派发生命周期已契约化：create / list / claim / heartbeat / submit / process / deposit-knowledge / retry；human executor 被 `_deny_human_executor` 拒绝 | `backend/routers/external_dispatch.py` |
| F10 | 知识飞轮 API 已存在：tender / solution-final deposit-knowledge + knowledge bases/documents 查询 | `backend/routers/flywheel.py` |
| F11 | 前端约 40 页，覆盖商机 / 招标 / 分析 / 评分 / 策略 / 方案 / 商务 / 定价 / 组装 / 结果 / 复盘 / 知识 / 治理 / 可观测 / 平台控制台 | `ls frontend/src/pages/` |
| F12 | Business AI Launcher（Phase 37）已上线；PLATFORM_AI 的 analysis.suggest capability 当前诚实 fail-closed（未配置），WORKBUDDY 通道已支持 | `docs/roadmap.md` 尾部 |
| F13 | E2E 动态身份链改造（BLOCKER-2）= PENDING：测试仍依赖固定 User/tenant 身份 | WAVE1-E2E-DATA-AUTHORITY-CONVERGENCE-001 |
| F14 | 外部执行器真实验收（RG-03）= DEFERRED：真实 WorkBuddy Desktop 客户端尚未完成端到端验收 | `docs/V1.2.0-RC-REPORT.md` |

---

## 4. WAVE2 产品愿景与定位

### 4.1 一句话定位
**把 WAVE1 已打通的投标业务闭环，升级为「AI 可受托、外部智能体可接入、知识可复用」的企业投标智能中枢。**

### 4.2 三个跃迁

| 维度 | WAVE1（v1.2.0 已达成） | WAVE2（v1.4.0 目标） |
|------|------------------------|----------------------|
| AI 角色 | Advisory（建议呈现）+ 诚实 fail-closed | Assisted（受托执行，human-gated）+ 真实通道验收 |
| 外部智能体 | 契约就绪（MCP 工具面 + 派发生命周期） | 真实集成验收（RG-03 全绿，机械证据） |
| 知识 | 可 deposit / 可查询 | 飞轮闭环：复盘 → 入库 → 检索增强 → 引用可追溯 → 反哺评分 |

### 4.3 成功画像（Definition of Done for WAVE2）
1. 一个真实外部执行器（WorkBuddy Desktop 优先）经 MCP 完成 claim → heartbeat → submit → process → deposit 全链路，证据为机械日志 / API 响应，非叙述。
2. 平台 AI 能力至少一项（analysis.suggest）从 fail-closed 转为 configured，且经 AI Gateway + provider 路由（starsea 主 / volcark 备）真实调用成功，输出为 Recommendation 且人工确认后才生效。
3. 一次完整的「投标结果 → 复盘 → 知识入库 → 检索引用」飞轮闭环可在 E2E 中复现。
4. E2E 身份链动态化（BLOCKER-2 关闭），无固定 user_id / 固定 tenant_id 硬编码。
5. 全部既有铁律零回归（静态门禁 + 测试计数 + CI job conclusion 三重证明）。

---

## 5. 目标与非目标

### 5.1 目标（GOALS）

| ID | 目标 | 对应能力域 |
|----|------|-----------|
| G1 | 外部 AI 执行器真实集成验收（RG-03）：MCP 客户端真实接入，生命周期全链路机械证据 | A |
| G2 | AI Gateway 双通道路由落地：starsea 主通道 + volcark 备用通道，配置化切换，禁硬编码 | A / B |
| G3 | 平台 AI 能力真实配置启用：analysis.suggest 等从 fail-closed → configured，保持 human gate | B |
| G4 | AI 辅助决策深化：评分仿真 / 策略评审的 AI 建议质量提升，draft ≠ confirmed 语义保持 | B |
| G5 | 知识飞轮闭环强化：retrospective → deposit → RAG 检索增强 → citation traceability 反哺 | C |
| G6 | 身份与治理收敛：E2E 动态身份链（BLOCKER-2）、identity bridge 幂等证明、audit 全覆盖 | D |
| G7 | 产品缺口收敛：17 模块链路中剩余的体验 / 数据一致性缺口 | E |

### 5.2 非目标（NON-GOALS — 明确不做）

| ID | 非目标 | 理由 |
|----|--------|------|
| N1 | 不新增第 14 个 Commander 命令（严格 13 个不变） | WAVE1 frozen contract |
| N2 | 不新建第二业务权威 / 不做 canonical 实体重构 | R3 |
| N3 | 不引入 Public API（对外开放 API）除非显式授权 | R5 边界 |
| N4 | 不做自动 Auto-Approve / 无人值守最终判定 | R6 |
| N5 | 不做生产部署 / 不打 tag / 不 push GitHub（除 CI 自然推送外，均需显式授权） | R9 |
| N6 | 不重写 AI Gateway / Adapter 栈（WAVE1 已封版，只做配置与验收） | 稳定性优先 |
| N7 | 不在 WAVE2 做前端框架迁移（Vite+React18+RR6 不变） | 范围控制 |
| N8 | 不替换 SQLite dev / PG CI-prod 双轨（DATABASE_URL 机制不变） | 范围控制 |

---

## 6. 用户角色与核心用户故事

### 6.1 角色

| 角色 | 身份平面 | 说明 |
|------|----------|------|
| 投标负责人（Bid Lead） | TenantUser + RBAC role | 全链路操作 + 最终人工确认 |
| 投标专员（Bid Specialist） | TenantUser + RBAC role | 分析 / 评分 / 方案执行 |
| AI 平台管理员（AI Admin） | TenantUser + RBAC role | provider / 路由 / capability 配置 |
| 外部执行器（WorkBuddy / Doubao） | MCP AuthContext（非人类） | 仅工具面交互，human gate 不可绕过 |

### 6.2 核心用户故事（按能力域）

**能力域 A — 外部 AI 执行器真实集成（RG-03）**
- US-A1：作为 AI 平台管理员，我希望在平台注册一个外部执行器（身份 / lease / 工具范围 / 生命周期），使其可被 MCP 认证。
- US-A2：作为外部执行器，我希望经 `get_executor_contract` 获取注册契约，经 `claim` 领取授权任务包，经 `heartbeat` 保活，经 `submit` 提交 Recommendation。
- US-A3：作为投标负责人，我希望看到外部执行器提交的每一条 attempt 及其处理状态（process / retry），异常可重试、可审计。
- US-A4：作为架构验收者，我希望 RG-03 输出机械证据（MCP wire log、API 响应、attempt 状态机迁移），证明无 fake success。

**能力域 B — AI 能力真实配置与辅助决策深化**
- US-B1：作为 AI 平台管理员，我希望在 provider 配置中启用 analysis.suggest capability（经 env: 密钥引用），平台从诚实 fail-closed 转为可用。
- US-B2：作为投标专员，我在分析中心触发 AI 建议时，希望看到明确的「AI 建议 ≠ 正式分析」标识与人工确认入口。
- US-B3：作为投标负责人，我希望评分仿真 / 策略评审的 AI 辅助输出带引用来源（citation），可追溯到知识 chunk。

**能力域 C — 知识飞轮闭环强化**
- US-C1：作为投标专员，我希望复盘结论一键 deposit 到知识库（WAVE1 已支持，WAVE2 强化引用完整性）。
- US-C2：作为投标专员，我在分析 / 方案编写时希望检索到历史投标知识，且检索结果带 citation traceability。
- US-C3：作为架构验收者，我希望 E2E 复现「结果 → 复盘 → 入库 → 检索 → 引用」闭环。

**能力域 D — 身份与治理收敛**
- US-D1：作为 E2E 作者，我希望测试身份链完全动态（User → Identity Binding → TenantUser → Role → Resource），无硬编码 user_id。
- US-D2：作为安全审计者，我希望 identity bridge 解析全 fail-closed 且有跨租户拒绝证据。
- US-D3：作为治理官，我希望所有 AI 调用 / 外部 attempt / 人工确认均有 audit 记录。

**能力域 E — 产品缺口收敛**
- US-E1：作为投标负责人，我希望 17 模块链路的空态 / 降级态诚实呈现（AVAILABLE / EMPTY / DEGRADED / UNAVAILABLE），无伪造 ready。
- US-E2：作为回归验收者，我希望 WAVE2 全部门禁（tsc / vitest / build / pytest / E2E / CI）绿，且无铁律回归。

---

## 7. 能力域详细需求

### 7.1 能力域 A — 外部 AI 执行器真实集成验收（RG-03）

**范围**：真实 WorkBuddy Desktop MCP 客户端接入 + Doubao Agent 通道 + AI Gateway 路由（starsea 主 / volcark 备）。

| 需求 ID | 需求 | 验收标准 |
|---------|------|----------|
| A-01 | 外部执行器注册契约落地（get_executor_contract 返回身份 / lease / 工具 / 生命周期） | 契约 JSON schema 化；客户端可解析 |
| A-02 | MCP 认证链真实化：auth_provider 解析凭证 → (tenant_id, tenant_user_id) 或 executor 身份 | 无效凭证 fail-closed；有效凭证工具调用成功 |
| A-03 | claim → heartbeat → submit → process 全链路 E2E（真实 MCP 客户端） | 每步 API 200 + 状态机正确迁移；机械日志留痕 |
| A-04 | deposit-knowledge：accept 的 attempt 知识入库，带 attempt 溯源 | 入库记录含 source attempt id |
| A-05 | retry：失败 attempt 可重试，重试不丢审计 | retry 后新 attempt 关联原 dispatch |
| A-06 | human executor 拒绝保持（`_deny_human_executor` 不回归） | 人类身份 claim 被拒 |
| A-07 | starsea 主通道真实调用成功（deepseek-v4-flash 或同族模型，经 env 密钥） | 调用成功 + AIResponse 规范化 + 无 prompt/Secret 落日志 |
| A-08 | volcark 备用通道可切换（配置级，非代码级） | routing.json 切换后调用走备用通道 |
| A-09 | RG-03 验收报告：机械证据汇编（wire log / API / 状态机 / CI） | 报告含可复现命令与原始输出 |

**明确不做**：不在 WAVE2 引入新的外部智能体品牌（WorkBuddy + Doubao 已足够）；不做执行器自动扩缩容。

### 7.2 能力域 B — AI 能力真实配置与辅助决策深化

| 需求 ID | 需求 | 验收标准 |
|---------|------|----------|
| B-01 | analysis.suggest capability 配置启用（经 AI Gateway） |  capability 查询返回 configured；调用返回 Recommendation |
| B-02 | AI 建议人工门禁保持：draft ≠ confirmed；AI 建议 ≠ 正式分析 | E2E：AI 建议页面明示需人工确认；确认后才进正式态 |
| B-03 | 评分仿真 / 策略评审 AI 辅助带 citation | 输出含知识引用，可点击追溯 |
| B-04 | AI 调用可观测：metrics + traces（WAVE1 ai_metrics / traces 已存在，WAVE2 补 provider 维度） | 控制台可见 provider / model / 成败 / duration |
| B-05 | AI 降级语义：provider 不可用时诚实 DEGRADED / UNAVAILABLE | 禁伪造 ready / 禁 fake 进度 |

**明确不做**：不做 AI 自动评分定稿；不做无人工门的自动 workflow 推进。

### 7.3 能力域 C — 知识飞轮闭环强化

| 需求 ID | 需求 | 验收标准 |
|---------|------|----------|
| C-01 | retrospective → deposit 链路保持并强化溯源（WAVE1 已有，WAVE2 补 attempt/来源链） | 知识文档含来源投标 / 复盘记录 id |
| C-02 | RAG 检索增强：分析 / 方案编写时可检索历史知识 | 检索经 AI Gateway 或既有 RAG 权威，禁第二检索权威 |
| C-03 | citation traceability：检索结果可追溯到 KnowledgeChunk | UI 展示引用；点击可定位 |
| C-04 | 飞轮闭环 E2E：结果 → 复盘 → 入库 → 检索 → 引用 | E2E 用例全绿，机械证据 |
| C-05 | 知识库租户隔离：KB / 文档 / chunk 全部 tenant-scoped | 跨租户查询 fail-closed |

**明确不做**：不建第二知识权威；不做知识自动定稿（入库仍 human-gated）。

### 7.4 能力域 D — 身份与治理收敛

| 需求 ID | 需求 | 验收标准 |
|---------|------|----------|
| D-01 | E2E 身份链动态化（BLOCKER-2）：测试自建 User → Identity Binding → TenantUser → Role → Resource | 无硬编码 user_id / tenant_id；跨 spec 隔离 |
| D-02 | identity bridge 幂等 + fail-closed 证明（`backend/identity_bridge.py`） | 重复解析不建重复 Membership；未知用户拒绝 |
| D-03 | permissions_of_user 主键碰撞防护保持（TenantUser 主键 vs legacy User.id） | 测试覆盖碰撞场景 |
| D-04 | audit 覆盖：AI 调用 / 外部 attempt / 人工确认 / 配置变更 | AuditLog 记录齐全 |
| D-05 | 治理事件可追溯：GovernanceEvent 覆盖关键状态迁移 | 状态机迁移有事件 |

**明确不做**：不做身份体系重构（双平面不变）；不新增表除非显式授权。

### 7.5 能力域 E — 产品缺口收敛

| 需求 ID | 需求 | 验收标准 |
|---------|------|----------|
| E-01 | 17 模块链路空态 / 降级诚实呈现（AVAILABLE / EMPTY / DEGRADED / UNAVAILABLE） | 无伪造 ready；无 fake 进度 |
| E-02 | ResultsCenter 数据权限收敛保持（BLOCKER-1 修复不回归） | 无硬编码 tenant_id=3 / project_id=1 |
| E-03 | 全部门禁绿：tsc / vitest / vite build / pytest / E2E / CI 四道 | CI job conclusion 全 success |
| E-04 | 文档同步：roadmap / PROJECT_STATUS / 架构文档随实现更新 | 文档与代码一致 |

---

## 8. 验收标准总表（WAVE2 Definition of Done）

| # | 验收项 | 证据类型 | 门槛 |
|---|--------|----------|------|
| 1 | RG-03 外部执行器真实集成 | MCP wire log + API 响应 + attempt 状态机 | 全链路机械证据，零 fake |
| 2 | starsea / volcark 双通道 | provider 配置 + 调用日志（脱敏） | 主通道成功；备通道可切换 |
| 3 | analysis.suggest configured | capability 查询 + 调用响应 | Recommendation + human gate |
| 4 | 知识飞轮闭环 | E2E + 知识库记录 | 闭环可复现 |
| 5 | BLOCKER-2 关闭 | E2E spec + 静态扫描 | 零硬编码身份 |
| 6 | 铁律零回归 | 静态架构门禁 + 测试计数 | 门禁 PASS |
| 7 | CI 四道绿 | GitHub Actions job conclusion | test / test-postgres / frontend-test / docker-build 全 success |
| 8 | 后端全量 | pytest 计数 + exit code | exit code = 0（authoritative gate） |

---

## 9. 风险与缓解

| # | 风险 | 影响 | 缓解 |
|---|------|------|------|
| K1 | 外部执行器真实环境不可控（WorkBuddy Desktop 版本差异） | RG-03 延期 | 契约先行（get_executor_contract）；降级到 CLI/脚本执行器验收 |
| K2 | starsea 通道稳定性（代理抖动历史） | A-07 受阻 | volcark 备用；重试策略已在治理内（非无限） |
| K3 | 密钥注入缺失（host env 未提供） | A-07 / B-01 受阻 | FAIL CLOSED：诚实报「密钥未注入」，禁 mock 成功 |
| K4 | Windows Playwright worker 子进程限制（历史 300s 强杀） | E2E 本地受阻 | spec 供 Linux CI；本地以 CI 为最终门禁 |
| K5 | 范围蔓延（WAVE2 贪多） | 质量稀释 | 能力域 A/B/C 优先，D/E 随后；每 TASK 显式 scope |
| K6 | BLOCKER-2 改造触碰既有绿测 | 回归 | 只追加不替换；动态身份 fixture 先行 |

---

## 10. 已明确 vs 待定（CONFIRMED vs PENDING）

### 10.1 已明确（CONFIRMED）
- C1 WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9...`，基线锁定。
- C2 WAVE2 目标版本 = V1.4.0，文档先行（R1 = 架构设计轮）。
- C3 五条继承铁律：Tenant Isolation / RBAC / Canonical Authority / AI Gateway 抽象 / MCP 边界。
- C4 能力域划分：A 外部集成 / B AI 能力 / C 知识飞轮 / D 身份治理 / E 产品缺口。
- C5 双通道：starsea 主（starseaapi.com/v1，deepseek-v4-flash 族）+ volcark 备（火山方舟）。
- C6 Human gate / no-fake-success / secrets-host-env 三红线永久有效。
- C7 本 R1 任务 = 纯文档，禁 implementation / migration / commit / push / tag / deployment。

### 10.2 待定（PENDING）+ 默认推荐

| # | 待定项 | 默认推荐方案 | 需裁决点 |
|---|--------|--------------|----------|
| P1 | WAVE2 是否拆 R1（架构）/ R2（实施）两轮？ | **推荐 R1 文档验收后开 R2**，与 WAVE1 节奏一致 | Architecture Controller |
| P2 | analysis.suggest 的真实模型选型 | **默认沿用 starsea 主通道 deepseek-v4-flash**（已验证可用），不新引模型 | AI 平台管理员 |
| P3 | 外部执行器验收目标客户端 | **首选 WorkBuddy Desktop**（已有 MCP 客户端）；次选脚本化 CLI 执行器 | Architecture Controller |
| P4 | 知识飞轮是否引入向量检索升级（pgvector） | **默认不升级**：WAVE1 RAG 权威已存在，WAVE2 只强化闭环与引用 | Architecture Controller |
| P5 | BLOCKER-2 改造是否进 WAVE2 范围 | **推荐纳入**（能力域 D），因它是 E2E 全绿前置 | Architecture Controller |
| P6 | WAVE2 是否触碰 VERSION bump | **默认不 bump**：实现轮（R2）封印时才 bump 至 1.4.0 | Architecture Controller |

---

## 11. 与 WAVE1 的差异摘要

| 维度 | WAVE1（v1.2.0） | WAVE2（v1.4.0） |
|------|------------------|------------------|
| 主题 | 业务闭环（把链路打通） | AI 赋能（让 AI 进生产链路） |
| AI 状态 | Advisory + 诚实 fail-closed | Assisted + 真实配置 + 双通道 |
| 外部集成 | 契约就绪 | 真实验收（RG-03） |
| 知识 | deposit / 查询 | 飞轮闭环 + citation 反哺 |
| 身份 | 双平面已建 | 动态身份链 E2E 化 |
| 文档 | 各 Phase spec | 本 PRD + 5 份架构文档 + roadmap |

---

## 12. HARD STOP（本文档边界）

- 本文档**不授权**任何 implementation / migration / schema 变更 / commit / push / tag / deployment。
- 本文档**不授权** memory 写入。
- 下一步动作（打开 R2 实施轮 / 调整能力域优先级 / 裁决 P1–P6）= Architecture Controller 决策。

**WAVE2_PRD_STATUS = DRAFTED（pending Architecture Controller review）**
