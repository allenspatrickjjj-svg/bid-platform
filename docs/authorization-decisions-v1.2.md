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

## D-05 — #470 agent_governance 测试收集范围（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权「你作为 Architecture Controller，去自主裁决，做下一步的任务」）。
- **背景**：`backend/agent_governance/__tests__/`（3 文件 36 例，覆盖 policy_engine
  fail-closed 租户隔离与 provider config 安全约束）位于 pytest 标准收集范围之外——
  裸 `pytest`（`pytest.ini testpaths = tests`）与 CI 显式路径（`ci.yml` 两处
  `python -m pytest tests`）均不覆盖，`tests/` 对该包 grep 零命中。
- **裁决**：**Option B —— 显式扩大收集范围**（`testpaths` 与 CI 两处调用同扩），
  而非迁回 `tests/`（Option A）或维持排除（Option C）。
- **依据（四项，均可核验）**：
  1. **零覆盖实证**：`grep -rn "policy_engine\|PolicyEnforcement" tests/` 零命中；
     `grep -rln "ai_provider_config\|provider_integration" tests/` 零命中。
  2. **hermetic**：36 例环境依赖全部走 `patch.dict('os.environ', {...})` 测试值，
     无网络、无真实密钥，可安全纳入 CI 门禁。
  3. **考古纠正**：`git log --diff-filter=A -- backend/tests/test_*.py` 三路径均无
     记录；`0b7521c`（10-13）直入 `agent_governance/__tests__/` 路径，`31f0df9`
     （10-20 coherence）提交未跟踪文件于原位——**三文件从未在 `tests/`**，
     Option A「迁回」前提不成立。
  4. **红线**：Option C 使 fail-closed 安全代码永久无门禁覆盖，违背质量红线。
- **落地**：`backend/pytest.ini` `testpaths = tests agent_governance/__tests__`；
  `.github/workflows/ci.yml` Full regression / Strict test 两处调用同扩
  （`python -m pytest tests agent_governance/__tests__ ...`，strict 的 -W 过滤
  参数原样保留）。静态守卫 `tests/test_ci_workflow_structure.py` 只锁 job 结构
  （needs/if/timeout/step 名），不断言 pytest 命令行，不受影响。
- **根因修复（strict 门禁实证价值）**：本地 strict 预跑暴露
  `config/ai_provider_config.py` 两处 Pydantic V1 `@validator` 在**导入期**触发
  `PydanticDeprecatedSince20`，被 `-W error` 升级为收集期错误（2 errors）——
  此前 strict 从未覆盖该模块（tests/ 零导入）。已迁移为 V2 `@field_validator`
  + `@classmethod`（错误信息与语义逐字不变，36/36 复跑通过）；全仓 grep 确认
  此为唯一 V1 校验器用法。**未**给 strict 加 pydantic ignore——该弃用由项目代码
  触发，加 ignore 属掩蔽（违背本文件「不得代替用户决策/不得降低门禁」精神）。
- **状态**：**已封**（commit `1a31e75` 已 push，remote master SHA 实测 == 本地 HEAD；真实 runner CI run **41026989871**（head_sha exact 40 位过滤）六 job 全 success：test Full regression **2977 passed**（504.79s）/ Strict `-W error` **2977 passed**（486.55s，V1→V2 根因修复于 runner 复验成立）/ frontend-test **419 passed** / browser-e2e **98 passed** / test-postgres / docs-gate / classify；docker-build run **41026989886** success）

## D-06 — agent_execution 租户推导契约（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权 Architecture Controller 自主裁决）。
- **背景**：`routers/agent_execution.py` 5 处端点（execute/get/approve/reject/context）
  以 `get_tenant_id()` = 「当前用户**首个** `LegacyUserMembership`」无排序推导租户；
  多成员用户（种子账号均预建 legacy-default 成员）语义歧义——fail-closed 方向
  正确（不信任客户端 tenant_id、绝不跨租户），仅过约束且不确定。
  同型缺陷另见 `agent_optimization/api.py` 7 处端点（**已挂载** live router，
  main.py L284；roadmap 原记录未含，本轮作为同一缺陷类并案修复）。
- **裁决**：契约改为「**显式租户上下文 + 成员校验**」——全面改用平台 canonical
  依赖 `legacy_tenant_http.require_legacy_tenant`（`X-Tenant-ID` 请求头 +
  **活跃**租户成员校验，fail closed：未指定且成员关系不唯一 → 403；指定但不
  属于该用户 → 404 不泄露存在性；单一成员且未指定 → 取之）。同时
  `Depends(get_current_user)` → `Depends(require_password_current)`（= 前者 +
  首登/被重置需改密 403 门禁，平台 PROTECTED 范式，`routers/agents.py` 同款）。
- **影响面**：
  1. 删除两模块本地 `get_tenant_id()`（杜绝两条并行推导路径）；导入面同步收敛；
  2. `bind_tenant(db, tenant_id)` 随依赖激活：已实证 `agent_runtime` 无 Core 写
     （`query.update()`/bulk delete 零命中），不会触发 `LegacyTenantDenied`→404；
  3. 前端零改动：`api.js request()` 全局注入 `X-Tenant-ID`（L31-35）；
  4. E2E 零触及：grep 实证无 spec 调用 `/api/agent/executions|optimization` 端点；
  5. MCP 零复用：`mcp_transport` 未以纯函数方式调用该 router。
- **测试**：新增 `tests/test_agent_execution_tenant_contract.py` 4 例
  （多成员无头 → 403 歧义反转；非成员 → 404；成员带头 → 200；单一成员无头 → 200）；
  改写 `tests/agent_optimization_tests/test_integration.py` 两处结构断言
  （原 import 已删除的 `get_tenant_id` → 断言 canonical 依赖接线）；
  既有 `test_phase47_wave_f_audit.py` 等受影响文件 14 例复跑通过。
- **状态**：**已封**（commit `1a31e75` 已 push，remote master SHA 实测 == 本地 HEAD；真实 runner CI run **41026989871**（head_sha exact 40 位过滤）六 job 全 success：test Full regression **2977 passed**（504.79s）/ Strict `-W error` **2977 passed**（486.55s，V1→V2 根因修复于 runner 复验成立）/ frontend-test **419 passed** / browser-e2e **98 passed** / test-postgres / docs-gate / classify；docker-build run **41026989886** success）

## D-07 — R3 §13 seal artifact（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权 Architecture Controller 自主裁决）。
- **背景**：#408 要求的 R3 §13 最终报告 + seal artifact 全历史不存在
  （`git log --all -S` 双字符串 0 命中 + 工作区 grep 0 命中）——从未落盘，
  非丢失。decision B 前置已满足（`70ecdd9` ANCESTOR of HEAD，其 DOCX 内容
  测试 + 3 安全测试均在 `tests/` 标准门禁内）。
- **裁决**：**产出 seal artifact**（`R3-SEC13-WAVE1-CANONICAL-SEAL-2026-10-30.md`），
  三字段逐字段附可核验证据，不虚构任何字段：
  1. **COMMERCIAL DOCX CONTENT satisfied**——70ecdd9 ANCESTOR 实证 +
     test_phase36_docx.py 4 passed + test_security_tenant_auth.py 31 passed
     （本session 实跑，exit 0）；
  2. **WAVE-1 READY TO SEAL**——五提交链全部 ANCESTOR 实证 + CI run
     40854831379 六 job success + alembic 单头 142001 + HEAD==origin/master；
  3. **LOCAL DELIVERY READY=YES**——R3-SEC10 浏览器验收 94/94（失败诊断+
     隔离复跑 4/4）+ 合并范围门禁 2973 passed（normal+strict 双跑）+
     本地生产三容器 healthy 实测。
- **边界**：Gate B 外部依赖不纳入封印（D-08）；封印仅覆盖 R3/Wave-1 范围。
- **状态**：**已封**（artifact 已落盘 `R3-SEC13-WAVE1-CANONICAL-SEAL-2026-10-30.md`；随 `1a31e75` 过真实 runner CI run **41026989871** 六 job 全 success（test 2977+2977 / frontend 419 / e2e 98 全绿）；#408 已销项）

## D-08 — Gate B 外部依赖状态（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权 Architecture Controller 自主裁决）。
- **背景**：TASK-AI-BID-005 Gate B = 外部 Agent import-draft **真实闭环**
  （在线外部 Agent 经 MCP claim → 执行 → submit 回传），roadmap L663/L689
  已如实记录为「待在线外部 Agent 集成依赖」。
- **裁决**：**维持外部依赖状态，不虚构完成**。本地环境无满足条件
  （需在线外部执行器实例 + 其真实 MCP 连接），任何「本地模拟通过」都等同于
  伪造 Gate B——违背禁假成功红线。状态继续如实记录为外部依赖，
  触发条件（在线外部 Agent 就绪）满足前不销项。
- **状态**：**BLOCKED（外部依赖，如实记录）**

## D-09 — Wave2 C-5 授权 + 孤儿 mcp router repair-and-mount + audit 加列裁决（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权 Architecture Controller 自主裁决：
  「你作为 Architecture Controller，去自主裁决，做下一步的任务」）。
- **背景**：任务板 622/622 清零后按 roadmap 推进下一阶段。经 git 考古，
  Wave2 C-1（MCP Runtime）～C-4（集成）已落地（提交链 0b7521c~4135b1f
  实证），**C-5 为下一未实施阶段**（`docs/wave2/C5-ARCHITECTURE-PLAN.md`
  449 行，PLAN APPROVED）。C-5 动工前勘察发现关键安全问题：
  1. `backend/routers/mcp.py` 是**孤儿 router**——不在 `main.py`
     PROTECTED/LEGACY 任何列表，全仓无挂载、零 HTTP 覆盖；其
     `get_auth_context()` 用 `db.query(LegacyUserMembership).filter(
     user_id==current_user.id).first()` 无排序推导租户（注释自认
     "simplified version"），且 `next(get_db())` 独立会话——与 D-06
     （agent_execution 租户推导歧义，已封）**同型缺陷**；
  2. C-5 计划 §10 对 `mcp_execution_audit` 自相矛盾：L200 表格行标
     "Add new table"，L339 括注却写 "(extend existing MCPExecution)"，
     而 L90-91 明确「Extend `mcp_executions` with audit fields：
     `tool_version`, `execution_duration`, `token_count`, `success`」。
- **裁决**（三项）：
  1. **授权 C-5 实施**，按能力域分片推进，首切片 = **C-5.1 MCP Tool
     Ecosystem**（versioning + marketplace + audit + 权限细化）；
  2. 孤儿 router 取 **repair-and-mount**：删除歧义推导，端点改 canonical
     `require_legacy_tenant`（X-Tenant-ID 头 + 活跃成员校验，镜像 D-06
     修法）+ `require_password_current`，保留 Phase 48 审计，挂载入
     `main.py` PROTECTED。**不删除**（C-1 设计的 MCP HTTP 面 + C-5
     端点宿主），**不裸挂**（裸挂即把歧义推导暴露成 HTTP 面）；
  3. `mcp_execution_audit` 取**加列扩展** `mcp_executions`
     （`tool_version`/`token_count`/`success`，nullable additive；
     `execution_duration` 映射既有 `duration_ms` 列，不重复建列）——
     并行审计表 = 第二权威，违 R3 canonical 收敛方向。计划 §10 表格行
     的 "Add new table" 表述以本裁决为准修正。
- **影响面**：`backend/routers/mcp.py`（修复 + 三新端点）、
  `backend/mcp_runtime/{models,registry,executor}.py`、迁移 **143001**、
  `backend/rbac.py`（新增 `mcp.read`/`mcp.manage` 两点）、
  `backend/main.py`（PROTECTED 挂载）；新测试 ≥10 例（HTTP 租户契约
  镜像 D-06 夹具范式 + marketplace 租户隔离 + 版本化 + audit）。
- **状态**：**已授权（C-5.1 分片已落地，本地门禁全绿，CI 核验中）** —— 实现：
  143001 迁移 + MCPToolVersion 模型 + registry/executor 版本化 +
  routers/mcp.py canonical 修复挂载 + mcp.read/manage RBAC +
  test_mcp_http_contract.py 16 例。本地门禁实测：backend full 回归
  **2994 passed / 0 failed**（RC=0）+ strict 模式（-W error + CI 三条
  既有忽略）**2994 passed / 0 failed**（RC=0）+ compileall exit 0 +
  PG16 pg_smoke **ALL PASSED**（143001 真实 upgrade/downgrade/回填 +
  seed/demo 幂等重建，130 表）+ 前端 tsc=0 / vitest 419 passed /
  vite build exit 0（零 /api/mcp 前端调用方，不受影响）；最终以真实
  runner CI FULL 门禁逐 job 核验收口。

## D-10 — Wave2 C-5.2 授权 + Tool Dependency Graph scope 裁决（2026-10-30 Architecture Controller 授权）

- **授权人**：用户（本轮对话显式授权 Architecture Controller 自主裁决：
  「你作为 Architecture Controller，去自主裁决，做下一步的任务」；
  「继续下一阶段」）。
- **背景**：D-09 授权框架「C-5 按能力域分片推进」下，C-5.1（MCP Tool
  Ecosystem：版本化 + marketplace + 审计 + 孤儿 router repair-and-mount）
  已封（commit `3af0db1`，真实 runner CI run **41057861250** 六 job 全
  success）。C5 计划 §3.2「Tool Dependency Graph」为 C-5 下一分片：
  - Tools can declare dependencies on other tools
  - Enforce dependency ordering during execution
  - Prevent circular dependencies
  - Enable tool composition for complex workflows
  勘察确认 MCP 域无任何工具级持久化依赖概念（`agent_planner` 步骤级
  depends_on、`workflow_runtime` 节点绑定均为其他域既有实现，不冲突）。
- **裁决**（五项 scope 边界）：
  1. **新表 `mcp_tool_dependencies`**（迁移 **143002**）：`(id, tenant_id,
     mcp_tool_id, depends_on_tool_id, created_at)`，双 FK 指向 `mcp_tools.id`
     + tenant 隔离，`UNIQUE(tenant_id, mcp_tool_id, depends_on_tool_id)`
     防重复声明；镜像 143001 幂等范式（has_table 守卫、对称 downgrade）。
     业务表数 130 → 131（`test_alembic_migration` 同步）。
  2. **声明校验 fail closed**（Registry 服务层）：两端工具必须同租户已登记
     （否则 404）；禁自依赖；禁环——声明时以「depends_on 的依赖闭包是否
     含 tool」做全图环检测（重复声明 409；环/自依赖 409）。
  3. **Executor transitive closure 可用性门禁**（fail closed）：执行前计算
     被调工具依赖闭包，任一闭包内工具未登记/已禁用 → 拒绝执行，失败记录
     落 `mcp_executions`（error_code = `ToolDependencyError`，与参数校验
     失败同款审计落库路径）。门禁置于幂等检查之后（已成功执行的重放不受
     依赖状态变化影响）、工具定义解析之后、参数校验之前（结构性前置）。
     闭包遍历自身带 visited 集合防环死循环（纵深防御）。
  4. **拓扑排序计划面**：`GET /api/mcp/graph/topological` 返回租户全图
     拓扑序（依赖在前，tool_name 字典序保确定性），环存在时 409——纯计划
     视图，不触发任何执行。
  5. **Composition 多工具编排执行留待后续分片**：C5 计划 §3.2
     "Enable tool composition" 属独立能力域（多工具编排执行 + 结果传递 +
     Human Gate 边界审视），本分片**不实施**，防范围蔓延；后续分片授权时
     另行记录。
- **影响面**：`backend/mcp_runtime/models.py`（MCPToolDependency）、
  `backend/alembic/versions/143002_*.py`（新表）、
  `backend/mcp_runtime/registry.py`（依赖图服务六方法）、
  `backend/mcp_runtime/executor.py`（可用性门禁 + ToolDependencyError）、
  `backend/mcp_runtime/tools.py`（异常类）、`backend/routers/mcp.py`
  （五端点：dependencies GET/POST/DELETE + closure + topological）；
  RBAC **复用** C-5.1 的 `mcp.read`/`mcp.manage`（读 vs 写分离，不新增
  权限点）；新测试 ≥14 例（镜像 `test_mcp_http_contract.py` 夹具范式）。
- **状态**：**已封（真实 runner CI 逐 job 实证）** —— 实现：
  143002 迁移 + MCPToolDependency 模型 + registry 依赖图服务八方法 +
  executor 传递闭包可用性门禁（ToolDependencyError 落库可区分）+
  routers/mcp.py 五端点 + test_mcp_tool_dependency_contract.py 20 例
  + test_alembic_migration 143002 用例（表数 130 → 131）。本地门禁实测：
  backend full 回归 **3015 passed / 0 failed**（RC=0，2994 基线 + 20
  依赖契约 + 1 迁移例精确对账）+ strict 模式（-W error + CI 三条既有
  忽略）**3015 passed / 0 failed**（RC=0）+ compileall exit 0 + PG16
  pg_smoke **ALL PASSED**（131 表 schema/ORM 零漂移 + downgrade
  base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 /
  vitest 419 passed / vite build exit 0（零 /api/mcp 前端调用方，
  不受影响）+ 本地全量 Browser E2E **98 passed（3.7m）零失败**。真实
  runner CI：push `ecab438`（remote master SHA 已核）触发 run
  **41071401760**，classify 判定 `gate=FULL`（high-risk 8 命中 +
  `SECURITY_CHANGE_FULL_GATE=1 MIGRATION_CHANGE_FULL_GATE=1` 强制），
  **六 job 全 success**：test Full **3015 passed**（492.56s）/ Strict
  **3015 passed**（485.32s）/ frontend-test **419 passed**（35
  files）/ browser-e2e **98 passed**（6.9m）/ test-postgres PG-SMOKE
  **ALL PASSED**（131 表 schema/ORM 零漂移）/ docs-gate
  `git diff --check` clean；另 docker-build run **41071401560**
  （classify + docker-build 双 job）success。踩坑备忘：strict 复跑首发
  242 ERROR 系 pytest 显式 `--basetemp` 复用触发 safe-delete shim 批量
  删除护栏（SystemExit 级联），换全新 basetemp 后 3015 全绿——环境
  因素非代码缺陷（full 模式同代码全新 basetemp 3015/3015 反证）。

## D-11 — Wave2 C-5.3 授权 + Tool Composition Execution scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续下一阶段」，承 D-09「C-5 按能力域分片推进」
  授权框架 + D-10 ⑤「composition 留待后续分片，授权时另行记录」——
  本节即该后续分片的授权记录）。
- **背景**：C-5.1（版本化/marketplace/审计，`3af0db1`）与 C-5.2
  （依赖图/循环预防/可用性门禁/拓扑面，`ecab438`，真实 runner CI run
  41071401760 六 job 全 success）已封。C5 计划 §3.2 剩余两项——
  "Enforce dependency ordering during execution" 的**排序执行**语义与
  "Enable tool composition"——经勘察确认 MCP 域零 composition 概念
  （`grep composition backend/mcp_runtime` 零命中）；预定义工具仅 2 个
  只读上下文工具（`get_task_package`/`get_project_context`，权限
  `tender.read`/`project.read`），MCP 运行时无写工具。
- **裁决**（六项 scope 边界）：
  1. **显式步骤列表顺序编排**：composition = 有序步骤列表，每步经
     `ToolExecutor.execute_tool` 全门禁链执行（per-tool 权限 → 幂等 →
     定义解析 → 依赖可用性门禁 → 参数校验 → 版本落库 → 审计），
     **不新建执行路径**（防第二执行权威）。
  2. **顺序须满足声明依赖图的线性扩展**：步骤中某工具的已声明依赖若
     同在该 composition 中，必须出现在更早步骤；违则 **409
     `COMPOSITION_ORDER_VIOLATION`，零执行**（直接边校验即线性扩展
     完备判定：违例 ⟺ 存在边 u→v 且 pos(u)<pos(v)）。不自动补跑未列入
     的依赖（调用方显式控制执行面，防意外副作用/权限跳跃）。
  3. **`$ref` 结果传递**：步骤参数值可为 `{"$ref": "<tool>.<点分路径>"}`，
     指向先前步骤结果（dict 键 + 列表下标段）；不可解析 → 该步失败并
     中止（fail closed，确定性重放同样失败）。静态（非 $ref）参数在
     **任何执行前**预校验（400）。
  4. **首败中止 + 幂等重放**：per-step execution_id 确定性派生
     （`{comp_id}:{i}:{tool_name}`），重放时已完成步骤经既有幂等机制
     返回 `from_cache`；**已有失败步骤的 composition 重放只返回缓存
     失败摘要，不复活**；同一 execution_id 复用但步骤形态不同 → 409
     冲突（fail closed）。
  5. **不建新表**：per-step `mcp_executions` 行即 canonical 审计
     （延续 D-09「禁并行审计表」裁决）；composition 关联经
     execution_id 前缀（`comp-<uuid>:`），read-back 端点按前缀重构
     步骤坐标（不返回 result  body，与 audit 端点同款纪律）。
  6. **Human Gate 边界审视**：composition 经 `execute_tool` 执行，
     per-tool 权限与既有边界不变；**不引入任何写能力**（现预定义工具
     均只读）。未来若 MCP 增加写工具，其两步可信确认/Human Gate 由
     该工具自身机制承载，composition 不绕过。
- **影响面**：新模块 `backend/mcp_runtime/composition.py`
  （CompositionExecutor + 三类类型化异常）；`backend/routers/mcp.py`
  两端点（`POST /api/mcp/compositions/execute` + `GET
  /api/mcp/compositions/{execution_id}`，RBAC 均 `mcp.read`——与
  execute 端点同款，per-tool 权限在 executor 内强制执行）；
  `executor.py` 增公共 `resolve_tool_definition` 包装（composition
  预校验取工具定义，禁跨模块摸私有方法）；新测试约 14–16 例（镜像
  `test_mcp_tool_dependency_contract.py` 夹具范式）。
- **状态**：**已封（真实 runner CI 逐 job 实证）** —— 实现：
  `backend/mcp_runtime/composition.py`（CompositionExecutor +
  CompositionValidationError/CompositionOrderError/CompositionConflictError
  三类类型化异常）+ `executor.py` 公共 `resolve_tool_definition` 包装 +
  `tools.py` validate_parameters 可选 schema 参数（并修复 C-1 起
  `GetProjectContextTool.execute` 残留 import 致 ImportError 的隐藏
  缺陷——该工具自 C-1 起实际不可执行）+ `routers/mcp.py` execute /
  read-back 两端点（audit entity_type="mcp_composition"）+
  `__init__.py` 导出 + test_mcp_composition_contract.py **22 例**
  （授权时估计约 14–16 例）。本地门禁实测：backend full 回归
  **3037 passed / 0 failed**（RC=0，3015 基线 + 22 编排契约精确
  对账）+ strict 模式（-W error + CI 三条既有忽略）**3037 passed /
  0 failed**（804.58s，RC=0）+ compileall exit 0 + PG16 pg_smoke
  **ALL PASSED**（131 表 schema/ORM 零漂移 + downgrade base/
  re-upgrade 对称 + seed/飞轮 demo 幂等重建，零新表）+ 前端 tsc=0 /
  vitest 419 passed（35 files）/ vite build exit 0（零 /api/mcp
  前端调用方，不受影响）+ 本地全量 Browser E2E **98 passed（3.5m）
  零失败**。真实 runner CI：push `afaa73a`（remote master SHA 已核）
  触发 run **41153151466**，classify 判定 `gate=FULL`（high-risk 6
  命中 + `SECURITY_CHANGE_FULL_GATE=1 MIGRATION_CHANGE_FULL_GATE=1`
  强制），**六 job 全 success**：test Full **3037 passed**（517.31s）
  / Strict **3037 passed**（511.80s）/ frontend-test **419 passed**
  （35 files）/ browser-e2e **98 passed**（5.5m）/ test-postgres
  PG-SMOKE **ALL PASSED**（131 表 schema/ORM 零漂移）/ docs-gate
  `git diff --check` clean；另 docker-build run   **41153151461**
  （classify + docker-build 双 job）success。

## D-12 — Wave2 C-5.4 授权 + Tenant Token Budget scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续下一阶段」，承 D-09「C-5 按能力域分片推进」
  授权框架；本地优先模式：本地全量门禁 + local-prod 真实冒烟为当期准入
  证据，push/远程 CI 不作开发前置）。
- **背景**：C-5.1/2/3 已封（`3af0db1`/`ecab438`/`afaa73a`）。C5 计划
  §3.3「AI Gateway Runtime Enhancement」剩余未实施域经勘察确认：
  Multi-Provider Routing 的基础设施（`ai_infra/router.py` 静态路由 +
  注册表解析）已在 C-1 落地，**Token Budget 为零实现**（全仓 grep 无
  budget 持久化概念）；`ai_executions.total_tokens`/`estimated_cost` +
  `AIExecutionTokenUsage` 已在 Phase B 建；**关键边界**：
  `AIGateway.execute()` 当前**无生产调用方**（真实 AI 调用走 legacy
  `llm.py:chat_json`，无租户上下文、无用量记录）——预算闸只能落在
  gateway choke point，生产接线属 routing.json 声明的 TASK-002+
  范围，**本分片不虚构接通**。
- **裁决**（八项 scope 边界）：
  1. **新表 `ai_tenant_budgets`**（迁移 **144001**）：
     `(id, tenant_id UNIQUE FK→tenants.id, monthly_token_limit nullable,
     enabled, created_at, updated_at)`；`monthly_token_limit` nullable
     语义 = **无限制**；`enabled` = 显式停用开关（暂停强制而不丢配置）。
     无存量回填（新表天然从空开始）。业务表数 131 → 132
     （`test_alembic_migration.EXPECTED_HEAD_TABLES` 同步）。幂等范式
     镜像 143002（has_table 守卫 + 索引存在性检查 + 对称 downgrade）。
  2. **同迁移顺带修复 Phase B 存量缺陷**：`ai_executions` 加列
     `total_tokens`（nullable Integer + 回填
     `total_input_tokens + total_output_tokens`，inspect 守卫幂等）。
     实证：`models.AIExecution` **无** `total_tokens` 列
     （`hasattr` False），而 `ai_infra/services.py` L115 已意图赋值
     持久化（当前静默丢失）、L209 `func.sum(models.AIExecution.
     total_tokens)` 必抛 AttributeError → `GET /api/ai/executions`
     恒 500（该端点零测试覆盖故未暴露）。补列后两处自然修复，与
     C5 计划 §3.3「`ai_executions` table extended」的既定方向一致。
  3. **服务 `ai_infra/budget.py`**：`get_budget` / `upsert_budget` /
     `window_usage` / `check` + 类型化异常 `BudgetExceededError` /
     `BudgetCheckError`。窗口 = **日历月**（本地时间基准，与
     Phase 62 `_deadline_date` 等同代码库一致；`now` 可注入保确定性）。
     用量口径 = **全状态** sum(total_tokens)（保守：pending/error
     执行也可能已消耗 provider 额度，只计 success 会低估支出）。
     强制语义三分：未配置行 / `enabled=false` / `enabled=true 且
      limit=None` → **不强制**（向后兼容：未配置租户行为不变）；
     `enabled=true 且 limit 非空` → `used >= limit` 即阻断。
     **实现细化（budget.py 落地时记入）**：闸门在 provider 调用前
     执行，唯一可得的调用前消耗信号为 `request.max_tokens`，故
     阻断式为 `used + estimate >= limit`（`estimate` 缺省 0，无
     max_tokens 时退化为上述基准式；estimate 经 Gateway 传入）。
  4. **gateway.execute 预算闸**（fail closed）：置于**幂等早返回之后、
     start_execution 之后、provider.generate 之前**——幂等重放
     （status=success 早返回）不受预算状态变化影响；阻断时经既有
     `except → fail_execution` 落库 `error_code=BudgetExceededError`
     （镜像 D-10/D-11「门禁失败落 `mcp_executions` 可区分」范式）。
     **仅 db 模式强制**（`db=None` 时无持久化、无预算存储，跳过
     强制而非伪造）；检查自身异常（DB 故障等）→ `BudgetCheckError`
     **阻断**（不静默放行——支出管控安全方向）。
     **实现修订（scope ④ 落地时实证追加，Phase B 存量缺陷族第三/四例，
     与 ② 同源：services.py 按不存在的 ExecutionContext 形态编写、
     db 路径零调用方零测试故未暴露）**：① `start_execution` 引用
     `context.model_id` / `context.provider_id` /
     `context.idempotency_key`——`AIExecutionContext` 无此三字段
     （运行时 AttributeError 实证）→ db 模式 `execute()` 自 Phase B
     起 100% 必抛，预算闸无可依附路径；② 幂等「error 继续重试」
     分支对同 `request_id` 再插行 → UNIQUE 必冲突。修复：model/
     provider 坐标改由 Gateway 路由决策显式传入（路由前置——
      start_execution 随之移至路由后，执行记录自始携带准确坐标；
      **行为增量**：路由失败不再落执行行——路由错误是执行前配置
     失败，非执行；幂等检查仍先于路由，success 重放不受影响）、
     `idempotency_key` getattr 容缺、error 行改 `retry_execution`
     同行复位（latest-attempt-wins，保审计行与唯一约束，
     started_at/created_at 刷新为重试时刻——防跨月重试把 token
     记进已关闭预算窗口）。
  5. **端点**：`GET /api/ai/budget` + `PUT /api/ai/budget`。租户经
     canonical `require_legacy_tenant`（显式 X-Tenant-ID + 活跃成员
     校验，镜像 D-06），**不采用**计划 §6/§11 的
     `GET /api/ai/budget/{tenant_id}` 路径参数形态（路径传租户 =
     客户端声明租户，违背 CTL-2 canonical 契约）。**删除**计划中的
     `POST /api/ai/budget/reset`：用量由 `ai_executions` 聚合派生，
     reset 需删执行历史 = 第二权威 + 毁审计；月度窗口随日历月自然
     滚动，限额变更走 PUT。两点均需 `ai.budget.manage`（预算面为
     治理面，最小暴露；GET 同时暴露配置与用量）。
  6. **RBAC**：新增 `ai.budget.manage`（入 `SYSTEM_PERMISSIONS` +
     `BIZ_ADMIN_PERMISSIONS`）；**附带修复** `mcp.read` 补入
     `BIZ_ADMIN_PERMISSIONS`（C-5.1 起运行态缺口：本轮 local-prod
     冒烟实证 biz_admin 调 `/api/mcp/compositions` 403，手动授权不随
     新卷重建存活；入集后启动期 `provision_tenant_business_admin`
     自动授予，根治）。platform_admin 不自动获得租户 ai.budget
     权限（同 analysis.confirm 范式）。
  7. **测试**：服务层（窗口聚合/三分强制语义/upsert 幂等/check 异常
     fail closed）+ HTTP（租户契约四态 + 403 + PUT→GET roundtrip +
     跨租户隔离）+ 迁移（144001 upgrade/downgrade/re-upgrade 对称 +
     表数 132 + total_tokens 回填断言）。
  8. **边界记录（不虚构接通）**：生产 AI 调用仍走 legacy `llm.py`；
     预算闸位于 gateway choke point，当日**配置与状态 API 可用**；
     把真实调用迁入 gateway（含租户上下文与用量记录）属后续
     TASK-002+ 决策，另行授权。
- **影响面**：`backend/models.py`（AITenantBudget + AIExecution
  total_tokens）、`backend/alembic/versions/144001_*.py`、
  `backend/ai_infra/budget.py`（新）、`backend/ai_infra/gateway.py`
  （预算闸 + 路由前置 + 导出）、`backend/ai_infra/services.py`
  （total_tokens 随补列自然生效 + Phase B 幽灵属性/重试 UNIQUE
  缺陷修复）、`backend/routers/ai_infra.py`（两端点 +
  canonical 依赖）、`backend/rbac.py`（ai.budget.manage 两点集 +
  mcp.read 补 BIZ_ADMIN）、`tests/test_alembic_migration.py`（132 +
  144001 用例）；新测试文件 `backend/tests/test_ai_budget_contract.py`。
- **状态**：**已封（本地全量门禁矩阵 + local-prod 真实冒烟实证；远程 CI 按用户裁决暂缓，转任务 #648 待账单解除补跑）** —— 实现：分片一（`06e9788`：迁移 144001 + AITenantBudget 模型 + budget.py 服务 + Phase B `total_tokens` 存量缺陷修复）、分片二（`0028236`：gateway 执行前预算闸 fail closed + Phase B 幽灵属性/重试 UNIQUE 存量缺陷族第三/四例修复）、分片三（`1929cce`：GET/PUT /api/ai/budget canonical 端点 + `ai.budget.manage` RBAC + `mcp.read` 补位）、分片四（`2786370`：`test_ai_budget_contract.py` 36 例三层契约 + `test_c54_ai_tenant_budgets_upgrade_downgrade` 迁移例）、分片五（收口提交：本地全量门禁 + local-prod 冒烟 + 文档回填）。本地门禁实测：backend full 回归 **3074 passed / 0 failed**（exit=0；3037 基线 + 36 契约 + 1 迁移例精确对账，点阵计数 3074 与收集计数三方一致）+ strict 模式（CI 同款 `-W error` + 三条既有忽略）**3074 passed**（954.30s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（132 表 schema/ORM 零漂移——131+1 `ai_tenant_budgets`，144001 upgrade/downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（零 `/api/ai/budget` 前端调用方）+ 本地全量 Browser E2E **98 passed（5.6m）零失败**。local-prod 真实冒烟（从已提交源码重建 api 镜像，PG 卷启动期自动迁移 144001）：`mcp.read`/`ai.budget.manage` 根治实证——预撤角色既有 `mcp.read`（模拟新卷，57→56 项）后容器重启，启动期 `provision_tenant_business_admin` 自动补授（56→58 项）；经 nginx 18080 以 biz_admin 实测：mcp tools 200 / budget 配置 roundtrip + 400/404/403 四态 fail closed 全绿。**边界如实记录**：生产 AI 调用仍走 legacy `llm.py`，预算闸位于 gateway choke point（D-12 ⑧，不虚构接通）。

## D-13 — Wave2 C-5.5 授权 + Multi-Provider Routing scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续」，承 D-09「C-5 按能力域分片推进」授权框架；本地优先模式：本地全量门禁 + local-prod 真实冒烟为当期准入证据，push/远程 CI 不作开发前置）。
- **背景**：C-5.1/2/3/4 已封（`3af0db1`/`ecab438`/`afaa73a`/`8708ba9`）。C5 计划 §3.3「AI Gateway Runtime Enhancement」剩余未实施域经勘察确认 = **Multi-Provider Routing**（同节 Cost Control & Token Budget 已由 D-12/C-5.4 封）。勘察证据（三项 diverged）：
  1. **链声明与实现脱节**：`packages/config/routing.json` 已按 capability 声明 `primary` + `fallback[]` **有序链**（starsea/volcark/qwen，含 `strategy`/`degraded`/`required_capabilities`/`timeout_seconds`；`_comment` 自述「当前 V0.1 实际 AI 调用仍走 legacy llm.py，本文件为 TASK-002+ 目标形态」），但 `backend/ai_infra/router.py` 的 `ModelRouter` 是**纯静态表**（task_type → 单一 (provider, model)，`RouteDecision.strategy="static"`），完全无视 routing.json——链语义零实现。
  2. **端点与单例脱节**：`GET /api/ai/providers`（C5 计划 §6「API Impact」已声称规划）当前返回**全新 `build_default_registry()`**（mock provider + 3 mock 模型），与 `routers/ai_infra.py` 的 `_GATEWAY` 进程级单例注册表 diverged——端点所见非网关所用。
  3. **回退无判定基础**：`ProviderError`（providers/base.py）无 retryable 分类，全仓 failover 概念零实现；`AIGateway.execute()` 固定流程 = 幂等检查 → 单次路由 → 单次 provider.generate → 记账 → 落库（D-12 scope ④ 已把路由前置 + start_execution 移至路由后）。
  另：计划 §3.3 声称「Database Impact: No schema change (config stored in existing `ai_model_configs`)」与实现 diverged（路由配置实际在 routing.json 文件，非 `ai_model_configs` 表），且本分片需引入 trail 持久化列，计划声明须修正（**已修正**：C5 计划 §3.3「Multi-Provider Routing」D-13 修正注 + §6 D-13 修正注于收口时回填，迁移 **144002** additive 加列 `ai_executions.failover_trail`，表数 132 不变）。
- **裁决**（八项 scope 边界）：
  1. **routing profile 层**（新建 `ai_infra/routing_profile.py`）：`RoutingProfile` 按 **task_type** 键（ai_infra 命名空间，跨命名空间映射须显式，**禁按名猜/静默映射**）；候选链 = 有序 (provider_id, model_id) 对；profile 加载时校验候选须**已注册且 enabled** 且**能力匹配**（`TASK_CAPABILITY`）。`ModelRouter.route()` 决策树：task_type 为空 → `RoutingError`（保持 fail-closed）；profile 链存在 → 验证候选（未注册/停用/能力不匹配者**逐个剔除**；全无效 → `RoutingError`）；否则维持现有静态单目标（**向后兼容**：`DEFAULT_ROUTES` 行为与既有 `test_router.py` 断言不变）。
  2. **ProviderError 显式分类**（providers/base.py）：新增 `retryable: bool = False`；**回退仅由 `ProviderError(retryable=True)` 触发**——显式分类，禁静默替换 provider；非 retryable → 立即中止（fail fast，原错面上抛，不做无判定重试）。
  3. **Gateway failover 循环**（gateway.py `execute()`）：单次决策改**有界 attempt 循环**（上限 = 候选链长度，天然有界）；语义：retryable 失败 → 下一候选；**provider 实例缺失 → 推进**（与 retryable 失败同等推进，避免注册表瞬时抖动误伤）；全链耗尽 → `GatewayError`（携带 trail）。**预算闸循环前一次**（沿用 D-12 scope ④ 位置，每请求一次——禁每 attempt 重复执行检查，防链长放大预算消耗假象）；**记账仅记最终成功 attempt 的 usage**（禁双计）；**幂等重放语义不变**（status=success 早返回仍先于一切路由/尝试）；`AIInfraResponse.metadata["failover_attempts"]` 携带 trail（**发生过回退即写**——单 attempt 无回退零行为变化，旧消费者无感）。
  4. **持久化 trail**：迁移 **144002** 给 `ai_executions` 加 `failover_trail`（Text **nullable**；**加列非加表，业务表数 132 不变**——`test_alembic_migration.EXPECTED_HEAD_TABLES` 不变）。db 模式候选切换经既有 `retry_execution` **同行复位**更新坐标（latest-attempt-wins 保 UNIQUE 审计行，延续 D-12 scope ④ 范式）；最终 attempt 成功时 trail 随 `complete_execution` 落库；无回退（单 attempt）不写。services.py 对应扩展（参数可选、缺省不破坏既有调用方）。
  5. **端点**：新增 `GET /api/ai/routing`（只读：task_type → 候选链 + 当前静态路由表），**无鉴权**（与 `/health`/`/models`/`/providers` 一致——只读可观测面，不引入新权限点）；**修正** `GET /api/ai/providers` 返回 `_GATEWAY` 单例真实注册表（消除 diverged ②——端点所见即网关所用；同时**不实现**计划 §6 的 `POST /api/ai/routing/config`，见 ⑥c）。
  6. **暂缓项（不实现，五项，理由显式记录）**：
     a. **负载均衡**（计划 §3.3「Load balancing across providers」）：多候选同权重轮转引入不确定性，与审计可复现性冲突（同输入须同路由才可复盘）；确定性有序链优先，LB 留待有明确产品场景再裁。
     b. **成本自动排序**（「Cost-based routing cheapest first」）：执行前 token 估计不可靠（输入 token 数未知），按价排序会在估计失真时选错 provider；`ModelDescriptor` 的 `input_cost_per_1k`/`output_cost_per_1k` 已在 registry 存在（数据基础就绪），排序策略暂缓。
     c. **每租户路由配置表 + `POST /api/ai/routing/config`**（计划 §6）：生产 AI 调用仍走 legacy `llm.py`（D-12 ⑧ 边界），无租户级差异化路由的真实需求载体；且运行期变更配置 = 引入第二权威（routing.json 是 git 锚定事实来源，承 Phase 5-B1「配置 git 锚定」范式），禁双权威。
     d. **degraded 自动降级 simulated**（routing.json `degraded: "simulated"`）：全链耗尽时自动以模拟结果应答 = 静默伪造结果（违背 D-03 约束 ①「AI 建议必须显式标注来源，禁止与人工/真实混淆」），必须以显式错误中止；degraded 实现须携带显式 `engine=simulated` 标注 + 调用方显式 opt-in，另行授权。
     e. **把真实生产调用迁入 gateway**（TASK-002+）：同 D-12 ⑧，本分片只交付机制 + 契约 + 可观测面，不虚构接通。
  7. **测试**：路由层（profile 校验/链决策/静态向后兼容/剔除语义/全无效 RoutingError）+ Gateway 层（retryable 回退成功/非 retryable 中止/实例缺失推进/全链耗尽 GatewayError + trail/预算闸每请求一次/禁双计/幂等重放不受回退影响/metadata trail 非空才写）+ HTTP 层（/routing 只读 200 + /providers 单例一致性）+ 迁移（144002 upgrade/downgrade/re-upgrade 对称 + 表数 132 不变 + trail 落库/不写断言）。范式镜像 C-5.4 `test_ai_budget_contract.py` 三层结构。
  8. **边界记录（不虚构接通）**：failover 机制在 gateway choke point 可用并可观测；生产 AI 调用仍走 legacy `llm.py`；把真实调用迁入 gateway（含租户上下文、trail 审计）属 TASK-002+ 范围，另行授权。
- **影响面**：`backend/ai_infra/routing_profile.py`（新）、`backend/ai_infra/router.py`（routing_profile 参数 + 链决策 + static_routes 只读视图）、`backend/ai_infra/providers/base.py`（retryable 分类）、`backend/ai_infra/gateway.py`（failover 循环 + metadata trail + 预算闸循环前一次）、`backend/ai_infra/services.py`（failover_trail 落库）、`backend/models.py`（AIExecution.failover_trail 列）、`backend/alembic/versions/144002_*.py`、`backend/routers/ai_infra.py`（/routing 新端点 + /providers 单例修正）、`tests/test_alembic_migration.py`（144002 对称例）；新测试文件 `backend/tests/test_ai_routing_contract.py`（54 例，三层契约）。
- **状态**：**已封（2026-10-31，本地优先模式收口）** —— 分片落地：#656 本裁决记录（docs-only 独立提交 `44e602d`）→ #657 分片一（`RoutingProfile` + `ProviderError` retryable 分类 + `ModelRouter.candidates()` 链决策，`53ce767`）→ #658 分片二（Gateway 有界 failover 循环 + metadata trail + 禁双计 + 幂等不变，`611c640`）→ #659 分片三（迁移 **144002** + models + services 落库 + `/routing` 只读端点 + `/providers` 单例修正，`88ae15a`）→ #660 分片四（三层契约测试 `test_ai_routing_contract.py` 54 例，`0cc0e12`）→ #661 分片五（本地全量门禁矩阵 + local-prod 真实冒烟 + 本收口）。**实现期两项显式修正（均已在本记录同步）**：(a) scope ① 原述「profile 加载时校验候选须已注册且 enabled 且能力匹配」落地为**运行期决策时剔除**——`RoutingProfile` 只做结构校验与持有（配置层与运行期分离：同一 profile 可配不同 registry），一致性由 `ModelRouter.candidates()` 决策树逐候选剔除（未注册/停用/能力不匹配），理由与边界见 `routing_profile.py` docstring；(b) trail 写入条件定为「**发生过回退即写**」（`len(trail) > 0`，非失败条目数 >1）——单次失败后第二 attempt 成功（trail 仅 1 条）同样必须落库，单 attempt 无回退时元数据无键、DB 列 NULL（零行为变化）。**门禁证据（本地优先模式，push/远程 CI 暂缓转 #648）**：backend full **3129 passed / 0 failed**（3074 基线 + 144002 迁移例 + 54 契约例精确对账，15m3s）+ strict（CI 同款 `-W error` + 三条既有忽略）**3129 passed**（14m44s）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（132 表零漂移、144002 加列非加表、downgrade/re-upgrade 对称、seed/飞轮幂等重建）+ 前端 tsc exit 0 / vitest **419 passed** / vite build exit 0 + 本地全量 Browser E2E（计数见 CHANGELOG C-5.5 条）；local-prod 从已提交源码重建冒烟（failover/trail/拓扑端点实证）。远程 CI 门禁待账单解除后按「真实 runner 为最终门禁」纪律补跑（任务 #648）。

## D-14 — Wave2 C-5.6 授权 + Context Intelligence 补完 scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续下一阶段」，承 D-09「C-5 按能力域分片推进」授权框架；本地优先模式：本地全量门禁 + local-prod 真实冒烟为当期准入证据，push/远程 CI 不作开发前置）。
- **背景**：C-5.1/2/3/4/5 已封（`3af0db1`/`ecab438`/`afaa73a`/`8708ba9`/`89850f9`）。C5 计划 §3 剩余未实施域经只读勘察确认 = **§3.4 Context Intelligence Enhancement**（同节 §3.1 Agent Runtime Evolution 已有实质存量——`agent_runtime/` executor 565 行/selector 311 行/planner 151 行共约 1900 行，其 Task Execution Graph 与 C-5.3 编排能力重叠，留后续单独分片；§3.5 Human Gate Evolution 属人工门禁敏感域，另行裁决）。§3.4 勘察证据（四项）：
  1. **存量已实现但为孤儿**：`context_intelligence/`（Phase C-3）六模块齐备（models/snapshot/resolver/permission/explain/api），resolver 已经 W2-B03 P0 修复接 canonical bridge；但 `api.py` 四端点（`GET /api/context/projects/{project_id}`、`/snapshots/{snapshot_id}`、`/snapshots/execution/{execution_id}`、`/explain/{execution_id}`）**从未挂载 main.py**（import 验证四路由注册 OK 但无 HTTP 面）、**零前端调用方**、**零 HTTP 测试覆盖**。
  2. **租户推导歧义（D-06 同型缺陷）**：四端点均为 `db.query(LegacyUserMembership).filter(user_id == current_user.id).first()` 无排序推导——多成员用户取到任意租户，与 C-5.1 修复前 `get_auth_context` 同型。
  3. **模型未接入主 metadata 链**：`backend/models.py` 不 import `context_intelligence.models`（`AgentContextSnapshot` 仅在 `pg_smoke.py` 第 3 步显式 import 收载；迁移 900001 为手写 raw migration）；测试夹具 `Base.metadata.create_all`（镜像 `test_ai_budget_contract.py`）需经 `import main` 拉链收载——挂载后自动满足，**无需改 models.py**（避免与 api.py→resolver→models 的既有引用形成循环 import）。
  4. **存量测试不受挂载影响**：`tests/agent_planner_tests/test_planner.py` 多处 `patch.object(ContextResolver, 'resolve_project_context')` mock 化；`tests/context_intelligence/test_context_resolver.py` 为服务层夹具。
  另：C5 计划 §3.4 三子能力（Ranking/Cache/Versioning）与 §5/§10 新表清单第 4 项 `context_cache` **零实现**。
- **裁决**（六项 scope 边界 + 一项暂缓）：
  1. **孤儿 router repair-and-mount**（镜像 D-09/C-5.1 先例，**不删除、不裸挂**）：删除四端点 `LegacyUserMembership.first()` 歧义推导，改 canonical `require_legacy_tenant`（显式 X-Tenant-ID 头 + 活跃成员校验，端点内 `Depends`）；挂载入 main.py `PROTECTED`（路由级 `require_password_current`）并附先例注释。Human Gate 语义（`is_ai_generated`/`requires_human_review` 标记）**原样保留**。
  2. **新表 `context_cache`**（迁移 **144003**，**加表：业务表数 132 → 133**，`test_alembic_migration.EXPECTED_HEAD_TABLES` 同步 + 新增 144003 对称回滚例）：`(id, tenant_id FK→tenants.id, project_id FK→projects.id, context_hash String(40), cached_data JSON, created_at, expires_at)` + `UNIQUE(tenant_id, project_id, context_hash)` + 租户/过期索引；幂等范式镜像 900001/144001（`has_table` 守卫 + 对称 downgrade）。**无存量回填**（新表天然从空开始）。
  3. **Cache 服务**（新 `context_intelligence/cache.py`）：`get` / `get_latest` / `put` / `invalidate_project`；**tenant 强制**（构造注入 tenant_id，禁调用方传租户参数——镜像 ContextSnapshotManager 范式）；`now`/`ttl` 可注入保确定性；**TTL 默认 3600s**；**不引入定时 purge**——过期条目读时过滤（诚实空态），清理走显式 invalidate 或后续单独授权。
  4. **Snapshot Versioning additive**（同迁移 **144003**，**加列非加表**）：`agent_context_snapshots` 加 `version`（Integer nullable）+ `previous_hash`（String(40) nullable）两列，存量行 NULL（向前兼容）；`snapshot.py` 新方法 `create_versioned_snapshot` / `get_version_chain`（版本链 = previous_hash 追溯）；**不改存量 `create_snapshot` 幂等拒绝语义**（同 execution_id 再建仍 raise ValueError——版本化是新入口，非替换）。
  5. **三新端点**（同挂载面，canonical 租户契约）：`GET /api/context/cache/{project_id}`（**诚实空态**：无缓存/已过期一律 `hit=false` + 200，禁伪造命中）；`POST /api/context/cache/invalidate`（**写端点**，需 RBAC `context.cache.manage`——镜像 `ai.budget.manage` 入 `SYSTEM_PERMISSIONS` + `BIZ_ADMIN_PERMISSIONS`；platform_admin 不自动获得）；`GET /api/context/history/{execution_id}`（版本链只读投影）。
  6. **Ranking 暂缓（不实现，理由显式记录）**：计划 §3.4/§7「rank relevance」五步算法要求"用户反馈/历史采纳/人工评分"等**客观信号源**——全仓无点击、采纳、人工评分数据（AI 推荐≠已批准的治理红线，承 D-03 约束 ①）；无信号源的排名 = **虚构智能**。数据基础（adoption 反馈链路）就绪后再裁，另行授权。
- **影响面**：`backend/context_intelligence/api.py`（repair-and-mount + 三新端点）、`backend/context_intelligence/models.py`（`ContextCache` 新模型 + `AgentContextSnapshot` 两列）、`backend/context_intelligence/cache.py`（新）、`backend/context_intelligence/snapshot.py`（versioning 两方法，存量语义不动）、`backend/context_intelligence/__init__.py`（cache 导出）、`backend/alembic/versions/144003_*.py`（新表 + 两列 + 对称回滚）、`backend/rbac.py`（`context.cache.manage` 两点集）、`backend/main.py`（PROTECTED 挂载 + 先例注释）、`backend/tests/test_alembic_migration.py`（133 + 144003 例）；新测试文件 `backend/tests/test_context_intelligence_contract.py`（三层契约：服务层 cache 五态/versioning 链 + HTTP 租户契约/403/诚实空态 + 迁移对账，**≥20 例**）。
- **状态**：**已封（2026-10-31）** —— 分片执行：#662 裁决记录（docs-only 提交 `e3517e7`）→ #663 分片一（repair-and-mount + 迁移 144003 + models，`8a0f7a1`）→ #664 分片二（cache 服务 + versioning + 三端点 + RBAC，`cf2a327`）→ #665 分片三（三层契约测试 32 例 + 两处实现纪律修复，`4de7b41`）→ #666 分片四（本地全量门禁矩阵 + local-prod 真实冒烟 + 收口回填）。门禁实证（本地优先模式）：backend full **3162 passed / 0 failed**（16m55s，3129 基线 + 1 迁移例 + 32 契约例精确对账）+ strict（CI 同款 `-W error` + 三忽略）**3162 passed**（15m25s）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（**133 表** schema/ORM 零漂移 + 144003 downgrade/re-upgrade 对称 + seed 幂等）+ 前端 tsc=0 / vitest **419 passed** / vite build exit 0 + 本地全量 Browser E2E（见 CHANGELOG [Unreleased] C-5.6 条）。local-prod 真实冒烟（从已提交源码 `4de7b41` 重建，启动期自动迁移 144002→144003 + biz_admin provision）：Part B 容器内 19/19 PASS（链头 144003 / 表结构 UNIQUE+三索引 / additive 两列 / 身份桥解析+biz_admin 持 `context.cache.manage` / 服务层五语义含绑定会话 invalidate / 版本链 previous_hash 完整对齐 / 存量幂等拒绝保持）+ Part A 经 nginx 18080 pre+post 全 PASS（多成员无头 403 / invalidate 200 / 诚实空态 hit=false / snapshot 404 / execution 空 200 / history 可达 / 跨租户隔离 / 直埋后 hit=true / 版本链对齐 / 失效闭环）。远程 CI 暂缓转 #648。
  - **实现期纪律修复两处**（#665 契约测试开发期实证，D-14 scope ③④ 内，`4de7b41`）：① `invalidate_project` 禁 bulk delete——`query.delete()` 在租户绑定会话（canonical `require_legacy_tenant`→`bind_tenant`）触发 `legacy_tenant_access` 的 `do_orm_execute` 守卫（非 select → `LegacyTenantDenied`），曾使 `POST /api/context/cache/invalidate` 恒 500；改 ORM 对象级删除（项目既定范式），语义不变；② `create_versioned_snapshot` 版本号读写口径对齐——存量行 NULL 由「视为 0」改「视为 1」（与 `get_version_chain` 投影口径逐字一致），消除存量行+首个版本化行在链投影中双双显示 version 1 的矛盾。
  - **新待裁项（D-15 候选，local-prod 冒烟实证发现，不阻断本片封存）**：`context_cache.project_id` 与 `agent_context_snapshots.project_id` 均 FK→legacy `projects.id`（后者为 Phase C-3 存量设计，本片 schema 承袭）。V1.0-42 legacy→canonical 收敛后，canonical 租户（`biz_projects`）**无 legacy projects 行**（local-prod 实测：tenant 3 的 `biz_projects` 2 行 vs legacy `projects` 0 行）→ **cache/versioning 写路径在生产不可达**（PG 强制 FK 拒绝 insert；读/失效端点不受影响，恒诚实空态）。当前无生产写侧调用方（`ContextCacheService.put` / `create_versioned_snapshot` 零调用方，D-14 scope ③④ 只交服务与端点未接线 resolver），故不构成本片阻塞；**resolver→cache 写侧接线时须先裁 project 坐标靶**（legacy projects 行 vs canonical `biz_projects.id`，含是否 nullable/改 FK 的迁移方案），承「禁虚构授权」另行裁决。

## D-16 — Wave2 C-5.7 授权 + Human Gate Evolution scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续下一阶段」，2026-10-31 19:34 / 20:24 两次下达；承 D-09「C-5 按能力域分片推进」授权框架；本地优先模式：本地全量门禁 + local-prod 真实冒烟为当期准入证据，push/远程 CI 不作开发前置）。
- **背景**：C-5.1..C-5.6 已封（`3af0db1`/`ecab438`/`afaa73a`/`8708ba9`/`89850f9`/`9c39d61`）。C5 计划 §3 剩余域经只读勘察逐项核实，结论 = **唯一零实现缺口是 §3.5 Human Gate Evolution**。勘察证据（四项）：
  1. **§3.1 Agent Runtime Evolution 已有实质存量（无新增缺口）**：`agent_runtime/`（executor 状态机 + gate + planner + selector + collector + context + definitions + models）、`agent_planner/planner.py`（TaskPlanner，Phase C-2）、`execution_graph/`（Graph/Node/Edge/DependencyResolver + executor）、`execution_runtime/`（scheduler/decision_loop/retry/checkpoint/executor）、`agent_optimization/`（performance / evaluation / recommendations / tool-performance / tool-recommendations / cost / insights 七端点，main.py 已挂载）。计划 §3.1 三项子能力（TaskPlanner / Task Execution Graph / Self-Optimization）均有对应实现；其中「auto-adjust tool selection based on historical performance」属**自治行为变更**（自动改选工具会改变执行确定性与审计可复现性），须单独裁决，**不在本片范围**。
  2. **§3.2 Tool Marketplace 已完成（无缺口）**：`routers/mcp.py` 实测 15 个端点，含 `GET /marketplace`、`GET|POST /tools/{name}/versions`、`POST .../versions/{v}/deprecate`、`GET /tools/{name}/audit` + 依赖图五端点 + 编排两端点；`mcp_runtime/registry.list_marketplace()` 已实现（C-5.1，D-09）。计划 §5「Tool Marketplace API」三端点形态全部落地。
  3. **§3.3 / §3.4 已完成（含显式暂缓）**：Multi-Provider Routing（D-13，五项暂缓）+ Tenant Token Budget（D-12）+ Context Intelligence 补完（D-14，Ranking 暂缓）。
  4. **§3.5 Human Gate Evolution 零实现**：全仓 grep `batch/approve` / `batch_approve` / `batch/reject` / `batch_reject` / `approval_workflow` **全部零命中**；现存人工门禁仅单条形态 `POST /api/agent/executions/{execution_id}/approve|reject`（`routers/agent_execution.py`，经 `HumanGate.approve/reject` + `audit_write` 逐条审计；鉴权 = `require_password_current` + `require_legacy_tenant`，**无 RBAC 权限点**）。计划 §3.5 两项子能力（Batch Approval/Rejection、Approval Workflow）均未实现。
- **裁决**（三项 scope 边界 + 一项暂缓）：
  1. **批处理审批（原子预校验 + 逐条 Gate + 逐条审计）**：新增 `POST /api/agent/executions/batch/approve` 与 `POST /api/agent/executions/batch/reject`。
     - **请求形态**：`{"execution_ids": [int...], "notes": str?}`（approve）/ `{"execution_ids": [int...], "reason": str}`（reject，必填）。
     - **结构校验 → 400 零写入**：空列表 / 重复 id / 超上限（`MAX_BATCH = 50`）。
     - **预校验（fail closed，任一不通过整批拒绝、零状态变更、零审计）**：全部 id 在租户内存在（不存在 → **404**，镜像单条端点语义）；全部处于 `WAITING_HUMAN`（否则 → **409**，detail 携带失败 id 与当前状态清单）。
     - **执行**：逐条经 `HumanGate.approve/reject` **原生路径**（**禁批量 UPDATE / ORM bulk 绕过 Gate**；**禁一条批量审计替代逐条决策留痕**）——每条目一条 `audit_write`（`action=approve|reject`，detail 含 `by=` + 批次标注）。
     - **响应诚实性**：`{"success": bool, "batch_id": str, "requested": n, "approved|rejected": n, "failed": n, "partial": bool, "items": [{execution_id, status, ok, error}]}`；执行期并发竞态致个别条目失败时 **如实标 `partial=true`** 并逐条给出原因，**禁伪报「全部成功」**。
     - **不放松语义（硬约束）**：批处理**不改变任何单条判定** —— 每条仍要求 `WAITING_HUMAN`、仍逐条审计、仍禁止自动写业务数据；批量 ≠ 免审，`requires_human_review` 语义零变更。
     - **鉴权口径**：沿用单条端点既有形态（`require_password_current` + `require_legacy_tenant`），**不新增权限点**（避免同一能力两套权限面；单条端点缺 RBAC 权限点属**存量缺口**，记录为后续候选，不在本片夹带修复）。
  2. **服务层落点**：新建 `agent_runtime/batch_gate.py`（`BatchHumanGate`），**组合**既有 `HumanGate` 实例逐条执行 —— **不改动 C-4 既有组件**（C-5 计划 §2「Phase C-4 components will not be modified」），批处理逻辑完全 additive。
  3. **端点落点**：`routers/agent_execution.py` **追加**两端点（additive，既有两单条端点零改动）。
  4. **暂缓（不实现，理由显式记录）**：**多级审批工作流**（计划 §3.5 Approval Workflow：`approval_workflows` 表 + steps/approvers/roles + `agent_tasks.approval_workflow_id`）—— 全仓零流程定义数据、零 approver 角色配置、零前端入口、零需求载体；建流程引擎而无流程定义 = **虚构产品能力**（同 D-14 Ranking 暂缓口径）。且 §3.5 明文「Still enforces `requires_human_review = True`」，批处理已覆盖计划中唯一有真实需求载体的能力。数据基础（多级审批需求 + approver 角色模型）就绪后再裁，另行授权。
- **影响面**：`backend/agent_runtime/batch_gate.py`（新）、`backend/routers/agent_execution.py`（两新端点 + 请求 schema，additive）、`backend/tests/test_human_gate_batch_contract.py`（新，三层契约 ≥20 例）。**零迁移、零新表、零新权限点、零前端改动**（前端批处理 UI 不在本片：无既有页面消费面，避免虚构入口）。
- **状态**：**已封（2026-10-31，本地优先模式收口）** —— 分片落地：#667 本裁决记录（docs-only 独立提交 `a4d109b`）→ #668 服务层（`agent_runtime/batch_gate.py`，`BatchHumanGate` 组合既有 `HumanGate`；类型化异常 400/404/409；`prevalidate` 只读 + 循环内重断言租户作用域）→ #669 端点（`routers/agent_execution.py` additive 两端点，**前置声明**避开 int 路径参数遮蔽）→ #670 契约测试（`backend/tests/test_human_gate_batch_contract.py` **33 例**；审计覆盖守卫按 `SERVICE_LAYER_AUDIT` 正规扩展点登记链路，非豁免）→ #671 本地全量门禁矩阵 + local-prod 真实冒烟 + 本收口（实现提交 `f48e2d5`，5 files +864/−1）。
  **门禁证据（本地优先模式，push/远程 CI 暂缓转 #648）**：backend full **3196 passed / 0 failed**（16m09s，exit=0；3162 基线 + 33 批处理契约 + 1 服务层链路参数化例精确对账）+ strict（CI 同款 `-W error` + 三条既有忽略，**未追加 `-p no:warnings`**——那会禁用 warnings 插件使 `-W error` 失效成假绿）**3196 passed / 0 failed**（16m08s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（**133 表**零漂移——本片零迁移零加表；downgrade base/re-upgrade 对称；seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（本片零前端改动）+ 本地全量 Browser E2E **98 passed（5.0m）零失败**（exit 0）。
  **local-prod 真实冒烟（从已提交源码 `f48e2d5` 重建，PG 卷未动、启动期迁移幂等，api healthy）**：Part B 容器内置数 5 条 `WAITING_HUMAN`（tenant 3）+ 1 条 `APPROVED` + 1 条跨租户（tenant 1）；Part A 经 nginx **18080** 以 admin（tenant 3，真实 Bearer token）**16/16 PASS**——空批 400 / 超上限 400 / 重复 400 / 未知 id 404 / 跨租户 404 / 状态不符 409 且 `blocked={"7":"APPROVED"}` 精确 + **零写入实证**（同批合法条目仍 `WAITING_HUMAN`）/ 驳回空白理由 400 / 批量批准 3 条 200 `approved=3 failed=0 partial=false` + `batch_id=batch-*` / 状态持久化 `APPROVED`×3 / 批量驳回 2 条 200 `rejected=2` / 状态持久化 `REJECTED`×2 / 已决策再批 409 / 未登录 401。**逐条审计实证**：PG `audit_logs` 中 `entity_type=agent_task` 恰 **5 行**（approve 3 + reject 2），每行 `detail` 含 `by=admin batch=<id> size=N note=...`，同批次可关联且**无批量汇总行**——D-16 §1「禁批量汇总审计」在真实环境成立。
  **实现期发现（如实记录，不在本片修复）**：`agent_tasks.request_id` 在 PG 为 **NOT NULL**（迁移定义），而 ORM `AgentTask.request_id` 未声明 `nullable=False` → ORM 与 PG 存在 nullability 口径差（本片冒烟造数首跑即撞 `NotNullViolation`）。属 Phase C-2 存量 schema/ORM 漂移，与本片无关（本片零迁移），登记为后续候选；测试夹具（SQLite）不强制 NOT NULL 故不暴露，再次印证「涉及 schema 的门禁以 PG 为准」。

## D-17 — Wave2 C-5.8 授权 + Tool Version Permission 分级 scope 裁决（2026-10-31 Architecture Controller 授权）

- **授权人**：用户（「继续下一阶段」，2026-10-31 21:47 下达；承 D-09「C-5 按能力域分片推进」授权框架；本地优先模式：本地全量门禁 + local-prod 真实冒烟为当期准入证据，push/远程 CI 不作开发前置）。
- **背景**：C-5.1..C-5.7 已封（`3af0db1`/`ecab438`/`afaa73a`/`8708ba9`/`89850f9`/`9c39d61`/`f48e2d5`）。C5 计划 §3 经只读复核，剩余项逐项判定（四项证据）：
  1. **§3.2「Tool Permission Model Enhanced」中的「Tool version permissions can differ」是唯一有界、非自治的未实现项**：`mcp_tools.permission_required`（工具级，`String(100) NOT NULL`）已存在并由 `executor._check_permission` 强制执行；但 `MCPToolVersion`（C-5.1 D-09 落地）**无 permission_required 列**（`models.py` 实测仅 `version`/`changelog`/`deprecated` + 审计字段）→ 同一工具的不同版本无法要求不同权限，计划原文该子句零实现。同节另两项已满足：**per-tool permission per tenant**（工具行本身 tenant-scoped，权限码随行）+ **dependency validation before execution**（C-5.2 D-10 传递闭包门禁）。
  2. **§3.1「Agent Self-Optimization：auto-adjust tool selection based on historical performance」不在本片**：自动改选工具会改变执行确定性与审计可复现性（同输入不再同路径），属自治行为变更，须单独裁决（承 D-13 ⑥a 对不确定性的同口径处理）。
  3. **§3.5「Approval Workflow」保持暂缓**（D-16 ④）：全仓零流程定义数据、零 approver 角色配置、零前端入口。
  4. **D-15 候选（`context_cache`/`agent_context_snapshots` 的 `project_id` FK 靶）保持待裁**：属架构坐标决策，非本片范围。
- **裁决**（五项 scope 边界）：
  1. **迁移 144004**：`mcp_tool_versions` additive 加列 **`permission_required`（String(100) nullable）**；**加列非加表 → 业务表数 133 不变**（`test_alembic_migration.EXPECTED_HEAD_TABLES` 不变）；**无存量回填**——存量行 NULL 语义 = **继承工具级权限**，零行为变化（幂等范式镜像 144002：inspect 守卫 + 对称 downgrade）。
  2. **生效权限解析（fail closed）**：`effective_permission(tool, version_row) = version_row.permission_required or tool.permission_required`。**禁静默降级**：版本级为空时回退工具级是**显式继承语义**（非"缺失即放行"）；工具级仍为 `NOT NULL` 的权威兜底，故任何路径都存在非空权限码。
  3. **登记期校验（fail closed）**：`register_version(..., permission_required=None)` 若给定该值，必须能在本租户 RBAC `Permission` 表中查到该 code —— **未知权限码 → 400 拒绝登记**（新增 `UnknownPermissionError`，router 优先捕获映射 400，不得落入既有 `ValueError → 409` 重复版本分支）。理由：写错一个不存在的权限码 = 该版本永久 403 而错误被登记"成功"掩盖，属静默失效。
  4. **执行期校验**：`executor._check_permission` 由「只读工具级权限」改为「解析**本次执行将记录的版本**（`get_latest_version`，与 `_resolve_tool_version` 同源）后取 effective_permission」；错误消息展示**生效权限码**（便于运维定位，不泄露其他信息）。语义不变：`auth.user_id is None`（内部/系统执行）仍跳过权限检查（既有行为）。
  5. **端点（additive）**：`POST /api/mcp/tools/{tool_name}/versions` 请求体增可选 `permission_required`；`GET .../versions` 与 marketplace 投影返回该字段（`null` = 继承）。**不新增权限点**（登记仍 `mcp.manage`，执行仍按生效权限码判定）；**零前端改动**（无既有调用方传该字段）。
- **暂缓（不实现，理由显式）**：① Self-Optimization 自动改选（自治行为，需单独裁决）；② Approval Workflow（零流程数据，D-16 ④）；③ 版本级权限的**租户管理员自助配置面**（无前端入口需求载体，本片只开 API 契约）；④ 版本级权限的**审计报表/差异视图**（可观测性需求未提出，先保数据与执行语义正确）。
- **影响面**：`backend/mcp_runtime/models.py`（MCPToolVersion 加列）、`backend/alembic/versions/144004_*.py`（新）、`backend/mcp_runtime/registry.py`（register_version 参数 + UnknownPermissionError + effective_permission + 投影）、`backend/mcp_runtime/executor.py`（_check_permission 生效权限解析）、`backend/routers/mcp.py`（请求体字段 + 400 映射 + 投影）；`backend/tests/test_alembic_migration.py`（144004 对称例）；新测试文件 `backend/tests/test_mcp_version_permission_contract.py`（三层契约 ≥18 例）。
- **状态**：**已封（2026-10-31，本地优先模式收口）** —— 分片落地：#672 本裁决记录（docs-only 独立提交 `310c177`）→ #673 迁移 144004 + `MCPToolVersion.permission_required` 列 + 迁移对称例 → #674 Registry（`register_version` 版本级权限 + `_validate_permission_code` fail closed + `effective_permission` / `resolve_effective_permission`）与 Executor（`_check_permission` 按将记录版本取生效权限）→ #675 端点（请求体字段 + 400 优先捕获 + versions/marketplace 投影）→ #676 契约测试 19 例 + 本地全量门禁矩阵 + local-prod 真实冒烟 + 本收口（实现提交 `c2f881b`，8 files +744/−7）。
  **门禁证据（本地优先模式，push/远程 CI 暂缓转 #648）**：backend full **3216 passed / 0 failed**（15m57s，exit=0；3196 基线 + 19 版本权限契约 + 1 迁移例精确对账）+ strict（CI 同款 `-W error` + 三忽略，未加 `-p no:warnings`）**3216 passed / 0 failed**（16m54s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（**133 表**零漂移——144004 加列非加表；downgrade base/re-upgrade 对称；seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（本片零前端改动）+ 本地全量 Browser E2E **98 passed（4.7m）零失败**（exit 0）。
  **local-prod 真实冒烟（从已提交源码 `c2f881b` 重建，5m32s，api healthy，PG 卷未动）**：启动期自动迁移至 **alembic head = 144004**，`mcp_tool_versions.permission_required` 实测 `is_nullable=YES / character varying`；**Part B（容器内服务层，独立探针工具避免扰动在用版本链）8/8 PASS**——v1 NULL 继承工具级（`mcp.read`）/ v2 版本级覆盖（`mcp.manage`）/ latest 解析生效权限 / 按版本标签解析 v1 / 未知权限码拒绝（`Unknown permission code: 'ghost.permission'`）/ **拒绝后不留版本行**（2→2）/ 空白权限码拒绝 / 重复版本 `ValueError`；**Part A（经 nginx 18080 真实 HTTP，admin@tenant3）8/8 PASS**——`GET versions` 200 且逐版本权限投影 `{1.0.0: null, 2.0.0: mcp.manage}` + `effective_permission=mcp.manage` / marketplace 投影 `permission_required=mcp.read` 而 `effective_permission=mcp.manage`（版本级覆盖可见）/ **登记版本 403 fail closed**（`权限不足: 需要 mcp.manage`——tenant 3 的 biz_admin 实测仅持 `mcp.read`，无 `mcp.manage`）/ 未知权限码请求同样先被 RBAC 拒绝 403 / 跨租户 fail closed / 未登录 401。
  **实现期发现（如实记录）**：① 跨租户读取在「该租户内也无读权限」时返回 **403 而非 404**（权限检查先于存在性检查）——两者同为 fail closed 且不泄露资源存在性，冒烟断言按集合（403/404）而非单值，避免把正确的 fail-closed 语义误判为缺陷；② tenant 3 的 `biz_admin` 当前**不含** `mcp.manage`（59 项权限中 mcp.* 仅 `mcp.read`），故 HTTP 层到不了 400（未知权限码）分支——该分支由服务层 Part B + 契约测试证；如需生产侧自助登记版本，须经 D-12 先例的 RBAC provision 决策另裁（本片未擅自扩权）。
## D-18 — Commander CMD-10 解冻：`reminder.create.request.v1` 接入既有提醒权威（2026-11-02 用户裁决）

- **背景**：006B-R1C 精确冻结的 13 命令中，CMD-10（`reminder.create.request.v1`）被裁定 `AVAILABLE = FALSE` / `EXECUTION_OWNER = NONE` / `FAIL_CLOSED_REASON = REMINDER_CAPABILITY_NOT_AVAILABLE`。冻结理由原文为「canonical 基线**无** reminder/notification 权威（全局检索 `reminder` **零命中**）」，且契约明示「**不得在 006B-R 中创建 reminder 基础设施**」——即当时是**条件性冻结**：契约目的句本身写着「经现有 reminder/notification 权威（**若存在**）请求创建提醒」。
- **复核触发（2026-11-02）**：冻结之后 Phase 38 落地了提醒/里程碑域，故对 CMD-06/07/08/10 四项不可用/部分可用命令做只读复核，验证冻结前提是否仍然成立。
- **复核证据（四项，只读）**：
  1. **CMD-06** `inquiry.candidate.materialize`：全仓检索 `candidate.materialize` 零命中 → **PARTIAL 仍成立**，不改。
  2. **CMD-07** `automated-bid.observe`：全仓无 `automated-bid` 概念 → **UNAVAILABLE 仍成立**，不改。
  3. **CMD-08** `automated-bid.retry`：仅有 dispatch/attempt 重试（`mcp_tools.retry_dispatch`、`external_agent_gateway.retry_task`、`execution_runtime.retry.RetryPolicy`），**不属 automated-bid 域** → **UNAVAILABLE 仍成立**，不改。
  4. **CMD-10** `reminder.create`：**冻结前提已失效**——提醒权威现已完整存在且受治理：
     - 模型 `Reminder`（`backend/models.py:2746`）；
     - 服务 `reminder_service.create_reminder()`（`backend/reminder_service.py:122`，含 `get_milestone` 跨租户守卫 → 404）；
     - API `POST /api/reminders`（`backend/routers/milestones.py:290`），含 `require_legacy_tenant` 租户守卫 + `reminder.write` RBAC 判定 + 审计留痕；
     - 权限点 `reminder.read` / `reminder.write` 已在 `SYSTEM_PERMISSIONS`（`rbac.py:117-118`）且在 `BIZ_ADMIN_PERMISSIONS` 内（`rbac.py:427`）。
- **裁决**（用户 2026-11-02 选「解冻接入」）：
  1. **CMD-10 升为 `AVAILABLE`**，`execution_owner` 指向 reminder 权威（`models.Reminder + reminder_service.py + routers/milestones.py POST /api/reminders`），`required_permissions = {"reminder.write"}`，`side_effect = REQUEST_ONLY`（对齐同族 `external-execution.prepare.v1` / `advisory.reanalyze.v1` 的「经既有权威发起请求」形态），`fail_closed_reason` 置空，`result_authority = "Reminder"`。
  2. **不新建提醒基础设施**（守 006B-R 契约红线）：Commander 侧仍是**应用层编排**——产出可执行计划/引用，**实际创建仍走既有 `POST /api/reminders` 权威**。编排器对 AVAILABLE 命令的既有语义即「executable plan/reference (not execution)」，本裁决不越界引入执行器。
  3. **同步冻结断言**：`test_bid_commander.py` 中 `test_I_cmd10_is_unavailable` 等针对 CMD-10 可用性的冻结断言**显式改写**为可用态断言，并补权限闸契约（缺 `reminder.write` → `PERMISSION_GAP` 且不可执行）。**禁止静默绕过冻结断言**。
  4. **范围约束（如实记录）**：提醒为**里程碑绑定**——`create_reminder` 强制 `milestone_id` 且做跨租户守卫。故 CMD-10 仅在里程碑上下文中可用，**不是任意提醒**。
  5. `COMMAND_IDS` 恒为 13、顺序不变、无新增/重命名命令（`test_A` 断言不受影响）；`AVAILABLE_COMMANDS` / `UNAVAILABLE_COMMANDS` 由定义动态推导，CMD-10 自动移出 UNAVAILABLE。
