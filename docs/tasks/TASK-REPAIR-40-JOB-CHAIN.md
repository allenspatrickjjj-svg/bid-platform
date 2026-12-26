# REPAIR-40 — AI 任务全生命周期与业务模块关联闭环

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（链路读取与展示打通；AI 执行能力保持现状）** |
| 时间 | 2026-12-05 23:32–00:05 |
| 基线 | HEAD `f41e77c`，dirty 269，staged 0，迁移 144031 |

## 1. 真实关联盘点（information_schema + 服务代码）

| 实体 | 关联字段 | 性质 |
|---|---|---|
| `ai_jobs` | `biz_project_id`、`tender_id`（144031 新增）、`result_json` | 真列，任务创建时服务端写入 |
| `tender_analysis_versions` | `tender_analysis_id` → `tender_analyses.tender_id` | 2 跳真 FK |
| `solutions` | `tender_id` | 真 FK |
| `quote_versions` | `quote_id` → `quotes.tender_id`；另有 `source_analysis_version_id` | 真 FK，且已绑定分析版本 |
| `delivery_packages` | `biz_project_id` | 真 FK |
| `retrospectives` | `biz_project_id` + `tender_id` | 双列真 FK |
| 人工确收 | `ReviewResult.source_job_id` + `source_result_digest` | 既有 Human Gate，`/api/jobs/{id}/review` |

结论：**关联链本来就存在**（经 tender / project），缺的是服务端聚合入口与 UI 入口。
本轮未新增表、未改 schema。

## 2. 实施

### 服务端
新增 `GET /api/jobs/{job_id}/chain?tenant_id=`（`routers/jobs.py`）：
- 租户由会话成员关系解析；任务跨租户直接 404；
- 只按 `job.tender_id` / `job.biz_project_id` 经真实外键 JOIN，
  **不按 ID 相等猜测**，不接受客户端传入项目扩大范围；
- 返回 project / tender / analysis_versions / solutions / quote_versions /
  delivery_packages / retrospectives / result_available。

### 前端
`AITaskCenter` 任务详情新增「业务链路」面板，展示上述关联计数；
`api.jobChain(jobId, tenantId)` 走真实接口，无 mock。

## 3. 验收

**真实 API**（job 10 / project 21 / tender 14）：

```
analysis_versions=1  solutions=1  quote_versions=1
delivery_packages=1  retrospectives=1
```

**pytest 3 passed**：完整链路、无招标任务不猜测关联、跨租户 404。

**Chromium**：任务详情链路面板 PASS（chars=2558，无 JS 异常、无 5xx）。

**回归**：确收门禁 + 飞轮 + 复盘 + 案例 + 安全 9 文件（见 `.tmp/repair40/reg.log`）。

## 4. 边界

- 本轮打通的是**关联查询与展示**，没有改变 AI 执行规则；
- AI 结果仍需人工 review/accept 才成为正式成果（既有 Human Gate 未动）；
- Phase 10.4 关闭，未开放 MCP/HTTP/Provider 自动调用；
- 没有新增数据库结构，无需迁移。

---

## 入库说明（2026-12-26）

- 随 47A-09/40 链入库：`routers/jobs.py::job_chain_api`（`GET /api/jobs/{job_id}/chain`，纯 JOIN 真实外键链，
  跨租户 404/无权访问），测试 `test_repair40_job_chain.py`。
