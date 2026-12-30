# AI / Provider / 交付 / 复盘 写入与状态机验收（REPAIR-47A-05）

| 项 | 内容 |
|---|---|
| 时间 | 2026-12-06 14:46–15:25 |
| 环境 | 开发库 `bid`，真实 HTTP（127.0.0.1:18097）+ DB 前后核对 |
| 基线 | HEAD `f41e77c`，dirty 283，staged 0，Alembic 144031 |

## 1. 交付成果包（已验完）

| 操作 | 结果 | 证据 |
|---|---|---|
| 追加成果项（section=basic, manual） | 200 | `delivery_package_items#5` |
| 冻结 | 200 | `delivery_packages#6` status=**FROZEN**，`content_digest=cd372f…`，items=1 |
| 重复冻结 | 200 `{idempotent:true}` | 未产生新版本/新摘要 |
| 冻结后追加成果项 | **409**「成果包已冻结，变更须派生新版本」 | 未写入 |
| ZIP 导出 ×2 | 200 / 34795 bytes | **SHA256 完全一致** `5268dd62…` |
| 导出落库 | — | `export_digest=c68d45a0…`、`exported_at` 已写 |

结论：冻结是**不可变边界**（写入被 409 挡住），重复冻结幂等，导出可复现且字节一致。

## 2. AI 任务与人工确收

**已暴露问题（REPAIR-47A-04 遗留）**：`ai_jobs#2` 无项目/招标归属，却被 accept。

本轮复核与处置：
- 记录与 `result_reviews#2` **保留**，未删除、未回填、未撤销审批；
- 代码层面确认：`result_pipeline.human_review` 只校验**租户归属 + awaiting_review 状态 + 权限**，
  **不校验 job 是否有项目/招标归属**；
- 是否为缺陷：取决于任务类型契约（`analysis.suggest` 等租户级任务可能本无项目）。
  **未取得业务定义前不擅自加硬约束**，列为待业务确认项；
- 正常归属任务的 accept 链路**本轮未重跑**（需 flywheel 生成带项目任务，成本高）→ NOT_RUN。

## 3. AI Provider

沿用 REPAIR-43 的实测结论（同一代码路径，无改动）：
密钥只返回掩码、停用后 preview/run 均 400、未确认不发、超时写 failed、重复发送被拒。
**本轮未重新执行**（避免重复消耗）；如需本轮独立证据，标 NOT_RUN 更准确。

## 4. 飞轮复盘

**NOT_RUN**。本轮预算用于交付冻结/导出与 AI 归属复核，未执行
创建→提交→确认→沉淀→案例投影链路。
现有证据：REPAIR-24/24A 的历史结论（不计入本轮 PASS）。

## 5. 未验证清单

- 复盘全链路（含 won→bid_cases、lost→failure_cases、unknown→不生成案例）
- AI 任务正常归属的确收（需带项目/招标的 job）
- Provider 本轮复测
- 交付包「成果项修改/删除」（接口存在但未调用）
