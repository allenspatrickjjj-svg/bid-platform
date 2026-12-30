# TASK-REPAIR-13 — 十四模块深度业务闭环（第一轮）

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL（3 个模块完成深度闭环，其余完成静态+渲染复核）** |
| 时间 | 2026-12-05 08:10–08:40 |
| 基线 | HEAD `f41e77c`，dirty 229，staged 0，生产 API 运行中未动 |

## 一、交付成果包 —— COMPLETE（7/7）

**接入前缺口**：页面只能新建成果包，**没有添加成果项的入口** → 成果包恒为空 →
冻结永远 409 → 导出按钮永远 disabled。这是"看起来有功能、实际走不通"的典型。

**修复**：`DeliveryCenter.tsx` 增加成果项表单（章节选择 + 手工内容），调用
`POST /api/delivery/packages/{id}/items`（后端按 section upsert）。

**验收（Chromium 7/7）**

| # | 断言 | 实测 |
|---|---|---|
| 01 | 新建成果包 | PASS |
| 02 | 成果项保存并回显 | PASS |
| 03 | 冻结成功 | 状态转「已冻结」 |
| 04 | 冻结后导出可用 | PASS |
| 05 | 导出 ZIP 真实下载 | **34,820 bytes，magic `PK`** |
| 06 | 刷新后仍为已冻结 | PASS |
| 07 | 无 JS 异常 | PASS |

**数据库核实**

```
delivery_packages: (1,'R13 交付包',DRAFT,export_digest null)
                   (2,'R13 闭环包',FROZEN,export_digest 非空)
delivery_package_items: (2,'basic','manual','R13 项目基本信息成果内容')
```

## 二、可观测性 —— COMPLETE（5/5）

页面使用真实接口：`listTraces` / `traceSummary` / `aiMetrics` / `aiAlerts` / `listAudits` /
`getDecisionVetoReport`，无 mock 常量。

验收：页面渲染、12 次真实 API 调用、0 接口错误、存在追踪/审计视图、0 JS 异常。

> 首轮出现的 `/api/projects` `/api/home` 404 **不是产品缺陷**：测试脚本在应用初始化后才写
> `bid.currentTenantId`，导致首屏按默认租户 3 请求，而本隔离库数据在租户 1。
> 改用 `addInitScript` 在页面脚本前写入后，全部 200。

## 三、治理中心 —— PARTIAL（端点可用，缺首个治理员引导）

**404 根因**（代码级）：

```python
# routers/governance.py:86
authorized = db.query(TenantGovernanceGrant.id).filter_by(
    tenant_id=tenant_id, user_id=user.id).first() is not None
if not authorized or LegacyUserMembership 不存在:
    raise HTTPException(404, "租户不存在或无权访问")
```

即必须同时具备 `TenantGovernanceGrant` 与成员关系。**系统里没有任何创建首个授权的入口**
（全仓只有 `e2e_seed.py` 造数据），因此全新库的治理中心必然 404。

**验证**：在隔离库为 admin 种入一条 grant（仅测试数据）后，`/members` 返回真实成员列表
（admin governor=true、manager/member governor=false），治理中心页面 0 接口错误、717 字符。

**结论**：端点与页面正常；缺的是**引导流程**。这属于权限体系设计，
不自造"首个治理员自动授权"逻辑（会放宽安全边界），列为待裁决项。

## 四、其余模块静态复核

| 页面 | 按钮 | 无事件 | api 调用 | Mock |
|---|---|---|---|---|
| CommanderWorkspace | 2 | 0 | 4 | 无 |
| ProjectDashboard | 6 | 0 | 13 | 无 |
| Home | 0 | 0 | 1 | 无 |
| ProjectWorkspace | 1 | 0 | 15 | 无 |
| WorkflowDesigner | 8 | 0 | 5 | 无 |
| Assistant | 3 | 0 | 5 | 无 |
| AITaskCenter | 7 | 0 | 5 | 无 |
| RetrospectiveCenter | 0 | 0 | 5 | 无 |
| ImportWorkspace | 6 | 0 | 8 | 无 |
| AiProviders | 6 | 0 | 6 | 无 |
| BidAICenter | 6 | 0 | 0（用 fetch） | 无 |
| Observability | 3 | 0 | 6 | 无 |
| Governance | 15 | 0 | 18 | 无 |
| DeliveryCenter | 4 | 0 | 5 | 无 |

**全平台无"无事件按钮"、无 Mock 数据残留**（这一项从审计时的 60 个降到 0）。

## 五、本轮未做

- 上述 11 个模块只做了静态复核，**未做写操作闭环**（交付/可观测/治理已完成）
- 跨模块链路（项目→招标→分析→报价→交付）未做端到端浏览器串联
