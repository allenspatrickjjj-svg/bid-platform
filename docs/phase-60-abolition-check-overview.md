# Phase 60 — 废标/否决自查「招标级核对汇总」上列表层（只读聚合）

> 承接 Phase 59（`docs/phase-59-requirement-check-closure.md`）：自查项已可人工
> 逐条核对（满足/不满足/未核 + 核对人/时间），但状态只藏在**单个招标的详情面板**里。
> 投标前"到底还有哪些招标没核对完、哪条不满足"需要逐个点开才能回答，招标列表层
> （/tenders）与驾驶舱视角没有任何汇总信号。
> Phase 60 把 `category='disqualification'` 行的三态核对状态按招标聚合，暴露到
> 招标列表层：逐招标徽标（核 满足/总数 + 三态配色）+ 全局汇总提示条。
> **汇总只读、零写操作、零迁移；状态依然只能人工设置；汇总仅为人工把关提示，
> 绝不自动判定废标或否决投标。**

## 1. 背景与断点

- Phase 56：废标条款经一键分发落为 `requirements` 行（`category='disqualification'`）。
- Phase 58：前端拆出红色只读自查区块（详情面板内）。
- Phase 59：行内三态人工核对闭环（PATCH check + 服务端派生核对人/时间 + 进度/红色提醒）。
- 断点：核对状态**没有列表级投影**。用户进入「招标作战中心」只能看到招标名称/
  状态/预算，无法回答"这些招标里废标自查核对到哪一步了"；必须逐一点开详情。
  本期以最小只读聚合补齐这一视角，不新增任何写路径与 schema 变更。

## 2. 范围

| 维度 | Phase 60 |
| --- | --- |
| 数据库 schema | **零变更、零迁移**（复用 Phase 59 的 `check_status/checked_by/checked_at` 三列） |
| 后端服务 | `tender.abolition_check_overview(db, tenant_id)`：仅 disqualification 行、按招标聚合 total/satisfied/unsatisfied/unchecked + `last_checked_at` + 全局 totals；纯读 |
| 后端端点 | `GET /api/tenants/{tenant_id}/tenders/abolition-check-overview`，canonical 授权链 + `tender.read`；只读不写审计 |
| 前端 | 列表新增「废标自查」列：逐招标徽标（三态配色 + title 明细 + 点击展开详情）+ 面板顶部汇总提示条（三态优先级）；`api.js`/`api.d.ts` 只读封装 |
| 写/判定 | **零写**；解析/simulated/doc_autofill 仍不写状态；不自动判定废标、不改任何招标/投标状态 |

## 3. 服务层契约（`backend/tender.py`）

`abolition_check_overview(db, tenant_id) -> dict`：

1. 查询范围：`Requirement.tenant_id == tenant_id AND category == "disqualification"`，
   按 `(tender_id, id)` 排序全量取回（聚合规模=租户废标项总数，无分页必要；
   如未来出现超大租户再评估）。
2. 按 `tender_id` 聚合：`total/satisfied/unsatisfied/unchecked`；
   状态归一化 `check_status or "unchecked"`（None/缺省 → 未核）。
3. `last_checked_at`：该招标下所有**非空** `checked_at` 的最大值。时间列为服务端
   定长 `'%Y-%m-%d %H:%M'`，字典序即时序；全部未核 → `None`。
4. 无自查项的招标**不出现**在 `tenders` 数组（零项 ≠ 已清，不制造虚假的安全感）。
5. `totals`：`{tenders, total, satisfied, unsatisfied, unchecked}`，为各招标求和。
6. 纯读：无任何 `add/commit`，无审计事件（只读投影不产生审计噪声）。

返回结构：

```python
{
  "tenders": [
    {"tender_id": 1, "tender_title": "…", "total": 2, "satisfied": 1,
     "unsatisfied": 0, "unchecked": 1, "last_checked_at": "2026-01-01 09:30" | None},
    …
  ],
  "totals": {"tenders": N, "total": N, "satisfied": N, "unsatisfied": N, "unchecked": N},
}
```

## 4. 端点与授权（`backend/routers/bidops.py`）

`GET /api/tenants/{tenant_id}/tenders/abolition-check-overview`

- 复用本文件 canonical 授权链 `_authorize`：
  `resolve_tenant_for_user`（非成员 → 404）→ `resolve_principal`（未绑定身份 → 403）
  → `rbac.has_permission(..., 'tender.read')`（缺权 → 403）。
- **只读**：成功路径不写审计、不写任何状态（与 Phase 59 的 PATCH 全量审计刻意区分）。
- 错误经既有 `_err` 映射，与域内其它端点一致。

前端封装（`api.js`，只读、无 method/body）：

```js
getAbolitionCheckOverview: (tenantId = defaultTenant()) =>
  request(`/api/tenants/${tenantId}/tenders/abolition-check-overview`)
```

## 5. 前端交互（`frontend/src/pages/TenderCenter.tsx`）

- 列表表格 8 列 → 9 列，状态与详情之间插入「废标自查」列；空态 colSpan 同步 8→9。
- 逐招标徽标（`.tc-abol-badge`，button，点击=展开该招标详情，与「查看」同链路）：
  - 文案 `核 {satisfied}/{total}`；无汇总的招标（无自查项）回落 `<span class="tc-muted">—</span>`。
  - 三态配色优先级：`unsatisfied>0` → `is-risk`（红）> `unchecked>0` → `is-pending`（琥珀）
    > 其余 → `is-clear`（绿）。
  - `title`  Tooltip：`废标/否决自查共 N 条：满足 X · 不满足 Y · 未核 Z[；最近核对 …]
    （系统仅提示，不自动判定废标）`。
- 面板顶部汇总提示条（`.tc-abol-summary`，与徽标同三态优先级）：
  - 风险：`⛔ 废标/否决自查共 N 条，其中 Y 条核对为「不满足」，存在废标/否决风险，请重点处置（系统仅提示，不自动判定废标）。`
  - 未决：`⚠️ 废标/否决自查共 N 条，还有 Z 条尚未核对，请在投标前逐条核对完毕（系统仅提示，不自动判定废标）。`
  - 全清：`✅ 全部 N 条废标/否决自查项均已人工核对且满足。系统仅作提示，不自动判定废标。`
  - **`totals.total == 0` 不渲染汇总条**（没有自查项 ≠ 核对已清）。
- 加载策略：`getAbolitionCheckOverview` **绝不并入** `Promise.all([listTenders,
  listBidProjects])`，独立 `.catch(() => setAbolishOverview(null))`——无 `tender.read`
  的成员调用汇总会 403，必须降级为"看不到徽标"，不得阻断整个列表加载。
- 明细内人工核对成功后（Phase 59 的 `setAbolishCheck`）同步刷新汇总徽标，
  同样独立容错（汇总不可用不影响核对结果本身）。
- 全部新样式以 `tc-abol-*` 前缀入 `styles.css`，页面零内联，design-system `tc-`
  守卫继续兜底。

## 6. 治理红线

- **只读聚合**：服务层零写、零迁移、零审计；端点不提供任何改状态通道。
- **状态依然只能人工设置**：汇总仅投影 Phase 59 的人工核对结果；
  解析/simulated/doc_autofill 路径仍一律不写状态。
- **不自动判定废标**：徽标 title 与汇总文案均明示"系统仅提示，不自动判定废标"。
- **403 降级不阻断**：无 `tender.read` 成员看到的是完整列表（无徽标），而非白屏/报错。
- **不制造虚假安全感**：零自查项招标无徽标、不进汇总；`totals.total=0` 不显示汇总条。
- **租户严格隔离**：聚合以 `tenant_id` 过滤 + canonical 授权链，跨租户 404、缺权 403。

## 7. 测试门禁

- 新增后端测试 `backend/tests/test_phase60_abolition_check_overview.py`（12 例）：
  空态；无自查项招标排除；逐招标三态计数；仅 disqualification 计入（technical 等不污染）；
  `last_checked_at` 取最大且全未核为 None；跨招标 totals 聚合；只读不改行；
  跨租户 404；租户隔离；缺 `tender.read` 403；未认证 401。
- 新增前端契约测试 `frontend/tests/phase60-abolition-check-overview.test.tsx`
  （9 例，.tsx 不 import `node:*`）：api 只读封装（无 method/POST）、`api.d.ts`
  结构、独立加载独立容错（`Promise.all` 仅两个请求、catch 内不 notify）、9 列与
  colSpan、徽标三态与点击展开、汇总条三态优先级与 total=0 不显示、文案红线、
  核对后同步刷新、零内联样式。
- 回归：tender 域六套件（phase56/57/58/59/60/tender/tender_ops）合计 65 passed；
  phase58+phase59+design-system 三套件 104 passed；tsc=0、vite build 通过。
- E2E `frontend/tests-e2e/tenders.spec.ts` 新增第 5 例（真实链接）：授权成员 →
  UI 建 4 招标（风险/未决/全清/无项）→ API 种不同核对状态 → API 实读汇总断言
  服务端契约 → 刷新后断言徽标三态/title 红线/汇总条/无项回落 — → 点击徽标展开
  详情。 helpers.ts 的 `establishAuthorizedMember`/`provisionTenantUserViaGovernance`
  增加幂等复用（同一 spec 隔离 backend 内重复装配时复用既有租户身份与绑定），
  不影响各 spec 首次调用的全新 provision 语义。

## 8. 不做边界

- 不做按核对状态筛选/排序/导出（列表仍按既有口径）。
- 不做驾驶舱/首页级汇总挂件（本期只到招标列表层）。
- 不做核对截止时间、@提醒、通知推送。
- 不做从列表层直接改核对状态（仍须进详情人工核对，写面不扩大）。
- 不自动判定废标、不触发任何投标状态流转；汇总仅人工把关提示。
