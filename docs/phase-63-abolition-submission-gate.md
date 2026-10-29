# Phase 63 — 递交前人工把关提示（递交留痕面板投影 × prompt 前置提示，只读）

> 承接 Phase 60（`docs/phase-60-abolition-check-overview.md`）、Phase 61
> （`docs/phase-61-abolition-check-filter.md`）与 Phase 62
> （`docs/phase-62-abolition-check-deadline.md`）：废标/否决自查核对态已投影到
> 招标列表（徽标 + 汇总条 + 四档筛选 + 风险优先排序 + 截止倒计时）。
> Phase 63 把同一口径投影到**投标前最后一道人工关口**——递交留痕面板
> （项目时间控制台 `LogisticsSection`）：面板顶部按当前招标的核对态渲染
> 三态把关条，并对 `package` / `upload_receipt` / `final_submit` 三类递交窗口内
> 动作的 `window.prompt` 前置提示文案。**仅提示、不阻断：登记/确认操作照常可用；
> 零新端点、零写、零迁移；绝不自动判定废标。**

## 1. 背景与断点

- Phase 60–62 之后，「核对到哪一步、先处理哪个、离截止还有多久」都已在招标
  列表层可答；但**真正递交的那一刻**（封装 / 电子上传回执 / 最终递交），操作者
  看到的仍只有递交留痕面板本身——自查是否核完、是否有「不满足」项、截止是否
  临期，都需要再切回招标列表确认。
- 断点：递交动作发生前缺少最后一次人工把关提示。本期以最小 additive 改动补齐：
  复用 Phase 60/62 同一份只读 overview 数据，在递交留痕面板顶部与三类递交
  prompt 上做**只读投影**；无任何新请求、新写入、新迁移。

## 2. 范围

| 维度 | Phase 63 |
| --- | --- |
| 数据库 schema | **零变更、零迁移** |
| 后端服务/端点 | **零变更**（不新增、不扩展任何端点；继续消费 Phase 60 `abolition_check_overview`，含 Phase 62 additive 三字段） |
| 前端 | 新建共享纯函数模块 `frontend/src/abolition.ts`（自 TenderCenter 抽取 Phase 60–62 五个函数 + 新增 Phase 63 两个投影函数）；`TimelineWorkspace.tsx` 接线；`styles.css` 三态把关条样式 |
| 写/判定 | **零写、零新端点、零推送**；把关条与 prompt 文案均为纯视图派生，不改任何核对/递交/投标状态 |

## 3. 架构决策：抽取共享模块，而非页内复制

两个页面（TenderCenter / TimelineWorkspace）需要**同一口径**的截止与核对态派生
（临期窗口、待办定义、严重度优先级、红线文案）。若在 TimelineWorkspace 页内复制
一份，两处各写一份必然口径漂移——违背「统一 gating 口径」的治理红线。故按既有
先例（`procurement.ts` / `timeline.ts`）新建共享纯函数模块：

```
frontend/src/abolition.ts
  ├─ Phase 60–62（自 TenderCenter.tsx 原样抽取，行为零变化）
  │   ABOLISH_DEADLINE_WINDOW_DAYS / abolishDeadlineUrgent / abolishDeadlinePending
  │   abolishDeadlineChip / abolishDeadlineText
  └─ Phase 63（新增）
      abolitionGateView(s)          -> { tone, cls, text, deadline } | null
      abolitionGatePromptNotice(s)  -> string | null
```

TenderCenter 改为 import 引用（页内定义删除，原 5 个函数体与注释整体迁入模块）。

## 4. 纯函数契约（`frontend/src/abolition.ts`）

统一口径（与 Phase 60/61/62 完全一致，治理红线）：

- 临期窗口 `ABOLISH_DEADLINE_WINDOW_DAYS = 7`（含已过截止）；
- 待办 = `unchecked + unsatisfied`（已全清即无待办，不打扰）；
- 严重度：`unsatisfied > 0` → risk；`unchecked > 0` → pending；否则 clear；
- **无自查项（`total <= 0`）→ null**：「没有自查项」≠「核对已清」，不制造
  虚假的安全感；
- **无截止（`days_left == null`）→ 不预警、不编造天数**；截止后缀仅临期
  （≤7 天含已过）时追加，复用 `abolishDeadlineText` 明细文案口径；
- 红线文案：「（系统仅提示，不自动判定废标，不阻断递交）」。

```ts
abolitionGateView(s?) -> AbolitionGateView | null
  // null：无 summary / total<=0（零打扰）
  // risk：     ⛔ …共 N 条，其中 M 条核对为「不满足」，存在废标/否决风险，请重点处置后再递交（红线）
  // pending：   ⚠️ …共 N 条，还有 K 条尚未核对，请在递交前逐条人工核对（红线）
  // clear：     ✅ …N 条废标/否决自查项均已人工核对且满足。系统仅作提示，不自动判定废标，不阻断递交。

abolitionGatePromptNotice(s?) -> string | null
  // null：无 summary / 无自查项 / 已全清（clear）→ prompt 零打扰
  // risk / pending：一段可前置到 window.prompt 的文案（含临期截止后缀「；⏰ …」+ 红线）
```

## 5. 交互设计（`TimelineWorkspace.tsx`）

- **把关条**（`.lg-abol-gate`，位于递交留痕面板 `lg-toolbar` 之上，`role="note"`）：
  - `is-risk`（红）/ `is-pending`（黄）/ `is-clear`（绿）三态组合类；
  - 主文案 = `abolitionGateView().text`；临期时追加上截止后缀
    `.lg-abol-gate-dl`（`（⏰ 距投标截止还有 N 天）`）；
  - `gate` 为 null（无 summary / 无自查项 / 403 降级）→ 整条不渲染。
- **prompt 前置提示**（仅 `package` / `upload_receipt` / `final_submit`）：
  - `window.prompt(notice ? `${notice}\n${basePrompt}` : basePrompt, '')`；
  - `opening`（开标）已过递交窗口 → **不加提示**，保持原基础文案；
  - 仅文案前置：不校验、不拦截、不改变任何写入语义——**仅提示不阻断**。
- **数据加载**：`getAbolitionCheckOverview(defaultTenant())` 独立 effect、
  独立 `.catch(() => setAbolishOverview(null))`——403（无 `tender.read`）或失败
  绝不波及招标列表 / 里程碑链路；概览一次性加载（覆盖全部招标，无需随
  tenderId 重取），按当前 `tenderId` 经三个 `useMemo` 纯派生
  （`abolishSummary` / `abolishGate` / `abolishGateNotice`）。
- 类名收集安全：动态修饰类走模块级辅助函数
  `const lgGateCls = (cls: string) => `lg-abol-gate ${cls}``（design-system
  守卫的 className 收集正则会被模板字符串 `${}` 内引号截断）。
- 全部新样式入 `styles.css`（`lg-abol-gate` 基类 + 三态 + `lg-abol-gate-dl`），
  页面零内联；design-system CONVERGED 同文件双前缀注册（`tl-` 与 `lg-`）。

## 6. 顺带修复：Time控制台招标下拉恒空（Phase 38 存量缺陷）

E2E 实测复现：`/api/canonical/tenders` 后端契约为
`{ tenant_id, count, items }`（与 AnalysisCenter / SelectionWorkspace 同口径），
而 TimelineWorkspace 的 `loadTenders` 自 Phase 38 起按**不存在的** `data.tenders`
解析 → 招标下拉恒为空（`（当前租户暂无招标）`），本页一切依赖招标选择的功能
（含本期把关投影）无从验证。最小根因修复：解析改为
`data.items || data.tenders || []`（`items` 为契约真相，`tenders` 保留历史回退），
并新增契约测试断言防回归。**该缺陷不在 Phase 63 需求范围内，属为完成本期
E2E 验证而必须修复的阻断性存量 bug**；InquiryCenter 存在同形态解析
（`data.tenders`），本轮未动（超出本期范围，建议单独立项）。

## 7. 治理红线

- **零新端点、零写、零迁移**：abolition 域前端只调用既有
  `getAbolitionCheckOverview`（E2E 以请求集合断言：abolition 域请求
  **全部**指向该端点）；`api.d.ts` 不新增任何 gate 契约。
- **不自动判定废标**：把关条与 prompt 文案均带「系统仅提示，不自动判定废标，
  不阻断递交」；三态只是当前人工核对态的投影。
- **仅提示不阻断**：risk 态下应答 prompt 后，最终递交照常登记成功（E2E 实证）。
- **核对状态依然只能人工设置**：本期无任何写路径，解析 / simulated /
  doc_autofill 仍绝不写状态。
- **403 优雅降级**：无 `tender.read` → overview 置 null → 把关条不渲染、
  prompt 不加提示，递交功能不受影响。
- **单一真相**：所有数字来自后端 overview；页面禁 `new Date()` 自算
  （截止天数由后端 `days_left` 计算，契约测试静态断言锁定）。

## 8. 测试门禁

- **共享模块行为** `frontend/src/abolition.test.ts`（21 例，tsc 类型检查下直调）：
  窗口常量、urgent 边界（None/>7/7/0/负数）、待办求和、芯片全分支、text 五分支、
  gateView 全分支（null×3 / risk / pending / clear / 截止后缀四态 / 全清+已过
  截止 tone 不变）、promptNotice（null×3 / risk 红线+非临期不含 ⏰ / pending /
  临期内嵌后缀）。
- **前端契约** `frontend/tests/phase63-abolition-submission-gate.test.js`（12 例，
  `.js` + `node:fs` 实读）：模块 import 接线、概览独立加载+独立容错（禁硬编码
  租户）、按 tenderId 三 useMemo 派生、把关条渲染+gating、props 下传、
  prompt 仅三类+四类 basePrompt 原文保留、类名收集安全、CSS 三态组合类、
  零新端点（abolition 域 api 调用集合 = {getAbolitionCheckOverview} +
  api.d.ts 无 AbolitionGate）、模块行为冒烟、零内联双保险、
  canonical 招标列表 `items` 契约防回归。
- **Phase 62 契约重写** `frontend/tests/phase62-abolition-check-deadline.test.js`
  （13 → 9 例）：5 项函数体源码正则已迁行为测试，替换为「纯函数已抽取至共享
  模块」import 接线断言（正向 + 精确负断言）；保留预警条派生、单一真相、
  渲染接线、403 降级、类名辅助函数、CSS 定义、api.d.ts、Phase 61 不回归。
- **回归**：`tsc --noEmit` exit 0；全量 vitest **34 文件 / 413 测试**
  （391 基线 + 21 abolition.test.ts + 1 新增断言）；design-system 守卫 94
  （TimelineWorkspace 双前缀注册）；`vite build` 通过。
- **E2E**（真实链接）`frontend/tests-e2e/abolition-submission-gate.spec.ts`
  （新独立 spec）：授权成员（tender.read/write + logistics.read/write +
  milestone.read + reminder.read）→ UI 建 +2 天截止招标 → API 种 2 条
  disqualification + 人工 PATCH 走 **risk → pending → clear 三态** →
  断言把关条三态组合类与文案（含截止后缀，天数由 overview 实读派生）→
  三类递交 prompt 前置提示（final_submit/package/upload_receipt 含提示；
  opening 只有基础文案）→ **仅提示不阻断**（risk 态应答 prompt 后最终递交
  照常登记入表）→ 请求监听证明 abolition 域零新端点（全部指向既有
  overview）。**1 passed。**

## 9. 不做边界

- 不做递交动作的强制拦截/审批流（把关仅提示；阻断属产品流程变更，需另行裁决）。
- 不开站内推送/邮件/企业微信提醒（同 Phase 62 搁置论证：自查待核数随人工
  核对动态变化，与 Phase 38 里程碑锚定 exactly-once 语义不匹配）。
- 不修 InquiryCenter 同形态 `data.tenders` 解析（超出本期范围，建议单独立项）。
- 不做多语言、不做自定义临期窗口（7 天为产品内置常量）。
- 不自动判定废标、不触发任何投标状态流转；一切投影仅为人工把关的只读视图辅助。
