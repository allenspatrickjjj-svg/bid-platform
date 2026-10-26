# Phase 54 — D-03 增量 · AI 决策分歧率报表

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-03** 约束②「人工否决 AI
> 建议时，审计须记录 `veto_ai_suggestion`（可追溯 AI 与人工分歧）」。Phase 51 已
> 落地建议端点 + 否决留痕；本期把这些既有审计事件**只读聚合**为分歧率报表，
> 供治理/复盘查看「AI 建议被人工否决的比例」。**不新增表、不改写任何状态、
> 不做自动决策**。

## 1. 交付内容

### 后端（纯聚合 + 只读端点）

- `observability.ai_decision_veto_report(db, tenant_id, project_id=None)`：
  纯只读聚合，数据源是三类**既有**审计事件：
  | 审计 action | 含义 |
  | --- | --- |
  | `ai_suggestion` | 每生成一条 AI 投标建议 +1（detail 含 `suggestion=`） |
  | `decide` 且 detail 含 `ai_suggestion=` | 一条**引用了 AI 建议**的人工决策（同意/否决都算） |
  | `veto_ai_suggestion` | 人工最终结论与 AI 建议不一致（detail 含 `ai=` / `human=` / `suggestion_job=`） |
- 端点：`GET /api/v11/decision-veto-report?tenant_id=&project_id=`
  - 需登录 + 身份桥主体 + `bid.decision` 权限（与决策端点同源，fail closed → 403）；
  - 指定 `project_id` 时经 `_project` 校验项目归属，跨租户 → 404；
  - 租户严格隔离（聚合查询始终带 `tenant_id`）。

### 前端（治理可见）

- `api.getDecisionVetoReport(projectId, tenantId)` + `api.d.ts` 类型
  （`DecisionVetoReport / DecisionVetoProject / DecisionVetoEvent`）。
- 可观测性页（Observability）「审计日志」tab 顶部新增只读面板：
  四个指标（AI 建议数 / 引用建议的人工决策数 / 人工否决数 / 分歧率）+
  分歧事件明细表（项目、AI 建议、人工最终决策、时间，红/蓝标签对照）+
  口径说明。懒加载，拉取失败不阻塞下方审计表；零内联（`obv-veto*` 语义类，
  该页本就在 design-system CONVERGED 清单，前缀 `obv-`）。

## 2. 分歧率口径（避免误导）

- **分歧率 = 人工否决数 / 引用了 AI 建议的人工决策数**。
- **分母不含**「未带 `ai_suggestion_id` 的独立人工决策」——那类决策没有参考 AI
  建议，纳入分母会人为稀释分歧率。
- 当分母为 0（没有任何引用建议的决策）时，`veto_rate` 诚实返回 **`null`**，
  前端展示「—（无引用决策）」，**不伪造 0%**（0% 会被误读成"AI 全被采纳"）。
- 报表同时给租户级 `by_project[]` 聚合；项目级分母为 0 时同样 `null`。
- AI 建议始终是参考：页面明示「最终投标与否以人工决策为准」，不据此自动派发或写 Final。

## 3. 不做（诚实边界）

1. **不做服务端「草稿结论」落库 / 前端预填**：D-03 另一增量项，独立实施。
2. **不做趋势图 / 时间窗**：本期是固定口径的当前快照聚合；趋势演进属后续。
3. **不新增写路径**：端点只读，复用既有审计，无迁移、无新表、无新权限点。

## 4. 门禁

- 新增 `backend/tests/test_phase54_veto_report.py`（6 例）：
  分歧率分母口径、未引用决策不计入、零分母返回 `null`、按项目聚合 + project 过滤、
  租户隔离（含跨租户 project_id → 404）、无 `bid.decision` → 403。
- 新增 `frontend/tests/phase54-veto-report.test.tsx`（4 例）：只读 GET 封装、
  `veto_rate: number | null` 契约、审计 tab 四指标 + 事件 + 口径、零内联语义类。
- 前端：`tsc --noEmit` = 0；全量单测 **324 passed**。
- 后端全量回归：**2859 collected，exit 0（无失败）**（本机耗时随负载上升约 39 分钟；
  CI runner 单轮 ~9-10 分钟，低于 30 分钟 job 上限）。
- Strict（`-W error`）下 phase54 + phase51 共 13 例通过。
- CI（push `9b8ff77`）：CI run **40276302990** `success`，**六 job 全 success**
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**，
  无跳过）；docker-build run **40276302985** success。
