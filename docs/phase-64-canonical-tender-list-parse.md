# Phase 64 — Canonical 招标列表解析契约修复（Commercial / Inquiry / Sourcing 三页恒空缺陷族收口）

> 承接 Phase 63（`docs/phase-63-abolition-submission-gate.md` §6/§9 已记录
> 「InquiryCenter 存在同形态解析（`data.tenders`），本轮未动，建议单独立项」）：
> Phase 63 仅修复了 `TimelineWorkspace.tsx` 一页并以 E2E 实测复现。本期按该
> 立项线索全仓盘点，实证**同形态缺陷实际波及 3 页**（`CommercialCenter` /
> `InquiryCenter` / `SourcingCenter`，其中 `SourcingCenter` 为 Phase 63 文档
> 遗漏项），一并修复 + 契约测试全页面锁定 + 新 E2E spec 反证。

## 1. 背景与断点：契约形状缺陷族

- **后端契约真相**（`backend/routers/canonical.py:122-127`）：

  ```python
  @router.get("/tenders")
  def tenders(...):
      rows = view.tender_view(db, session_tenant)
      return {"tenant_id": session_tenant, "count": len(rows), "items": rows}
  ```

- **api 层零解包**（`frontend/src/api.js:508-509`）：`listCanonicalTenders`
  原样返回 `request()` 响应体，页面层必须自行按 `{items}` 收窄。
- **缺陷形态**：页面按**不存在的** `data.tenders` 解析 → `undefined || []`
  → 招标下拉恒空（「（无可用招标）」+ EmptyBlock），页面核心功能不可达。
- **缺陷谱系**：Phase 38 首次引入（TimelineWorkspace，E2E 实测复现）→
  Phase 63 修复 TimelineWorkspace 一页，文档记录 InquiryCenter 同形态未动
  → 本期全仓 `grep data\.tenders` 盘点，实证 3 页同缺陷 + 4 页正确口径 +
  1 页已修。

## 2. 全仓盘点（8 个调用页面，单一契约口径）

| 页面 | 路由 | Phase 64 前解析 | 状态 |
| --- | --- | --- | --- |
| `AnalysisCenter.tsx:129` | `/analysis/business` | `(res as {items?}).items ?? []` | 正确 |
| `BidAssemblyWorkspace.tsx:17` | `/bid-assembly` | `r?.items \|\| []` | 正确 |
| `PricingWorkspace.tsx:180` | `/pricing` | `(res as {items?}).items ?? []` | 正确 |
| `SelectionWorkspace.tsx:46` | `/selection` | `r?.items \|\| []` | 正确 |
| `TimelineWorkspace.tsx:258` | `/timeline` | `data.items \|\| data.tenders \|\| []` | Phase 63 已修 |
| **`CommercialCenter.tsx:84`** | **`/commercial`** | **`data.tenders \|\| []`** | **本期修复** |
| **`InquiryCenter.tsx:77`** | **`/inquiries`** | **`data.tenders \|\| []`** | **本期修复** |
| **`SourcingCenter.tsx:63`** | **`/sourcing`** | **`data?.tenders \|\| []`** | **本期修复** |

三页均实挂路由（`App.jsx:277/282/287`），缺陷影响真实交付功能：
商务条款、问询函、寻源自动比对的招标下拉恒空。

## 3. E2E 掩盖链分析（为何 CI 90 passed 未暴露）

1. `sourcing-closed-loop.spec.ts` 在 V1.0-42 已重写为「寻源中心空态契约」
   断言（无产品 Panel / 已寻源 0/0）——空态下恒空下拉不可见，spec 不触及；
2. `CommercialCenter` / `InquiryCenter` **无任何 UI 级 E2E 覆盖**
   （nav-convergence 仅验路由可达/可见性）；
3. CI 全绿 ≠ 缺陷不存在——本期以新 spec 补齐商业条款中心 UI 级覆盖。

## 4. 修复明细（3 页，同 Phase 63 样板）

统一为 `items` 优先 + `tenders` 兼容回退，并带契约注释（防后人「简化」
回缺陷形态）：

```ts
// 后端 /api/canonical/tenders 契约为 { tenant_id, count, items }
// （与 AnalysisCenter / SelectionWorkspace 同口径；Phase 64 修复按不存在的
//  data.tenders 解析导致商务条款页招标下拉恒空的缺陷）。
const list = Array.isArray(data) ? data : (data.items || data.tenders || [])
```

- `CommercialCenter.tsx`：类型标注补 `items?: CanonicalTender[]`；
- `InquiryCenter.tsx`：类型标注补 `items?`；
- `SourcingCenter.tsx`：`data?.items || data?.tenders || []`（AutoMatchPanel）。

## 5. 防回归：契约测试 + E2E 反证

- **契约测试** `frontend/tests/phase64-canonical-tender-list-parse.test.js`
  （6 例，node:fs 实读源码）：后端契约真相断言（`{"tenant_id": ..., "count": ...,
  "items": rows}` 且无 `"tenders"` 键）↔ api 层零解包 ↔ 调用页面集合锁定
  （8 页，新页面须显式入册）↔ 每页按 `{items}` 解析且禁裸 `data.tenders`
  主解析 ↔ 本轮三页锚点（items 优先 + tenders 回退）↔ 解析口径行为冒烟。
- **E2E 新 spec** `frontend/tests-e2e/commercial-tender-dropdown.spec.ts`
  （1 例，per-spec 隔离 backend）：UI 真实建招标 → `/commercial` 下拉按
  `{items}` 契约真实填充并默认选中（`option[value=tenderId]` 存在即反证
  恒空缺陷复萌）→ 新建条款 DRAFT → 服务端实读 → 提交 SUBMITTED → 批准
  （真实 `window.prompt` 人工操作者）→ APPROVED 锁定态。
- **回归**：`sourcing-closed-loop.spec.ts` 3 passed（空态契约不受影响）。

## 6. 踩坑记录（跨会话价值）

1. **侧边栏导航按钮 accessible name 含 emoji 前缀**（如 `"📄 招标作战中心"`）：
   `navItemExact`（`exact: true`）匹配失败；E2E 须用非 exact `navItem`
   （该子串在侧边栏唯一，无 strict mode violation）。
2. **Panel `hasText` 全文本过滤会误中**：`locator('.panel', { hasText: '商务条款' })`
   命中「选择招标」面板——其 option 文案含招标标题「E2E 商务条款 …」。
   精确口径：`has: page.locator('.panel-h > .t', { hasText: /^商务条款$/ })`。
3. `.js` 契约测试严禁 TS 类型注解（vite/oxc 不做 TS 解析，`PARSE_ERROR`）。

## 7. 门禁证据

- `tsc --noEmit`：0 错误；
- vitest 全量：35 文件 419 tests passed（基线 413 + 本轮 6）；
- `vite build`：成功（E2E 跑 dist 产物）；
- E2E：新 spec 1 passed + sourcing 回归 3 passed；
- 后端 pytest 全量：见 CHANGELOG / 提交说明（本轮零后端改动）。
