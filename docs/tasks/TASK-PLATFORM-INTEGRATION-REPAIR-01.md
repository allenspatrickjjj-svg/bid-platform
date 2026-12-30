# TASK-PLATFORM-INTEGRATION-REPAIR-01 — 全平台业务功能真实接入

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL**（2 处明确缺陷修复 + 1 个页面真实接入；其余 5 页完成能力映射未接线） |
| 时间 | 2026-12-04 |
| 基线 | HEAD `f41e77c`，工作树 54 M / 156 ?? / 0 staged |
| 环境 | 隔离开发库 `m1a2-pg/bid` @144028，`BID_RELEASE_MODE=1` + 质量整改关闭 |

---

## 1. 路由问题（R-03）— FIXED

**结论**：`/templates` 两处定义不是"新旧替代"，而是两个不同页面被同一路径遮蔽。

| 组件 | 标题 | 归属 |
|---|---|---|
| `TemplateWorkspace.tsx` | 历史模板与 AI 编写工作台 | 侧栏「历史模板与 AI 编写」 |
| `TemplatesCenter.tsx` | 🗃️ 企业模板 / 知识库 | 侧栏「企业模板/知识库」 |

**改动**：
- `App.jsx:335` `path="/templates"` → `path="/templates/builtin"`
- `App.jsx:134` 导航项 path 同步改为 `/templates/builtin`
- `/templates` 保留给 `TemplateWorkspace`（与 App.jsx:283 及导航 121 行一致）

**验证**：Chromium 点击侧栏「企业模板/知识库」→ URL 变为 `/templates/builtin`；两页各自渲染不同标题。

## 2. Quality Alerts（R-04）— FIXED

**根因**（两个）：
1. `load()` 失败时只 `notify`，`d` 保持 `null`，渲染分支 `!d ? EmptyBlock{busy || '加载中'}` → 永久"加载中"。
2. 手写 `fetch` 且租户头取 `localStorage.currentTenantId`（实际键为 `bid.currentTenantId`），永远落到兜底租户 `3`。

**改动**：
- 引入显式状态机 `loading | ready | empty | unavailable | error`
- 503 → 「该功能未包含在本次发布中」+ 错误码 + **重试按钮**；其它错误 → 错误态 + 重试
- 改用 `api.qualityAlerts(qs)` 封装，租户头由 `tenantStore` 统一提供
- 顶部副标题随状态变化，不再恒显示"加载中"

**验证**：11 项浏览器断言全通过，含"重试后仍正确回到未包含态"、"文案不含 SELECT/psycopg2"。

## 3. 六个重点页面能力映射

| 页面 | 现状 | 后端能力（实测存在） | 判定 | 本轮 |
|---|---|---|---|---|
| **BidDashboard** | 硬编码 2 个项目 + 伪造中标率 | `GET /api/projects`、`GET /api/tenders` | A 可直接接入 | **已接入** |
| PricingCenter | 15 处 mock、0 api、16 按钮 | `/api/pricing/tenders/{id}/quote-versions` 等 17 条 | A 可接入 | 未接线（PLANNED） |
| ProposalCenter | 8 处 mock、11 按钮 0 事件 | `/api/proposal-generation/plans`、`section-tasks` 等 22 条 | A 可接入 | 未接线（PLANNED） |
| BidAgentCenter | 28 按钮 5 事件、3 处 api | `/api/bid-agents/tasks`（GET/POST/approve/dispatch…）14 条 | A 可接入 | 未接线（PLANNED） |
| BidAICenter | `loadMockData()` + 8 死按钮 | 无对应聚合接口；现有 `ai/*` 为执行侧 | C 需先定服务边界 | 未接线（PLANNED） |
| SelectionCenter | 82 行纯静态，0 取数 | 仅 `GET /api/selections/{id}`，**无列表接口** | B 需补列表服务 | 未接线（BLOCKED：缺列表 API） |

### BidDashboard 接入细节
- `api.getProjects()` + `api.listCanonicalTenders()` 并行拉取
- 项目总数 = 真实项目数；投标总额 = 招标 `budget` 求和
- **中标数/中标率置「—」并注明"投标结果数据接入后显示"**（无数据源，不编造）
- 新增 `loading / error(bd-error) / empty(bd-empty)` 三态

## 4. 60 个控件处置

明细见 `docs/CONTROL_DISPOSITION_REPAIR01.md`。

| 处置 | 数量 | 说明 |
|---|---|---|
| FALSE_POSITIVE | 8 | 表单提交/受控 disabled，非死按钮（Assistant、LoginPage、ForceChangePassword、DocumentsCenter 5 个） |
| FIXED | 1 | BidDashboard 相关展示项（该页无 no-action 控件，属数据源修复） |
| PLANNED | 51 | 集中在 4 个 Mock 页面，随页面接线一并处理 |

> 按页面维度继承处置，未逐个验证的控件不声称已修。

## 5. 51 个无调用 API

明细见 `docs/API_DISPOSITION_REPAIR01.md`。

- **已接线 1 个**：`qualityAlerts`
- 废弃候选 2 个：`applyAnalysis` / `batchTasks`（同一路径重复定义）
- 补接候选 11 个：分析版本 confirm/submit/supersede、item 编辑与链接、方案详情/版本等业务主线
- 其余 37 个保留，未删除

## 6. 项目上下文

- BidDashboard：不依赖项目上下文（全局统计），符合定位
- QualityAlerts：项目筛选下拉走 `api.qualityDashboard()`，无项目上下文依赖
- 其余 4 页：均自带 `projectId` 输入框但未接 store（PLANNED）
- **本轮未放宽任何权限，未改后端 RBAC**

## 7. 验收

| 项 | 结果 |
|---|---|
| TypeScript | `tsc --noEmit` exit 0 |
| 前端构建 | `vite build` 成功（19.58s） |
| Chromium 验收 | **11/11 PASS**（路由 2 项、503 状态机 3 项、驾驶舱 3 项、全局 2 项、构建生效 1 项） |
| 未捕获 JS 异常 | 0 |
| 非预期 5xx | 0（503 为功能闸门，已单列） |

## 8. 修改文件

```
frontend/src/App.jsx                    路由 /templates/builtin + 导航同步
frontend/src/pages/QualityAlerts.tsx    状态机 + 503 处理 + api 封装
frontend/src/pages/BidDashboard.jsx     接真实接口 + 去假指标 + 三态
frontend/dist/*                         已重建
docs/PLATFORM_CAPABILITY_MATRIX.md      3 行更新
docs/PLATFORM_INTEGRATION_AUDIT.md      追加处置结果
docs/CONTROL_DISPOSITION_REPAIR01.md    新增（60 控件）
docs/API_DISPOSITION_REPAIR01.md        新增（50 个剩余 API）
```

未提交、未 reset/clean、未动生产。

## 9. 下一阶段

1. PricingCenter / ProposalCenter / BidAgentCenter 逐页接线（后端已就绪，每页独立验收）
2. BidAICenter 先定服务边界（聚合接口 or 复用 ai 执行侧）
3. SelectionCenter 需先补 `GET /api/tenants/{tid}/selections` 列表接口（含租户/项目过滤 + 测试）
4. 分析版本确认链路（confirm/submit）补 UI 入口
