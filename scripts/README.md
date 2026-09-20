# scripts/ — 开发期验证与 E2E 脚本

这里归档的是历史里程碑（V1.0-04/15/18/26/27/28 等）真实跑通过的**验证脚本**，
用于守住「API 通 ≠ UI 点击通」「Mock ≠ Real」的工程纪律。它们**不是**自动化测试套件
（正式回归在 `backend/tests/`，由 pytest/CI 运行），而是需要本机环境（Chrome / venv /
真实后端）的半手工验收工具。

所有机器相关常量已参数化（环境变量覆盖 + 按脚本位置推导仓库根），仓库内不含任何
绝对路径或密钥。

## 目录

```
scripts/
├── e2e/      # 浏览器点击级 E2E（CDP 驱动本机 Chrome）
├── ops/      # 隔离的非生产运维演练（备份/恢复证据）
└── verify/   # MCP 全链路自检 / 配置路径验证 / 数据审计 / 连接器重信任
```

## 通用环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `BID_REPO_ROOT` | 按脚本位置推导（scripts 的上两级） | 仓库根，供 Python 脚本定位 backend/ |
| `BID_PYTHON` | 当前解释器 `sys.executable` | verify 脚本起子进程时用的 Python（建议托管 venv） |
| `CHROME_BIN` | `C:\Program Files (x86)\Google\Chrome\Application\chrome.exe` | Chrome 可执行路径 |
| `E2E_CDP_PORT` | 各脚本不同（9876~9879 / 9223，避开 Windows 保留段） | Chrome 远程调试端口 |
| `E2E_BASE_URL` | `http://127.0.0.1:5173` | 被测站点；compose 部署时设 `http://127.0.0.1:8000` |
| `E2E_USERDIR` | 系统临时目录（mkdtemp） | Chrome 隔离画像目录 |
| `E2E_REPORT` | 系统临时目录 | 文本报告输出路径 |

## e2e/（Node，需 Node 22+，脚本内用内置 WebSocket）

先准备被测站点：开发态在 `frontend/` 跑 `npm run dev`（5173），或
`E2E_BASE_URL=http://127.0.0.1:8000` 指向 compose 全栈。运行：

```bash
node scripts/e2e/browser_e2e.mjs      # 登录后逐页验证真实渲染（首页/企业/招标/评分/复盘/可观测…）
node scripts/e2e/login_debug.mjs      # 登录流程与 authState 调试（登录后需手动刷新那类缺陷）
node scripts/e2e/retro_e2e.mjs        # 复盘页 /retrospective 基础验证
node scripts/e2e/retro_click.mjs      # 复盘页点击：编排(不沉淀) → 人工确认(+1)
node scripts/e2e/retro_chain.mjs      # V1.0-27/28：编排自动挂接方案 → 真实评审/仿真产物 + Knowledge Gate
```

关键约定：React 受控输入须用原生 setter + input 事件；主内容区用 `.content` 选择器；
复盘 toast 约 2.6s 自动消失，**点击后必须高频轮询捕获，不能 sleep 后再读**。

## verify/（Python，用托管 venv 运行）

```bash
# MCP stdio 全链路（真实 DB + 与 WorkBuddy 相同的 mcp_transport.py 入口），含负向鉴权断言
python scripts/verify/mcp_e2e_check.py
python scripts/verify/mcp_e2e_full.py   # V1.0-03-R：WorkBuddy 作为 External AI Executor 全链路 + 知识闸门

python scripts/verify/verify_config_path.py  # V1.0-18：容器布局 packages/config 解析 + BID_CONFIG_DIR 覆盖
python scripts/verify/audit_demo.py          # 只读：打印示范租户的招标/要求/评分卡/方案/映射
python scripts/verify/audit_demo3.py         # 只读：审计招标 1/3 的评审与仿真产物
```

## ops/（只操作隔离临时数据）

```bash
python scripts/ops/backup_restore_drill.py --evidence /approved/path/restore-evidence.json
```

该演练使用临时 SQLite 与合成哨兵数据，真实调用应用备份/恢复函数并校验 integrity 与 SHA-256；
不接受生产数据库地址，不访问客户数据，证据文件路径必须由操作者显式指定。

> ⚠️ **`mcp_retrust.py` 是一次性运维工具**：它会**改写全局** `~/.workbuddy/mcp.json`
> 与 `mcp-approvals.json`（在 MCP server 的 env 键变更后重算信任哈希）。信任键算法：
> `sha256(command|args排序|env键名排序)::serverName`。仅在确需重信任时运行，并先备份两个文件。

## 安全说明

- 脚本不含 API key / token / 密码。MCP 侧的 `MCP_AUTH_TOKEN` 在运行时从用户环境读取
  （`mcp_e2e_check.py` 读注册表 `HKCU\Environment`，未配置则按 MISSING 处理）。
- 浏览器脚本只操作本地 Chrome 调试端口与 `127.0.0.1`，登录态落在临时画像目录。
