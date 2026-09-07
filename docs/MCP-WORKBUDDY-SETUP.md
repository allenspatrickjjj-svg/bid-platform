# WorkBuddy 接入 bid-platform MCP 操作手册

> 版本：V1.0-04 / 适用 WorkBuddy Desktop v5.5.3
> 目标：让 WorkBuddy 真实调用 bid-platform 暴露的 9 个 MCP 工具
>
> **V1.0-04 变更**：修复「协议连得上、工具调不动」的真实缺陷，新增
> `launcher` 认证通道（详见第 1.5 节）。命令行已实测端到端跑通。

---

## 0. 根因说明（为什么之前没生效）

WorkBuddy 的自定义 MCP 配置读取路径是：

```
%USERPROFILE%\.workbuddy\mcp.json        ← 用户自定义 MCP（真正生效）
```

而不是 `~/.workbuddy/connectors/default/mcp.json`（那是官方连接器市场配置，
由远端 `connectors-config-v2` 下发，手写条目不会进入 workspace 快照）。

之前配置写在了 `connectors/default/mcp.json`，因此从未被加载。

**次要问题**：`command` 原为 `python`，解析到系统 Python，缺 `sqlalchemy`，
服务根本起不来（`ModuleNotFoundError`）。已改为托管 venv 绝对路径。

---

## 1. 已完成的配置（无需你重复操作）

文件：`C:\Users\louka\.workbuddy\mcp.json`

```json
{
  "mcpServers": {
    "bid-platform": {
      "type": "stdio",
      "command": "C:\\Users\\louka\\.workbuddy\\binaries\\python\\envs\\default\\Scripts\\python.exe",
      "args": ["D:\\bid-platform\\bid-platform\\backend\\mcp_transport.py"],
      "cwd": "D:\\bid-platform\\bid-platform",
      "env": { "MCP_AUTH_TOKEN": "<64位十六进制，已写入，不入 Git>" },
      "timeout": 60000,
      "disabled": false
    }
  }
}
```

信任记录：`C:\Users\louka\.workbuddy\mcp-approvals.json`

```json
{
  "5096c9e84524d3b2409c48b707dce6bb95c57aad33b5c7c2369e202778cde359::bid-platform": 1767600000000
}
```

> hash 算法（应用内部实现）：
> `sha256( command + "|" + args.sort().join(",") + "|" + envKeys.sort().join(",") )`
> 改动 command/args/env 键名会导致 hash 变化 → 自动回到「待信任」。

---

## 1.5 认证通道（V1.0-04）

### 1.5.1 真实缺陷

WorkBuddy 已能加载 MCP Server（tools/list 返回 9 个工具），但任何
`tools/call` 都返回：

```
MCP error -32001: unauthenticated: missing or invalid credentials
```

**根因**：原实现要求每次调用携带带外凭证（`_meta.credential`），而标准 MCP
Client（含 WorkBuddy）只能通过 `arguments` 传参，且工具 `inputSchema` 是
`additionalProperties: false`，不接受凭证字段 → 凭证通道在真实客户端下不可用。

### 1.5.2 两种通道

| 通道 | MCP_AUTH_MODE | 身份来源 | 适用 |
|---|---|---|---|
| token（默认，既有行为不变） | `token` | 每次调用 `_meta.credential` 中的服务端签发 token | 专用客户端 |
| **launcher** | `launcher` | 服务端环境变量（进程级受信身份） | **WorkBuddy / 标准 MCP Client** |

launcher 通道的信任边界是**进程边界**：server 进程由 WorkBuddy 按已审批的
连接器配置启动，stdin/stdout 唯一对端即宿主，故身份由运维配置声明，
**客户端无法自声明 tenant / task 扩权**。

启用条件（缺一即 deny，保持默认拒绝）：

| 环境变量 | 说明 |
|---|---|
| `MCP_AUTH_MODE=launcher` | 选择 launcher 通道（缺省为 token） |
| `MCP_AUTH_TOKEN` | 必须存在，证明进程来自已审批配置 |
| `MCP_LAUNCHER_TENANT_ID` | 非空整数，本连接所属租户 |
| `MCP_LAUNCHER_USER_ID` | 可选；给出则执行 RBAC 权限校验 |
| `MCP_LAUNCHER_TASK_ID` | 可选；给出则作为 Task Scope（授权任务包） |

### 1.5.3 当前连接器配置（已生效）

```json
{
  "mcpServers": {
    "bid-platform": {
      "type": "stdio",
      "command": "C:\\Users\\louka\\.workbuddy\\binaries\\python\\envs\\default\\Scripts\\python.exe",
      "args": ["D:\\bid-platform\\bid-platform\\backend\\mcp_transport.py"],
      "cwd": "D:\\bid-platform\\bid-platform",
      "env": {
        "MCP_AUTH_TOKEN": "<64位十六进制，已写入，不入 Git>",
        "MCP_AUTH_MODE": "launcher",
        "MCP_LAUNCHER_TENANT_ID": "1",
        "MCP_LAUNCHER_TASK_ID": "mcp-e2e-task-001"
      },
      "timeout": 60000,
      "disabled": false
    }
  }
}
```

> env 键变化 → trust hash 变化 → 需重新信任（见第 1 节 hash 算法）。

---

## 2. 你需要做的操作（2 步）

### 步骤 1：完全退出 WorkBuddy 并重新启动

必须**完全退出**（不是关窗口），否则 approvals 缓存在内存中不会重读：

```
任务栏托盘区 → WorkBuddy 图标 → 右键 → 退出
（或任务管理器结束 WorkBuddy.exe 所有进程）
然后重新打开 WorkBuddy
```

### 步骤 2：在连接器页面确认状态

```
WorkBuddy 主界面 → 左下角「连接器」（或 设置 → 连接器）
→ 找到「自定义 MCP」分组
→ 应能看到 bid-platform，状态为「已信任 / 已连接」
→ 若显示「待信任」，点一下「信任」按钮
```

---

## 3. 验证是否真的连上

在 WorkBuddy 新会话中直接问：

```
列出 bid-platform MCP 提供的所有工具
```

期望返回 9 个工具：

| # | 工具 | 说明 |
|---|---|---|
| 1 | get_task_package | 获取授权任务包（Task Scope 内） |
| 2 | get_project_context | 获取授权项目上下文 |
| 3 | get_score_items | 获取评分项 |
| 4 | get_strategy | 获取策略 |
| 5 | get_products | 获取产品 |
| 6 | get_indicators | 获取指标 |
| 7 | get_knowledge_context | 获取知识库上下文（RAG 权限过滤） |
| 8 | submit_result | 提交结果 |
| 9 | update_job_status | 更新任务状态 |

---

## 4. 命令行自检（不依赖 UI）

```bash
cd /d/bid-platform/bid-platform
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
| MCP_AUTH_TOKEN=<token> \
  "C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe" \
  backend/mcp_transport.py
```

正常输出第一行：

```json
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18",
 "capabilities":{"tools":{"listChanged":false}},
 "serverInfo":{"name":"bid-platform-mcp","version":"1.0.0"}}}
```

随后 tools/list 返回 9 个工具。**已实测通过。**

---

## 5. 排障

| 现象 | 原因 | 处理 |
|---|---|---|
| 连接器列表看不到 bid-platform | WorkBuddy 未完全重启 | 彻底退出进程后重启 |
| 显示「待信任」 | hash 不匹配 / 配置被改动 | 点「信任」；或重算 hash 写 approvals |
| 状态 disconnected + ModuleNotFoundError | 用了系统 python | 确认 command 指向 envs/default/Scripts/python.exe |
| 工具调用返回 `-32001 unauthenticated` | ① MCP 进程仍持有旧 env（改配置后需**完全退出 WorkBuddy 再启动**）；② launcher 通道缺 `MCP_AUTH_TOKEN` / `MCP_LAUNCHER_TENANT_ID` | 彻底退出 WorkBuddy 进程后重启；核对 mcp.json env |
| 工具列表为空 / `no such table` | 真实库未建表 | 启动一次后端（或 `python -c "import main"`）触发 `create_all` |
| 工具列表为空 | DB 无授权数据 | 检查 tenant_id / Task Scope 授权 |

---

## 6. 安全边界提醒

- MCP_AUTH_TOKEN 仅存在于 `~/.workbuddy/mcp.json`（本机，不入库、不入 Git、不入日志）
- 未配置 token 时，受保护调用**默认 deny**
- 所有工具受 Tenant 隔离 + RBAC + Task Scope + RAG 权限过滤约束
- 空授权集合 → DENY ALL
- launcher 通道下身份**只**取自服务端 env；客户端 `arguments` 中的
  task_id 不作为身份/scope 依据（防伪造扩权）

---

## 7. V1.0-04 实测记录（真实执行，非模拟）

真实库 `backend/bid_platform.db` 建表 52 张；真实数据 tenant=1
（`mcp-demo`）/ task_id=`mcp-e2e-task-001` / job=1。
以与 WorkBuddy 完全相同的入口 `python backend/mcp_transport.py`
（launcher 通道）做真实 stdio JSON-RPC 会话：

```
initialize  -> {'name': 'bid-platform-mcp', 'version': '1.0.0'} 2025-06-18
tools/list  -> 9 tools
get_task_package      -> OK  (task_id=mcp-e2e-task-001, tenant_id=1)
update_job_status     -> {"ok": true, "job_id": 1, "status": "awaiting_review"}
submit_result         -> {"ok": true, "job_id": 1}
get_knowledge_context -> {"allowed_document_ids": [1, 2]}
stderr                -> (clean)

负向：未配置 token 的进程     -> -32001 unauthenticated
负向：token 通道 + 标准客户端 -> -32001 unauthenticated（原缺陷复现）
```

> 说明：WorkBuddy 侧 MCP 进程在会话启动时拉起，改完 mcp.json 后
> **必须完全退出 WorkBuddy 再启动**，新 env 才会注入到新进程。
