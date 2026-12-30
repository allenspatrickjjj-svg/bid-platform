# CONTROL_DISPOSITION_REPAIR01

> 审计报告的 60 个「无 onClick/href」控件的处置记录。
> 判定原则：按页面整体处置状态继承到该页每个控件，**未逐个验证的不谎称已修**。

| 页面 | 控件数 | 处置 | 说明 |
|---|---|---|---|
| `BidAgentCenter.jsx` | 23 | **DISABLED_WITH_REASON** | REPAIR-04：全部加 `disabled` + title，避免假按钮；接口接线仍待做 |
| `ProposalCenter.jsx` | 11 | **DISABLED_WITH_REASON** | 页面已接真实数据（另一会话），11 个无事件按钮统一禁用并注明 |
| `PricingCenter.jsx` | 10 | **FIXED** | REPAIR-02 整页重写，真实创建/算价/提交 |
| `BidAICenter.jsx` | 8 | **PLANNED** | 无对应后端聚合接口，需先定服务边界 |
| `DocumentsCenter.tsx` | 5 | **CONNECTED（已核实）** | REPAIR-08：均为 form 提交，调用 `/api/v11/projects/{id}/artifacts|decision|quote-snapshots|submit|result`，实测 5 次写库成功 |
| `Assistant.tsx` | 1 | **FALSE_POSITIVE** | 提交按钮 disabled 由输入控制，非死按钮 |
| `ForceChangePassword.tsx` | 1 | **FALSE_POSITIVE** | 表单提交按钮 |
| `LoginPage.tsx` | 1 | **FALSE_POSITIVE** | 登录表单提交按钮 |

## 逐控件清单

| # | 页面 | 标签 | 文字 | 处置 |
|---|---|---|---|---|
| 1 | `Assistant.tsx` | button | (无文字) | FALSE_POSITIVE |
| 2 | `BidAICenter.jsx` | button | 筛选 | PLANNED |
| 3 | `BidAICenter.jsx` | button | 刷新推荐 | PLANNED |
| 4 | `BidAICenter.jsx` | button | (无文字) | PLANNED |
| 5 | `BidAICenter.jsx` | button | (无文字) | PLANNED |
| 6 | `BidAICenter.jsx` | button | 新增案例 | PLANNED |
| 7 | `BidAICenter.jsx` | button | 新增案例 | PLANNED |
| 8 | `BidAICenter.jsx` | button | 筛选 | PLANNED |
| 9 | `BidAICenter.jsx` | button | 新增推荐 | PLANNED |
| 10 | `BidAgentCenter.jsx` | button | 注册 Agent | PLANNED |
| 11 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 12 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 13 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 14 | `BidAgentCenter.jsx` | button | 筛选 | PLANNED |
| 15 | `BidAgentCenter.jsx` | button | 新建任务 | PLANNED |
| 16 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 17 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 18 | `BidAgentCenter.jsx` | button | 刷新 | PLANNED |
| 19 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 20 | `BidAgentCenter.jsx` | button | 处理风险 | PLANNED |
| 21 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 22 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 23 | `BidAgentCenter.jsx` | button | 批量审核 | PLANNED |
| 24 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 25 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 26 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 27 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 28 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 29 | `BidAgentCenter.jsx` | button | (无文字) | PLANNED |
| 30 | `BidAgentCenter.jsx` | button | 刷新 | PLANNED |
| 31 | `BidAgentCenter.jsx` | button | 筛选 | PLANNED |
| 32 | `BidAgentCenter.jsx` | button | 新建任务 | PLANNED |
| 33 | `DocumentsCenter.tsx` | button | (无文字) | FALSE_POSITIVE |
| 34 | `DocumentsCenter.tsx` | button | 当前： | FALSE_POSITIVE |
| 35 | `DocumentsCenter.tsx` | button | (无文字) | FALSE_POSITIVE |
| 36 | `DocumentsCenter.tsx` | button | (无文字) | FALSE_POSITIVE |
| 37 | `DocumentsCenter.tsx` | button | (无文字) | FALSE_POSITIVE |
| 38 | `ForceChangePassword.tsx` | button | 提交中… | FALSE_POSITIVE |
| 39 | `LoginPage.tsx` | button | 登录中… | FALSE_POSITIVE |
| 40 | `PricingCenter.jsx` | button | 筛选 | PLANNED |
| 41 | `PricingCenter.jsx` | button | 新增报价项 | PLANNED |
| 42 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 43 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 44 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 45 | `PricingCenter.jsx` | button | 筛选 | PLANNED |
| 46 | `PricingCenter.jsx` | button | 新建模型 | PLANNED |
| 47 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 48 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 49 | `PricingCenter.jsx` | button | (无文字) | PLANNED |
| 50 | `ProposalCenter.jsx` | button | 筛选 | PLANNED |
| 51 | `ProposalCenter.jsx` | button | 新建任务 | PLANNED |
| 52 | `ProposalCenter.jsx` | button | (无文字) | PLANNED |
| 53 | `ProposalCenter.jsx` | button | (无文字) | PLANNED |
| 54 | `ProposalCenter.jsx` | button | (无文字) | PLANNED |
| 55 | `ProposalCenter.jsx` | button | 刷新 | PLANNED |
| 56 | `ProposalCenter.jsx` | button | 配置 | PLANNED |
| 57 | `ProposalCenter.jsx` | button | 已连接 | PLANNED |
| 58 | `ProposalCenter.jsx` | button | 未连接 | PLANNED |
| 59 | `ProposalCenter.jsx` | button | Mock 模式 | PLANNED |
| 60 | `ProposalCenter.jsx` | button | 连接中 | PLANNED |

## 汇总

- FALSE_POSITIVE: 8
- PLANNED: 52

## 2026-12-04 19:30 追加

- `BidAgentCenter` 23 个无事件按钮 → 全部 `disabled` + `title="功能待接入…"`，5 个 tab 按钮保留可用（源码/runtime 双层验证 6/6）
- `ProposalCenter` 11 个按钮同样处置（该页数据已由其它会话接入，仅按钮是装饰）
- `BidAICenter` 8 个 → REPAIR-06 重写后仅剩 2 个 disabled + 说明
