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
> 本 HANDOFF 由 WorkBuddy 在 V1.0-48（Phase 10.3 投标流程模板）完成后写入。

## Repository

Repository:
D:\bid-platform\bid-platform

Branch:
master

HEAD:
89f4fa8

Working Tree:
clean

## Current Roadmap Position

Phase:
Phase 10 — Workflow

Version / Task:
V1.0-48 — Phase 10.3 投标流程模板

Task Status:
COMPLETED

下一硬性未完成项：**Phase 10.4 与 AI Agent 联动（节点可挂 AI 能力 / 工具动作）**
（Phase 10 顺序：10.1 引擎 ✅ V1.0-45 → 10.2 可视化 ✅ V1.0-47 →
10.3 模板 ✅ V1.0-48 → 10.4 Agent 联动）

## Completed In Current Task

- `backend/bid_workflow.py`（新增，约 250 行）：**声明式、无存储**的投标流程模板目录。
  - `bid.standard` 标准投标流程：立项 → 解析 → 选型 → 报价 → 出稿 → 复核 → 定稿交付（7 节点）。
  - `bid.lean` 小额快速投标流程：立项 → 解析 → 选型 → 报价 → 出稿（5 节点，免复核）。
  - `STAGES` 阶段注册表（动作 / 输入契约 / 工具绑定声明 / 风险等级）、
    `list_templates()` / `get_template()` / `template_tool_bindings()` / `instantiate()`；
    **导入即 `_self_check()`**：模板引用的动作 / 条件必须已在 `workflow_runtime` 注册。
- `backend/workflow_runtime.py`（扩展）：注册六阶段**真实确定性动作**
  `bid.stage.initiate` / `.parse` / `.select` / `.quote` / `.draft` / `.review` / `.deliver`
  （实际是 7 个动作，其中 6 个对应 roadmap 六阶段 + 1 个交付闸门），
  以及条件 `bid.review.enabled`；`ACTION_SPECS` / `CONDITION_SPECS` 增加 `category: 投标` 条目。
  动作只读运行入参与上游结果，不写库、不发 HTTP；入参不合法即抛错 → 引擎 fail closed。
- `backend/routers/workflow.py`（扩展）：
  - `GET  /api/workflow/templates` —— 模板目录（阶段 / 依赖 / 输入契约 / 工具绑定）。
  - `POST /api/workflow/templates/{template_id}/instantiate` —— **服务端权威实例化**：
    只接受 `workflow_id` / `name` 覆盖，节点结构由服务端蓝图决定；未知模板 404、
    越界 / 类型错误 400、服务端蓝图自身不可校验 500（不用 400 掩盖装配缺陷）。
- `backend/tests/test_bid_workflow_templates.py`（新增）：**71 passed**（含参数化）。
- 前端：`api.js` 增 `getWorkflowTemplates` / `instantiateWorkflowTemplate`；
  `WorkflowDesigner.jsx` 调色板顶部新增「从投标流程模板新建」下拉 + 载入逻辑；
  `styles.css` 增 `.wf-template-select`。
- 文档：`docs/V1.0-48-bid-workflow-templates.md`；`docs/roadmap.md`（Phase 10 表 10.3 → ✅、
  当前指针 → V1.0-48）；`PROJECT_CONTEXT.md`（V1.0-48 条目 + 最后更新行）。

## Current Uncommitted Work

NONE

## Tests Already Run

Focused:
`pytest tests/test_workflow_engine.py tests/test_workflow_api.py tests/test_bid_workflow_templates.py` → exit 0

Full:
**804 passed**（61 个测试文件），exit 0（基线 733 → +71）；
junit 复核 `testcases=804 / failures=0 / errors=0 / skipped=0`

Strict:
`-W error` + 三条例外 → exit 0

Compile:
`compileall bid_workflow.py workflow_runtime.py routers/workflow.py tests/test_bid_workflow_templates.py` → exit 0

Security:
新增 / 修改文件无 API key / token / password / secret 泄漏；`git diff --check`（含 `--cached`）exit 0

Architecture:
`bid_workflow.py` 仅依赖标准库 + `workflow_runtime`；`workflow_runtime.py` 仍不 import
SQLAlchemy / Session / requests / httpx；`routers/workflow.py` 不写数据库

Real E2E:
独立临时 SQLite（`DATABASE_URL=sqlite:///D:/bid-platform/_e2e48/e2e.db`）+ 真实 uvicorn →
`/api/health` 200；**真实 HTTP 18 项断言全过**（401 / 模板目录 / 7 个 `bid.stage.*` 目录项 /
未知模板 404 / 超长名称 400 / 实例化 7 节点分层 / 服务端校验 / 全链路 succeeded /
交付闸门输出 / Decimal 到分 260000.0 + 23.08 / 复核失败 → 交付 blocked /
免复核 → 复核 skipped + 交付 completed / 立项失败 → 下游 6 节点全 blocked /
bid.lean 出稿为终态 / 请求体身份被忽略）。真实开发库未被改动（**54 表**、行数一致）。
临时目录已送回收站。

Frontend build:
`vite build` → 69 modules，exit 0

## Known Failures

NONE

> 踩坑记录（非项目缺陷）：给 pytest 传 `--basetemp=/tmp/<name>` 时，在 Git Bash 下
> 会被解析为 `D:\tmp\<name>`；若父目录 `D:\tmp` 不存在，pytest 的 `tmp_path` 夹具会
> 以 `FileNotFoundError` 在 **setup 阶段**批量报错（本次首轮全量跑出约 25 个 setup error）。
> 处理：`--basetemp=D:/<name>`（父目录为盘根，必然存在）。判据仍以 exit code 为准。

## Exact Resume Point

V1.0-48（Phase 10.3 投标流程模板）已完整实现、验证并 commit（`89f4fa8`），
工作树 clean。当前停在 **Phase 10.3 完成、Phase 10.4 尚未开始**。

## Next Exact Step

启动 **Phase 10.4 与 AI Agent 联动**（节点可挂 AI 能力 / 工具动作）。**先只读审计**：

1. 读 `docs/phase-9.3-identity-blocker.md` —— 10.4 若要让节点执行 Agent 工具，
   **必须**先解决 legacy `User` ↔ `TenantUser` 身份桥；`rbac.permissions_of_user`
   （`rbac.py:259`）只识别 `TenantUser`，而 HTTP 会话主体是 legacy `User`。
2. 读 `backend/bid_workflow.py:STAGES` 里的 `tool_binding` 声明 —— 那是 10.4 的绑定清单
   （`bid.project.lookup` / `bid.product.search` / `bid.cost.calculate` / `bid.task.create`），
   其中 `bid.task.create` 是 WRITE，必须有人工确认器才放行。
3. 读 `backend/ai/agent/bid_tools.py` 与 `runtime.py:execute_tool()` —— 工具执行入口与门禁。
4. 建议顺序：**先裁决身份桥**（或先做仅针对显式可信身份上下文的工具节点，且明确禁止
   由 legacy 会话直接触发写工具），再在 `workflow_runtime` 注册 `bid.tool.*` 动作，
   通过注入的 invoker 调用 `AgentRuntime.execute_tool`，装配层仍不 import 数据层。

红线：不得为「让 10.4 跑起来」而绕过 RBAC / Task Scope / 人工确认；
不得把工具执行硬接到 legacy 会话身份上形成「必然 fail-closed 的假功能」。

## Suggested Next Command

```bash
cd D:/bid-platform/bid-platform
git log --oneline -5
cat docs/phase-9.3-identity-blocker.md
cat docs/V1.0-48-bid-workflow-templates.md     # 决策记录：为何本阶段不执行工具
sed -n '1,80p' backend/bid_workflow.py        # STAGES 与 tool_binding
grep -n "def execute_tool" -A 15 backend/ai/agent/runtime.py
```

Python 解释器绝对路径（如跑测试）：
`C:\Users\louka\.workbuddy\binaries\python\envs\default\Scripts\python.exe`
（注意：`--basetemp` 用 `D:/<name>` 形式，勿用 `/tmp/<name>`）

## Files Currently In Scope

- `backend/bid_workflow.py`（10.3 新增：模板目录；10.4 会在此扩展工具绑定）
- `backend/workflow_runtime.py`（10.3 已注册 `bid.stage.*`；10.4 会注册 `bid.tool.*`）
- `backend/routers/workflow.py`
- `backend/tests/test_bid_workflow_templates.py`
- `frontend/src/pages/WorkflowDesigner.jsx`、`frontend/src/api.js`
- `docs/V1.0-48-bid-workflow-templates.md`
- `WORK_HANDOFF.md`

## Do Not Repeat

- 已完成：workflow engine 实现与 14 项单测（V1.0-45，不要重写）
- 已完成：可视化编排工作台 + catalog/validate/run + 27 项 API 测试（V1.0-47，不要重写）
- 已完成：投标流程模板 + 六阶段确定性动作 + templates/instantiate + 71 项测试（V1.0-48，不要重写）
- 已完成：双执行器协议建立（V1.0-46，不要重写）
- 已完成：V1.0-42 引用溯源 / V1.0-43 Tool Registry / V1.0-44 投标工具集 / V1.0-37 集中配置
- 不要启动 Phase 9.3/9.4：身份桥未裁决，属 ARCHITECTURE BLOCKER
- 不要改数据库 schema、AIJob 状态机、Tenant/RBAC 或 legacy identity
  （10.1/10.2/10.3 frozen boundary 延续：编排定义体与模板均不落库）

## Blockers

Phase 9.3 对话式投标助手 = **ARCHITECTURE BLOCKER**
（legacy `User` ↔ `TenantUser` 身份桥需架构裁决，见
`docs/phase-9.3-identity-blocker.md`；9.3 与依赖同一可信身份链的 9.4 暂停）。

**该阻塞现在同时是 Phase 10.4 的前置条件**：10.4 若要节点执行 Agent 工具，
授权判定链必须建立在可信身份之上；当前 legacy 会话身份下 RBAC 恒为拒绝。
10.1 / 10.2 / 10.3（纯确定性编排）不受影响。

## Architecture / Security Notes

- 引擎与装配层不访问数据库、SQL、Provider、Model、Adapter、MCP 或外部 HTTP。
- 编排定义由前端持有（JSON 导入导出），服务端**无状态**：不落库、不改 schema。
- 模板同样不落库；服务端权威实例化只接受 `workflow_id` / `name`，节点结构不可注入。
- 服务端权威：请求体定义一律重新构造校验；未注册动作 / 畸形载荷 400；身份不可由请求体伪造。
- 未来工具动作必须通过 Agent Tool Registry，不得绕过；WRITE / EXTERNAL 必须有可信人工确认。
- 不改 Recommendation / Final / Human Accept 与 Knowledge Gate。
- 全量回归稳定基线：**804 passed**（V1.0-48 时点，61 个测试文件）。
- 双执行器：任意时刻单一 ACTIVE WRITER；本机锁 `.agent/ACTIVE_WRITER`（不提交 Git）。

## Handoff Timestamp

2026-09-11 11:58 +08:00
