# Phase 56 — 废标/否决条款「一键分发自动填充」（投标自查清单）

> 承接 Phase 55（`docs/phase-55-doc-auto-fill.md`）的分发中枢，新增第六个可分发
> 区段 `abolishments`，把解析器**早已产出、却从未落库**的废标/否决条款
> （`abolishments: string[]`）灌入既有 `requirements` 表，作为投标前逐条自查清单。
> **无新表、无迁移、无新权限点。**

## 1. 背景与定位

- 招标文件解析（LLM 契约与规则化 `_simulate_analysis`）一直返回 `abolishments`
  字段（废标/否决条款，纯字符串数组），前端也只读展示「⚠️ 废标条款预警」面板，
  但该字段**从未进入任何写库路径**——最高危、最依赖人工肉眼盯的内容反而停在屏幕上。
- Phase 56 只做**分发编排的新增区段**，不新造解析器、不改解析契约：
  来源仍是 `routers/biddoc` 的解析结果，落库走 Phase 55 的
  `POST /api/v11/doc-autofill`。
- 产品定位是**效率工具**：把废标条款变成可核对、可追踪的自查清单项，而非让系统
  代替人做废标判定。

## 2. 落库靶：复用 requirements 表（零 schema 变更）

复用 TASK-014 既有 `requirements` 表（`models.Requirement`），字段映射：

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `tenant_id` / `tender_id` | 分发租户 / 锚点招标 | 跨租户招标在路由层即 404 |
| `section_id` | `NULL` | 解析结果无章节锚点，不强绑章节 |
| `category` | **`disqualification`** | 新增第三类语义：废标/否决（区别于准入性 `qualification`、技术/商务 `technical`/`business`） |
| `requirement_type` | `must` | 废标条款天然强制性 |
| `name` | 条款原文（strip 后） | `NOT NULL`，空串/非字符串条目被过滤 |
| `content` | `""` | 原文即名称，不额外拆写 |
| `source_ref` | `招标文件解析自动填充（废标/否决条款自查）` | 血缘可溯 |

可行性已核查：baseline DDL 中 `category`/`requirement_type` 均为裸 `String`、
**无 CHECK 约束**；下游消费（`routers/proposal_generation.py`）仅透传 `category`，
全仓无 `category in (...)` 白名单拦截，故新增枚举值不破坏任何既有路径。
Phase 33 `AnalysisItem` 不复用（其 `domain` CHECK 限 BUSINESS/TECHNICAL/PRICE，
且版本/证据生命周期过重）。

## 3. 第六区段编排契约

`doc_autofill.py`：

- `SECTION_PERMISSIONS["abolishments"] = "tender.write"`（与 basic/score 相同，
  **不新增权限点**，不触发 RBAC Model Change）。
- 固定执行序：`basic → score → abolishments → tasks → inquiries → milestones`。
  `abolishments` 依赖 basic 解析出的 `tender_id` 锚点（与 score 同级）。
- 勾选由调用方在 `sections` 显式给出（= 一次人工确认），默认全选仅为前端初始值。
- 规整：仅接受 `isinstance(c, str)` 的条目（杜绝 `str(None)`→字面量 `"None"`），
  strip 后丢弃空串；同批内重复条款计入 `skipped`。
- 幂等：只与**同一招标下既有 `category='disqualification'` 项**按 `(category,name)`
  去重；**绝不触碰**人工录入的 `qualification`/`technical`/`business` 要求。
- 批量 `db.add + flush` 后**单次 commit**（区段原子性），`ids` 返回新建主键。

成功 note：`新增废标/否决自查项 N 条，去重 M 条（仅投标前自查清单，不自动判定废标）`。

### 3.1 区段级错误隔离（沿用 Phase 55）

- 无招标锚点（未勾选/提供 basic 或 tender）→ 该区段 `status=error`，
  note「废标条款需要先确定目标招标…」，不写任何 Requirement。
- `abolishments` 为空 → `status=error`，note 含「废标」，其余区段不受影响。
- 跨租户属安全事件，仍立即中止（不由区段错误吞掉）。

## 4. 治理红线（与 Phase 55 完全一致）

1. **解析结果 ≠ 最终数据，且不触发判定**：废标项只写为**自查清单**，
   绝不改变招标/投标状态、绝不产生否决结论、绝不驱动任何下游动作。
2. **simulated 示例默认拒绝**：`engine=simulated` 时
   `SimulatedParseError → HTTP 409 SIMULATED_PARSE_REQUIRES_CONFIRM`，
   仅在显式 `allow_simulated=true`（前端琥珀色二次确认）后放行，并写入
   `doc_autofill` 审计。内置示例固定 4 条（未按时递交 / 超最高限价 /
   未响应★关键参数 / 资格证明不齐）。
3. **按域 RBAC fail-closed**：路由对每个勾选区段预检权限，缺 `tender.write`
   即整体 403，发生在任何写入之前。
4. **租户隔离**：读取与写入均按 `tenant_id` 作用；跨租户招标目标 → 404。
5. **幂等去重**：重复分发不产生重复自查项。

## 5. HTTP 契约

`POST /api/v11/doc-autofill`，请求体在既有 `sections` 中追加可选值 `abolishments`
（无新端点、无新参数）。返回体 `sections.abolishments`：

```json
{
  "status": "ok",
  "created": 4,
  "skipped": 0,
  "ids": [101, 102, 103, 104],
  "note": "新增废标/否决自查项 4 条，去重 0 条（仅投标前自查清单，不自动判定废标）"
}
```

错误态与其他区段同形：`{ "status": "error", "created": 0, "skipped": 0,
"ids": [], "note": "..." }`，并在顶层 `errors[]` 追加一条
`{ "section": "abolishments", "message": "..." }`。

## 6. 前端（BidDocAnalysis 页）

- `AUTOFILL_SECTIONS` 在「评分卡与评分项」后插入第六项
  `{ key:'abolishments', title:'废标/否决条款自查',
  desc:'落为投标前逐条自查清单，不自动判定废标', count: r => r.abolishments.length }`。
- 默认勾选六区段；弹窗勾选行、结果明细全部由同一份 `AUTOFILL_SECTIONS` 数据驱动，
  无结构性改动，零内联样式（沿用 `bda-fill-*` 语义类）。
- 只读「⚠️ 废标条款预警」面板保持原样（解析预览），分发面板是其**落库**入口。
- `DocAutofillSectionKey` 类型追加 `'abolishments'`。

## 7. 测试与门禁

- 新增 `backend/tests/test_phase56_abolitions.py`（11 例）：落库字段语义、
  strip/空串/非字符串/批内重复规整、跨次幂等、与人工 qualification/technical
  共存且不误去重、无判定状态变更、空列表/无锚点区段错误隔离、缺权 403、
  simulated 409/显式放行、跨租户 404。
- `test_phase55_doc_autofill.py`：全量冒烟由五区段改六区段（20 例零回归）。
- 前端 `phase55-doc-autofill.test.tsx`：枚举/页面 key 五→六、新增废标契约断言
  （8 例）；tsc=0、全量 vitest 332 串行通过、vite build 成功。
- E2E `biddoc-score-closed-loop.spec.ts`：勾选行 5→6、补废标 chip 与结果
  「新增废标/否决自查项 4 条 / 不自动判定废标」断言；步骤1授权已含 `tender.write`，
  无需新增权限种子。

## 8. 不做（诚实边界）

- 不做废标条款的**类型细分 / 页码 / 法条引用**结构化（解析契约当前仅为字符串数组）。
- 不解析资格条件（`SAMPLE_DOC` 内 3 条资格描述未结构化，无 `qualifications` 字段）。
- 不做任何自动废标/否决判定、不拦截投标流程、不产生评分扣减。
- 不新增权限点、新表或迁移；不升级为正式核查流程或审批。
