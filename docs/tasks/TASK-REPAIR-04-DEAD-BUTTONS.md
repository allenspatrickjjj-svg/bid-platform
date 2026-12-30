# TASK-REPAIR-04 — BidAgentCenter / ProposalCenter 死按钮处置

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE**（诚实化处置，接口接线另行排期） |
| 时间 | 2026-12-04 23:10–23:35 |

## 事实

- `BidAgentCenter.jsx`：28 个按钮，仅 5 个 tab 有 onClick，其余 23 个纯装饰
- `ProposalCenter.jsx`：11 个按钮，0 个 onClick

## 处置

统一加 `disabled` + `title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用"`。
理由：审批/派发/取消等动作有真实业务后果，在缺少确认流程与权限校验前不宜半实现；
禁用 + 明示比"点了没反应"诚实。

## 验收（6/6）

源码层：28 个按钮全部检视、23 个禁用、0 个缺原因；
运行时：带原因禁用按钮存在、5 个 tab 可用、0 JS 异常。
脚本：`.tmp/repair7/verify-agent3.js`

## 后续

列 REPAIR-04b：为 `approve/dispatch/cancel/retry` 接真实接口（需确认弹窗 + 权限校验 + 幂等）。
