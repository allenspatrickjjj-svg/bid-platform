# TASK-REPAIR-05 — 选型列表服务与前端接入

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-04 23:00–23:50 |
| 基线 | HEAD `f41e77c` |

## 1. 缺口

`product_selections` 只有 `GET /api/selections/{id}`（按 id），**没有列表端点**，
导致「产品选型中心」无法列出本项目选型工作区。

## 2. 后端新增

`GET /api/selections`（`routers/selection.py`）

| 能力 | 实现 |
|---|---|
| 租户隔离 | `resolve_tenant_for_user`（会话成员校验，fail closed）+ `_actor/_require("selection.read")` |
| 租户来源 | 同时接受 `X-Tenant-ID` 头与 `tenant_id` 查询参数，均只作"选择项" |
| 项目过滤 | `JOIN tenders ON tenders.id = product_selections.tender_id` → `tenders.biz_project_id` |
| 分页 | `limit`(1–200 默认 50) / `offset`，返回 `total`、`count`、`items` |
| 排序 | `id DESC` |

未新增列、未改表结构。

## 3. 测试（6 passed）

`backend/tests/test_repair05_selection_list.py`

| 用例 | 断言 |
|---|---|
| 租户隔离 | 只返回本租户，另一租户数据不出现 |
| 项目过滤 | 经 `biz_project_id` 生效；不存在的项目返回 0 而非全量 |
| 分页与排序 | total/count 正确、倒序、limit 边界 422 |
| 缺权限 | 无 `selection.read` → 403 |
| 非成员租户 | 404/403 |
| 空租户 | 空页结构正确 |

```
6 passed, 2 warnings in 31.84s
```

## 4. 前端接入

`SelectionCenter.tsx` 新增「选型工作区（真实数据）」面板：
`api.listSelections(?project_id=&limit=&offset=)`，含加载/空/错误三态与上/下一页。

## 5. 浏览器验收（6/6）

| # | 断言 | 结果 |
|---|---|---|
| 01 | 真实数据行渲染 | rows=1 |
| 02 | 显示新建的「R05 选型工作区」 | PASS |
| 03 | 分页控件存在 | PASS |
| 04 | 刷新后仍在 | rows=1 |
| 05 | 换到无数据项目显示空态 | PASS |
| 06 | 无 JS 异常 | PASS |

## 6. 环境侧

补授 `selection.read` / `selection.write` 至隔离库测试角色；生产 RBAC 未动。
