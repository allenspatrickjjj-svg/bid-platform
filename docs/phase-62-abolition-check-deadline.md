# Phase 62 — 投标截止倒计时 × 废标自查核对临期风险投影（只读 additive）

> 承接 Phase 60（`docs/phase-60-abolition-check-overview.md`）与 Phase 61
> （`docs/phase-61-abolition-check-filter.md`）：核对汇总已上列表层（徽标 + 汇总条 +
> 四档筛选 + 风险优先排序），已回答"每个招标核对到哪一步、先处理哪个"。
> Phase 62 兑现前两阶段「不做边界」共同剩余项中的**截止时限**维度：在同一份只读
> 汇总上叠加截止倒计时投影——后端 `abolition_check_overview` additive 扩展
> （`bid_deadline` 原文回显 + `days_left` 日历日差 + `pressure` 五档），前端三处
> 只读投影（列表级临期预警条 + 徽标旁倒计时芯片 + 明细面板倒计时行）。
> **零迁移、零新端点、零写操作；倒计时仅作人工把关提示，不触发任何提醒/推送，
> 不自动判定废标。**

## 1. 背景与断点

- Phase 60/61 之后，列表已回答"核对到哪一步、谁最该先处理"。
- 断点：没有回答"离截止还有多久"。截止时限是投标前备战的硬约束——截止在即但
  自查未核完，是最常见的废标诱因；而已全清的招标不应被反复打扰。
- 本期以最小 additive 改动补齐：复用 Phase 60 的同一只读端点，把 `Tender.bid_deadline`
  （既有 String 列，与 `routers/home.py` 同口径解析）投影为倒计时，前端只做展示派生。

## 2. 范围

| 维度 | Phase 62 |
| --- | --- |
| 数据库 schema | **零变更、零迁移**（`bid_deadline` 为 `Tender` 既有 String 列） |
| 后端服务/端点 | `abolition_check_overview` **additive** 扩展（每招标 +3 字段；存量 8 字段与 `totals` 结构不变，Phase 60 测试零破坏）；`now` 为注入参数（默认真实时钟，仅供测试确定性） |
| 前端 | `TenderCenter.tsx` 三处只读投影 + `styles.css` 11 行 + `api.d.ts` additive 类型 |
| 写/判定 | **零写、零新端点、零推送**；倒计时为纯视图派生，不改任何招标/核对/投标状态 |

## 3. 数据流与纯函数契约

### 3.1 后端（`backend/tender.py`）

```python
def _deadline_date(value) -> date | None
  # 与 routers/home.py::_deadline_date 完全同口径：前 10 字符 strptime('%Y-%m-%d')，
  # ValueError → None（fail closed）；兼容 datetime/date 对象；空白/缺失 → None。

def _deadline_pressure(days_left) -> str
  # overdue 已过截止（<0）/ critical 0–3 天 / soon 4–7 天 / normal 8 天以上 /
  # none 无截止或不可解析。pressure 仅时间压力，不构成任何废标/否决判定。

abolition_check_overview(db, tenant_id, *, now=None) -> dict
  # 每招标 additive：
  #   bid_deadline：Tender 行原文回显（strip 后空白 → None）
  #   days_left：   (deadline_date - now.date()).days 日历日差；None = 无截止/不可解析
  #   pressure：    _deadline_pressure(days_left)
```

### 3.2 前端（`frontend/src/pages/TenderCenter.tsx`）

**单一真相原则**：`days_left` / `bid_deadline` / `pressure` 全部由后端计算，前端只做
展示派生；**页面禁用 `new Date()` 自算日期**（契约测试以静态断言锁定）。

临期窗口与待办口径：

```ts
ABOLISH_DEADLINE_WINDOW_DAYS = 7
abolishDeadlineUrgent(s)   = s.days_left != null && s.days_left <= 7   // 临期（含已过）
abolishDeadlinePending(s)  = s.unchecked + s.unsatisfied               // 待办（已全清即无待办）
```

- 芯片、预警条、明细行强调态统一为「**临期 × 有待办**」才出现——已全清不打扰；
- **无截止（`days_left == null`）不预警、不编造天数**：明示"未设置/无法解析"。

## 4. 交互设计

- **临期预警条**（`.tc-abol-deadline`，位于汇总条之后、筛选条之前；仅汇总可用时渲染）：
  - 集合含已过截止 → `is-risk`（红）：`⏰ N 个招标临近或已过投标截止时间，其中 M 个已过截止，废标/否决自查仍未核对完毕，请立即人工复核确认（系统仅提示，不自动判定废标）。`
  - 仅临期 → `is-pending`（黄）：`⏰ N 个招标将在 7 天内投标截止，废标/否决自查尚未全部核对完毕，请抓紧逐条核对（系统仅提示，不自动判定废标）。`
  - N/M 由 overview 实读集合派生，不硬编码。
- **倒计时芯片**（徽标旁 `.tc-abol-dl`，三档）：
  - `is-overdue`（红）：`⏰ 已截止`（days_left < 0）
  - `is-critical`（琥珀）：`⏰ 今天`（0）/ `⏰ T-N`（1–3）
  - `is-soon`（琥珀描边）：`⏰ T-N`（4–7）
  - title 含截止原文 + 还有/已过天数 + 未核/不满足计数 + 红线声明。
- **明细倒计时行**（`.tc-abol-deadline-row`，位于明细自查面板进度行之后）：
  - urgent（临期且有待办）→ `is-urgent` 红框强调；否则普通行；
  - 无截止 → `⏰ 未设置投标截止时间`；有截止但不可解析 → `⏰ 投标截止时间「原文」无法解析，未纳入倒计时`。
- 全部新样式入 `styles.css`、页面零内联；三个动态 className 走辅助函数
  （`abolishDeadlineBannerCls/ChipCls/RowCls`），规避 design-system 守卫类名收集
  正则被模板字符串内引号截断的坑。

## 5. 治理红线

- **零写、零新端点**：本期连读都不新增（复用 Phase 60 端点）；Phase 59 的 PATCH 仍是
  唯一写入口，核对状态依然只能人工设置。
- **不自动判定废标**：`pressure` 仅是时间压力档；三处投影的文案/title 均带
  「系统仅提示，不自动判定废标」红线声明。
- **403 优雅降级**：无 `tender.read` 成员 `abolishOverview=null` → 预警条不渲染
  （gated on overview）、芯片/明细行经 `abolishSummaryOf` 返回 undefined → null，
  列表与明细核对功能不受影响。
- **无截止不编造**：`days_left == null` 时明示未设置/无法解析，绝不编造天数或默认置 0。
- **不做站内推送（搁置论证）**：Phase 38 提醒系统以项目里程碑锚定 + exactly-once
  语义，而自查待核数是随人工核对动态变化的量，两者语义不匹配；本期明确不做
  提醒/推送，倒计时仅在列表/明细层作人工把关提示。
- **租户隔离不变**：数据源仍是 Phase 60 的租户级只读聚合，本期无新查询面。

## 6. 测试门禁

- **后端** `backend/tests/test_phase62_abolition_check_deadline.py`（11 例，隔离内存库）：
  压力档六边界（今天/3/4/7/8/已过）、日期-only 与带时刻均解析且原文回显、非法串
  fail closed、空白与缺失 → none、`now` 注入确定性（a==b 且 +5 天后转 overdue）、
  `_deadline_pressure` 纯函数单元表、存量字段键集合与 totals 不变、无自查项不列入、
  投影只读；安全两例（端点响应含新字段、跨租户投影隔离）。
  与 Phase 60 套件同跑：**23 passed / 0 failed / 0 error**。
- **前端契约** `frontend/tests/phase62-abolition-check-deadline.test.js`（13 例，
  `.js` + `node:fs` 实读源码，`checkJs:false` 不进 tsc）：窗口常量与 urgent 口径、
  待办=unchecked+unsatisfied、芯片纯函数（null 分支/三档/文案/不碰 api 与 state）、
  title 红线、明细行五文案、预警条两态与红线、单一真相（`new Date()` 不在页面）、
  三处渲染接线 + Phase 60/61 锚点不回归、403 降级 gate、类名收集安全、
  `styles.css` 组合类实读、`api.d.ts` additive 字段。
- **回归**：Phase 61 契约 11 + design-system 守卫 90 + Phase 60 契约 9 = **110 passed**；
  `tsc --noEmit` exit 0；全量 vitest **32 文件 / 380 测试**；`vite build` 通过
  （7 个新类入 dist CSS、6 组文案入 dist JS）。
- **E2E**（真实链接）`tenders.spec.ts` 第 7 例：授权成员 → UI 建 4 招标（经 FormModal
  「投标截止时间」填真实截止：+2 天且 1 未核 / −1 天且 1 不满足 / +30 天且全清 /
  无截止且 1 未核）→ API 实读 overview **派生期望**（urgent/overdue 集合、天数、压力档）
  → 断言芯片 `⏰ T-N`+`is-critical` / `⏰ 已截止`+`is-overdue` / 全清与无截止无芯片、
  预警条 `is-risk` 文案与实读同口径、明细四行（两 urgent / 一普通 / 一未设置）、
  芯片 title 红线、reload 与交互期间 `deadline|countdown|reminder` 路径请求计数为 0
  （additive 零新端点契约）。

## 7. 不做边界

- 不做站内推送/邮件/企业微信提醒（Phase 38 衔接的搁置论证见 §5）。
- 不做多语言；不做按截止时间排序的方向切换（Phase 61 已列，本期仍不做）。
- 不做从投影层直接编辑截止时间（仍走新建/编辑表单，写面不扩大）。
- 不做自定义临期窗口配置（7 天为产品内置常量）。
- 不做批量导出核对/倒计时清单。
- 不自动判定废标、不触发任何投标状态流转；倒计时三处投影均仅为人工把关的只读视图辅助。
