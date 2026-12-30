# TASK-REPAIR-22 — 三台指标同源校验（首页/驾驶舱/指挥台）

| 项 | 内容 |
|---|---|
| 状态 | **BLOCKED（发现数据源分叉，需产品裁决）** |
| 时间 | 2026-12-05 14:05–14:30 |

## 1. 实测对比

| 面 | 接口 | project 12 结果 |
|---|---|---|
| 项目驾驶舱 | `GET /api/projects/12/dashboard` | `scores: []`, `tasks: []`, `products: []` |
| 项目工作台 | `GET /api/workbench/projects/12/summary` | `exists:false`（无脚手架） |
| 指挥台 | 复用 workbench 数据 | 与上同源 |

数据库真值：

```
score_cards 按项目：12→3 张，13→3，14→3，17→3，18→3，19→3
wb_tasks：project 12 = 0, project 20 = 0
```

## 2. 结论：不是"零数据"，而是**读错了源**

`routers/projects.py` 的 dashboard 只读 legacy `ScoreItem`（按 legacy project 映射），
而本项目实际的评分卡在 **`score_cards`（v2，按 tender 归属）**。
结果：项目 12 明明有 3 张评分卡，驾驶舱却显示 0 分项。

这不是渲染问题，也不是空数据问题，而是**两个评分模型并存且未打通**。

## 3. 为什么标 BLOCKED 而不是直接改

两条修法方向相反，属产品/数据模型决策：

| 方案 | 影响 |
|---|---|
| A. 驾驶舱改读 `score_cards`（v2） | 需定义 v2→项目投影规则；legacy 页面可能反过来变 0 |
| B. 建立 v2→legacy 同步 | 双写，维护成本高，易长期不一致 |

在没有裁决前擅自改任一侧，都会让另一侧数字变假。

## 4. 已排除的假说

- 不是租户过滤问题：同一 token、同租户 1，`score_cards` 查询确实命中 12
- 不是前端渲染问题：接口层就返回空数组
- 不是项目映射完全缺失：`products`/`tasks` 同样为空，而 `score_cards` 有数据，
  说明映射存在、只是没接这个模型
