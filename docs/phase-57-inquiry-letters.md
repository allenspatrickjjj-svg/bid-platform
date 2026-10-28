# Phase 57 — 问询草稿升级正式澄清函（一键分发第七区段 `letters`）

> 承接 Phase 55（`docs/phase-55-doc-auto-fill.md`）分发中枢与 Phase 39.2
> （问询函 AI 起草 + 落库 + 发函/回函跟踪），新增第七个可分发区段 `letters`，
> 把一键分发产出的轻量疑问点（`risks`）直接落成**正式澄清函空正文 DRAFT**
> （`InquiryLetter`），使其在「澄清函工作台」（/inquiries）可见、可 AI 起草、
> 可人工发函。**无新表、无迁移、无新权限点。**

## 1. 背景与断点

- 系统里长期存在**两套未打通的问询实体**：
  - 轻量 `CanonicalInquiry`（`canonical_inquiries`，默认状态「待发函」）：
    由 Phase 55 分发的 `inquiries` 区段与 `POST /api/canonical/inquiries` 写入，
    是「待办」性质的便签。
  - 正式 `InquiryLetter`（`inquiry_letters`，Phase 39.2）：具备完整生命周期
    `DRAFT → SENT → REPLIED → CLOSED`（+`CANCELLED`）、AI 起草、渠道、回函登记、
    跟踪概览，前端「澄清函工作台」`InquiryCenter`（/inquiries）**只消费它**。
- 断点后果：一键分发生成的问询草稿停在 `CanonicalInquiry`，在用户真正工作的
  澄清函工作台**完全不可见**，仍需人工逐页重录——与「以自动解析填写为主」相悖。
- Phase 57 只做**分发编排的新增区段**，复用 Phase 39.2 全套服务/HTTP/前端底座，
  不新造实体、不做双写同步。

## 2. 落库靶：复用 inquiry_letters（零 schema 变更）

经 `inquiry_service.create_letter(...)` 落 `models.InquiryLetter`，字段映射：

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `tenant_id` / `tender_id` | 分发租户 / 锚点招标 | `tender_id` 走服务层 `get_tender` 租户守卫，跨租户 → 安全中止 |
| `project_id` | `NULL` | 不臆造 legacy 项目锚点；函件以招标为锚 |
| `status` | **`DRAFT`** | 服务层固定建草稿 |
| `topic` | `[type] desc`，超 60 字截断加「…」 | 一句话主题；超长不塞进整段疑问 |
| `question` | `[type] desc`（全文保留） | `NOT NULL` 待澄清问题 |
| `source_ref` | `NULL` | 解析 risks 无结构化章节/页码，**不臆造**；用户可在工作台补 |
| `draft_body` | `NULL` | **空正文**：分发不批量调 AI、不自动发函 |
| `ai_engine` / `ai_note` | `NULL` / `NULL` | 未起草，无 AI 归因 |
| `sent_by` / `sent_at` / `sent_channel` | `NULL` | 绝不自动发函 |
| `created_by` | 分发操作者（服务端派生） | 审计血缘 |

## 3. 第七区段编排契约

`doc_autofill.py`：

- `SECTION_PERMISSIONS["letters"] = "inquiry.write"`（与 `inquiries` 相同，
  **不新增权限点**）。
- 固定执行序：
  `basic → score → abolishments → tasks → inquiries → letters → milestones`。
  `letters` 依赖 basic 解析出的 `tender_id` 锚点；排在 `inquiries` 之后（两者同源、
  并存：轻量待办 + 正式函草稿）。
- 勾选由调用方在 `sections` 显式给出（= 一次人工确认），前端默认七区段全选。
- 规整：仅接受 `isinstance(r, dict)` 且 `desc` strip 非空的条目；`type` 空白时
  回落「疑问」；非 dict / 空 desc 一律丢弃。
- 幂等：仅与**同一招标下既有 `status='DRAFT'` 函**按 `question` 去重；
  `SENT/REPLIED/CLOSED/CANCELLED` 是已进入正式流程的历史事实，**不视为重复**
  （允许就同一疑问重新拟一版 DRAFT）。
- 逐条 `create_letter`（内部 flush）后**单次 commit**（区段原子性），`ids`
  返回新建主键。

成功 note：`生成正式澄清函草稿 N 封，去重 M 封（仅空正文 DRAFT，不自动起草、不自动发函）`。

### 3.1 区段级错误隔离（沿用 Phase 55/56）

- 无招标锚点（未勾选/提供 basic 或 tender）→ 该区段 `status=error`，
  note「澄清函需要先确定目标招标…」，不写任何函件。
- `risks` 规整后为空 → `status=error`，note 含「疑问点」，其余区段不受影响。
- `InquiryTenancyError`（服务层租户守卫）按**安全事件立即中止**（同
  `CrossTenantError`），不由区段错误吞掉；其余 `InquiryError` 走区段错误收集。

## 4. 治理红线

1. **AI 只起草，绝不自动发函**：分发只建**空正文 DRAFT**，不批量调
   `generate_draft`、不调 `send_letter`。正文由用户在澄清函工作台对**单封函**
   点既有「AI 起草」（advisory，平台 AI → legacy LLM → 规则化降级，诚实标注
   engine/note）；发函前服务强约束必须有正文（`ck_inquiry_letter_sent_needs_body`
   + `send_letter` 校验）。
2. **解析结果 ≠ 最终数据**：函件为可编辑草稿；question/topic 均可在 DRAFT 期改写。
3. **simulated 示例默认拒绝**：`engine=simulated` 时
   `SimulatedParseError → HTTP 409 SIMULATED_PARSE_REQUIRES_CONFIRM`，
   仅在显式 `allow_simulated=true`（前端琥珀色二次确认）后放行，并写入
   `doc_autofill` 审计。
4. **按域 RBAC fail-closed**：路由对每个勾选区段预检权限，缺 `inquiry.write`
   即整体 403，发生在任何写入之前。
5. **租户隔离**：读取与写入均按 `tenant_id` 作用；跨租户招标目标 → 404，
   服务层 `create_letter` 内再守一道。
6. **不双写同步**：`inquiries` 与 `letters` 各自独立落库，不做隐式状态联动。

## 5. HTTP 契约

`POST /api/v11/doc-autofill`，请求体在既有 `sections` 中追加可选值 `letters`
（无新端点、无新参数）。返回体 `sections.letters`：

```json
{
  "status": "ok",
  "created": 2,
  "skipped": 0,
  "ids": [201, 202],
  "note": "生成正式澄清函草稿 2 封，去重 0 封（仅空正文 DRAFT，不自动起草、不自动发函）"
}
```

错误态与其他区段同形：`{ "status": "error", "created": 0, "skipped": 0,
"ids": [], "note": "..." }`，并在顶层 `errors[]` 追加一条
`{ "section": "letters", "message": "..." }`。

## 6. 前端（BidDocAnalysis 页 / InquiryCenter 工作台）

- `AUTOFILL_SECTIONS` 在「问询草稿」后插入第七项
  `{ key:'letters', title:'正式澄清函草稿',
  desc:'由疑问点在澄清函工作台建空正文 DRAFT，不自动起草/发函',
  count: r => r.risks.length }`（与 inquiries 同源计数）。
- 默认勾选七区段；**初始 useState 与 `openFillModal` 重置两处勾选数组都必须含
  `letters`**（Phase 56 曾因漏改 openFillModal 被 CI 抓到，本阶段两处同步并由
  契约测试锁定）。
- 弹窗勾选行、结果明细由同一份 `AUTOFILL_SECTIONS` 数据驱动，零结构改动、
  零内联样式（沿用 `bda-fill-*` 语义类）。
- `DocAutofillSectionKey` 类型追加 `'letters'`。
- **InquiryCenter 零改动**：分发产出的 DRAFT 经既有
  `GET /api/inquiry-letters` 自动出现在澄清函工作台，复用既有 AI 起草/编辑/
  发函/回函/关闭全套 UI。

## 7. 测试与门禁

- 新增 `backend/tests/test_phase57_inquiry_letters.py`（12 例）：空正文 DRAFT
  字段语义（draft_body/ai_*/sent_* 全空、created_by、project_id/source_ref 为空）、
  desc/type 规整与非 dict 过滤、长 topic 截断而 question 全文保留、跨次幂等、
  **SENT 同 question 不被去重**、与 CanonicalInquiry 并存、空 risks/无锚点
  区段错误隔离、缺 inquiry.write → 403、simulated 409/显式放行、跨租户招标 404。
- `test_phase55_doc_autofill.py`：全量冒烟由六区段改七区段（零回归）；
  `test_phase39_inquiry.py`（InquiryLetter 服务/HTTP，33 例）零回归。
- 前端 `phase55-doc-autofill.test.tsx`：枚举/页面 key 六→七、两处勾选数组断言
  含 letters、新增 letters 契约用例（9 例）；tsc=0、vite build 成功。
- E2E `biddoc-score-closed-loop.spec.ts`：勾选行 6→7、补「正式澄清函草稿」
  chip 与结果「正式澄清函草稿 2 封 / 不自动发函」断言；步骤1授权已含
  `inquiry.write`（inquiries+letters 复用），无需新增权限种子。

## 8. 不做（诚实边界）

- 分发时**不批量调 AI 起草正文**、**绝不自动发函**；起草与发函均为澄清函工作台
  内对单封函的显式人工动作。
- 不做 `CanonicalInquiry` 与 `InquiryLetter` 的隐式双向同步/状态联动（NO dual-write）。
- 不从 risks 臆造 `source_ref` 页码/章节（解析契约无此结构），留给人工补录。
- 不新增权限点、新表或迁移；不改变 InquiryLetter 既有生命周期与校验。
