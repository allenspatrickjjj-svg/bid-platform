# TASK-REPAIR-08 — DocumentsCenter 五个按钮真实功能核验

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（结论：无需改代码，按钮本就真实）** |
| 时间 | 2026-12-04 22:40–23:00 |

## 1. 结论先行

审计报告把 DocumentsCenter 的 5 个按钮列为"无动作控件"，**属误判**：
它们是 `<button type="submit">`，事件绑定在 `<form onSubmit>` 上，各自调用真实接口。

| 按钮 | API | 后端路由 |
|---|---|---|
| 登记材料版本 | `createBidArtifact` | `POST /api/v11/projects/{id}/artifacts` |
| 保存正式决策 | `decideBid` | `POST /api/v11/projects/{id}/decision` |
| 保存报价快照 | `createQuoteSnapshot` | `POST /api/v11/projects/{id}/quote-snapshots` |
| 创建不可变提交快照 | `submitBidSnapshot` | `POST /api/v11/projects/{id}/submit` |
| 记录结果证据 | `createBidResult` | `POST /api/v11/projects/{id}/result` |

## 2. 实测

首次运行 6/7 失败：点击后页面无新行。定位为 **403 `缺少 bid.submit 权限`**（环境权限缺口），
并非按钮无效。补授 `bid.submit` / `bid.decision` / `bid.result` / `quote.snapshot` 后：

| # | 断言 | 结果 |
|---|---|---|
| 01–05 | 五个动作提交 | PASS |
| 06 | 重新进入页面数据仍在 | PASS（材料 v1、决策 bid、提交快照 #1 + digest） |
| 07 | 无 JS 异常 | PASS |

**7/7 通过**，页面出现 `📄 R08-材料-001 · work v1`、`当前：bid …`、`提交 #1 · admin dc13e38fe`。

## 3. 价值

- 确认该页 5 个写操作**真实落库**，不是"点了没反应"
- 纠正审计误判（同类误判还有 ProposalCenter/BidAgentCenter，见 §10 更正）
- 暴露真实的环境权限缺口，已记入队列
