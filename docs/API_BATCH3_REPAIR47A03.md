# 业务写入与审批接口审计（REPAIR-47A-03）

| 项 | 内容 |
|---|---|
| 时间 | 2026-12-06 14:30–15:05 |
| 范围 | 14 个核心模块的 POST/PATCH/PUT/DELETE 共 **118** 条 |
| 证据 | api.js 路径字面量 + 真实 HTTP 写入 + 数据库核对 |

## 1. 分布

| 类 | 数量 | 判据 |
|---|---|---|
| A | 17 | `frontend/src` 存在该路径字面量（API 封装层） |
| U | 101 | 未在字面量层证明前端入口（部分可能经模板拼接调用） |

模块分布：scorestrategy=14, pricing=13, proposal_generation=13, selection=11, analysis=10, workspace=10, external_dispatch=10, bidops=10, bid_assembly=9, ai_authoring_api=7

## 2. 真实验证（开发库 `bid`，真实 HTTP + DB 前后核对）

| # | 操作 | 结果 | DB 证据 |
|---|---|---|---|
| 1 | 创建项目 `R47A03-143213` | 200 | `biz_projects#27` 落库，同 code 仅 1 行 |
| 2 | 重复同 code | **409** `DUPLICATE_PROJECT_CODE` | 未新增行（仍 1 行） |
| 3 | 创建方案（tender 14） | 200 | `solutions#5` tenant=1 tender=14 status=draft |
| 4 | 创建交付包（project 27） | 200 | `delivery_packages#6` project=27 status=DRAFT |
| 5 | 交付包缺 project_id | **404** | 未落库 |
| 6 | 跨租户写（tenant 5，token 属 tenant 1） | **404** | tenant5 下 `X-1` 行数 **0** |

状态落点正确：方案 `draft`、交付包 `DRAFT`，均非终态（不越过审批）。

## 3. 结论

- 写入接口**真实落库**，非假成功；
- 重复提交由唯一索引兜底 → 409，不产生重复记录；
- 跨租户写入被服务端拒绝，且未产生任何行；
- 本轮**未发现 P0/P1 缺陷**。

## 4. 明确未完成

- 118 条写接口中，只有 **17** 条在 `api.js` 字面量层证明有前端封装；
  其余 **101** 条**没有逐条证明**前端入口（模板拼接调用未逐一核对）→ 保留 U。
- 只对 **3 类写操作**（项目/方案/交付）做了真实 HTTP+DB 验证；
  分析、评分、报价、选型、复盘、知识沉淀的写接口**未在本轮实测**。
- 审批状态机（accept/reject/revise）本轮未重跑（REPAIR-45/47 有历史证据，不计入本轮 PASS）。
