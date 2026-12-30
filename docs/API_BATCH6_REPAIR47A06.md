# 六领域操作缺口补齐（REPAIR-47A-06）

| 项 | 内容 |
|---|---|
| 时间 | 2026-12-06 15:08–15:45 |
| 环境 | 开发库 `bid`，真实 HTTP 127.0.0.1:18097 + DB 核对 |
| 基线 | HEAD `f41e77c`，dirty 284，Alembic 144031 |

## 1. 技术分析：版本状态机（完整闭环）

| 操作 | 结果 | 状态变化 |
|---|---|---|
| `POST /api/analysis-versions/15/submit` | 200 | DRAFT → **PENDING_REVIEW** |
| `POST /api/analysis-versions/15/confirm` | 200 | PENDING_REVIEW → **CONFIRMED** |
| 重复 confirm | **409**「版本已确认，不可重复确认（不可原地变更）」 | 保持 CONFIRMED |

DB：`tender_analysis_versions#15` status=CONFIRMED；审计写入 `audit_logs`。

## 2. 报价：绑定与权限门禁

| 操作 | 结果 | 证据 |
|---|---|---|
| 追加分项（无 name） | 400「分项 name 必填」 | 参数校验真实生效 |
| 追加分项（带 name/qty） | 200 | `quote_items#7` |
| 空版本 calculate | 400「至少需要一条分项」 | 业务前置校验 |
| `bind-analysis {analysis_version_id:15}` | **200** | `quote_versions#6.source_analysis_version_id=15`（该版本 CONFIRMED） |
| 跨招标绑定（v8 属 tender 10） | **404**「不存在或不属于」 | 未污染，仍绑定 15 |
| `lock` | **403**「缺少 quote.lock 权限」 | 权限门禁真实拒绝 |

**未完成**：`calculate` 仍 400（MANUAL 定价需特定字段，分项字段名与接口期望不一致）；
未查清是接口契约问题还是参数命名问题 → 记入待办，未改代码。

## 3. 评分：业务约束真实生效

| 操作 | 结果 |
|---|---|
| 追加评分项 | 200（`score_items_v2#71`） |
| 确认评分卡 | **400** `SCORE_TOTAL_MISMATCH`「分值合计与总分不一致」 |

说明：确认不是"点一下就过"，合计校验是真约束。

## 4. 未完成（不冒充）

- 选型版本创建/修改（本轮未执行）
- 投标方案章节/评审/定稿（本轮未执行）
- 项目/招标修改与重复提交（前轮部分覆盖，本轮未重跑）
- 报价 `calculate` 字段契约未对齐，未判定是缺陷

## 5. 本轮结论

分析版本状态机、报价绑定与跨招标阻断、报价锁定权限、评分合计约束
均为**真实服务端行为**，非前端假象。未发现 P0/P1 缺陷。

## 6. 追加验证（REPAIR-47A-07 首个批次）

| 操作 | 结果 | DB |
|---|---|---|
| `POST /api/selections/2/versions` | 200 | `product_selection_versions#1` status=DRAFT |
| `POST /api/solutions/5/chapters` | 200 | `solution_chapters#4` solution=5 |
| `PATCH /api/tenants/1/projects/27` | 200 | `biz_projects#27.name` 已变更 |
| 跨租户 PATCH（tenant 5 上改 27） | **404** | 未变更 |

说明：项目修改在**跨租户路径**下被拒绝（资源不存在语义），未验证"同租户但无 project.write"的 403（需受限账号）。
