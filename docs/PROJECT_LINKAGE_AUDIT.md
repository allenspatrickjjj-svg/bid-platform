# 全平台项目关联审计（REPAIR-28）

> 证据来源：`information_schema`（列 + 外键）+ 实际接口返回。
> 判定口径：**真外键** > 可靠 JOIN 链 > 无关联（NULL，不猜）。

## 1. 两条项目平面并存（最重要的结构性事实）

| 平面 | 主键表 | 关联列 | 使用模块 |
|---|---|---|---|
| canonical | `biz_projects` | `tenders.biz_project_id`（FK）、`wb_tasks.biz_project_id`（FK）、`delivery_packages.biz_project_id`（FK） | 项目工作台、驾驶舱、交付、复盘 |
| legacy | `projects` | `bid_results.project_id`、`bid_tasks.project_id`、`products.project_id`、`cost_quotes.project_id`、`inquiries.project_id`、`bid_documents.project_id`（均 FK→`projects`） | 旧看板、产品/成本投影 |

**含义**：canonical 项目的业务数据不能直接按 `project_id` 查 legacy 表，
必须经 `canonical_entity_links` 映射（`routers/projects.py` 已按此实现：
无桥 = 空集合，不按 ID 相等猜测）。

## 2. 逐模块关联方式

| # | 模块 | 关联方式 | 风险 |
|---|---|---|---|
| 1 | 项目管理 | `biz_projects` 本身 | — |
| 2 | 招标管理 | `tenders.biz_project_id` → FK | — |
| 3 | 招标导入 | `import_sessions` 无 project/tender 列；commit 时写 `committed_project_id` | 草稿阶段无法按项目过滤（设计如此） |
| 4 | 技术分析 | `analysis_items`→`tender_analysis_versions`→`tender_analyses.tender_id`（3 跳） | 3 跳无冗余列，查询成本高但可靠 |
| 5 | 评分标准 | `score_cards.tender_id` → `score_items_v2.score_card_id`（2 跳） | — |
| 6 | 报价 | `quotes.tender_id` → `quote_versions.quote_id` | — |
| 7 | 投标方案 | `solutions.tender_id` | — |
| 8 | **AI 任务** | **原本无任何关联**（`ai_jobs` 仅 tenant_id） | **本轮已修**（ADR-F + 144031） |
| 9 | 工作任务 | `wb_tasks.biz_project_id` → FK | — |
| 10 | 流程编排 | 定义体不落库（ADR-A 待批） | BLOCKED |
| 11 | 飞轮复盘 | `retrospectives.biz_project_id` + `tender_id`（双写，均校验） | — |
| 12 | 成功/失败案例 | `bid_cases/failure_cases` 新增 `source_retrospective_id`/`biz_project_id`/`tender_id`（144030） | 旧案例行三列为 NULL（历史遗留） |
| 13 | 知识库 | `knowledge_documents` 无项目列；靠 `source_type/source_id` 与 `provenance` 溯源 | 无项目维度统计能力 |
| 14 | 选型 | `product_selections.tender_id`（FK） | — |
| 15 | 交付成果包 | `delivery_packages.biz_project_id` → FK | — |
| 16 | AI Provider | 租户级配置，无项目维度（设计如此） | — |
| 17 | 项目驾驶舱 | `biz_project_id` + 项目内招标聚合（scores 走 V2） | 已修（REPAIR-22/25） |
| 18 | 首页总指挥台 | 租户级聚合，按 `biz_projects` + `tenders` | tasks_open 已修（REPAIR-25） |

## 3. 孤立记录核验

```sql
-- 招标指向不存在项目（悬空外键）
select count(*) from tenders t where t.biz_project_id is not null
  and not exists (select 1 from biz_projects p where p.id=t.biz_project_id);  -- 0
-- 招标无项目归属（未挂项目）
select count(*) from tenders where biz_project_id is null;  -- 1（demo 招标 #3 DEMO-FLY-001）
-- 工作任务指向不存在项目
select count(*) from wb_tasks w left join biz_projects p on p.id=w.biz_project_id where p.id is null; -- 0
-- 复盘指向不存在项目
select count(*) from retrospectives r left join biz_projects p on p.id=r.biz_project_id where p.id is null; -- 0
```

## 4. 硬编码与前端过滤

- 全仓 `frontend/src` 中 `project_id=1` 之类硬编码：**未发现**（`grep` 结果为空）
- 项目级页面均通过 `useProjectScope` / 路由参数取项目，请求带服务端过滤参数
- AI 任务页为租户级队列，**不按项目过滤**（本轮补了 API 参数，页面未加筛选器）

## 5. 本轮修复

| 项 | 内容 |
|---|---|
| 迁移 144031 | `ai_jobs` + `biz_project_id`/`tender_id`/`source`/`created_by` + 索引 |
| 回填 | 仅从 `input_json` 已存在的 `tender_id` 回填，再由 `tenders.biz_project_id` 推导项目；实测 job 3–9 成功，1–2 保持 NULL |
| 创建侧 | `job.create_job()` 支持显式归属；`tender_ops.create()` 写入 tender + project + `source='flywheel'` |
| 查询侧 | `list_jobs(project_id=)` + `GET /api/tenants/{t}/jobs?project_id=` |
| 验证 | `project_id=20` → 2 条（3,4）；`project_id=12` → 5 条（5–9）；不带参数 → 9 条 |
