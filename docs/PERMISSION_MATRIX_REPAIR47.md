# 全平台权限矩阵（REPAIR-47）

> 角色取自**真实 RBAC 数据**（`tenant_id=1`），不是假设：
> - `import_admin`（8 权限）
> - `quote_operator`（21 权限，含 `solution.write`/`review.accept`/`quote.*`）
> - 另：`legacy admin` 仅在其端点实现回退时有效（bidops 写路径）
> - 未登录 = 无任何身份

## 1. 角色实际权限（DB 实测）

| 角色 | 权限码 |
|---|---|
| import_admin | analysis.confirm/edit/link_score/link_strategy/read、project.read/write、tender.read |
| quote_operator | analysis.confirm/edit/read、bid.agent.read、bid.decision、bid.proposal_generation.read、bid.result、bid.submit、knowledge.read、project.read/write、quote.read/review/snapshot/write、review.accept、selection.read/write、solution.write、tender.read/write |

## 2. 模块 × 权限码 × 角色预期（静态推导 + 实测标注）

| # | 模块 | 代表 API | 需要权限 | 未登录 | import_admin | quote_operator | 管理员(legacy) | 证据 |
|---|---|---|---|---|---|---|---|---|
| 1 | 首页总指挥台 | `GET /api/home` | 登录 + 租户成员 | 401 | 视图 | 视图 | 视图 | 本轮 20 页抓包 |
| 2 | 作战指挥台 | `GET /api/tenants/{t}/command-center` | project.read + analysis.read | 401 | ✅ | ✅ | 回退 | 抓包 |
| 3 | 项目驾驶舱 | `GET /api/projects/{id}/dashboard` | project.read | 401 | ✅ | ✅ | 回退 | REPAIR-45 实测 |
| 4 | 项目工作台 | `GET /api/projects/{id}/context` | project.read | 401 | ✅ | ✅ | 回退 | 抓包 |
| 5 | 招标管理 | `GET /api/tenants/{t}/tenders` | tender.read | 401 | ✅ | ✅ | 回退 | 抓包 |
| 6 | 智能导入 | `POST /api/import/sessions/{id}/commit` | project.write | 401 | ✅ | ✅ | 实测 200 | REPAIR-30/40 |
| 7 | 技术分析 | `POST /api/tenders/{id}/analysis/versions` | analysis.edit | 401 | ✅ | ✅ | 回退 | REPAIR-30 |
| 8 | 评分标准 | `POST /api/tenants/{t}/score-cards` | project.write | 401 | ✅ | ✅ | 回退 | REPAIR-30 |
| 9 | 报价中心 | `POST /api/pricing/tenders/{id}/quote-versions` | quote.write | 401 | ❌ | ✅ | 回退 | REPAIR-30 |
| 10 | 投标方案 | `POST /api/tenants/{t}/solutions` | solution.write | 401 | ❌（曾 403，已补） | ✅ | 回退 | REPAIR-32 前修复 |
| 11 | AI 任务 | `GET /api/tenants/{t}/jobs` | 租户成员 + project.read | 401 | ✅ | ✅ | 回退 | REPAIR-40 |
| 12 | AI 确收 | `POST /api/jobs/{id}/review` | review.accept + agent.review | 401 | ❌ | ✅ | 仅 legacy admin/manager | 9 用例矩阵（REPAIR-45） |
| 13 | 飞轮复盘 | `POST /api/retrospectives/{id}/confirm` | review.accept | 401 | ❌ | ✅ | 回退 | REPAIR-24 |
| 14 | 知识/案例 | `GET /api/cases` | knowledge.read | 401 | ❌ | ✅ | 回退 | REPAIR-24A/40 |
| 15 | 交付成果包 | `POST /api/delivery/packages` | project.write | 401 | ✅ | ✅ | 回退 | REPAIR-30 |
| 16 | AI Provider | `POST /api/ai-providers` | project.write | 401 | ✅ | ✅ | 回退 | REPAIR-45 实测 |
| 17 | AI 平台配置 | `GET /api/ai/budget` | ai.budget.manage | 401 | ❌ | ❌ | 回退 | 静态推导 |
| 18 | 治理中心 | `GET /api/governance/tenants/{t}/audit` | tenant 治理授权 | 401 | ❌ | ❌ | ❌（需 grant） | REPAIR-45 实测 |
| 19 | 可观测性 | `GET /api/tenants/{t}/traces` | 租户成员 | 401 | 视图 | 视图 | 视图 | REPAIR-39 |
| 20 | 选型中心 | `GET /api/selections` | selection.read | 401 | ❌ | ✅ | 回退 | 抓包 |

图例：✅ 有权限；❌ 无权限（预期 403/404）；"回退"= 该端点用 legacy admin/manager 回退判定，未在本轮逐点实测。

## 3. 真实探测（本轮复用 + 新增）

| 场景 | 结果 |
|---|---|
| 未登录 GET projects/jobs/traces | 401 |
| 跨租户列表/详情 | 404 |
| X-Tenant-ID 伪造 | 404 |
| 只读成员写项目 | 403/404 |
| `project_id` 篡改 | 200 + 空集 |
| Provider 写需 project.write | 403（memberA） |
| 治理审计无 grant | 403/404 |

## 4. 局限（不冒充完整）

- 上表**不是** 20 模块 × 全部 69 权限码 × 5 身份的穷举矩阵；
  权限码需求来自源码扫描，允许/拒绝来自角色实际授权集合推导。
- `legacy admin/manager` 回退路径**未逐端点实测**（仅 bidops 写路径有历史证据）。
- 删除类权限（`project.delete`）本轮未探测（会破坏数据，需专用隔离库）。
