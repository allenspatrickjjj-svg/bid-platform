# WAVE2 AI Gateway 与 MCP 设计文档 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-AIMCP-001
> **配套文档**：WAVE2-PRD.md → WAVE2-ARCHITECTURE.md → WAVE2-DATA-MODEL.md → WAVE2-API-DESIGN.md → **本文** → WAVE2-DEVELOPMENT-ROADMAP.md
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`
> **文档性质**：DESIGN ONLY。禁 implementation / migration / commit / push / tag / deployment。唯一允许写入：`docs/wave2/`。

---

## 0. 铁律（前置）

| # | 铁律 | 本设计落点 |
|---|------|-----------|
| R1 | TENANT ISOLATION | MCP 工具输出 scope 裁剪；跨租户 404 |
| R2 | RBAC FAIL-CLOSED | auth_provider 解析失败 = 拒绝；submit_result 恒为 Recommendation |
| R3 | CANONICAL AUTHORITY | 工具数据源 = canonical 实体 |
| R4 | AI GATEWAY | 一切模型调用经 DefaultAIGateway；禁直连 / 禁硬编码模型 |
| R5 | MCP BOUNDARY | 外部执行器唯一入口；禁代理任意 HTTP 端点 |
| R6 | HUMAN GATE | deposit 须已 Human Accept 并产生 Final |
| R7 | NO FAKE SUCCESS | 验收以 wire log / 状态机 / CI 为证；degraded 必须诚实 |
| R8 | SECRETS | env: 引用；日志禁 prompt / Secret |
| R9 | AUTHORIZATION | 每阶段显式授权 |
| R10 | WRITE SCOPE | 本文纯设计 |

---

## 1. 设计目标

1. **RG-03 可验收**：把「契约就绪的 MCP + 派发生命周期」升级为「真实外部执行器端到端验收」，且每一步都有机械证据。
2. **双通道落地**：starsea 主 / volcark 备经配置生效，业务零感知。
3. **能力诚实化**：capability 状态可查询（CONFIGURED / FAIL_CLOSED / DEGRADED / UNAVAILABLE），禁伪造 ready。
4. **边界零退化**：WAVE1 已封版的 Gateway / Adapter / MCP 安全边界在真实集成压力下零回归。

---

## 2. 现有 AI 栈盘点（WAVE1 实测 — 零重构对象）

### 2.1 Runtime 六件套（`backend/ai/`）

| 组件 | 职责 | 硬边界（实测） |
|------|------|----------------|
| `gateway.py`（DefaultAIGateway） | 统一调用入口：AIRequest → 校验 → Registry → Adapter → AIResponse | 不做模型选择（provider/model 显式）；不读 Secret；不发网络；business-agnostic；stateless；日志只记 request_id/trace_id/provider/model/duration/成败 |
| `protocols.py` | AIGateway / ProviderAdapter / ModelRouter 协议 | 只定义接口；依赖方向 entities ← registries ← gateway/router → protocols |
| `provider_registry.py` | Provider 实体注册与状态 | provider_id 唯一；enabled 标志 |
| `model_registry.py` | Model 实体注册与 Provider 关系 | provider↔model 关系校验 |
| `router.py` | Model Router（能力→模型） | 按 routing.json 配置驱动 |
| `service.py` | 上层服务封装 | 只依赖协议 |

### 2.2 Adapter 四件套（`backend/ai/adapters/`）

| 组件 | 硬边界（实测） |
|------|----------------|
| `transport.py`（HttpTransport 协议 + HttpxTransport） | **唯一网络出口**；Authorization header 只存在于 Transport 内部 |
| `secrets.py`（SecretResolver + EnvSecretResolver） | `env:` 引用唯一实现；禁明文 |
| `openai_compat.py`（OpenAICompatibleAdapter） | 只按 `Provider.adapter` 分派（deepseek/qwen/zhipu/kimi 均可 openai_compat）；不访问 Registry；base_url 仅来自 Provider（AIRequest 禁指定 URL，防 SSRF） |
| `runtime.py`（ProviderAdapterRuntime） | Gateway 注入点；无自动 Retry / 无 Streaming / 无 Provider SDK |

### 2.3 MCP 服务器（`backend/mcp_transport.py` + `mcp_tools.py`）
- 协议：JSON-RPC 2.0 over stdio；`initialize → notifications/initialized → tools/list → tools/call`。
- 认证：`auth_provider` 可注入；凭证 → 身份（`MCPAuthContext`）；tools/call 必须携带凭证。
- 能力协商：`capabilities.tools.listChanged = False`（工具面稳定）。

---

## 3. MCP 工具面全景（18 工具 — WAVE1 实测）

### 3.1 数据获取类（7，scope 裁剪）
| 工具 | 用途 | 安全属性 |
|------|------|----------|
| get_task_package | 授权任务包 | Task Scope 内 |
| get_project_context | 项目上下文 | tenant+project 解析 |
| get_score_items | 评分项 | score_card_id 授权 |
| get_strategy | 策略 | strategy_id 授权 |
| get_products | 产品引用 | task_id scope |
| get_indicators | 指标引用 | task_id scope |
| get_knowledge_context | 知识上下文 | **最小权限：只含 allowed_document_ids** |

### 3.2 结果提交类（2，human-gated）
| 工具 | 用途 | 语义 |
|------|------|------|
| submit_result | 提交 AI 执行结果 | **Recommendation，非 Final** |
| update_job_status | Job 状态迁移 | 走状态机，禁任意跳转 |

### 3.3 执行器生命周期类（10，RG-03 主链路）
| 工具 | 状态机语义 |
|------|-----------|
| get_executor_contract | 注册契约（身份/lease/工具/生命周期） |
| list_claimable_dispatches | 本租户可领取/可恢复 attempt |
| claim_dispatch | 认领 → CLAIMED（executor=WorkBuddy） |
| heartbeat | lease 续约（首次 CLAIMED→RUNNING） |
| get_dispatch_context | task-scoped 最小必要上下文（**禁 dump 全库**） |
| submit_dispatch_result | 提交结果 → SUBMITTED（Recommendation） |
| get_dispatch_status | 状态与 lease 审计视图 |
| process_dispatch_submission | submit 后触发下游：AI Review + Score Simulation |
| deposit_dispatch_knowledge | 沉淀知识（**须已 Human Accept 并产生 Final**） |
| retry_dispatch | 失败/过期 attempt 重试（新建 READY attempt） |

### 3.4 状态机（attempt）
```
READY ──claim──▶ CLAIMED ──heartbeat(首次)──▶ RUNNING ──submit──▶ SUBMITTED
  ▲                  │                          │
  │                  │ lease 过期               │ 处理失败
  └────retry─────────┴──────────────────────────┘
                        SUBMITTED ──process──▶ PROCESSED ──(Human Accept + Final)──▶ deposit
```

---

## 4. Provider 配置模型（双通道）

### 4.1 配置形态（实测）
```jsonc
// packages/config/providers.json
{ "providers": [{
    "id": "starsea", "adapter": "openai_compat", "enabled": true,
    "base_url": "https://starseaapi.com/v1",
    "api_key_ref": "env:STARSEA_API_KEY",   // 禁明文
    "capabilities": [...]
}]}
```

### 4.2 WAVE2 双通道目标配置（PROPOSED）

| 通道 | 角色 | provider id | base_url | api_key_ref | 模型例 |
|------|------|-------------|----------|-------------|--------|
| 主 | starsea | `starsea` | `https://starseaapi.com/v1` | `env:STARSEA_API_KEY` | `deepseek-v4-flash`（已验证可用） |
| 备 | volcark | `volcark` | `https://ark.cn-beijing.volces.com/api/plan/v3` | `env:VOLCARK_API_KEY` | 方舟 Agent Plan 模型族 |

**规则**：
- 通道切换 = providers.json `enabled` + routing.json `primary/fallback`，**代码级零改动**（ADR-W2-003）。
- 密钥仅 host env 注入；缺失 = capability 诚实 FAIL_CLOSED（`api_key_not_injected`），禁 mock 成功。
- 业务代码只声明 capability id，不感知通道与模型。

### 4.3 路由配置（routing.json 实测形态）
```jsonc
"capabilities": {
  "bid_doc_parse": { "strategy": "quality_first", "execution_mode": "internal_model",
    "primary": "starsea/deepseek-v4-flash", "fallback": ["qwen/qwen-max", "kimi/moonshot-v1"],
    "degraded": "simulated", "required_capabilities": ["json_mode", "long_context"],
    "timeout_seconds": 180 }
}
// task_scope.allow_database_access / allow_sql 恒为 false（架构安全边界）
```

**WAVE2 治理注记（PENDING）**：`degraded: "simulated"` 语义与「禁伪造」铁律存在张力——simulated 输出必须**显式标注为模拟**且禁进入正式态（禁当真实 AI 结果消费）。默认推荐：WAVE2 将 degraded 语义收敛为「诚实降级 + 显式标识」，simulated 仅在测试/演示环境显式开启。

---

## 5. MCP 认证模型（auth_provider）

### 5.1 解析链（实测）
```
tools/call（带 credential）
  → auth_provider(credential)
      → _default_auth_provider / _launcher_auth_provider（可注入）
      → MCPAuthContext（tenant_id / tenant_user_id 或 executor 身份）
  → 失败 = fail-closed 拒绝
```

### 5.2 设计要点
- **标准 MCP Client（含 WorkBuddy）只能通过 tool arguments 传凭证**（WAVE1 真实缺陷修复背景）→ launcher auth provider 兼容该形态。
- 凭证解析 = 身份证明；解析出的租户 = 唯一信任租户；客户端声明 tenant_id 无效。
- 外部执行器身份 ≠ 人类 TenantUser：executor 经 `executor` 字段标识（如 WorkBuddy），禁冒充人类操作者。
- **human executor 拒绝**：`_deny_human_executor` 保持（WAVE1 实测存在），WAVE2 不得回归。

---

## 6. 外部执行器生命周期（RG-03 验收设计）

### 6.1 验收主链路（happy path — 机械证据清单）

| 步骤 | 动作 | 证据 |
|------|------|------|
| 1 | initialize + tools/list | wire log：initialize 响应 + 18 工具清单 |
| 2 | get_executor_contract | 契约 JSON（身份/lease/工具/生命周期） |
| 3 | list_claimable_dispatches | 租户内 attempt 列表 |
| 4 | claim_dispatch | attempt → CLAIMED；executor=WorkBuddy |
| 5 | heartbeat | CLAIMED → RUNNING；lease_expires_at 续期 |
| 6 | get_dispatch_context | task-scoped 上下文（禁全库） |
| 7 | submit_dispatch_result | → SUBMITTED；submission_digest 落库 |
| 8 | get_dispatch_status | 状态 + lease 审计视图 |
| 9 | process_dispatch_submission | → PROCESSED；触发 AI Review + Score Simulation |
| 10 | 人工确认（Human Accept） | AgentConfirmation 凭据；产生 Final |
| 11 | deposit_dispatch_knowledge | 知识入库（带 source_attempt_id） |
| 12 | retry_dispatch（异常路径） | 新 READY attempt 关联原 dispatch |

### 6.2 异常路径证据
| 场景 | 预期 | 证据 |
|------|------|------|
| 无效凭证 tools/call | fail-closed 拒绝 | wire log 错误响应 |
| lease 过期后 heartbeat | 拒绝 / 需 retry | 状态查询 |
| 重复 submit（同 idempotency_key） | 幂等，不产生重复 attempt | DB 唯一性 |
| human executor claim | 拒绝 | API 403/404 |
| 未 Human Accept 直接 deposit | 拒绝 | API 错误 |

### 6.3 验收门（RG-03 Exit Criteria）
- G-A1：真实 WorkBuddy Desktop（或降级：脚本化 CLI 执行器）完成 §6.1 全链路。
- G-A2：全部证据为机械产物（wire log 原文 / API 响应 / DB 状态），非叙述性总结。
- G-A3：零 fake：无 mock 成功、无伪造状态、无跳过人工门。
- G-A4：starsea 主通道真实调用成功（A-07）；volcark 备通道切换成功（A-08）。
- G-A5：验收报告含可复现命令与原始输出摘录。

---

## 7. Human Gate 语义（永久）

| 规则 | 说明 |
|------|------|
| H1 | submit_result / submit_dispatch_result = Recommendation，永不是 Final |
| H2 | deposit_dispatch_knowledge 的前置 = 已 Human Accept 且已产生 Final（WAVE1 实测约束） |
| H3 | AI 建议页面必须明示「AI 建议 ≠ 正式分析/评分」，确认后才进正式态 |
| H4 | 模拟分 ≠ 最终分（ScoreSimulation 语义保持） |
| H5 | 人工确认凭据 = AgentConfirmation（状态表）+ AgentConfirmationEvent（事件） |

---

## 8. 失败与降级语义（诚实矩阵）

| 失败模式 | 语义 | 客户端表现 | 禁做 |
|----------|------|-----------|------|
| 密钥未注入 | FAIL_CLOSED | capability=UNAVAILABLE + reason | 禁 mock 响应 |
| provider 网络故障 | DEGRADED | 诚实降级提示 + 可切备用 | 禁伪造成功 |
| capability 未配置 | FAIL_CLOSED（WAVE1 现状） | 诚实 fail-closed | 禁假进度 |
| 模型超时 | 失败（可重试，非无限） | 错误 + duration 记录 | 禁无限 retry |
| MCP 凭证无效 | FAIL CLOSED | 工具调用拒绝 | 禁放行 |
| 跨租户访问 | FAIL CLOSED | 404 | 禁泄露存在性 |
| simulated degraded | 显式模拟标识 | 明示「模拟输出」 | 禁冒充真实 |

---

## 9. 可观测性（AI 维度）

| 维度 | WAVE1 已有 | WAVE2 增强 |
|------|-----------|-----------|
| 指标 | ai_metrics（成败/duration） | + provider_id / model_id / capability / channel |
| 追踪 | AITrace | + 外部 attempt 链路（dispatch→attempt→deposit） |
| 控制台 | AI Platform Console（V1.0-58） | capability 状态面板（API-1 消费） |
| 告警 | ai_alerts（V1.0-57） | 通道故障 / lease 大面积过期告警 |

**禁记**：prompt 全文、Secret、完整业务 payload、Authorization header。

---

## 10. RG-03 验收环境与 DB 安全

| 规则 | 说明 |
|------|------|
| E1 | 验收用独立临时 SQLite（每 spec 一库一 uvicorn，Playwright 隔离模型） |
| E2 | DB safety proof 前置：仅测试库 + 无竞争 pytest |
| E3 | 密钥 host env 注入；验收日志脱敏 |
| E4 | Windows Playwright worker 禁 spawn 子进程 / 禁 HTTP 客户端（历史 300s 强杀教训）→ backend 生命周期在 globalSetup；本地受阻时以 Linux CI 为最终门禁 |
| E5 | E2E 跑 dist 构建产物（改前端先 vite build） |

---

## 11. 已明确 vs 待定

### 11.1 已明确（CONFIRMED）
- AI 栈六件套 + Adapter 四件套硬边界（§2）零重构。
- MCP 18 工具面与状态机（§3）。
- 双通道目标配置（§4.2）：starsea 主 / volcark 备，配置级切换。
- auth_provider 模型与 human executor 拒绝（§5）。
- RG-03 全链路证据清单与退出门（§6.3）。
- Human gate 五规则（§7）与诚实降级矩阵（§8）。

### 11.2 待定（PENDING）+ 默认推荐
| # | 待定项 | 默认推荐 | 关联 |
|---|--------|----------|------|
| P1 | degraded=simulated 语义 | 收敛为「诚实降级 + 显式模拟标识」；simulated 仅测试/演示显式开 | §4.3 |
| P2 | 验收执行器客户端 | WorkBuddy Desktop 优先；受阻降级脚本化 CLI 执行器 | PRD P3 |
| P3 | volcark enabled 默认值 | true（备用即就绪），主通道由 routing 决定 | ADR-W2-003 |
| P4 | 执行器注册表 | 不新增表；get_executor_contract 契约即注册 | DATA C-1 |
| P5 | streaming / retry 支持 | WAVE2 不引入（Adapter 硬边界保持） | ADR-W2-001 |

---

## 12. HARD STOP

- 本文档不授权任何实现 / 配置变更 / 提交 / 推送 / 标记 / 部署。
- RG-03 验收门（§6.3）= PROPOSED exit criteria，待 Architecture Controller accept。

**WAVE2_AI_GATEWAY_MCP_STATUS = DRAFTED（pending Architecture Controller review）**
