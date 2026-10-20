# WAVE2-AI-GATEWAY-IMPLEMENT-001 报告

- TASK: TASK-V1.4.0-WAVE2-IMPLEMENT-001（AI Gateway Foundation，WAVE2 Phase A）
- AUTHORIZATION: CP-1 APPROVED
- BASELINE: HEAD `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27` / branch `master` / VERSION `1.2.0` / Migration `139001_commercial.py`
- DATE: 2026-10-12
- STATUS: **WAVE2_AI_GATEWAY_STATUS = COMPLETED**（验收 A–F 全满足；HARD STOP 遵守，未 commit / 未 push / 未 tag / 未 deploy）

---

## 1. Phase 0 基线检查（机械证据）

| 检查项 | 命令 | 结果 |
|---|---|---|
| HEAD 未变 | `git rev-parse HEAD` | `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27` ✅ 与任务期望一致 |
| 分支 | `git branch --show-current` | `master` ✅ |
| Working tree | `git status --short` | 无 tracked 修改（仅历史遗留 untracked 诊断脚本 + R1 产物 `docs/wave2/`）✅ |
| VERSION | `cat VERSION` | `1.2.0` ✅ 与任务一致 |
| Migration head | `ls backend/alembic/versions/` | `139001_commercial.py` 存在 ✅ 与任务声称的 139001 一致（注：摘要中"仅见 7 个迁移"为过期信息，实际树含 28 个迁移文件） |
| 路由碰撞 | `grep prefix backend/routers/ai.py` | 既有 `/api/ai` 端点为 knowledge-sources / config / test / documents / rewrite / strategy，**不含** `/health`、`/models` → 新增两端点零冲突 ✅ |
| 注册模式 | `grep include_router backend/main.py` | auth 无依赖直注册；PROTECTED 循环带依赖 → 新 infra 路由按 auth 模式单行注册 ✅ |

---

## 2. 命名空间适配决策（重要，任务建议结构的工程适配）

任务 Phase 1 建议结构为 `backend/ai/{gateway,protocols,registry,router,context,accounting}.py`。**实测该结构与 WAVE1 封版栈同名碰撞**：

- `backend/ai/gateway.py`（DefaultAIGateway）、`backend/ai/protocols.py`（AIGateway/ProviderAdapter/ModelRouter 协议）、`backend/ai/router.py`、`backend/ai/model_registry.py`、`backend/ai/provider_registry.py`、`backend/ai/entities.py` 等均为 WAVE1 SEALED 文件；
- 直接写入将**覆盖封版栈**，违反任务自身 HARD RULES「禁止修改 WAVE1 业务逻辑」及 ADR-W2-001「WAVE2 不做 AI 栈重构」。

**决策**：依据任务条款「必须适配现有 FastAPI 架构」，新骨架放入**新包 `backend/ai_infra/`**，保持任务要求的模块命名结构（protocols / registry / router / context / accounting / gateway / providers），与 WAVE1 零碰撞、零修改。测试目录同理适配为 `backend/tests/ai_infra/`（原因见 §6.3）。

---

## 3. Implemented files（实现清单）

### 3.1 新增包 `backend/ai_infra/`（11 个文件）

| 文件 | 职责（对应任务 Phase） |
|---|---|
| `__init__.py` | 包导出面（entities/context/accounting/protocols/registry/router/gateway/providers） |
| `entities.py` | ProviderDescriptor / ModelDescriptor / AIInfraRequest / AIInfraResponse；能力常量 analysis/generation/embedding（Phase 3） |
| `protocols.py` | `AIProvider` Protocol：generate() / stream() / health_check()（Phase 2） |
| `providers/base.py` | `AIProviderBase` ABC（抽象三方法）+ `ProviderError` + 确定性 token 估算启发式 |
| `providers/mock.py` | `MockProvider`：确定性内容、零网络、静态 mock 计价表、禁复读 prompt |
| `providers/__init__.py` | 导出 MockProvider 等；文档声明真实 Provider 属后续 Phase |
| `registry.py` | `ModelRegistry`：provider/model 注册 + 能力查询 + resolve 校验；`build_default_registry()`（Phase 3） |
| `router.py` | `ModelRouter`：**静态** task_type→(provider, model) 表，可注入；未知任务 fail-closed（Phase 4） |
| `context.py` | `AIExecutionContext`：tenant_id/user_id/task_type/request_id/trace_id；tenant 强制非空；`to_dict()` 脱敏（Phase 5） |
| `accounting.py` | `TokenUsage` + `TokenAccounting` 内存 mock sink：input/output/total_tokens、estimated_cost、provider、model、execution_id（Phase 6） |
| `gateway.py` | `AIGateway.execute()` 七步流程 + health()/describe_models() + `build_default_gateway()`（Phase 7） |

### 3.2 新增路由 `backend/routers/ai_infra.py`（Phase 8）

- `GET /api/ai/health` — Gateway 状态（provider 健康 / 注册计数 / 路由表 / 记账条数）
- `GET /api/ai/models?capability=` — 已注册模型清单，能力过滤，非法能力 400 + `error_code=invalid_capability`
- **无业务 AI 执行端点**（不开放 execute/generate）

### 3.3 唯一 tracked 修改 `backend/main.py`（2 处纯新增）

```diff
+from routers import ai_infra as ai_infra_router          # import 区追加
...
+# AI Gateway 基础设施只读端点（WAVE2-A）：无需登录、无 DB/网络依赖
+app.include_router(ai_infra_router.router)               # auth 同级注册
```

`git diff --check` exit 0；无任何既有行修改/删除。

### 3.4 新增测试 `backend/tests/ai_infra/`（7 文件）

| 文件 | 覆盖（任务 Phase 9 六项 + API） |
|---|---|
| `test_ai_infra_provider.py` | ① Provider 接口：Protocol/ABC 约束、确定性、禁复读 prompt、stream 一致性、health、token 启发式 |
| `test_ai_infra_registry.py` | ② Registry：默认表、三能力查询、重复注册拒绝、孤儿模型拒绝、能力非法拒绝、disabled 过滤 |
| `test_ai_infra_router.py` | ③ Router：三 task_type 静态路由、未知/空任务 fail-closed、目标不可用 fail-closed、能力不匹配 fail-closed、路由表可注入 |
| `test_ai_infra_context.py` | ④ Context 隔离：tenant/task_type/request_id 强制、trace_id 派生、frozen、脱敏视图、多租户区分 |
| `test_ai_infra_accounting.py` | ⑤ Accounting：字段校验、总量/分模型聚合、有界缓冲、类型拒绝 |
| `test_ai_infra_gateway.py` | ⑥ Gateway：七步流程、usage 落账、ID 回填、task_type 不一致拒绝、非 context 拒绝、无 provider 实例失败不落账、零 usage 合成 |
| `test_ai_infra_api.py` | Phase 8 接线：/health、/models、capability 过滤、400 校验、业务 AI 端点不存在（405/404） |

---

## 4. Architecture（架构说明）

### 4.1 依赖方向（无环）

```
entities ← accounting
entities ← context
entities + context ← protocols
protocols + entities + context ← providers/{base,mock}
entities ← registry
entities + registry ← router
entities + context + protocols + registry + router + accounting + providers ← gateway
```

### 4.2 execute() 七步流程（Phase 7 实现）

```
AIInfraRequest
  ↓ 1 Context Validate   context 类型校验 + request.task_type == context.task_type
  ↓ 2 Router             ModelRouter.route()：静态表 → registry.resolve_model → 能力校验
  ↓ 3 Provider           providers[provider_id].generate(request, context, model)
  |                      （实例缺失 → GatewayError，无静默回退）
  ↓ 4 Accounting         TokenAccounting.record(usage)；execution_id = request_id
  ↓ 5 Response           回填 request_id / trace_id，返回 AIInfraResponse
```

失败路径（上下文非法 / 任务未知 / 目标不可用 / provider 缺失）全部 **fail-closed 抛错且不落账**。

### 4.3 与 WAVE1 封版栈的关系

- 平行包、零 import 关系；WAVE1 `backend/ai/*` 与 `routers/ai.py` 一行未改（`git status` 证据）。
- 命名刻意区分：`AIInfraRequest/AIInfraResponse`（WAVE2）vs `AIRequest/AIResponse`（WAVE1）；`AIGateway.execute()`（WAVE2）vs `AIGateway.generate()`（WAVE1 协议）。
- 业务 AI 流量仍全部走 WAVE1 `/api/ai/*`（PROTECTED）；WAVE2-A 只加两个只读基础设施端点。

### 4.4 可扩展性（验收 C）

新增真实 Provider（OpenAI/Claude/Gemini/DeepSeek/豆包/WorkBuddy）只需：实现 `AIProviderBase`（或遵循 `AIProvider` 协议）→ 在 `build_default_gateway()` 的 providers 映射注册 → 在注册表登记 model 元数据。**Gateway / Router / Accounting / API 零改动**。路由表可经 `ModelRouter(routes=...)` 注入，为配置驱动路由预留。

---

## 5. Security review（Phase 10）

### 5.1 Tenant 隔离 — ✅ 强制

- `AIExecutionContext.__post_init__` 对 `tenant_id`（及 task_type/request_id）空值抛 `ExecutionContextError`——**构造即失败**，不存在无租户上下文；
- `AIGateway.execute()` 二次校验：拒绝非 `AIExecutionContext` 入参、拒绝 request/context task_type 不一致；
- 本 Phase 无任何接受 tenant 入参的 HTTP 端点（/health、/models 均不执行 AI），无租户注入面。
- 测试证据：`test_ai_infra_context.py`（4 项强制字段 + frozen + 脱敏）、`test_ai_infra_gateway.py`（rejects_missing_tenant / rejects_non_context / rejects_mismatch）。

### 5.2 API Key — ✅ 无明文

- `ProviderDescriptor` **设计上不含** api_key/base_url/Authorization 字段（docstring 明示）；
- 机械证据：`grep -riE "api_key|secret|password|bearer|credential" backend/ai_infra/` 仅 1 处命中，为 entities.py 文档字符串「api_key / base_url 等连接信息……不属于本骨架」的说明文字，无任何密钥变量/常量/环境读取；
- `ai_infra` 全包无 env 读取、无文件写入。

### 5.3 Provider 绕过 — ⚠️ 结构约束 + 已知限制（见 §7-L3）

- 协议签名强制 `(request, context, model)`：经协议调用必须携带上下文；
- HTTP 面只有 /health、/models，**不存在**可达 Provider 的执行端点（测试断言 POST /api/ai/execute|generate → 405，GET /api/ai/execute → 404）；
- 已知限制：作为进程内库，`MockProvider().generate(...)` 可被同进程代码直接调用而绕过记账——强制点在未来 Service 层统一经 `AIGateway.execute()`（本 Phase 无业务调用方，风险面为零）。

### 5.4 Logging — ✅ 零泄露

- `ai_infra` 全包 **无 logger/print**（机械证据：`grep -rnE "logger|logging|print\(" ai_infra/` 零命中）；
- `AIExecutionContext.to_dict()` 仅输出标识字段（tenant/user/task/request/trace/source），**排除 metadata**；
- MockProvider 响应内容只含 `[mock:model] task=… tenant=… digest=sha1[:12] input_chars=N`，绝不复读 prompt（两项测试断言）；
- 平台既有请求日志中间件只记录 method/path/status/duration，不含 body。

### 5.5 网络 — ✅ 零网络

- `grep -rnE "httpx|requests|urllib|socket|http.client|aiohttp" ai_infra/` 零命中；MockProvider 不发起任何连接，测试可离线运行。

---

## 6. Tests（Phase 9）

### 6.1 新增套件结果

```
$ pytest tests/ai_infra/ -q
60 passed in 3.06s（exit 0）
```

7 个文件全部通过；零网络、零 DB 依赖（TestClient 不触发 lifespan）。

### 6.2 全量回归（WAVE1 无破坏证明）

```
$ pytest -q（backend/ 全量，7m19s）
exit=0；进度点阵 1719 × '.'、0 个 F/E/s → 1719 passed, 0 failed, 0 errors
```

- 构成：WAVE1 既有 1659 + 本任务新增 60 = **1719 passed**（注：项目记忆中"491 passed"为 V1.0-31 旧 Phase 基线，当前树已演进至 1659）；
- 汇总行缺失为本环境已知怪癖（pytest -q），计数取自进度点阵机械统计 + exit code 权威门禁；
- 冒烟证据：WAVE1 `/api/ai/config` 仍返回 401（PROTECTED 未受影响）；`/api/ai/health`、`/api/ai/models` 200。

### 6.3 测试目录适配说明

任务建议 `tests/ai/`。实测若建 `backend/tests/ai/`：① 无 `__init__.py` 时扁平模块名 `test_gateway` 等与既有 `backend/tests/test_gateway.py`、`test_router.py`、`test_model_registry.py` **模块名碰撞**（pytest import file mismatch）；② 有 `__init__.py` 时包名 `ai` 会在 sys.path 上**遮蔽 WAVE1 `backend/ai` 包**，破坏既有测试。故定名 `backend/tests/ai_infra/`（无 `__init__.py`，全部用例文件以 `test_ai_infra_` 前缀保证全局唯一；`import ai_infra` 仍正确解析到 backend 包——常规包优先于命名空间包）。

---

## 7. Known limitations（已知限制）

| # | 限制 | 影响 / 后续 |
|---|---|---|
| L1 | Provider 仅 MockProvider；无真实 LLM 接入 | 本 Phase 设计目标（骨架 + 可扩展）；真实 Provider 属后续 Phase，届时经同一 AIProvider 边界接入 |
| L2 | Router 为静态表，无打分/权重/熔断/降级链 | 任务 Phase 4 明确「先实现 static routing」；表可注入，配置化属后续 |
| L3 | 记账为内存 mock sink，重启即丢失；进程内可直接调 Provider 绕过记账 | 后续 Phase 引入持久化 sink + Service 层统一入口；本 Phase 无业务调用方 |
| L4 | `/api/ai/health`、`/api/ai/models` 无需登录（与 /api/health 同级） | 只暴露静态基础设施信息（provider/model 名称、能力、健康布尔），无租户数据、无凭证；如需收紧可在后续加依赖 |
| L5 | token 计数为 4 字符≈1 token 的确定性启发式，非真实 tokenizer | 仅 mock 记账口径；真实 Provider 必须返回精确 usage |
| L6 | estimated_cost 用静态 mock 价格表（CNY/1K tokens） | 演示计费链路；真实计价以 Provider 账单为准 |
| L7 | 未创建任何 Alembic 迁移 | 本 Phase 零 schema 变更（纯内存骨架），符合任务约束 |

---

## 8. Acceptance criteria 逐项核验

| # | 标准 | 结果 | 证据 |
|---|---|---|---|
| A | WAVE1 代码无业务变化 | ✅ | `git status`：唯一 tracked 修改为 main.py 2 处纯新增；`backend/ai/*`、`routers/ai.py`、ResultsCenter/Bid Assembly/Tenant Resolver/Canonical Authority 零改动；全量回归 exit=0（1719 passed） |
| B | AI 调用统一入口 | ✅ | `AIGateway.execute()` 七步流程（§4.2）；本 Phase 无其他执行入口 |
| C | Provider 可扩展 | ✅ | AIProvider 协议 + ABC；新 Provider 零改 Gateway/Router/Registry/API（§4.4） |
| D | Router 存在 | ✅ | `ModelRouter` 静态路由三 task_type + fail-closed + 可注入（§3.1/§6.1） |
| E | Mock Provider 可运行 | ✅ | 60 passed 含 provider 行为 10 项；API 冒烟 200 |
| F | 测试通过 | ✅ | 新增 60 passed（7 文件）；全量回归 exit=0、1719 passed、0 failed |

---

## 9. HARD STOP 遵守证明

- ❌ commit：未执行（`git status` working tree 仍为本次改动未提交状态）
- ❌ push / ❌ tag / ❌ deploy：未执行
- ❌ WAVE2 Phase B：未启动
- ❌ 真实 LLM 调用 / ❌ 保存真实 API Key / ❌ 修改生产配置：均未发生（§5.2/§5.5 机械证据）
- ❌ 新增迁移 / 第 14 个 Commander 命令 / Public API：均未发生

---

## 10. 交付物路径

- 包：`backend/ai_infra/`（11 文件，含 providers/ 子包 3 文件）
- 路由：`backend/routers/ai_infra.py`
- 接线：`backend/main.py`（+2 行）
- 测试：`backend/tests/ai_infra/`（7 文件）
- 本报告：`docs/wave2/WAVE2-AI-GATEWAY-IMPLEMENT-001-REPORT.md`

**WAVE2_AI_GATEWAY_STATUS = COMPLETED**
