# V1.2 裁决记录（Architecture / Product Decisions）

> 本文件是**用户授权的唯一事实来源**。禁止在缺乏此处记录的情况下代替用户决策；
> 也禁止把「未记录的口头倾向」当作授权实施。

## D-01 — A4：平台内置 executor（2026-10-25 授权）

- **裁决**：**引入真实内置 executor**（平台可直接执行任务包，调用既有 AI 服务；
  外部执行器由「唯一通道」降为「可选通道」）。
- **授权人**：用户（本轮对话明确选择「引入真实内置 executor」）。
- **影响面（实施时必须遵守）**：
  1. dispatch 兜底语义改变：无外部执行器时平台可自行完成，但**不得**绕过
     Human Gate（AI Review → Score Simulation → Human Accept）；
  2. 执行结果仍以 `ExternalExecutionAttempt` / `AIJob` 为权威载体时，必须区分
     `executor_kind = platform | external`，**禁止**让平台执行伪装成外部回传；
  3. 审计：平台执行须记 `action=execute_internal`（内部执行）而非 `submit`（外部回传），
     避免审计报表把两者混为一谈；
  4. 失败与重试沿用既有 RetryPolicy / lease 语义（平台执行不引入第二套重试机制）。
- **状态**：**PARTIALLY IMPLEMENTED**（Phase 49，`docs/phase-49-d01-platform-executor.md`）
  - 已落地：控制面触发式平台执行（`POST /api/external-dispatch/{id}/execute-platform`）、
    `executor_kind` 列与迁移 `141001`、四条约束全部有测试证据。
  - **补充条款（2026-10-26 用户裁定，三项参数）**：
    1. **超时阈值 = 10 分钟**，与既有 `LEASE_TTL_MINUTES` 一致（不引入第二套超时）；
    2. **仅标记 + 人工触发**：扫描只产出「可接手候选清单」，**不自动执行**；
       真正执行仍须人工调用 `execute-platform`；
    3. **lease 未过期不可接手**：外部 `lease_expires_at` 仍在未来时一律不列候选
       （宁可慢，不可双执行）。
    已落地于 `platform_fallback.py` + `POST /api/external-dispatch/fallback-scan`
    （Phase 52，`docs/phase-52-d01-fallback-scan.md`）。

## D-02 — 真实模板库（2026-10-25 授权）

- **裁决**：**内置官方模板包**，由工程侧起草模板正文（章节骨架 + 写作指引），
  标注来源为平台预置，允许被客户覆盖/派生。
- **约束**：模板内容**不得虚构**具体招标事实、评分条款或客户信息；只提供结构性写法指引。
- **状态**：**IMPLEMENTED（第一段 + 前端入口）**
  - 已落地：3 套内置模板（骨架 + 每章写作指引）、REST 目录/详情/采纳、采纳幂等与租户副本隔离、
    内容红线 lint（禁分值/金额/具体工期/客户信息）。
  - 前端入口已落地（Phase 53，`docs/phase-53-d02-builtin-template-ui.md`）：
    `/templates` 由硬编码假数据改为接真实内置包（目录/详情 Modal/采纳），移除虚构 mock，
    采纳显示 PENDING「待评审」、区分幂等首次/重复。
  - **未落地**：按模板 AI 扩写正文（需先解决生成内容的"不虚构"校验链）。

## D-03 — 真 AI 决策边界（2026-10-25 授权）

- **裁决**：AI **可给出 bid / no_bid 建议**并预填结论，**人工可否决/修改**；
  最终态仍以人工提交为准（`bid.decision` 权限点 + 服务端派生 `decided_by`）。
- **约束**：
  1. AI 建议必须显式标注来源（模型/时间/依据），禁止与人工结论混淆；
  2. 人工否决 AI 建议时，审计须记录 `action=veto_ai_suggestion`（可追溯 AI 与人工分歧）；
  3. 未人工确认前，AI 建议**不得**驱动任何下游状态（不得自动派发、不得写 Final）。
- **状态**：**IMPLEMENTED（第一段 + 分歧率报表）**（Phase 51 / Phase 54）
  - 已落地：建议端点（来源标注 + 审计 `ai_suggestion`）、人工否决留痕
    （`veto_ai_suggestion` 含 ai/human 双值）、建议不写决策的三重防护。
  - 分歧率报表已落地（Phase 54，`docs/phase-54-d03-veto-report.md`）：
    `GET /api/v11/decision-veto-report` 只读聚合三类既有审计事件，可观测性
    「审计日志」tab 可视化；分母只含引用了 AI 建议的人工决策，零分母返回 null 不伪造 0%。
  - **未落地**：服务端「草稿结论」落库与前端预填 UI（预填目前在返回体里，不落 BidDecision）。
  - **解析自动填充边界（Phase 55 落地，`docs/phase-55-doc-auto-fill.md`）**：招标文件
    解析结果可经 `POST /api/v11/doc-autofill` 一键分发回填，但沿用本裁决的人工确认红线——
    ①写哪些区段必须由调用方在 `sections` 显式勾选（= 一次人工确认），后端对每个勾选区段
    做按域 RBAC 预检，任一缺权即整体 403（不发生部分越权写入）；②落库物一律是可编辑
    草稿/待办（评分卡 draft、任务未开始、问询待发函），**不批准、不冻结、不发函、不递交**，
    与约束③一致；③`engine=simulated` 的内置**示例样例并非来自本文件**，默认拒绝落库
    （HTTP 409 `SIMULATED_PARSE_REQUIRES_CONFIRM`），仅在前端琥珀色二次勾选 + 显式
    `allow_simulated=true` 时放行，并在 `doc_autofill` 审计中如实留痕——防止样例冒充真实
    解析静默落库。
  - **废标/否决条款自动填充（Phase 56 落地，`docs/phase-56-abolition-autofill.md`）**：
    解析器早产出的 `abolishments` 经同一 `doc-autofill` 端点第六区段落库，复用既有
    `requirements` 表（`category=disqualification`、`requirement_type=must`），**无新表、
    无迁移、无新权限点**（复用 `tender.write`）。严守本裁决人工确认红线：废标项**只作
    投标前自查清单，不自动判定废标、不改任何招标/投标状态**；simulated 内置 4 条示例仍
    默认 409、显式二次确认才放行；按 (category,name) 幂等且不触碰人工 qualification/
    technical 要求；缺权整请求 403、跨租户招标 404、空列表/无锚点走区段级错误隔离。
  - **问询草稿升级正式澄清函（Phase 57 落地，`docs/phase-57-inquiry-letters.md`）**：
    一键分发的疑问点（`risks`）经同一 `doc-autofill` 端点第七区段 `letters`，调用既有
    `inquiry_service.create_letter` 落正式 `InquiryLetter`，**无新表、无迁移、无新权限点**
    （与 `inquiries` 复用 `inquiry.write`）。严守本裁决与 Phase 39.2 红线：分发**只建空
    正文 DRAFT，不批量调 AI 起草、绝不自动发函**——正文由用户在澄清函工作台对单封函显式
    点「AI 起草」（advisory + 诚实 engine/note 降级），发函前服务强约束必须有正文；
    simulated 仍默认 409、显式二次确认才放行；仅对同招标 DRAFT 按 question 幂等
    （SENT/CLOSED 等正式流程历史不当重复）；不与轻量 `CanonicalInquiry` 双写联动；
    缺权整请求 403、跨租户招标服务层守卫安全中止/404、空 risks/无锚点走区段级错误隔离。
  - **废标自查只读消费区块（Phase 58 落地，`docs/phase-58-abolishment-self-check.md`）**：
    纯前端、只读、**零 schema/零写端点/零权限点**。把 Phase 56 落库的
    `category=disqualification` 自查项从「招标作战中心」通用招标要求表分离为独立红色
    中文区块「⚠️ 废标/否决条款自查」，展示条款名/强制标记/解析血缘 `source_ref`，并在
    区块内显式声明**仅为投标前自查清单、不自动判定废标或否决**；通用表排除废标项且
    类别/类型列中文化（不再裸渲染英文）。数据仍走带租户守卫的只读端点，前端零新请求；
    新增要求表单不提供 disqualification（该类别仅解析链产生）。可核对自查状态（满足/
    不满足/未核 + 核对人/时间）的持久化明确推迟，需另案授权（迁移 + 写端点 + RBAC + 审计）。
  - **废标自查项人工核对闭环（Phase 59 落地，`docs/phase-59-requirement-check-closure.md`）**：
    上述「另案授权」项已经用户显式拍板（在 Phase 58 收口后的方向选择中选定「自查项可核对
    闭环」）。`requirements` 加 `check_status/checked_by/checked_at` 三列（迁移 142001，
    默认未核、兼容既有行），新增 `PATCH .../requirements/{id}/check`，复用 `tender.write`
    + canonical 授权链 + 全量审计，行锁 + (id,租户,招标) 三键定位，**仅 disqualification
    行可改**（普通要求 400）。核对人服务端由身份主体派生、时间服务端生成（忽略客户端传入）。
    **状态只能人工设置**：解析/simulated/doc_autofill 落库路径一律不写；`unsatisfied` 仅
    记录人工结论与红色提醒，**绝不自动判定废标/否决、不改任何招标或投标状态**。

## D-04 — 本轮范围（2026-10-25 授权）

- **裁决**：本轮先推进 **Wave E 工程债**（`rbac` 4 + `workflow` 5 + 知识系 7 = 16 个写端点）。
- **理由**：无需产品/架构前置，可当日闭环并过 CI；D-01/D-02/D-03 随后续 Phase 实施。
