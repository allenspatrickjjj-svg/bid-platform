# Phase 61 — 招标列表按核对状态筛选 + 风险优先排序（只读视图辅助）

> 承接 Phase 60（`docs/phase-60-abolition-check-overview.md`）：核对汇总已上列表层
> （逐招标徽标 + 汇总提示条），但列表本身仍是"一锅平铺"——风险招标、待核招标、
> 全清招标、无自查项招标按建单顺序混排，用户仍要逐行扫描徽标才能回答
> "现在最该处理哪个招标"。
> Phase 61 在 Phase 60 的同一份只读汇总数据上叠加**视图辅助**：按核对状态四档
> 筛选（全部/有不满足项/有待核对/已全清，各档带实时计数）+ 风险优先排序
> （不满足 > 未核 > 全清 > 无自查项，同级稳定）。
> **零迁移、零新端点、零后端改动、零写操作；筛选/排序纯前端态切换，不发起任何
> 请求；状态依然只能人工设置，系统仅提示，绝不自动判定废标。**

## 1. 背景与断点

- Phase 60 之后，列表已回答"每个招标核对到哪一步"（徽标 + title + 汇总条）。
- 断点：没有**切片与优先级**视角。投标前备战通常是"先把有不满足项的处置掉、
  再把未核的核对完"，但混合排序下用户必须逐行找红/琥珀徽标；
  "只看不满足的招标"这类最基本的问题也无法回答。
- 本期以最小纯前端改动补齐：复用 Phase 60 overview 的既有响应，
  按 `tender_id` 关联回列表行，不碰后端、不碰 schema。

## 2. 范围

| 维度 | Phase 61 |
| --- | --- |
| 数据库 schema | **零变更、零迁移** |
| 后端服务/端点 | **零改动**（完全复用 Phase 60 的 `abolition_check_overview` 与只读端点） |
| 前端 | 列表面板新增核对状态筛选条（四档 + 实时计数 + 激活态）；表格行改按"风险优先"稳定排序；筛选空态文案 |
| 写/判定 | **零写**；筛选/排序为纯前端态，不触发任何请求；不自动判定废标、不改任何招标/投标状态 |

## 3. 数据流与纯函数契约（`frontend/src/pages/TenderCenter.tsx`）

数据流：Phase 60 的 `abolishOverview`（按 `tender_id` 索引）→ 每行 severity →
筛选 + 稳定排序 → `visibleTenders`。全部为模块级纯函数（无副作用、可静态契约测试）：

```ts
type AbolitionFilter = 'all' | 'unsatisfied' | 'unchecked' | 'clear'

// severity 口径与 Phase 60 徽标三态完全一致；summary 缺失 = 无自查项 = 'none'
abolishSeverityOf(s?: AbolitionCheckTenderSummary): string
  = !s ? 'none' : (s.unsatisfied > 0 ? 'unsatisfied' : (s.unchecked > 0 ? 'unchecked' : 'clear'))

matchesAbolitionFilter(severity, filter) = filter === 'all' ? true : severity === filter

ABOLISH_SEVERITY_RANK = { unsatisfied: 0, unchecked: 1, clear: 2, none: 3 }

sortTendersByAbolitionRisk(rows, severityOf)  // 稳定排序：rank 升序，同级按原 index
```

关键语义：

1. **无自查项招标（`none`）不属于任何核对态**：只命中 `all`——与 Phase 60
   "零项 ≠ 已清、不进汇总"同口径，不制造虚假的安全感。
2. **`全部` 不隐藏任何东西**：筛选是视图辅助；且风险行因优先排序恒在最前，
   「不满足」永远第一个被看到。
3. **汇总不可用（403 降级，`abolishOverview=null`）时**：全部行 severity='none'，
   排序退化为原顺序、筛选条不渲染——功能优雅消失，列表照常工作。
4. **计数基于全量列表**（不随当前筛选收窄），四档计数恒等于可切换目标的真实规模。

## 4. 交互设计

- **筛选条**（`.tc-abol-filters`，`role="group"` + aria-label，仅汇总可用时渲染）：
  分段按钮四档，`aria-pressed` 表激活态，文案 `{标签}（{计数}）`；
  默认「全部」（不默认隐藏任何招标）。点击 = `setAbolishFilter` 纯态切换，
  **不发任何 API 请求**（E2E 以请求计数 0 实证）。
- **风险优先排序**：默认即生效（无需额外开关）。`unsatisfied` 行置顶、
  `unchecked` 次之、`clear` 再次、`none` 垫底；同级严格保持原建单顺序（稳定排序），
  避免同风险行反复跳动。
- **空态二分支**：列表本身为空 → 沿用 Phase 14.2 以来的原空态文案
  （`暂无招标项目，点击右上角「新建招标」开始`）；**筛选为空** → 各档明确空态：
  - 有不满足项：`当前没有核对为「不满足」的废标/否决自查项（系统仅提示，不自动判定废标）`
  - 有待核对：`当前没有待核对的招标：所有废标/否决自查项均已人工核对（系统仅提示，不自动判定废标）`
  - 已全清：`当前没有「已全清」的招标：有自查项的招标均还有未核或不满足项`
  - 空态明确告知"这是筛选结果为空"而非"没有数据"，引导切回「全部」。
- 不满足/未核两档空态重申红线「系统仅提示，不自动判定废标」。
- 全部新样式 `tc-abol-filters` / `tc-abol-filters-label` / `tc-abol-filter`（含
  `.is-active` 复合类）入 `styles.css`，页面零内联，design-system `tc-` 守卫兜底。

## 5. 治理红线

- **零新端点、零写路径**：筛选/排序不发明任何请求；Phase 59 的 PATCH 仍是唯一写入口。
- **状态依然只能人工设置**：本期连读都不新增，更无写；解析/simulated/doc_autofill 照旧不写状态。
- **不自动判定废标**：空态与 Tooltip 明示"系统仅提示，不自动判定废标"。
- **不隐藏风险**：「全部」档永远全量可见；风险行优先排序置顶；任何档位都不删除数据。
- **403 降级不阻断**：无 `tender.read` 成员看不到汇总 → 筛选条不渲染、排序退化为原顺序，列表完整可用。
- **不制造虚假安全感**：无自查项 ≠ 已全清（`none` 不进 clear 档）。
- **租户隔离不变**：数据源仍是 Phase 60 的租户级只读聚合，本期无新查询面。

## 6. 测试门禁

- 新增前端契约测试 `frontend/tests/phase61-abolition-check-filter.test.tsx`
  （11 例，.tsx 不 import `node:*`）：筛选四档定义与同口径、匹配语义（all 恒真、
  none 仅命中 all）、severity 优先级与稳定排序（index 决胜 + 未知兜底 rank=9）、
  `visibleTenders` 组成与空态二分支、无自查项仅出现在「全部」、筛选条仅汇总可用时
  渲染 + `aria-pressed` + 纯态切换、文案红线、零内联、类名收集安全
  （className 走辅助函数，规避 design-system 类名收集正则被模板字符串内引号截断的坑）。
- 回归：design-system 守卫 90 passed；Phase 60 契约 9 passed 无回归；
  tsc=0；vite build 通过（`tc-abol-filter` 入 dist CSS、筛选文案入 dist JS）。
- E2E（真实链接，两例）：
  1. `tenders.spec.ts` 第 6 例：授权成员 → UI 建 4 招标（风险/待核/全清/无项）→
     API 种不同核对状态 → API 实读汇总派生期望计数 → 刷新后断言四档计数与
     API 同口径、默认「全部」下四标风险优先相对次序、逐档点击后仅对应招标可见
     （aria-pressed 同步）、点击期间 API 请求计数为 0、回「全部」后无项招标回归
     （仅「全部」可见）、Phase 60 徽标/汇总条不受影响。
  2. `abolition-filter.spec.ts`（新增独立 spec，per-spec 隔离 backend）：全新库
     只建 1 个全清招标 → 四档计数确定（全部 1/不满足 0/待核 0/全清 1）→
     「有不满足项」「有待核对」两档空态文案逐字断言（含红线声明）→ 「已全清」
     该招标在列 → 回「全部」仍在。（空态契约必须独立 spec：tenders.spec.ts 的
     同库前序用例已覆盖四种状态，无法构造空筛选。）

## 7. 不做边界

- 不做多选筛选组合、URL 深链/刷新保持筛选态、筛选条件收藏。
- 不做排序方向切换或按其它字段（截止时间/预算）排序。
- 不做核对截止时间、@提醒、通知推送（Phase 60 已列，本期仍不做）。
- 不做从列表层直接改核对状态（仍须进详情人工核对，写面不扩大）。
- 不做导出（CSV/Excel）核对清单。
- 不自动判定废标、不触发任何投标状态流转；筛选与排序均仅为人工把关的视图辅助。
