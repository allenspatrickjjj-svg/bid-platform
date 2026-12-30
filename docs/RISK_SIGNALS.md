# 风险信号盘点（REPAIR-25A）

实测环境：隔离开发库 `bid` @ 144031（2026-12-05）。

| # | 信号 | 数据源 | 当前项目 20 实测 | 缺失 |
|---|---|---|---|---|
| 1 | 投标截止时间 | `tenders.bid_deadline`（varchar） | 4 条有值 | 文本类型，无法算"剩余天数/逾期" |
| 2 | 资料完整性 | — | 不可计算 | 无必需资料清单模型（`tender_documents` 只有文件，没有"应有哪些"） |
| 3 | 技术分析问题 | `analysis_items` | 4 条 PENDING_REVIEW | — |
| 4 | 评分缺口 | `score_items_v2` | 缺目标分 0 / 低于目标 0 | `target_score` 大量为 NULL（全库 63 条） |
| 5 | 报价异常 | `quote_versions` | 不可计算 | 无成本/报价偏离阈值 |
| 6 | 未解决风险 | `retrospective_findings(kind=risk)` | 0 | 复盘样本太少（当前 1 条复盘） |
| 7 | 逾期工作任务 | `wb_tasks` | 未完成 0 | 无到期日字段，只能算"未完成"不能算"逾期" |
| 8 | 历史失败经验 | `retrospectives(outcome in lost/invalid/abandoned)` | 1 | — |

## 结论

- **可计算的 6 类**已作为 `risk_signals` 暴露，均为事实计数，不含阈值判断。
- **不可计算的 3 类**（资料完整性、报价异常、逾期任务）已在响应中返回 `null` + 原因。
- `risk_level` 保持 `null`，等 ADR-G 的阈值定义。

## 待产品确认

1. 风险等级枚举与阈值
2. 多信号合成规则
3. 是否补齐 `tenders.bid_deadline` 的日期类型与 `wb_tasks.due_date`
