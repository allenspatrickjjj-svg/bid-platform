# BID-PLATFORM WORK HANDOFF

## Ownership

Previous Writer:
WorkBuddy

Next Writer:
UNASSIGNED

Handoff Status:
ACTIVE

Reason:
normal

> 注：git author 均为 `Louka <louka@workbuddy.ai>`，无法从提交元数据区分执行器。
> 本 HANDOFF 由 WorkBuddy 在 V1.0-47（Phase 10.2 可视化流程编排）完成后写入。

## Repository

Repository:
D:\bid-platform\bid-platform

Branch:
master

HEAD:
93e0f55

Working Tree:
clean

## Current Roadmap Position

Phase:
Phase 10 — Workflow

Version / Task:
V1.0-47 — Phase 10.2 可视化流程编排

Task Status:
COMPLETED

下一硬性未完成项：**Phase 10.3 投标流程模板**
（Phase 10 顺序：10.1 引擎 ✅ V1.0-45 → 10.2 可视化 ✅ V1.0-47 → 10.3 模板 → 10.4 AI Agent 联动）

## Completed In Current Task

- `backend/workflow_runtime.py`（198 行）：可信装配层，把确定性、无副作用的编排原语
  注册进 10.1 引擎 —— 动作 `input.echo` / `context.info` / `text.uppercase` /
  `text.length` / `merge.dependencies` / `assert.required`；条件 `always` /
  `input.flag` / `has.dependencies`；并导出目录元数据与 `build_registry()`。
- `backend/routers/workflow.py`（213 行）：`GET /api/workflow/catalog`、
  `POST /api/workflow/validate`、`POST /api/workflow/run`；不信任请求体、
  未注册动作 400、畸形载荷 400（不 500）、节点 ≤50、入参 ≤20000 字符、输出截断预览；
  身份取服务端会话 + 租户成员关系。
- `backend/tests/test_workflow_api.py`（277 行）：**27 passed**。
- 前端：`frontend/src/pages/WorkflowDesigner.jsx`（404 行，`/workflow` 工作台）、
  `api.js` 3 个方法、`App.jsx` 路由与侧边栏入口、`styles.css` 编排样式段。
- 文档：`docs/V1.0-47-visual-orchestration.md`；`docs/roadmap.md`（Phase 10 → ◑、
  10.1/10.2 标 ✅）；`PROJECT_CONTEXT.md`（V1.0-46 / V1.0-47 条目 + 最后更新行）。
- 前一 TASK：V1.0-46 双执行器协议（`463eb5d`）已建立，本 TASK 按该协议执行。

## Current Uncommitted Work

NONE

## Tests Already Run

Focused:
`pytest tests/test_workflow_engine.py tests/test_workflow_api.py` → exit 0

Full:
**733 passed**（60 个测试文件），exit 0（基线 706 → +27）

Strict:
`-W error` + 三条例外 → exit 0

Compile:
`compileall workflow_runtime.py routers/workflow.py tests/test_workflow_api.py` → exit 0

Security:
新增文件无 API key / token / password / secret 泄漏；`git diff --check` exit 0

Architecture:
`workflow_runtime.py` 仅依赖标准库与 `workflow`；`routers/workflow.py` 不 import
SQLAlchemy / Session / httpx / Provider / Adapter / MCP，不写数据库

Real E2E:
独立临时库（`DATABASE_URL=sqlite:///<tmp>`）起 uvicorn → `/api/health` 200；
真实 HTTP 17 项断言全过（目录 / 分层校验 / 循环 400 / 未注册动作 400 / 成功运行 /
fail-closed 阻断 / 条件跳过 / 未登录 401 / 身份不可伪造）。真实开发库未被动（54 表、3/6/3）

Frontend build:
`vite build` → 69 modules，exit 0

## Known Failures

NONE

## Exact Resume Point

V1.0-47（Phase 10.2 可视化流程编排）已完整实现、验证并 commit（`93e0f55`），
工作树 clean。当前停在 **Phase 10.2 完成、Phase 10.3 尚未开始**。

## Next Exact Step

启动 **Phase 10.3 投标流程模板**：先只读审计现有投标业务链路与 `workflow_runtime`
装配契约，确定「立项 → 解析 → 选型 → 报价 → 出稿 → 复核」模板的最小可用范围；
真实动作必须通过 `workflow_runtime.build_registry()` 注册，涉及工具调用的动作
**必须**经 Agent Tool Registry，不得在装配层直连数据库或外部 HTTP；
不得绕过 10.1 引擎的 DAG 校验与 fail closed 语义。

## Suggested Next Command

```bash
cd D:/bid-platform/bid-platform
git log --oneline -5
cat docs/roadmap.md              # Phase 10 表
cat backend/workflow_runtime.py  # 装配契约
cat backend/workflow.py          # 引擎契约
```

Python 解释器绝对路径（如跑测试）：
`C:\Users\louka\.workbuddy\binaries\python\envs\default\Scripts\python.exe`

## Files Currently In Scope

- `backend/workflow_runtime.py`（10.2 已建，10.3 会在此注册真实动作）
- `backend/workflow.py`（引擎，10.1 已完成）
- `backend/routers/workflow.py`
- `frontend/src/pages/WorkflowDesigner.jsx`
- `docs/V1.0-47-visual-orchestration.md`
- `WORK_HANDOFF.md`

## Do Not Repeat

- 已完成：workflow engine 实现与 14 项单测（V1.0-45，不要重写）
- 已完成：可视化编排工作台 + catalog/validate/run + 27 项 API 测试（V1.0-47，不要重写）
- 已完成：双执行器协议建立（V1.0-46，不要重写）
- 已完成：V1.0-42 引用溯源 / V1.0-43 Tool Registry / V1.0-44 投标工具集 / V1.0-37 集中配置
- 不要启动 Phase 9.3/9.4：身份桥未裁决，属 ARCHITECTURE BLOCKER
- 不要改数据库 schema、AIJob 状态机、Tenant/RBAC 或 legacy identity
  （10.1/10.2 frozen boundary 延续：编排定义体不落库）

## Blockers

Phase 9.3 对话式投标助手 = **ARCHITECTURE BLOCKER**
（legacy `User` ↔ `TenantUser` 身份桥需架构裁决，见
`docs/phase-9.3-identity-blocker.md`；9.3 与依赖同一可信身份链的 9.4 暂停）。
该阻塞**不影响** Phase 10.x 独立工作。

## Architecture / Security Notes

- 引擎与装配层不访问数据库、SQL、Provider、Model、Adapter、MCP 或外部 HTTP。
- 编排定义由前端持有（JSON 导入导出），服务端**无状态**：不落库、不改 schema。
- 服务端权威：请求体定义一律重新构造校验；未注册动作 / 畸形载荷 400；身份不可由请求体伪造。
- 未来工具动作必须通过 Agent Tool Registry，不得绕过。
- 不改 Recommendation / Final / Human Accept 与 Knowledge Gate。
- 全量回归稳定基线：**733 passed**（V1.0-47 时点，60 个测试文件）。
- 双执行器：任意时刻单一 ACTIVE WRITER；本机锁 `.agent/ACTIVE_WRITER`（不提交 Git）。

## Handoff Timestamp

2026-09-11 10:46 +08:00
