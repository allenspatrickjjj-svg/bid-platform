# CROSS_MODULE_DEPENDENCY_MAP

> 模块之间的数据、API、任务与业务依赖。**关系一律取自 `models.py` 的真实 `ForeignKey` 与 router 真实路径**，不凭产品图臆造。
> 采集：2026-12-04 · HEAD `f41e77c`

---

## 1. 权威数据链路（按真实外键）

```
tenants ──┬─ biz_projects ──┬─ tenders ──┬─ tender_documents
          │                 │            ├─ score_cards
          │                 │            ├─ requirements ── tender_sections
          │                 │            ├─ tender_analyses ── tender_analysis_versions ── analysis_items
          │                 │            ├─ solutions ── tender_strategies
          │                 │            └─ product_selections
          │                 ├─ import_sessions ── import_sources ── import_fields
          │                 ├─ wb_tasks ── score_items_v2
          │                 └─ delivery_packages
          └─ quotes / quote_versions / quote_items（经 tender_analysis_versions + analysis_items 关联）
```

**实取外键（`models.py`）**

| 模型 | 表 | 外键指向 |
|---|---|---|
| BizProject | `biz_projects` | tenants, organizations, enterprises |
| Tender | `tenders` | **biz_projects**, tenants |
| TenderDocument | `tender_documents` | tenders, tenants |
| ScoreCard | `score_cards` | tenders, tenants |
| Requirement | `requirements` | tenders, tender_sections, tenants |
| TenderAnalysis | `tender_analyses` | tenders, tenants |
| TenderAnalysisVersion | `tender_analysis_versions` | tender_analyses, tenants |
| AnalysisItem | `analysis_items` | tender_analysis_versions, users, tenants |
| Solution | `solutions` | tenders, tender_strategies, tenants |
| QuoteVersion | `quote_versions` | quotes, tender_analysis_versions, analysis_items, tenants |
| QuoteItem | `quote_items` | **quote_versions**, products, selected_product_snapshots, suppliers, tenants |
| ImportSession | `import_sessions` | **biz_projects**, tenants |
| ImportSource | `import_sources` | **import_sessions**(ondelete=CASCADE), tenants |
| ImportField | `import_fields` | import_sessions, tenants |
| WorkbenchTask | `wb_tasks` | **biz_projects**, score_items_v2, tenants |
| DeliveryPackage | `delivery_packages` | **biz_projects**, tenants |
| ProductSelection | `product_selections` | tenders, tenants |

## 2. 模块级依赖（业务视角）

| 上游 | 下游 | 依赖载体 | 是否真实存在 |
|---|---|---|---|
| 招标资料导入 | 项目工作台 | `import_sessions.biz_project_id` → `biz_projects` | ✅ |
| 项目工作台 | 投标智能助手 | `wb_tasks.biz_project_id` + `score_items_v2` | ✅ |
| 招标导入 | 技术/商务/价格分析 | `tender_analyses.tender_id` → `tenders` | ✅ |
| 分析 | 报价 | `quote_versions.tender_analysis_versions / analysis_items` | ✅ |
| 评分卡 | 工作台任务 | `wb_tasks.score_items_v2` | ✅ |
| 方案 | 交付成果包 | 经 tender → biz_project；**方案与交付包无直接外键** | ⚠️ 需业务确认 |
| AI 任务 | 复盘回流 | `ai_executions`（仅 tenants 外键） | ⚠️ 无项目直连，靠 task_id 关联 |
| 可观测性 | 所有模块 | 统一审计/追踪表 | ✅（跨模块只读） |
| 治理中心 | 所有模块 | tenants / roles / permissions / memberships | ✅ |

## 3. 已发现的依赖缺口

| # | 缺口 | 影响 | 处置建议 |
|---|---|---|---|
| D1 | 方案（`solutions`）与交付包（`delivery_packages`）无直接外键，只能经 tender/project 间接推导 | 无法直接回答"某方案产出了哪个交付包" | 需业务确认是否补 `solution_id` 或经 `bid_assemblies` 关联 |
| D2 | `ai_executions` 只挂 tenants，无 project/tender | AI 执行无法按项目统计 | **部分解**：`ai_jobs` 已补（144031）；`ai_executions` 仍缺 |
| D9 | canonical/legacy 双项目平面 | 跨平面统计需 `canonical_entity_links` 完整覆盖 | 数据治理项，逐表补映射 |
| D5 | `score_items`(legacy) 无写入点、0 行 | 驾驶舱原读它 → 恒空 | **已解**（ADR-B：改读 `score_cards`/`score_items_v2`，服务端适配） |
| D10 | 流程编排无持久化表 | 无法保存定义/版本/执行/节点 | 设计完成（34A），实施 34B 待批；Phase 10.4 保持关闭 |
| D6 | 无 `project↔template` 关联表 | 工作台无法回答"本项目用过哪些模板" | 需建模（REPAIR-23 遗留） |
| D7 | 复盘 → 案例中心 | **已解**（REPAIR-24A：144030 溯源列 + deposit 投影 + `/api/cases`） | — |
| D8 | 三台指标口径 | **部分解**（REPAIR-25：完成度/预计得分已统一，风险等级/时间窗仍缺模型） | 见 `docs/METRIC_DICTIONARY.md` |
| D3 | `quote_versions` 挂 analysis_items，但项目维度需再跳两层 | 报价的项目统计依赖多跳 JOIN | 已有项目级端点做 JOIN 过滤，性能需观察 |
| D4 | `product_selections` 只挂 tender，选购结果与报价之间靠 `selected_product_snapshots` | 链路长，易断 | 已有快照引用，保持现状 |

## 4. API 层依赖

- 统一租户入口：`require_legacy_tenant` → 所有业务 router
- 统一项目入口：`GET /api/projects/{id}/context` 聚合 counts；具体列表走各模块项目级端点
- 统一报价入口：`/api/pricing/tenders/{tid}/quote-versions`（16:9 版本化）
- 统一交付入口：`/api/delivery/packages?project_id=`
- 统一可观测入口：`/api/ops/*`、`/api/traces/*`、`/api/ai/audit/*`

## 5. 跨模块闭环验收口径

任一闭环必须能在数据库里用一条 JOIN 链走通，否则判定"未闭环"：

```sql
-- 项目 → 招标 → 分析 → 报价条目（已验证可行）
select p.id, t.id, v.id, qi.id
from biz_projects p
join tenders t on t.biz_project_id = p.id
join tender_analyses a on a.tender_id = t.id
join tender_analysis_versions v on v.tender_analysis_id = a.id
join quote_versions qv on qv.tender_analysis_version_id = v.id
join quote_items qi on qi.quote_version_id = qv.id
where p.tenant_id = :tenant_id and p.id = :project_id;
```


## REPAIR-44 补充：项目上下文一致性
| 项 | 结论 |
|---|---|
| 硬编码 project_id | 全仓 0 处 |
| 页面私有项目状态 | 0 处（AITaskCenter 本轮改为 store） |
| 顶栏切换事件监听 | 修复：改为 store 订阅，事件不再是唯一通道 |
| canonical/legacy 平面 | 维持 ADR-H S1，未迁移、未双写 |


## REPAIR-48 数据完整性补充（2026-12-06）
| 检查 | 结果 |
|---|---|
| 悬空外键（9 条关键边） | 0 |
| 跨租户关联 | 0 |
| 跨项目错连 | 0 |
| 重复业务编号 / 知识重复 | 0 / 0 |
| 归属缺失（历史保留） | 3：tender#3、ai_jobs#1/#2 |
