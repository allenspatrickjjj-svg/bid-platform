# Phase 51 — D-03 AI 投标与否建议 + 人工否决

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-03**（AI 可给出 bid / no_bid 建议并
> 预填结论，**人工可否决/修改**，最终态以人工提交为准）。

## 1. 三条约束的落地方式

| 约束（D-03 原文） | 实现 | 证据 |
| --- | --- | --- |
| 建议必须显式标注来源，禁止与人工结论混淆 | 建议结果含 `source{kind=ai_suggestion, capability, job_id, generated_at, purpose, basis_fields}`，并带 `is_decision=false` / `requires_human_confirmation=true` | `test_suggestion_has_source_and_writes_no_decision` |
| 人工否决须留痕 | 人工结论与可解析建议不一致 → `AuditLog(action="veto_ai_suggestion")`，detail 含 `ai=` / `human=` / `suggestion_job=` | `test_veto_records_both_values` |
| 未确认前不得驱动下游 | 建议端点**只写 AIJob**（`awaiting_review`），不写 `BidDecision`、不派发、不写 Final | 同上测试断言 `BidDecision` 计数为 0 |

## 2. 实现（不新增权威、不做迁移）

- **建议载体**：既有 `AIJob`（`job_type="decision.suggest"`，状态 `awaiting_review`），
  `job_id` 即建议 id；不新建表、无迁移。
- **能力选择**：复用**已接线**的 `strategy_suggest`（`packages/config/routing.json` 已有），
  以 `purpose="decision_advice"` 标注语义。**不新增未验证 capability**，避免改了路由配置
  却无人验证真实可用性。
- **端点**：
  - `POST /api/v11/projects/{id}/decision/suggestion` —— 生成建议（需 `bid.decision` 权限，
    审计 `action=ai_suggestion`）；
  - `POST /api/v11/projects/{id}/decision` —— 扩展可选 `ai_suggestion_id`，
    一致时 `decide` detail 记 `agreed=true`，不一致时另记 `veto_ai_suggestion`。
- 决策仍由 `/decision` **唯一**产生：服务端派生 `decided_by`、`bid.decision` 权限 fail closed。

## 3. 诚实性处理（这些是设计重点，不是边角）

1. **模型输出不可解析 → 不猜结论**：`suggestion=None` + `parse_state != "ok"`，保留 `raw`
   原文供人工阅读；宁可显示「无法解析」，也不把一段散文硬映射成 bid/no_bid。
2. **没有可比对象 → 不伪造否决**：仅当建议可解析（`bid` / `no_bid`）时才比较；
   `unknown` 或解析失败不算否决。
3. **能力不可用 → 422 且零记录**：不产生建议行、不留假进度。
4. **生成失败 → AIJob `failed`**：失败原因进 job，可被既有执行视图查询。
5. **跨租户建议 → 404**：建议按租户隔离，不能在别家用。

## 4. 未做（诚实边界）

1. **不自动预填决策**：D-03 允许「预填结论」，但产品上预填意味着写 `BidDecision`
   或草稿态结论；当前实现只返回建议供前端预填**表单**，服务端不落决策。
   若要落「草稿结论」，需新增状态位（另立决策）。
2. **不做建议质量评估**：建议准确性无 ground truth，故不记录 confidence 之外的评估字段，
   也不把它当 KPI。
3. **无 UI**：只提供 API。
4. **不接 veto 统计报表**：`veto_ai_suggestion` 已在审计里，统计口径属后续报表需求。

## 5. 门禁

- 新增 `tests/test_phase51_ai_decision_advice.py`（7 例）：来源标注 + 零决策、
  能力不可用诚实拒绝、不可解析不臆断、生成失败落 `failed`、否决记录双值、
  同意不记否决、跨租户 404。
- 回归：`phase40_governance` / `result_canonical_chain` / `phase42_audit_coverage` 全绿。
- 守卫：`v11.py` 属既有覆盖模块，新端点自带 `_audit` 调用，无需新增映射。
- 后端全量回归：**2843 例 collected，无失败**（22m59s）。
- CI（push `6f906a9`）：run **40207805391** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40207805599** success。
