# PLATFORM_MODULE_REGISTRY

> 14 个一级模块的能力档案与责任边界。**状态按证据给，不继承历史 PASS。**
> 采集：2026-12-04 18:00 · HEAD `f41e77c`
> 本轮运行时核验：**已执行**（PG 恢复后补跑 14 模块，见 §4）

---

## 状态图例

`COMPLETE` 全链路验收通过 · `PARTIAL` 部分通过 · `NOT_IMPLEMENTED` 未实现 · `BLOCKED` 有明确阻塞 · `NOT_RUN` 未执行验收

## 1. 模块档案

| # | 模块 | 路由 | 组件 | 后端入口 | 代码态 | 运行时态 | 责任边界 |
|---|---|---|---|---|---|---|---|
| 1 | 作战指挥台 | `/projects/:projectId/commander` | CommanderWorkspace | `/api/workbench/projects/*`、`/api/projects/{id}/context` | 已接 api | 渲染 OK（2320 字符，0 异常） | 只读投影，不做写操作；数据来自工作台权威表 |
| 2 | 项目驾驶舱 | `/project/:id` | ProjectDashboard | `/api/projects/{id}/dashboard` | 已接 api | 渲染 OK（352 字符） | 单项目概览 |
| 3 | 首页总指挥台 | `/` | Home | `/api/home` | 已接 api | 渲染 OK（540 字符） | 全局视图，不绑定单一项目 |
| 4 | 项目工作台 | `/projects/:projectId/workspace` | ProjectWorkspace | `/api/projects/{id}/*` | 已接 api（13 分区，含 NotWired 占位） | 渲染 OK（444 字符，偏少） | 项目上下文唯一入口 |
| 5 | 流程编排工作台 | `/workflow` | WorkflowDesigner | `/api/workflow/*` | 已接 api | 渲染 OK（1303 字符） | 流程定义与执行 |
| 6 | 投标智能助手 | `/assistant` | Assistant | `/api/ai/*`、`/api/agent/*` | 已接 api | 渲染 OK（677 字符） | 写工具需人工确认 |
| 7 | AI 任务确收 | `/ai-tasks` | AITaskCenter | `/api/ai/*`、`/api/jobs/*` | 已接 api | 渲染 OK（1077 字符，补 `tender.read` 后 0 错误） | 任务执行与确收 |
| 8 | 飞轮复盘回流 | `/retrospective` | RetrospectiveCenter | `/api/flywheel/*` | 已接 api | 渲染 OK（697 字符） | 复盘数据回流知识库 |
| 9 | 可观测性 | `/observability` | Observability | `/api/ops/*`、`/api/traces/*`、`/api/ai/audit/*` | 已接 api | **5/5**：12 次真实调用、0 接口错误、审计/追踪视图 | 日志/追踪/审计只读 |
| 10 | 交付成果包 | `/delivery` | DeliveryCenter | `/api/delivery/packages*`（6 条） | 已接 api + 新增成果项入口 | **7/7 闭环**：创建→加项→冻结→导出 34.8KB ZIP→刷新保持 | 成果冻结后不可变 |
| 11 | 招标资料智能导入 | `/import` | ImportWorkspace | `/api/import/sessions/*`（6 条） | 已接 api | 渲染 OK；补授 `project.write` 后 0 接口错误 | 七段核验 + 字段级追溯 |
| 12 | AI Provider 配置 | `/ai-providers` | AiProviders | `/api/ai/providers/*` | 已接 api | 渲染 OK（362 字符） | 密钥不落日志 |
| 13 | AI 平台配置台 | `/settings/bid-ai-center` | BidAICenter | `/api/bid-knowledge/cases|failures` | **已接真实接口（REPAIR-06）** | 渲染 OK + 真实案例行 + 推荐显式未接入 | 需先定聚合口径 |
| 14 | 治理中心 | `/governance` | Governance | `/api/governance/*`（17 条） | 已接 api | **PARTIAL**：端点在种入 grant 后正常；缺「首个治理员」引导流程（需裁决） | 租户/角色/策略/审计 |

## 2. 代码级取证方法

- 路由：`frontend/src/App.jsx` 的 `<Route>` 定义（63 条 path / 62 唯一）
- 组件真实取数：`frontend/src/pages/*` 中 `api.*` / `fetch` 出现次数
- 后端：`backend/routers/*.py` 的 `@router.*` + `APIRouter(prefix=...)`
- 数据关系：`backend/models.py` 的 `ForeignKey(...)`

## 3. 已确认的模块问题

| 模块 | 问题 | 证据 |
|---|---|---|
| 13 AI 平台配置台 | 唯一仍用 Mock 的模块：`loadMockData()` + `mockRecommendations`，8 个按钮无事件 | 源码；REPAIR-01 审计 |
| 4 项目工作台 | 13 个分区中仍有 NotWired 占位区 | `ProjectWorkspace.tsx` |
| 1 作战指挥台 | 定位为只读投影，未覆盖"指挥"写操作 | 代码注释与实现一致 |
| 全部 | 键鼠级交互未逐控件验证 | 本轮 NOT_RUN |

## 4. 本轮运行时核验结果（已执行）

`node .tmp/v3/modules.js`，14 模块逐个真实打开：

| 结果 | 数量 | 说明 |
|---|---|---|
| 页面渲染 | **14/14** | 全部有实质内容，最短 283 字符 |
| 未捕获 JS 异常 | **0** | — |
| 接口 4xx/5xx | 2 个模块 | #11 导入（POST 建会话 403，环境缺写权限）、#14 治理（`/members` 404，本库无治理成员） |

**过程中修复**：#7 AI 任务确收原 403（`tender.read`），为隔离库 admin 补授后 0 错误。

**环境侧遗留**（非代码缺陷）：
- 导入页挂载即 POST 建会话，admin 在本库缺导入写权限 → 403；生产 biz_admin 有该权限
- 治理中心需治理成员数据，本库 tenant 1 无 → 404

## 5. 恢复后必须补跑的验收

```bash
# 1) PG 恢复确认
python -c "import psycopg2;psycopg2.connect(host='127.0.0.1',port=55445,dbname='bid',user='bid',password='m1a2',connect_timeout=5)"
# 2) 启动 API（BOOTSTRAP 关、发布模式、质量整改关）
# 3) python .tmp/v3/modules.js  ← 14 模块逐页
```

判定标准：每模块 `/api/*` 无 4xx/5xx（403 需核实是否权限缺失）、无未捕获 JS 异常、页面有实质内容。

## 6. 项目上下文统一进度（REPAIR-07）

已接入 `useProjectScope` 的页面（本轮新增 5 个）：CommanderWorkspace、ProjectDashboard、
ScoringWorkbench、BidAgentCenter、ProposalCenter，加此前 13 个共 18 个。

验证（Chromium 8/8）：`/project/12` → store=12；`/projects/13/commander` → store=13；
顶栏跟随；工作台保持；方案中心显示 `项目 #13`（不再硬编码 #1）；刷新恢复；0 JS 异常。

## 7. 2026-12-05 后续修订

- **项目工作台**：`NotWired` 两分区已清理，模板/AI 均接真实接口（Chromium 6/6）；剩余缺口是 `project↔template` 关联模型。
- **项目驾驶舱**：`scores` 改读 `score_cards`(v2)，项目 12 由 0 → 18 条；响应新增 `scores_source`。
- **流程编排**：保持 BLOCKED（无 workflow 表，ADR-A 提议中）。

## 8. 2026-12-05 REPAIR-24/25 修订

- **飞轮复盘**：新增结构化复盘（`retrospectives` + `retrospective_findings`，迁移 144029），
  状态机 DRAFT→PENDING_REVIEW→CONFIRMED→已沉淀；页面 `/retrospective` 新增「结构化复盘」面板。
- **首页总指挥台**：`tasks_open` 改读 `wb_tasks`（原硬编码 0），响应新增 `metrics_meta` 口径说明。

## 9. 2026-12-05 REPAIR-24A/25 修订

- **案例中心**：`bid_cases`/`failure_cases` 新增复盘溯源列（迁移 144030），
  CONFIRMED 复盘沉淀时自动投影；`GET /api/cases` 支持 kind/project/q 过滤并可回溯复盘。
- **项目驾驶舱**：新增 `metrics` 统一指标块（完成度/预计得分/风险/时间窗），
  null 值附带 `null_reason`，前端显示 `—` 而非 0。

## 10. 2026-12-05 REPAIR-28/25A 修订

- **AI 任务**：`ai_jobs` 新增项目/招标归属（144031），`GET /api/tenants/{t}/jobs?project_id=` 服务端过滤。
- **项目驾驶舱**：新增 `risk_signals`（9 项事实信号，3 项因缺模型返回 null+原因）。
- **审计档案**：`docs/PROJECT_LINKAGE_AUDIT.md`、`docs/RISK_SIGNALS.md`。

## 11. 2026-12-05 设计层修订（未实施）

- **流程编排**：持久化设计完成（`TASK-REPAIR-34A-WORKFLOW-PERSISTENCE-DESIGN.md`），
  当前仍是"仅试运行、无持久化"；ADR-A = PROPOSED，实施任务 34B = NEEDS_APPROVAL。
- **案例中心**：失败案例展示名改用 `FailureCase.project_name`（此前显示类名+id）。
