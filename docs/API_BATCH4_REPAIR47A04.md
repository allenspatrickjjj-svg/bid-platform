# 业务写入闭环与前端入口反向映射（REPAIR-47A-04）

| 项 | 内容 |
|---|---|
| 时间 | 2026-12-06 14:37–15:20 |
| 环境 | 开发库 `bid`，真实 HTTP + DB 前后核对，Alembic 144031 |
| 基线 | HEAD `f41e77c`，dirty 282，staged 0 |

## 1. 三层证据方法（替代纯 URL 字面量匹配）

| 层 | 方法 | 结果 |
|---|---|---|
| 1 源码调用 | 解析 `api.js` 方法 → 路径；扫描 pages 中 `api.<method>(` 调用 | **237** 个 api 方法有端点；**194** 个端点有页面级调用者 |
| 2 运行时 | Chromium 抓包（REPAIR-47/47A 复采） | 20 页面 0 JS 异常、0 非 2xx |
| 3 后端关联 | OpenAPI operation + Router handler + ORM | 559 条全表已含模块/权限/模型 |

基于第 1 层，559 条中 A 类由 52 → **57**（新增 5 条为模板拼接路径）。
仍有大量端点无法在第 1 层证明（api.js 方法名与端点非一一对应），保留 U。

## 2. 六大领域真实写入（HTTP → DB）

| 领域 | API | 结果 | DB 证据 |
|---|---|---|---|
| 技术分析 | `POST /api/tenders/14/analysis/versions` | 200 | `tender_analysis_versions#15` tenant=1 tender_analysis=8 v2 **DRAFT** |
| 评分管理 | `POST /api/tenants/1/score-cards` | 200 | `score_cards#22` tenant=1 tender=14 **draft** |
| 报价管理 | `POST /api/pricing/tenders/14/quote-versions` | 200 | `quote_versions#6` quote=3 v2 **DRAFT** |
| 选型 | `POST /api/selections` | 200 | `product_selections#2` tenant=1 tender=14 |
| 方案 | （47A-03 已验）`POST /api/tenants/1/solutions` | 200 | `solutions#5` tender=14 draft |
| 项目 | （47A-03 已验）`POST /api/tenants/1/projects` | 200 | `biz_projects#27` |

全部落点为 **DRAFT/draft**，未越过审批直接成终态。

## 3. 审批状态机（真实调用）

| 操作 | 结果 | DB |
|---|---|---|
| `POST /api/jobs/2/review` decision=accept | **200** | `result_reviews#2` job_id=2 decision=accept reviewed_by=admin；`audit_logs` 2 条；job2 → completed |
| 重复 accept | **400**「Job 状态 completed 不能进行人工确认」 | 未新增第二条 |
| 非法前置状态 | 由服务端状态机拒绝（同上） | — |

**注意**：job#2 本身无项目/招标归属（REPAIR-48 已记录），本轮接受操作使
「无归属结果被人工接受」成为既成事实——这是历史数据缺陷的后果，不是本轮引入。
已在数据质量报告中保留记录。

## 4. 权限与租户（本轮复验）

- 跨租户写（tenant 5）→ 404，DB 0 行（47A-03 实测）
- 无权限写（只读成员）→ 403/404（REPAIR-45 矩阵）
- 本轮四类写接口使用 admin 身份，**未用受限角色逐一复验**，标未完成

## 5. 未完成（不冒充）

- 技术分析「条目新增/修改/评审/确认」只验了版本创建，条目级未实测
- 评分「评分项新增/修改」未实测
- 报价「分项新增/计算/提交评审/锁定」未实测
- 报价与已确认分析版本绑定（`bind-analysis`）未实测
- 选型「版本创建/修改」未实测
- 方案「章节/评审/定稿」未实测
- 194 个有页面调用者的端点中，只有上述 6 个做了 DB 级写入验证
