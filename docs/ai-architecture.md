# AI 架构文档 — 企业投标智能中枢（14 节完整版）

> 本文描述**目标架构（To-Be）**，由 TASK-001-PATCH 重整为 14 节，TASK-002/003 更新实现状态。
> 当前实现见 [architecture.md](./architecture.md)，进度快照见 [current-status.md](./current-status.md)，落地节奏见 [roadmap.md](./roadmap.md)。
> **TASK-002 实现 Provider/Model Registry + Config Loader；TASK-003 实现 AI Gateway Core（统一 Runtime 边界，无真实模型调用）；TASK-004 实现 Model Router Core（只决策不执行）；TASK-005 实现 Provider Adapter Runtime（SecretResolver + HttpTransport + OpenAI-Compatible Adapter + ProviderAdapterRuntime + 61 项测试）；TASK-006 实现 Business AI Service（能力驱动业务门面，迁移 3 处 legacy 调用点 + 42 项测试）。其余层均未实现。**
> 权威项目上下文见仓库根 [PROJECT_CONTEXT.md](../PROJECT_CONTEXT.md)。

---

## 目录

1. [Architecture Overview（架构总览）](#1-architecture-overview架构总览)
2. [AI Core（AI 核心层）](#2-ai-coreai-核心层)
3. [AI Gateway（统一网关）](#3-ai-gateway统一网关)
4. [Model Router（模型路由）](#4-model-router模型路由)
5. [Provider Registry（服务方注册中心）](#5-provider-registry服务方注册中心)
6. [Model Registry（模型注册中心）](#6-model-registry模型注册中心)
7. [Agent Layer（智能体层）](#7-agent-layer智能体层)
8. [AITaskPackage（标准任务包）](#8-aitaskpackage标准任务包)
9. [External AI Execution Layer（外部 AI 执行层）](#9-external-ai-execution-layer外部-ai-执行层)
10. [MCP Boundary（MCP 边界）](#10-mcp-boundarymcp-边界)
11. [WorkBuddy Executor（WorkBuddy 执行器）](#11-workbuddy-executorworkbuddy-执行器)
12. [Business Integration（业务集成）](#12-business-integration业务集成)
13. [Security Boundary（安全边界）](#13-security-boundary安全边界)
14. [Migration Strategy（迁移策略）](#14-migration-strategy迁移策略)

---

## 1. Architecture Overview（架构总览）

**AI 定位**：企业投标智能中枢。设计目标 —— 业务模块接入 AI 时**零感知模型差异**，新增模型**不改业务代码**。核心原则：配置驱动 · 协议归一 · 可观测 · 可回退 · 可迁移。

### 八层链路

```
┌────────────────────────────────────────────────────────────────┐
│ ① Business Module（业务模块）                                   │
│    routers/ai.py  routers/biddoc.py  （未来更多模块）            │
│    职责：声明「我要什么能力」，不关心用哪个模型、何种执行方式      │
└──────────────────────────┬─────────────────────────────────────┘
                           │  ai.execute(capability, context)
                           ▼
┌────────────────────────────────────────────────────────────────┐
│ ② Agent Layer（智能体层）                                       │
│    多步任务编排、工具调用、任务分解与结果聚合                     │
└──────────────────────────┬─────────────────────────────────────┘
                           │  gateway.complete(request)
                           ▼
┌────────────────────────────────────────────────────────────────┐
│ ③ AI Gateway（统一网关）                                        │
│    鉴权/配额、日志/Trace/成本、缓存、熔断降级                     │
└──────────────────────────┬─────────────────────────────────────┘
                           │  router.route(request)
                           ▼
┌────────────────────────────────────────────────────────────────┐
│ ④ Model Router（模型路由）                                      │
│    成本/质量/延迟感知选型、fallback 链、灰度分流                  │
└────────────┬─────────────────────────────────┬─────────────────┘
             │ registry.get(provider_id)       │ registry.get_model(model_id)
             ▼                                 ▼
┌──────────────────────────────┐ ┌────────────────────────────────┐
│ ⑤ Provider Registry          │ │ ⑥ Model Registry               │
│    服务方元数据/限流/健康      │ │    模型元数据/tier 分级          │
└──────────────┬───────────────┘ └──────────────┬─────────────────┘
               └──────────┬─────────────────────┘
                          │  adapter.complete(UnifiedRequest)
                          ▼
┌────────────────────────────────────────────────────────────────┐
│ ⑦ Model / Provider Adapter（协议适配层）                        │
│    openai_compat / anthropic / gemini / doubao / lingxi / ...  │
└──────────────────────────┬─────────────────────────────────────┘
                           │  HTTPS
                           ▼
┌────────────────────────────────────────────────────────────────┐
│ ⑧ External Model（外部模型服务）                                │
│    api.openai.com / api.deepseek.com / ark.volces.com / ...    │
└────────────────────────────────────────────────────────────────┘
```

**另有一条并行链路 —— External AI Execution**（第 9–11 节）：任务经 AI Gateway 选择 `external_ai` 执行模式后，走 MCP 边界委派给 WorkBuddy / 外部 Executor 执行。

### 现状声明（如实，2026-09-04 TASK-004 后）

- 当前实际 AI 调用 = **legacy 链路**：`Business → llm.py → OpenAI 兼容 API`（3 处调用点：`routers/ai.py:148`、`routers/ai.py:214`、`routers/biddoc.py:248`），冻结未动。
- `packages/config/` 三份 Schema + 示例已建立，**Config Loader 已实现**（TASK-002）：`load_all()` 可将示例配置真实装载进 Registry。
- `backend/ai/` 已建立（TASK-002/003/004/005/006）：Provider Registry / Model Registry / AI Gateway Core / Model Router Core / **Provider Adapter Runtime** / **Business AI Service** 均 **IMPLEMENTED**（222 项 pytest 全通过、零警告）。
- Gateway 是统一 Runtime 边界：协议（AIRequest/AIResponse）+ 校验链 + 结构化错误 + Adapter 边界（ProviderAdapter Protocol）；**不代表真实模型可调用**。
- Router 是决策核心：RoutingRequest → 七项过滤 → 确定性排序 → RoutingDecision（主模型 + fallback 链生成不执行）；**不做模型调用、不执行 fallback、不触发 external_ai/MCP**。
- 真实 Adapter Runtime 已实现（OpenAI-Compatible Adapter / SecretResolver / HttpTransport），Agent / MCP / External AI Execution 均 **NOT IMPLEMENTED**。

---

## 2. AI Core（AI 核心层）

AI Core 是 `backend/ai/` 包的统称，包含统一类型与能力编排：

```
backend/ai/                       # 【TASK-002/003/004 已建立（部分）】
├── __init__.py                   # 统一导出
├── entities.py                   # ✅ IMPLEMENTED：Provider/Model/AdapterType
│                                 #   + AIMessage/AIRequest/AIResponse/Usage/RequestContext
│                                 #   + RoutingRequest/RoutingDecision/RoutingCandidate
│                                 #     /RoutingPolicy/FallbackTarget（TASK-004）
├── errors.py                     # ✅ IMPLEMENTED：Registry + Gateway + Router 错误体系
├── provider_registry.py          # ✅ IMPLEMENTED：ProviderRegistry（内存型）
├── model_registry.py             # ✅ IMPLEMENTED：ModelRegistry（内存型）
├── config_loader.py              # ✅ IMPLEMENTED：packages/config → Registry 装载
├── protocols.py                  # ✅ IMPLEMENTED：AIGateway / ProviderAdapter / ModelRouter Protocol
├── gateway.py                    # ✅ IMPLEMENTED：DefaultAIGateway + AdapterRegistry
├── router.py                     # ✅ IMPLEMENTED：DefaultModelRouter（第 4 节，TASK-004）
├── service.py                    # ✅ IMPLEMENTED（TASK-006：Business AI Service，能力驱动业务门面）
├── adapters/                     # ✅ IMPLEMENTED（TASK-005）
```

> TASK-004 实现细节：Router 只决策不执行 —— 候选发现只用 Registry 公开接口；
> 七项过滤（Model enabled / Provider enabled / capability / required_capabilities /
> excluded_provider_ids / excluded_model_ids / max_cost_tier）；
> 确定性排序（preferred_model → policy 链 → preferred_provider → quality →
> latency → provider/model ID 字典序，禁随机）；fallback 链生成但不执行；
> execution_mode（internal_model/external_ai）仅记录；preferred ≠ exclusive
> （偏好未命中记录 preferred_misses，不报错）；NoRouteAvailableError 携带
> 过滤统计报告。

> TASK-003 实现细节：Gateway 只接受明确 provider_id/model_id（不做模型选择）；
> 校验链 7 步（Provider → Model → 关系 → Provider enabled → Model enabled →
> capability → Adapter 边界）；结构化错误（10 类，error_code + request_id）；
> Stateless、Business Agnostic、无网络调用、无 Secret Resolution；
> Fake Adapter 仅存在于测试代码。
>
> TASK-005 实现细节：Provider Adapter Runtime 完整实现 —— SecretResolver（env: 唯一实现，拒绝 vault:/file:）、HttpTransport（httpx 同步，安全包装异常）、OpenAICompatibleAdapter（AIRequest → OpenAI-compatible payload → 响应归一化）、ProviderAdapterRuntime（Adapter 分派 + 执行 + 统一错误包装）；Gateway 已集成 Runtime execute() 注入点；全部 61 项 TASK-005 测试零网络、零警告全通过。
>
> TASK-006 实现细节：Business AI Service（`backend/ai/service.py`）—— AIService 能力驱动业务门面，业务只声明能力 id（如 `bid_doc_parse` / `module_rewrite` / `strategy_suggest`），内部经 Router 选主模型 → Gateway 执行 → Adapter → Transport，返回统一 dict；`generate_with_fallback` 提供「平台优先 → legacy `llm.chat_json` 其次 → simulated 兜底」三级桥，未配置时业务行为与迁移前完全一致；`is_available()` 零网络预判；request_id/trace_id 传播、密钥/prompt/Authorization 不落日志不落响应；3 处 legacy AI 调用点（biddoc.analyze / ai.rewrite / ai.strategy）已迁移；全部 42 项 TASK-006 测试零网络、零警告全通过。

**能力（Capability）清单**（业务只引用能力 id）：

| 能力 ID | 对应业务 | 现状 |
| --- | --- | --- |
| `bid_doc_parse` | 招标文件结构化解析 | 现 `biddoc.py:248`（legacy 调用点） |
| `module_rewrite` | 方案模块文本改写 | 现 `ai.py:148`（legacy 调用点） |
| `strategy_suggest` | 评分点策略建议 | 现 `ai.py:214`（legacy 调用点） |
| `product_match` | 产品选型匹配 | 规划中 |
| `risk_review` | 投标风险审查 | 规划中 |
| `agent_bid_plan` | 投标作战 Agent 编排 | 规划中（走 External AI Execution） |

UnifiedRequest / UnifiedResponse 是与协议无关的内部数据结构，用于**彻底消除** `llm.py` 的 3 处 OpenAI 硬绑定（`/chat/completions` 端点拼接 L115、`response_format: json_object` L128、`choices[0].message.content` 解析 L141）。

---

## 3. AI Gateway（统一网关）

所有 AI 请求（内部直调与外部执行）的**唯一入口**。

> **实现状态：✅ Core IMPLEMENTED（TASK-003，`backend/ai/gateway.py` + `protocols.py`）**。
> 已实现：AIRequest / AIResponse / AIMessage / Usage / RequestContext 统一协议；
> DefaultAIGateway 校验链（Provider 解析 → Model 解析 → Provider/Model 关系 →
> 启用状态 → capability → Adapter 边界 → 响应规范化）；request_id/trace_id 生成与透传；
> timeout 边界接口（默认 30s，仅接口不触发网络）；结构化错误
> （error_code + request_id，不泄露 Secret/prompt）；最小结构化日志（仅元信息）。
> ProviderAdapter Protocol 已定义，**真实 Adapter / 真实模型调用 NOT IMPLEMENTED**。

| 职责 | 最小实现（当前） | 后续增强 |
| --- | --- | --- |
| 鉴权 | 未实现（Gateway 层不绑定 FastAPI，接入属后续 TASK） | 复用 `get_current_user` / 租户维度 |
| 限流 | ❌ 未实现 | 进程内计数 → Redis 令牌桶（Phase 6+，**Redis 尚未建立**） |
| 日志 | ✅ request_id/provider/model/duration/成败（不含 prompt/Secret） | TraceID 落库 `ai_call_logs` |
| 缓存 | ❌ 未实现 | 进程内 LRU → Redis |
| 熔断 | ❌ 未实现 | 连续失败 N 次 → 降级 |
| 降级 | ❌ 未实现（Gateway 层；业务侧 legacy simulated 双通道仍在） | Fallback → simulated 规则引擎 |
| 成本 | 字段预留（estimated_cost/currency），不伪造不计量 | 按 token 计费统计 |
| 执行模式选择 | ❌ 未实现（属 Model Router 接入后） | 按 routing.json 分发 internal/external |

---

## 4. Model Router（模型路由）

按**能力标签、成本、质量、延迟、健康度、租户策略**选择模型；策略由 `packages/config/routing.json` 驱动。

> **实现状态：✅ Core IMPLEMENTED（TASK-004，`backend/ai/router.py`：DefaultModelRouter + `protocols.py`：ModelRouter Protocol）**。
> **只决策，不执行** —— 不做模型调用（属 Gateway+Adapter）、不执行 fallback（属上层调用方）、不触发 external_ai / MCP。

已实现（TASK-004）：

- **实体协议**：`RoutingRequest`（capability + 偏好/约束）→ `RoutingDecision`（主模型 + fallback 链 + 执行模式记录）；`RoutingPolicy` 解析 routing config `capabilities` 段。
- **七项过滤**：Model enabled / Provider enabled / capability 匹配 / required_capabilities 全满足（请求级与配置级取并集）/ excluded_provider_ids / excluded_model_ids / policy.max_cost_tier。
- **确定性排序**（禁随机，routing schema 无 priority 字段）：preferred_model 命中 → policy 链等级（primary=0，fallback=1..n，全局 fallback_chain 随后）→ preferred_provider 命中 → quality_tier 命中 → latency_tier 命中 → (provider_id, model_id) 字典序。
- **preferred ≠ exclusive**：偏好未命中时正常回退其他候选，决策 metadata 记录 `preferred_misses`，不报错。
- **fallback 链生成但不执行**：排序后其余候选即 fallback 链（天然去重、primary 不入链、全部满足约束）。
- **结构化错误**：`RouterError`（error_code/request_id/metadata）→ `InvalidRoutingRequestError` / `NoRouteAvailableError`（含逐项过滤统计报告）/ `RoutingConfigurationError`。
- **业务能力语义**：有 policy 时业务能力（如 bid_doc_parse）由 policy 承担解析、模型能力约束由 required_capabilities 承担；无 policy 时 capability 视为模型能力标签直接过滤。

规划中（后续 TASK）：

- 四种策略的差异化排序权重（当前 strategy 记录于决策，排序为统一确定性规则）。
- 灰度分流：按项目 / 用户 / 百分比，支持 A/B 对比（canary 策略已在 routing.schema.json 定义）。
- 健康度感知（Provider health 元数据接入排序）。

---

## 5. Provider Registry（服务方注册中心）

管理**模型服务方**（Provider）元数据，配置来源 `packages/config/providers.json`（Schema：`schema/provider.schema.json`，示例含 11 家 Provider）。

> **实现状态：✅ IMPLEMENTED（TASK-002，`backend/ai/provider_registry.py`，内存型）**。
> 能力：register / get / list / remove / get_enabled / find_by_adapter；
> 重复注册抛 `ProviderAlreadyExistsError`；被 Model 引用时删除抛 `ProviderHasModelsError`。

| 字段域 | 说明 |
| --- | --- |
| `id` / `display_name` / `adapter` | 标识与所用协议适配器（七类：openai_compat / anthropic / gemini / doubao / lingxi / relay / custom） |
| `base_url` / `api_key_ref` | 接入地址与**密钥引用**（`env:` / `vault:` / `file:`，禁止明文） |
| `auth` | 认证方式（bearer / header / query / none） |
| `capabilities` / `limits` | Provider 级能力标签与 RPM/TPM/并发限流 |
| `pricing` / `health` | 计费与健康探测 |
| `enabled` | 启停开关 |

**目标覆盖**：OpenAI / Anthropic / Google Gemini / 豆包（火山引擎）/ 灵犀 / DeepSeek / 通义 / 智谱 / Kimi / 第三方中转站 / 私有化部署。

---

## 6. Model Registry（模型注册中心）

管理**具体模型**元数据，配置来源 `packages/config/models.json`（Schema：`schema/model.schema.json`）。与 Provider Registry 分离 —— 同一 Provider 挂载多模型，同一能力可跨 Provider 选择。

> **实现状态：✅ IMPLEMENTED（TASK-002，`backend/ai/model_registry.py`，内存型）**。
> 能力：register / get / list / remove / find_enabled / find_by_provider / find_by_capability；
> 注册前校验 provider 引用（`InvalidProviderReferenceError`，禁止孤儿 Model）；
> Model ID 全局唯一（`ModelAlreadyExistsError`）。

关键字段：

- `context_window` / `max_output`：上下文与输出限制。
- `capabilities`：chat / json_mode / function_call / vision / embedding / long_context / streaming / rerank。
- **三档分级**（供 Model Router 做感知路由）：`cost_tier`（very_low→very_high）、`quality_tier`（basic→frontier）、`latency_tier`（fast/normal/slow）。
- `tags`：业务标签（chinese_optimized / long_doc / ...）；`overrides`：模型级参数覆盖。

全局引用格式：`provider_id/model_id`（如 `deepseek/deepseek-chat`）。

---

## 7. Agent Layer（智能体层）

位于 Business Module 与 AI Gateway 之间，负责**多步任务编排**：

- **任务分解**：将复杂投标任务（如「分析这份招标文件并产出投标作战方案」）拆解为多个能力调用。
- **工具调用**：通过受控工具接口访问平台业务服务（查询历史标讯、读取产品库），工具权限受 MCP/task_scope 同样的最小权限原则约束。
- **结果聚合**：将多步结果聚合为业务可用的最终产出。
- **状态管理**：长任务进度持久化，支持中断续跑。

**实现状态**：设计定义阶段，尚未实现。规划中的 `agent_bid_plan` 能力是首个 Agent 场景。

---

## 8. AITaskPackage（标准任务包）

平台与外部 AI Executor 之间的**标准中间对象**，格式版本 `aitaskpackage/v1`：

```
┌─ AITaskPackage (aitaskpackage/v1) ─────────────────┐
│ package_meta    格式版本 / 任务 id / 发起方 / 时间戳 │
│ task_scope      允许的能力范围、数据访问边界（最小权限）│
│ context         脱敏后的业务上下文（非全量数据）        │
│ expected_output 输出 Schema（强制校验）/ 格式约束      │
│ constraints     超时 / 结果大小上限 / 成本上限          │
└─────────────────────────────────────────────────────┘
```

**纪律**：出平台前必须脱敏；执行方仅凭任务包工作，不获得平台内部结构信息；返回结果必须通过 `expected_output` Schema 校验。

---

## 9. External AI Execution Layer（外部 AI 执行层）

与内部模型直调（internal_model）并行的**第二种执行模式**，由 Gateway 按 routing 配置分发：

```
Business / Agent
  → AI Gateway（选择 execution_mode = external_ai）
  → External AI Execution Layer（组装 AITaskPackage）
  → MCP（受控协议边界）
  → WorkBuddy / External Executor（执行）
  → Result（Schema 校验 + 大小限制）
  → Platform（结果回写业务）
```

配置见 `routing.schema.json` 的 `execution.external_ai`：`mcp_server_ref`、`executor`（workbuddy / external / auto）、`task_package_format`（aitaskpackage/v1）、`task_scope`（安全边界）、`timeout_seconds`、`result_validation`。

**实现状态**：仅 Schema 定义。`external_ai.enabled` 示例值为 false，runtime 未实现。

---

## 10. MCP Boundary（MCP 边界）

外部 AI 执行的**唯一通道**，安全链路四层检查缺一不可：

```
WorkBuddy / Executor
  → MCP Server（协议边界）
  → Authentication（认证：谁在请求）
  → Authorization（授权：该主体能做什么）
  → Task Scope（任务范围：本次任务允许什么）
  → Business Service（业务服务：唯一数据入口）
  → Database（数据库）
```

**铁律**：

1. 外部 AI **不得直连数据库**、不得执行任意 SQL；一切数据访问经 MCP 边界内的业务服务。
2. `task_scope.allow_database_access` / `allow_sql` 恒为 `false`（Schema 强制 required 字段）。
3. 结果必须 Schema 校验 + 大小限制后才可回写。
4. 任务包出平台前必须脱敏。

---

## 11. WorkBuddy Executor（WorkBuddy 执行器）

WorkBuddy 是**首选的外部 AI Executor**（executor 配置：workbuddy / external / auto）：

- **角色**：接收 AITaskPackage，执行多步任务（检索、推理、生成），返回结构化结果。
- **约束**：WorkBuddy 在 MCP 边界外工作，**只能**通过 MCP 提供的受控工具访问平台能力，没有任何数据库凭证，不知道也不需要知道数据库结构。
- **契约**：输入输出均以 aitaskpackage/v1 为准；超时、结果大小、成本受 constraints 限制。
- **可替换性**：由于契约标准化，WorkBuddy 可被任何兼容 AITaskPackage 的外部执行器替换（executor=external），平台侧零改动。

**实现状态**：设计定义阶段，未实现。

---

## 12. Business Integration（业务集成）

### 现状（V0.1 legacy，仍在运行）

```
routers/ai.py:148  ──┐
routers/ai.py:214  ──┼──► llm.chat_json() ──► OpenAI 兼容 API（直连）
routers/biddoc.py:248 ─┘
```

- `llm.py`：唯一 AI 适配器，含 6 个 OpenAI 兼容 PRESETS，环境变量 `LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_ENABLED` 可覆盖，`engine=simulated` 双通道保留。
- **TASK-001 未修改 llm.py 及任何调用点。**

### 目标（Phase 4 收口）

```python
# 业务代码目标形态（示意，当前未实施）
from ai.service import ai_service
result = await ai_service.execute(capability="bid_doc_parse", context={"text": doc_text})
```

3 处调用点按序逐个切换：`biddoc.py:248 → ai.py:148 → ai.py:214`，每切换一个立即回归验证。

---

## 13. Security Boundary（安全边界）

全架构安全边界汇总：

| # | 边界 | 规则 |
| --- | --- | --- |
| 1 | 密钥管理 | API Key 只以 `api_key_ref`（env/vault/file）引用，禁止明文入库；真实配置 gitignore |
| 2 | 数据库隔离 | 外部 AI 永不直连数据库，唯一入口 = MCP 边界内业务服务 |
| 3 | 任务范围 | task_scope 最小权限；allow_database_access / allow_sql 恒 false |
| 4 | 出站脱敏 | AITaskPackage 出平台前脱敏，不含全量数据与内部结构 |
| 5 | 入站校验 | 外部结果强制 Schema 校验 + 大小限制，校验失败丢弃并降级 |
| 6 | 认证授权 | Gateway 统一鉴权 + MCP 三层检查（Authentication / Authorization / Task Scope） |
| 7 | 永远可降级 | 任何 AI 故障（含外部执行失败）→ simulated 规则引擎兜底，业务不中断 |
| 8 | 成本护栏 | cost_guard 每日预算，超额 degrade / reject / notify |

---

## 14. Migration Strategy（迁移策略）

渐进式迁移，**每阶段结束旧功能必须仍可完整运行**，不搞一次性替换：

```
【现在】V0.1 基线 + TASK-001 配置骨架
  Business Router ──► llm.chat_json()            （3 处调用点，不动）
  packages/config/                                （Schema + 示例，无 runtime）

【Phase 1】Provider 抽象（新建，不改旧）
  llm.py 内部改调 ai/adapters/openai_compat.py

【Phase 2】AI Gateway 插入
  llm.py ──► gateway ──► adapter

【Phase 3】Model Router + Registry
  llm.py ──► gateway ──► router ──► registry ──► adapter

【Phase 4】AI Service 收口（业务逐个切换）
  Business Router ──► ai.service ──► gateway ──► router ──► registry ──► adapter
  切换顺序：biddoc.py:248 → ai.py:148 → ai.py:214，逐个回归验证

【Phase 5+】Agent Layer / External AI Execution / MCP / WorkBuddy Executor
  按能力逐个启用 external_ai 模式（routing.json 配置驱动）
  同时评估 PostgreSQL + Alembic 迁移（当前 SQLite 不变）

【终态】
  llm.py 降级为兼容垫片（deprecated），确认无引用后移除
  八层链路 + External AI Execution 双通道全量运行
```

**基础设施事实**（与 PROJECT_CONTEXT.md 第 10 节一致）：当前为 SQLite / FastAPI / React+Vite；Docker、PostgreSQL、Redis **均尚未建立**，仅存在于本文档与 roadmap 的规划描述中。

---

## 附：目标 vs 现状差距速查（2026-09-04 TASK-006 后）

| 层 | 目标 | 现状 |
| --- | --- | --- |
| ① Business Module | 声明能力 id | ✅ **经 AIService 调用**（3 处 legacy 调用点已迁移；能力驱动；legacy llm.py 降级为兼容垫片） |
| ② Agent Layer | 多步编排 | ❌ 未实现 |
| ③ AI Gateway | 统一入口 | ✅ **Core IMPLEMENTED**（协议+校验+边界+Runtime 集成） |
| ④ Model Router | 感知路由 | ✅ **Core IMPLEMENTED**（过滤+确定性排序+决策+fallback 链生成；不执行调用） |
| ⑤ Provider Registry | 服务方注册 | ✅ **IMPLEMENTED**（内存型 + Config Loader） |
| ⑥ Model Registry | 模型注册 | ✅ **IMPLEMENTED**（内存型 + Config Loader） |
| ⑦ Adapter | 协议归一 | ✅ **OpenAI-Compatible IMPLEMENTED**（SecretResolver + HttpTransport + Runtime；其余 Adapter 未实现） |
| ⑧ Business AI Service | 业务统一 AI 门面 | ✅ **IMPLEMENTED**（TASK-006，`backend/ai/service.py`；能力驱动 + legacy 三级桥） |
| ⑧ External Model | 多家接入 | ✅ **执行链路已建立**（Gateway → Runtime → Adapter → Transport；零真实网络，Fake Transport 验证全链路） |
| AITaskPackage | 标准任务包 | ❌ 仅格式定义（aitaskpackage/v1） |
| External AI Execution + MCP + WorkBuddy | 外部执行链路 | ❌ 仅 Schema 安全边界定义 |
