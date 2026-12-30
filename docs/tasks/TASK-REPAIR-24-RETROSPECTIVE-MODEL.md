# TASK-REPAIR-24 — 飞轮复盘数据模型与业务闭环

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（后端 + 迁移 + 页面核心闭环）；页面联动部分 PARTIAL** |
| 时间 | 2026-12-05 15:06–16:20 |
| 基线 | HEAD `f41e77c`，迁移 `144028 → 144029` |
| ADR | ADR-2026-12-05-D |

## 1. 数据模型（新增两表，纯新增可回滚）

```
retrospectives
  uq_retrospective_tender(tenant_id, tender_id)   ← 防重复回流
  ck_retrospective_status  DRAFT/PENDING_REVIEW/CONFIRMED/REJECTED
  ck_retrospective_outcome won/lost/invalid/abandoned/unknown
  knowledge_status / knowledge_document_id        ← 回流结果（不新建知识表）

retrospective_findings
  ck_retrospective_finding_kind  success/failure/risk/improvement
  evidence_kind + evidence_id → 指向真实对象（bid_result / analysis_item / score_item …）
```

## 2. 状态机与门禁

```
DRAFT ──submit(需≥1条目)──▶ PENDING_REVIEW ──confirm(review.accept)──▶ CONFIRMED ──deposit──▶ 已沉淀
   ▲                              └──reject(需原因)──▶ REJECTED ──submit──▶ PENDING_REVIEW
```

- 未 `CONFIRMED` 调 deposit → **409**
- 重复 deposit → 返回同一 `knowledge_document_id`，`idempotent=true`
- AI/自动流程不能写 `CONFIRMED`（唯一入口是 `/confirm`，且需 `review.accept`）
- 单账号环境允许自审，审计记 `self_review=true`（否则新租户无法闭环）

## 3. 迁移验证（独立库 `bid_mig_test`）

```
upgrade head      → 144029，两张表 + uq/ck 约束 + 索引齐全
downgrade -1      → 两表删除（information_schema 计数 0）
upgrade head      → 再次成功
```

开发库（隔离）已升至 `144029`。

## 4. 验收

**后端 6 passed**（`test_repair24_retrospective.py`）

| 用例 | 断言 |
|---|---|
| 幂等创建 | 同招标两次 → 同 id，第二次 `created=false` |
| 提交门禁 | 无条目 → 400 |
| 状态门禁 | DRAFT 直接 confirm → 409 |
| 沉淀门禁 | 未确认 deposit → 409；确认后两次 deposit 同 doc |
| 跨租户 | 详情 404、列表 0 |
| 驳回 | 无原因 400；驳回后可改可重提 |

**回归**：REPAIR-21 + REPAIR-24 共 **10 passed**。

**Chromium 9/9**

| # | 断言 | 结果 |
|---|---|---|
| 01–03 | 面板渲染 / 新建入口 / 打开详情 | PASS |
| 04 | 条目落库并回显 | `成功经验 R24 成功经验：报价响应快` |
| 05–06 | 提交 → 确认 | PENDING_REVIEW → CONFIRMED |
| 07–08 | 沉淀 + 刷新保持 | 已沉淀 |
| 09 | 无 JS 异常 | PASS |

**数据库**：`retrospectives(1, tender 11, CONFIRMED, DEPOSITED, doc 5)`；
`knowledge_documents(5, source_type=retrospective, source_id=1)`；`findings=1`。

## 5. 页面联动（PARTIAL）

| 页面 | 状态 |
|---|---|
| 飞轮复盘回流 | **已接入**（结构化复盘面板，全流程可操作） |
| 知识库 | 间接（沉淀写入 `knowledge_documents`，可在知识库列表看到） |
| 项目工作台 / 驾驶舱 / 案例中心 / AI 任务确收 | **未接入**，待后续 |

## 6. 遗留

- `bid_cases` / `failure_cases` 与本模型尚未打通（案例中心仍读旧表）
- 复盘条目暂不支持附件上传，仅 `evidence_kind+id` 引用
- 自审策略为单账号环境的折中，多账号部署时应改为强制他审（配置项待加）
