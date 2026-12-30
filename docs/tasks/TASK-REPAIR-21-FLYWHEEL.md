# TASK-REPAIR-21 — 飞轮复盘回流

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL**（回流链路真实且已修幂等；结构化复盘记录缺失） |
| 时间 | 2026-12-05 13:06–14:05 |
| 基线 | HEAD `f41e77c` |

## 1. 能力盘点（实测，不靠页面名推断）

| 对象 | 现状 |
|---|---|
| 投标结果 `bid_results` | 表存在，0 行；有 `/api/v11/projects/{id}/result` 写入 |
| 交付成果 `delivery_packages` | 真实（REPAIR-13/14 已验） |
| AI 任务 `ai_jobs` | 真实（REPAIR-20 已验），**无 project_id** |
| 复盘记录 | **无对应表/模型**（`information_schema` 查无 retro/lesson 表） |
| 中标/未中标案例 | `bid_cases`(1) / `failure_cases`(0) |
| 知识库 | `knowledge_bases`(投标经验库) / `knowledge_documents` |
| 飞轮 | `POST /api/tenants/{t}/flywheel/run`、`/tenders/{id}/deposit-knowledge` |

## 2. 链路（真实执行）

```
flywheel/run(tender=10) → ai_jobs#4 tender_ops completed（steps: tender_analysis / scoring_breakdown …）
                        ↑ 注意：步骤引擎标记 "simulated"，不是真实 AI 调用
deposit-knowledge(confirmed=false) → 400 知识沉淀必须在人工 Accept 之后
deposit-knowledge(confirmed=true)  → knowledge_documents#1「复盘-R14 端到端测试项目」
```

**Knowledge Gate 真实有效**：未确认一律 400，不会提前沉淀。

## 3. 发现并修复的缺陷：重复回流

**现象**：同一招标连续调用两次 deposit → 生成两份完全同名的知识文档（#1、#2）。

**根因**：`_deposit_knowledge` 直接 `add_document`，未写 `source_type/source_id`，
而 `knowledge_documents` 上有唯一约束 `uq_knowledge_document_legacy_source(tenant_id, source_type, source_id)`
——两个 NULL 不冲突，约束形同虚设。

**修复**（`flywheel.py`）：
1. 写入前按 `(tenant_id, 'flywheel-retrospective', tender_id)` 查重，命中直接返回原 id；
2. 新建文档后补写 `source_type/source_id`，让数据库唯一约束兜底并发。

**验证**：tender 11 连续两次 → 均返回 `knowledge_document_ids:[3]`，库中仅一行且带 source 键。

## 4. 验收

**后端 4 passed**（`test_repair21_flywheel_deposit.py`）
- 未确认 → 400 且零文档
- 同一招标两次回流 → 同一 doc id、库中 1 行
- 跨租户 → 403/404
- 失败后再确认 → 经验库与文档各 1

**Chromium 5/5**：页面加载 9 条招标、点击「飞轮编排」发起真实 POST、点击「人工确认并沉淀」成功、无 JS 异常。

**数据库**：`ai_jobs#5 tender_ops completed`；`knowledge_documents#4 (flywheel-retrospective, source_id=4)`。

## 5. 未完成（判 PARTIAL 的原因）

| 缺口 | 说明 |
|---|---|
| 结构化复盘记录 | 无表可存"成功经验/失败原因/改进措施"，当前沉淀正文仅由招标标题 + 评审/模拟摘要拼成 |
| 结果状态联动 | `bid_results`（中标/未中标）未参与复盘内容组装，无法区分胜负经验 |
| 飞轮步骤引擎 | `ops_loop` 步骤标记 `simulated`，不是真实 AI 推理 |
| 新项目读取历史经验 | 依赖 RAG 检索链路，本轮只验证文档落库，未验证检索命中 |

前两项需新增模型/迁移（与 REPAIR-19 同类架构决策），**不擅自建表**。
