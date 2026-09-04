# packages/config — AI Provider / Model / Routing 配置层

> **TASK-001 交付物：配置骨架（Schema + 示例）。仅定义配置结构，不包含任何运行时代码。**

## 定位

本目录是「投标作战管控大数据一张图平台」AI 架构的**配置层基础设施**，对应目标八层链路中的 Provider Registry（⑤）/ Model Registry（⑥）的配置来源，以及 Model Router（④）的路由策略来源。

**核心原则（配置驱动）**：新增 / 切换 / 下线一个 Provider 或 Model，只需修改本目录下的 JSON 配置，**不改任何业务代码**。

## 目录结构

```
packages/config/
├── schema/
│   ├── provider.schema.json   # Provider 配置 Schema（密钥引用禁明文）
│   ├── model.schema.json      # Model 配置 Schema（成本/质量/延迟分级）
│   └── routing.schema.json    # 路由策略 + 执行模式 Schema（含 MCP 安全边界）
├── providers.example.json     # Provider 示例（11 家，覆盖全部目标接入类型）
├── models.example.json        # Model 示例（13 个，按 tier 分级）
├── routing.example.json       # 路由示例（5 个业务能力 + 降级链 + MCP task_scope）
└── README.md
```

## 三份配置的关系

```
providers.json（Provider：服务方）
      │  provider_id
      ▼
models.json（Model：模型，隶属 Provider）
      │  primary / fallback 引用 provider_id/model_id
      ▼
routing.json（Routing：业务能力 → 模型映射 + 执行模式 + 安全边界）
```

| 配置 | 职责 | 谁消费 |
| --- | --- | --- |
| `providers.json` | Provider 接入参数、密钥引用、限流、计费、健康探测 | Provider Registry（⑤） |
| `models.json` | 模型上下文窗口、能力标签、cost/quality/latency tier | Model Registry（⑥） |
| `routing.json` | 能力路由策略、fallback 链、降级模式、internal/external 执行模式、MCP task_scope | Model Router（④）+ AI Gateway（③） |

## 安全红线

1. **密钥不落明文**：`api_key_ref` 必须是 `env:<VAR>` / `vault:<path>` / `file:<path>` 引用，Schema pattern 强制校验。真实 `providers.json` 已列入 `.gitignore`，仓库只保留 `*.example.json`。
2. **外部执行最小权限**：`routing.json` 中 `execution.external_ai.task_scope` 的 `allow_database_access` / `allow_sql` **恒为 false**（架构安全边界：外部 AI 不得直连数据库，一切数据访问经 MCP 边界内的业务服务）。
3. **结果校验**：外部 AI 返回结果必须通过 Schema 校验（`require_schema: true`）且限制大小（`max_result_bytes`）。

## 使用方式（TASK-002+ 实现时）

```bash
# 复制示例为真实配置（不入库）
cp providers.example.json providers.json
cp models.example.json     models.json
cp routing.example.json    routing.json

# 设置密钥环境变量（示例）
export DEEPSEEK_API_KEY=sk-xxxx
```

运行时由 AI Gateway / Registry 加载并校验（加载器在后续 TASK 中实现，本目录不含运行时代码）。

## 明确不包含（NOT IMPLEMENTED）

- ❌ 任何 Python/JS 运行时代码（Adapter / Registry / Router / Gateway 实现均不在本目录）
- ❌ 真实密钥或连接配置
- ❌ MCP Server 连接细节（仅保留 `mcp_server_ref` 引用标识）
- ❌ apps/api 目录迁移（本目录独立于 backend/，为未来包化做准备）
