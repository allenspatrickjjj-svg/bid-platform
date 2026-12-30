# TASK-REPAIR-19 — 流程编排工作台

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL / BLOCKED（持久化需架构决策）** |
| 时间 | 2026-12-05 12:50–13:20 |
| 基线 | HEAD `f41e77c` |

## 1. 真实能力盘点（已核实）

| 能力 | 状态 | 证据 |
|---|---|---|
| 服务端动作目录 `GET /api/workflow/catalog` | 真实 | 页面加载成功 |
| 模板列表 `GET /api/workflow/templates` | 真实 | — |
| 服务端校验 `POST /api/workflow/validate` | 真实 | 校验有明确反馈 |
| 确定性试运行 `POST /api/workflow/run` | 真实 | 产出节点级结果（1423 字符结果区） |
| 模板实例化 `POST /api/workflow/templates/{id}/instantiate` | 真实 | — |
| 导出/导入 JSON、清空、加节点、删节点 | 真实（前端） | 按钮均有 handler |

**Chromium 验收 6/6**，且页面明确标注「试运行」，不冒充真实执行。

## 2. 为什么判 BLOCKED

`routers/workflow.py` 头部红线写得非常明确：

```
定义体**不落库**（不改任何 schema）
试运行是纯内存、无副作用：不写数据库、不调外部 HTTP / Provider / MCP
Agent 工具执行需要 legacy User ↔ TenantUser 身份桥（Phase 9.3 BLOCKER），属 Phase 10.4
```

数据库核实：**不存在任何 workflow 相关表**（`information_schema` 查询为空）。

因此"流程定义持久化 + 执行记录 + 项目关联"必须：
1. 新建 `workflow_definitions` / `workflow_runs` / `workflow_run_nodes` 表（Alembic 迁移）；
2. 决定是否打破 Phase 10.4 的 gate（工具执行依赖身份桥）；
3. 定义流程与项目/招标的归属关系（当前无任何 project 字段）。

这属于**架构与阶段门决策**，按章程不自行放行。

## 3. 已有价值

- 校验/试运行链路真实可用，可作为设计期验证工具
- 前端不复制服务端逻辑（校验以服务端为准），无 Mock
