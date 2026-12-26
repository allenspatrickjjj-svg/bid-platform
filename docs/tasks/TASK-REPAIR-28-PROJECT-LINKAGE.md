# TASK-REPAIR-28 — 全平台项目数据关联与上下文统一

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（AI 任务归属已修；18 模块审计完成；2 处结构性问题转为 ADR/待决）** |
| 时间 | 2026-12-05 19:44–21:10 |
| 基线 | HEAD `f41e77c`，迁移 `144030 → 144031` |
| ADR | ADR-2026-12-05-F |

## 1. 审计结论（详见 `docs/PROJECT_LINKAGE_AUDIT.md`）

最大结构性事实：**两条项目平面并存**
- canonical：`tenders.biz_project_id` / `wb_tasks.biz_project_id` / `delivery_packages.biz_project_id`（真 FK）
- legacy：`bid_results` / `bid_tasks` / `products` / `cost_quotes` / `inquiries` / `bid_documents` 的 `project_id` → `projects`

跨平面必须经 `canonical_entity_links`，不按 ID 相等猜测（既有实现已如此）。

18 模块中：14 个有可靠关联链（真 FK 或确定性 JOIN），
3 个设计上无项目维度（AI Provider、知识库、流程编排-未落库），
1 个（AI 任务）本轮补齐。

## 2. 修复：AI 任务项目归属

**迁移 144031**（nullable 增量 + 索引）：
`ai_jobs + biz_project_id / tender_id / source / created_by`

**回填**：只从 `input_json` 中**已存在**的 `tender_id` 取值，再由 `tenders.biz_project_id` 推导项目；
无法确定的保持 NULL。实测 job 3–9 回填成功（project 20/12），job 1–2 保持 NULL（未猜测）。

**创建侧**：`create_job()` 新增可选归属参数；`tender_ops.create()` 写入
`tender_id` + `biz_project_id` + `source='flywheel'`。

**查询侧**：`list_jobs(project_id=)` + `GET /api/tenants/{t}/jobs?project_id=`（服务端过滤）。

**未改动**：任务执行、人工确收规则（`/api/jobs/{id}/review`）完全不动。

## 3. 验收

**后端 5 passed**（`test_repair28_ai_job_project.py`）
显式归属持久化、input 推导、缺失不猜测、项目过滤隔离、租户隔离。

**服务端过滤实测**

| 请求 | 返回 |
|---|---|
| `?project_id=20` | 2 条（job 3,4） |
| `?project_id=12` | 5 条（job 5–9） |
| 无参数 | 9 条 |

**迁移**：`bid_mig_test` up→down（列归零）→up；开发库升至 **144031**。

## 4. 孤立记录核验

`tenders` / `wb_tasks` / `retrospectives` 指向不存在 `biz_projects` 的行数均为 **0**。

## 5. 未修（结构性，需决策）

| 项 | 原因 |
|---|---|
| legacy 平面表按 canonical 项目统计 | 需 `canonical_entity_links` 完整覆盖，缺一条就少一条数据；补映射属数据治理，不在本轮 |
| 知识库无项目维度 | `knowledge_documents` 无 project 列；靠 `provenance` JSON 溯源 |
| AI 任务页面无项目筛选器 | API 已支持，UI 未加（页面为租户级队列） |

## 6. 硬编码/前端过滤检查

`frontend/src` 中未发现 `project_id=1` 类硬编码；项目级页面均走 `useProjectScope`；
AI 任务页为租户级队列（不按项目筛）。

---

## 入库说明（2026-12-26）

- 随 47A-09/28/40 链入库：`job.py`/`routers/jobs.py` 作业项目归属与过滤分页、`business_ai_launcher._job_attribution`、
  `tender_ops` 建 job 归属；测试 `test_repair28_ai_job_project.py`。
