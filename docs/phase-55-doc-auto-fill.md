# Phase 55 — 招标文件解析结果「一键分发自动填充」中枢

> 用户诉求：上传招标文件后，系统应**自动解析并回填到各业务填写框**，而不是在每个
> 页面、每个环节都靠人工逐字段录入——**以自动解析填写为主**。
>
> 授权依据：`docs/authorization-decisions-v1.2.md` **D-03**（AI 只作参考、人工最终
> 拍板）与 D-01（平台内置执行器复用既有能力、不重复造轮子）。本期**不新造解析器**，
> 只做一层**分发编排**：把一次解析的结构化结果，按人工勾选的区段，灌入 canonical
> 表单。写入物一律是可编辑草稿/待办，**不批准、不冻结、不发函、不递交**。

## 1. 定位：编排层，不是新解析器

解析能力完全复用既有底座：

- `routers/biddoc` 的 LLM / 规则解析（产出 `engine = llm | simulated`）；
- `project_basic_parser` 的确定性字段抽取。

新增的 `backend/doc_autofill.py` 只负责**把解析结果分发到既有 canonical 表与服务**，
本身不做 OCR / LLM 调用，也不新增任何表或迁移。

## 2. 五个可分发区段

由调用方在 `sections` 中**显式勾选**（代表一次人工确认），后端常量
`SECTION_PERMISSIONS` 定义区段 → 所需权限点：

| 区段 key | 写入目标 | 所需权限 | 落库形态 |
| --- | --- | --- | --- |
| `basic` | `BizProject` + `Tender` 元数据 | `tender.write` | 项目（同名复用）+ 招标（code/title 去重） |
| `score` | `ScoreCard` + 评分项 | `tender.write` | 评分卡 `status=draft`，评分项带权重/满分 |
| `tasks` | `CanonicalBidTask` | `task.write` | 任务 `status=未开始`，`created_by` 留痕，待人工分派 |
| `inquiries` | `CanonicalInquiry`（由 `risks` 生成） | `inquiry.write` | `status=待发函`，**仅草稿，不自动发函** |
| `milestones` | 七节点里程碑（`milestone_service.backplan`） | `milestone.write` | 按投标截止时间倒排，默认不覆盖人工调整 |

执行顺序固定为 `basic → score → tasks → inquiries → milestones`：**basic 必须先跑**，
因为后续区段依赖它解析/确定的 `project_id` / `tender_id` 锚点。

### 2.1 关键规整规则（不臆造）

- **评分类别中文映射**：`技术→technical`、`商务→business`、`价格→price`
  （`_SCORE_CATEGORY_MAP`）；非法/缺失值回落 `technical`；解析项 `max → max_score`。
- **权重归一**：`weight = max_score / Σmax_score`（按满分合计归一，保留 6 位小数），
  满足既有 `validate_weights` 的「权重总和 ≤ 1」约束；评分项 `total_score` 取满分之和。
- **预算折算**：`_budget_to_wanyuan` 把「1280 万元 / 1.28 亿元 / 12800000 元」统一折成
  万元 float；无法解析时返回 `None`，**不猜测、不写 0 冒充**。
- 任务状态只接受 `已完成 / 进行中 / 未开始`，其余回落 `未开始`。
- 问询文本形如 `[类型] 描述`，空描述的风险点被剔除。

### 2.2 幂等去重（重复分发不产生脏数据）

同一解析对同一目标重复分发，按自然键去重，重复项计入 `skipped`：

- 项目：同名复用；招标：`code` / `title` 去重；
- 评分卡：同名卡复用；评分项：`(name, category)` 去重；
- 任务：同一 tender 内按 `name` 去重；
- 问询：同一 tender 内按 `question`（含描述文本）去重；
- 里程碑：复用 `backplan` 的既有计划保留语义。

## 3. 治理红线（不可由调用方绕过）

1. **解析结果 ≠ 最终数据**：只写可编辑草稿/待办。评分卡是 `draft`、任务是 `未开始`、
   问询是 `待发函`；**绝不触发审批/冻结/发函/最终递交**。写哪些区段必须人工显式勾选。
2. **simulated 示例默认拒绝落库（防样例冒充真实解析）**：
   - 当解析 `engine == "simulated"`（规则化内置**示例样例**，并非来自本次招标文件）且
     未显式 `allow_simulated=true` 时，服务层抛 `SimulatedParseError`，路由返回
     **HTTP 409**，响应体为顶层
     `{ "error_code": "SIMULATED_PARSE_REQUIRES_CONFIRM", "detail": "<可读原因>" }`。
   - 该结构刻意对齐前端 `request()` 的错误面：从顶层读 `error_code`、把字符串 `detail`
     拼进提示（参考 `routers/ai_infra.py`），前端据此弹「确认使用模拟样例」**二次勾选**，
     而非把 dict detail 字符串化成 `[object Object]`。
   - 仅当用户在警示条下显式勾选后才带 `allow_simulated=true` 放行，并在审计 detail 中
     如实记录 `simulated_allowed=True`。
3. **租户严格隔离**：所有读取与下游写入都带 `tenant_id`；跨租户项目 → 404、跨租户
   招标 → 404、跨租户已持久化文档 → 服务层 `DocAutofillError`（路由 400，且不写任何
   数据）。
4. **按域 RBAC，整体 fail-closed**：端点对**所有勾选区段逐一预检权限**，任一缺权即
   **整体 403**，在任何写入之前拒绝，不发生「写了一半的越权」。身份服务端派生
   （`_operator`），关键动作全量审计（action=`doc_autofill`）。

### 3.1 区段级错误隔离 vs 安全事件立即中止

- 普通业务错误（如某区段解析缺字段、里程碑缺投标截止时间）被捕获，写入
  `result["sections"][k] = {status:"error", note}` 并追加到 `result["errors"]`，
  **不**让整请求 500；其它区段仍尝试执行，前端逐区段展示成败。
- 跨租户 `CrossTenantError` 属安全事件，**立即中止**（路由层另有成员域/归属校验兜底，
  正常不会触达）。

## 4. HTTP 契约

`POST /api/v11/doc-autofill`（登录 + 每区段权限预检）

请求体（JSON）：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `tenant_id` | 是 | 租户（经成员域解析，非成员 → 404） |
| `sections` | 是 | 区段子集；空 / 含未知 key → 400 |
| `parsed` | 二选一 | 直接传一次解析的结构化结果（必须是对象） |
| `document_id` | 二选一 | 已持久化 `BidDocument` 的 id（按租户读取其 `parsed_json`） |
| `project_id` | 否 | 写入既有项目；缺省按解析名称新建/复用；跨租户 → 404 |
| `tender_id` | 否 | 写入既有招标；跨租户 → 404 |
| `score_card_name` | 否 | 评分卡名（勾选 score 时），缺省用解析名称 |
| `allow_simulated` | 否 | 必须显式 `true` 才放行 simulated 样例（否则 409） |
| `replan_milestones` | 否 | 里程碑是否重排，默认 false（保留人工调整） |

响应：`{tenant_id, engine, project_id, tender_id, sections:{每区段 status/created/
skipped/updated?/ids?/note}, errors:[{section,message}]}`。
错误码：400（参数/业务校验）、403（任一勾选区段缺权）、404（跨租户项目/招标/成员域）、
409（`SIMULATED_PARSE_REQUIRES_CONFIRM`）。

## 5. 前端（BidDocAnalysis 页）

- `api.distributeDocAutofill(payload)`（`api.js`，自动注入 `tenant_id`）+ `api.d.ts`
  类型 `DocAutofillRequest / DocAutofillResult / DocAutofillSection*`。
- 解析结果页把原「➡️ 落库到项目」面板替换为「**➡️ 一键分发自动填充**」面板：列出五区段
  及各自可填充条数；`simulated` 时显示琥珀色标签明示「规则化模拟，非本文件」。
- 点击主按钮打开「一键分发自动填充（人工确认）」`Modal`：
  - 警示条重申「仅生成草稿/待办，不自动批准、不发函、不递交」；
  - 选择目标项目（缺省取当前项目）、勾选要填充的区段（默认全选）；
  - 勾选 score 时出现评分卡名；勾选 milestones 时出现「重排里程碑」选项；
  - simulated 时出现**琥珀色二次确认勾选**，未勾选则前端先行拦截；即便绕过前端，
    后端仍以 409 兜底；
  - 提交后逐区段展示 `status / created / skipped / note`，错误区段红字标注，引导人工修订。
- 零内联样式：全部使用 `bda-fill-*` 语义类（该页 design-system CONVERGED 前缀为
  `bda-`，新增类挂其 `fill` 子前缀），CSS 定义存在性由 design-system 门禁权威校验。

## 6. 不做（诚实边界）

1. **不新造解析器 / 不做 OCR / 离线条款正则抽取**：解析仍走既有 `biddoc` 链路。
2. **不做废标强制项（Requirement/must）独立区段**：本期五区段不含资格性/废标条款的
   结构化抽取，属后续可选增量。
3. **问询不升级为正式 `InquiryLetter`**：只生成 canonical 待发函问询草稿，不自动建函、
   不自动发送。
4. **不做评分项资格性细分、不做跨文件多文档合并分发**。
5. **不做任何终态写操作**：无审批/冻结/发函/递交。

## 7. 门禁

- 新增 `backend/tests/test_phase55_doc_autofill.py`（20 例）：basic 新建/复用/幂等/
  缺名错误；score 类别映射、满分、权重归一、draft、去重；tasks/inquiries/milestones
  落库形态与 created_by、无 deadline 区段错误；document_id 持久化路径与跨租户文档
  拒绝且不写数据；按域 403（缺 `task.write` / `inquiry.write` 且不写 basic）、空/未知
  区段 400、跨租户 project/tender 404；simulated 默认 409（顶层 error_code + 字符串
  detail）与显式 `allow_simulated` 后五区段全 ok。
- 新增 `frontend/tests/phase55-doc-autofill.test.tsx`（7 例）：POST 路径与 tenant_id
  注入、d.ts 五区段/请求/结果类型、页面五 key 与旧落库逻辑已移除、Modal 人工确认、
  simulated 二次确认与 409 error_code、结果展示 note/草稿/不自动批准、零内联语义类。
- 前端：`tsc --noEmit` = 0；design-system 门禁全绿；`vite build` 成功；全量 vitest
  通过。后端全量回归、严格模式与 compileall 结果见提交时的 CHANGELOG / CI 实跑记录。
