# Changelog

All notable changes to Bid Platform are recorded here. Versions follow Semantic
Versioning; release tags use the matching `vMAJOR.MINOR.PATCH` form.

## [Unreleased]

### Security

- Human Gate 审批权限点补齐（`8fa84e6`）：`routers/agent_execution.py` 的
  单条/批量 approve/reject **四个端点此前无任何 RBAC 权限判定**——任意已登录用户
  （含 member）即可 bypass 人工门禁。新增权限点 `agent.review`
  （`SYSTEM_PERMISSIONS` + `BIZ_ADMIN_PERMISSIONS` 双注册，单点覆盖 approve+reject，
  AI 不得自行通过），并新增 `_enforce_review_permission`：真实 RBAC 优先、已绑定
  TenantUser 无权限 **fail closed 403**、未绑定纯 legacy 会话回退 `admin`/`manager`
  白名单。新增契约测试 13 项（401/403/200 三态）。
- Human Gate fail-closed 顺序加固（`bc3d81e`）：单条端点原为「先查存在性 404 再查
  权限 403」，与批处理（权限先行）语义不一致，且未授权用户可用 404/403 之差探测
  同租户执行 id 的存在性。现权限判定**上移至存在性查询之前**，四端点统一 fail closed；
  新增 2 项顺序契约（无权限+不存在 → 403 而非 404；有权+不存在 → 仍 404）。

### Added

- 租户级持久补授（`92f8bbe`，2026-11-02 用户裁决）：tenant 3 的 biz_admin 需自助
  登记 MCP 工具版本（`mcp.manage`），但**不全局放开**——`BIZ_ADMIN_PERMISSIONS`
  是全局集合，加进去会影响所有租户并推翻 C-5.1「治理写不随业务管理员自动授予」的
  裁定。新增 `provision_tenant_business_admin(..., extra_permissions=...)` 与
  环境变量 `BID_LOCAL_PROVISION_BIZ_ADMIN_EXTRA_PERMISSIONS`（逗号分隔），随既有
  双 env 门控在启动期 provision **重放**，故能扛卷重建（手工授权则不随重建存活）。
  安全护栏：编码须已存在、`SYSTEM_ONLY_PERMISSIONS` 永不下放、被拒编码回传
  `rejected`。新增契约测试 7 项。
- Commander CMD-10 解冻（`4168965`，D-18）：006B-R1C 冻结时 CMD-10
  （`reminder.create.request.v1`）的理由是「全局检索 `reminder` 零命中」，但 Phase 38
  后提醒权威已完整存在且受治理（模型/服务/API/权限点齐全），且契约目的句本身即条件式
  「**若存在**」→ 前提失效，升为 `AVAILABLE`、`required_permissions={reminder.write}`、
  `side_effect=REQUEST_ONLY`。**守 006B-R 红线**：Commander 侧仍是应用层编排
  （plan/reference），实际创建走既有 `POST /api/reminders`，不自建基础设施。同步改写了
  后端与前端的冻结断言；前端新增断言：CMD-10 解冻后仍 display-only
  （`interactive` 仅授予 advisory+AVAILABLE）。

### Fixed

- 结构化日志可观测性（`558c4c2`）：`biz_admin provisioned` 日志的 `role_id`/
  `tenant_id`/`granted`/`rejected` 因不在 `structured_logging.SAFE_EXTRA_FIELDS`
  白名单内被**静默丢弃**（提交信息曾据此误称「rejected 入日志告警」）。现仅增补具名
  字段 `role_id`/`tenant_id`/`rejected`（**不放宽为序列化任意 extra**，防凭据/PII
  外泄），`rejected` 传逗号拼接字符串；新增 2 项测试（具名字段必须落盘 + 任意/敏感
  extra 仍不得外泄）。运行时已验证字段真实落盘。
- 陈旧记录订正：`PROJECT_STATUS.md` 中「WEAK ROUTER SECURITY DEBT …
  V1.2.0 RC 前发布阻塞」实为 006B-R 期记录，已由 #299（projects.py 租户授权）与
  #300（scorestrategy.py 完整授权链）修复；复核证据为 `scorestrategy.py` 23/23 端点
  均走 `_authorize()`。已加订正说明，**不得再作为发布阻塞引用**。

### Removed

- 孤儿死代码 `frontend/src/components/ProviderStatusBadge.jsx`（112 行，`82a93dc`）：
  import 未安装的 `@arco-design/web-react`、全仓零代码引用、因无人引用而不进构建
  （故 build 常年通过）。复核订正：原记「孤儿 7 文件」为陈旧数据，实测残留 `.jsx`
  16 个中入口与 8 个 pages 及 5 个被引组件均在用，**真孤儿仅此 1 个**。
  删除后 vitest 35 files / 420 passed 与删除前一致（删除带走 0 个测试）。

## [1.4.0] - 2026-11-01

> **WAVE2 seal** — `v1.2.1..HEAD` 共 114 提交，覆盖 Phases 38–64 与 Wave2 C-5.1–C-5.8
> （D-09–D-17，8 个分片）。数据库全部为 additive 迁移：新增 4 表
> （`mcp_tool_versions` / `mcp_tool_dependencies` / `ai_tenant_budgets` /
> `context_cache`）、6 个迁移（143001 / 143002 / 144001–144004），业务表数 129 → 133；
> 无删列、无破坏性契约变更。封印依据：`docs/wave2/V140-SEAL-DECISION-PACKAGE.md`。

### Governance

- Phase 31 — V1.2 Product Planning & Gap Discovery (READ-ONLY) complete and FROZEN.
  Capability matrix + P0/P1/P2/P3 priorities + Phase 32–40 proposal recorded in
  `docs/phase-31-v1.2-product-gap-discovery.md`. Roadmap decisions A1–A4 / P1–P4 approved.
- Phase 32 — Canonical Business Domain Convergence started (READ-ONLY inventory +
  Entity Mapping Matrix first; Legacy = read compatibility, Canonical = single future
  write authority; NO dual-write / NO guessed mapping / NO ID-equality inference.

### Added

- Wave2 C-5.1（D-09 授权）— **MCP Tool Ecosystem：孤儿 router repair-and-mount + 工具版本化 + marketplace + 执行审计**。背景：`backend/routers/mcp.py` 是孤儿 router（C-1 起从未挂载、全仓零 HTTP 覆盖），且其 `get_auth_context()` 无排序取首个 `LegacyUserMembership` 推导租户 + `next(get_db())` 独立会话 + `MCPAuthContext.user_id` 直传 legacy `User.id`（身份体系最高风险：`permissions_of_user` 按 TenantUser 主键查询时的数字碰撞越权/误拒）；executor 另潜伏 `self._auth._authorize()`——调用 dataclass 上不存在的方法（因从未挂载而未执行）。D-09 裁决 **repair-and-mount**（不删除：保留 C-1 MCP HTTP 面与 C-5 端点宿主；不裸挂：不把歧义推导暴露成 HTTP 面）。实现：① 租户上下文改 canonical `require_legacy_tenant`（显式 `X-Tenant-ID` + 活跃成员校验，fail closed：多成员无头 403 / 非成员 404 / 成员 200 / 单一无头 200）；② 身份经身份桥 `resolve_principal` 解析 TenantUser principal，`MCPAuthContext.user_id` 恒为 TenantUser 主键，未绑定 → 403；③ executor `_authorize` 修为等价显式 tenant_id 校验；④ 版本化：新表 `mcp_tool_versions`（迁移 **143001**，存量工具回填 `1.0.0` 基线，NOT EXISTS 守卫幂等），工具身份留 `mcp_tools`、定义变更产新不可变版本行（重复 → 409），`deprecated` 仅从 latest 解析排除 + marketplace 打标；`mcp_executions` 加列 `tool_version`/`token_count`/`success`（nullable additive，取代 C5 计划中自相矛盾的并行 `mcp_execution_audit` 表——D-09 裁决，`token_count` 仅在工具显式上报时记录，不虚构用量）；⑤ 新端点：`GET /api/mcp/marketplace`、`GET/POST /api/mcp/tools/{tool_name}/versions`、`POST .../versions/{version}/deprecate`、`GET /api/mcp/tools/{tool_name}/audit`（新→旧，仅坐标/统计 9 键，不含 result/error 正文，limit 钳制 1–200）；⑥ RBAC 新增 `mcp.read`（发现/审计/调用）与 `mcp.manage`（版本定义写）两个独立权限点（最小授权、职责分离；platform_admin 不自动获得租户 mcp 权限）；⑦ 写操作经 Phase 48 `audit_ops` 留痕（detail 只记坐标/统计）；⑧ execute 端点原裸 `params: dict` 隐式绑定修为显式 Pydantic 请求体（FastAPI 0.141 实测裸 dict → body，契约模糊；该端点零调用方，无破坏面）。测试：`backend/tests/test_mcp_http_contract.py` **16 例**（租户 4 态 + 未绑定 403 + RBAC 双权限点分离 + 版本化 409/404/弃用语义 + marketplace 租户隔离含 disabled 打标 + execute 端到端含幂等 `from_cache` 重放/版本记录 2.0.0/未知工具 404/缺权 403/参数失败落库 `error_code` + audit 9 键形状 + 租户域隔离）；`test_alembic_migration.py` 增 143001 upgrade/downgrade 用例（含存量回填断言；业务表数 129 → 130）。
- Wave2 C-5.2（D-10 授权）— **MCP Tool Dependency Graph：工具级持久化依赖图 + 循环预防 + 执行时传递闭包可用性门禁 + 拓扑排序计划面**。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1（MCP Tool Ecosystem）已封，C5 计划 §3.2「Tool Dependency Graph」为 C-5 下一分片（Tools can declare dependencies on other tools / Enforce dependency ordering during execution / Prevent circular dependencies / Enable tool composition）。勘察确认 MCP 域无任何工具级持久化依赖概念（`agent_planner` 步骤级 depends_on、`workflow_runtime` 节点绑定均为其他域既有实现，不冲突）。D-10 裁决五项 scope 边界：① 新表 `mcp_tool_dependencies`（迁移 **143002**，`(tenant_id, mcp_tool_id, depends_on_tool_id)` 双 FK 指向 `mcp_tools.id` + tenant 隔离，`UNIQUE(tenant_id, mcp_tool_id, depends_on_tool_id)` 防重复声明，镜像 143001 幂等范式——has_table 守卫 + 对称 downgrade；业务表数 130 → 131）；② 声明校验 fail closed（Registry 服务层：两端工具必须同租户已登记否则 404、禁自依赖、禁环——以「depends_on 的依赖闭包是否含 tool」做全图环检测）；③ Executor transitive closure 可用性门禁（fail closed：执行前计算被调工具依赖闭包，任一闭包内工具未登记/已禁用 → 拒绝执行，失败记录落 `mcp_executions`，error_code = `ToolDependencyError` 与参数校验失败可区分；门禁置于幂等检查之后——已成功执行的重放不受依赖状态变化影响、工具定义解析之后、参数校验之前——结构性前置；闭包遍历带 visited 集合防环死循环，纵深防御）；④ 拓扑排序计划面（`GET /api/mcp/graph/topological`，依赖在前、tool_name 字典序保确定性，环存在时 409——纯计划视图不触发执行）；⑤ Composition 多工具编排执行**留待后续分片**（防范围蔓延，授权时另行记录）。实现面：`mcp_runtime/models.py`（MCPToolDependency）、`registry.py`（依赖图服务八方法：add/remove/list/closure/check_available/topological_order + 内部 `_closure_ids`/`_tool_row`）、`executor.py`（3.5 步门禁 + `_log_failed_execution` 增 `error_cls` 参数区分 error_code）、`tools.py`（ToolDependencyError）、`routers/mcp.py`（五端点：dependencies GET/POST/DELETE + closure + topological；RBAC **复用** C-5.1 的 `mcp.read`/`mcp.manage` 不新增权限点；写操作经 Phase 48 audit_ops 留痕）。测试：`backend/tests/test_mcp_tool_dependency_contract.py` **20 例**（声明 4 态成功/自依赖 409/重复 409/环 409 + 未知工具/未知依赖目标 404 + mcp.manage 缺权 403 + 移除成功/不存在 404/缺权 403 + 跨租户 404 不泄露 + mcp.read 缺权 403 + 菱形图拓扑序确定性 + 空图 + executor 门禁五景：依赖禁用拒绝并落库 error_code=ToolDependencyError/恢复后可执行/传递闭包禁用远端也被拦/幂等重放优先于门禁 from_cache/无依赖工具零影响 + 纵深防御：绕过声明校验直接落环边 → topological_order ValueError 且闭包遍历终止）；`test_alembic_migration.py` 增 143002 upgrade/downgrade 用例（含 UNIQUE/索引/零回填断言；业务表数 130 → 131）。本地门禁实测：backend full 回归 **3015 passed / 0 failed**（RC=0，2994 基线 + 20 依赖契约 + 1 迁移例精确对账）+ strict 模式（-W error + CI 三条既有忽略）**3015 passed / 0 failed**（RC=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（131 表 schema/ORM 零漂移 + downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed** / vite build exit 0 + 本地全量 Browser E2E **98 passed（3.7m）零失败**。
- Wave2 C-5.3（D-11 授权）— **MCP Tool Composition Execution：多工具编排执行**。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1（`3af0db1`）/C-5.2（`ecab438`）已封，C5 计划 §3.2 预留项「Enable tool composition」经 D-11 裁决（六项 scope 边界，docs/authorization-decisions-v1.2.md）落地。实现面：新模块 `backend/mcp_runtime/composition.py`（CompositionExecutor + 类型化异常：结构/静态参数 400、步骤工具未登记或无 executable 定义 404、顺序违例/execution_id 复用形态冲突 409）；`routers/mcp.py` 两端点（`POST /api/mcp/compositions/execute` + `GET /api/mcp/compositions/{execution_id}`，RBAC 均 `mcp.read`——per-tool 权限在 executor 内强制执行，写操作经 Phase 48 audit_ops 留痕）；`executor.py` 增公共 `resolve_tool_definition` 包装（禁跨模块摸私有）；`__init__.py` 导出。契约（fail closed）：① 显式步骤列表经 `ToolExecutor.execute_tool` 全门禁链顺序执行（per-tool 权限 → 幂等 → 定义解析 → 依赖可用性门禁 → 参数校验 → 版本落库 → 审计），**不新建执行路径**、不引入写能力；② 顺序须为声明依赖图的线性扩展（直接边校验即完备判定：违例 ⟺ 存在边 u→v 且 pos(u)<pos(v)；违则 409 零执行；不自动补跑未列入依赖）；③ `$ref` 结果传递（`{"$ref": "<tool>.<点分路径>"}` 指向先前步骤**结果载荷**，dict 键 + 列表下标段；不可解析 → 该步失败并中止）；④ 首败中止 + per-step execution_id 确定性派生（`{comp_id}:{i}:{tool_name}`）幂等重放（全缓存零新行；已有失败步骤的编排重放只返回缓存失败摘要——终态不复活；中断态重放返回缓存部分结局，重试须新 execution_id；同 id 复用形态不同 → 409）；⑤ **不建新表**（per-step `mcp_executions` 行为 canonical 审计，延续 D-09「禁并行审计表」裁决；composition 经 `comp-<uuid>:` 执行 id 前缀关联，read-back 按前缀重构步骤坐标、不返回 result body）。附带修复：`GetProjectContextTool.execute` 移除从未使用的残留 import（`from business_ai_context import get_project_context`——符号不存在，ImportError 使该工具自 C-1 起不可执行；Phase C-1 起即返回占位结果）。测试：`backend/tests/test_mcp_composition_contract.py` **22 例**（两步 $ref roundtrip + 确定性 per-step id + 单步退化 + 空步骤 400 + 重复工具 400 + 未知工具 404 + 静态参数预校验 400 零执行 + required 松弛由 executor 权威校验 + 顺序违例 409 零执行/依赖在前放行 + 首步/中段 $ref 不可解析中止且后续零执行 + 无 executable 定义 400 零执行 + per-tool 权限缺失中止 + 依赖禁用步骤失败落库 ToolDependencyError + 幂等重放零新行 + 失败终态不复活 + 复用形态冲突 409 + 中断态部分重放 + 回放坐标禁 body + 未知/跨租户 404 + 跨租户步骤工具 404 + mcp.read 缺权 403）。本地门禁实测：backend full 回归 **3037 passed / 0 failed**（RC=0，3015 基线 + 22 新增精确对账，收集计数佐证）+ strict 模式（CI 同款 `-W error` + 三条既有忽略）**3037 passed / 0 failed**（804.58s）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（131 表 schema/ORM 零漂移 + downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed** / vite build exit 0 + 本地全量 Browser E2E **98 passed（3.5m）零失败**。C5 计划 §3.2/§11 同步修正注与端点清单。
- Wave2 C-5.4（D-12 授权，分片提交一~五：scope ①-⑧ 全部落地并已封）— **Tenant Token Budget：租户月度 Token 预算子系统**（配置 + 日历月窗口用量派生 + fail closed 检查服务 + Gateway 执行前预算闸 + HTTP 治理面端点与 RBAC + 三层契约测试 + 本地全量门禁/local-prod 冒烟收口）。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1/2/3 已封，C5 计划 §3.3「AI Gateway Runtime Enhancement」剩余域勘察确认 Token Budget 为零实现（全仓无预算持久化概念）。D-12 裁决八项 scope（docs/authorization-decisions-v1.2.md）：① 新表 `ai_tenant_budgets`（迁移 **144001**，`(id, tenant_id UNIQUE FK→tenants.id, monthly_token_limit nullable, enabled, created_at, updated_at)`；`monthly_token_limit` nullable = 无限制、`enabled` = 显式停用开关；业务表数 131 → 132；幂等范式镜像 143002——has_table 守卫 + 索引存在性检查 + 对称 downgrade）；② 同迁移修复 Phase B 存量缺陷：`ai_executions` 补列 `total_tokens`（nullable Integer + `WHERE total_tokens IS NULL` 幂等回填 input+output；实证 `models.AIExecution` 无该列而 `ai_infra/services.py` L115 赋值静默丢失、L209 `func.sum` 必抛 AttributeError → `GET /api/ai/executions` 恒 500 且零测试覆盖，补列后两处自然修复）；③ 新服务 `backend/ai_infra/budget.py`：`TenantBudgetService`（get_budget / upsert_budget / window_usage / status / check）+ `month_window`（日历月、本地时间基准、`now` 可注入）+ 类型化异常 `BudgetError`/`BudgetInputError`/`BudgetExceededError`/`BudgetCheckError`（稳定 error_code）。**三分强制语义**（向后兼容）：未配置行 / `enabled=False` / `enabled=True 且 limit=None` → 不强制；`enabled=True 且 limit 非空` → `used + estimate >= limit` 阻断（estimate 缺省 0 退化为 D-12 基准式 `used >= limit`，Gateway 传 `request.max_tokens`）。**用量口径**：全状态 sum(total_tokens)（保守——pending/error 也可能已耗 provider 额度）+ 日历月窗口（ISO 字符串闭开区间比较，与 Phase 62 `_deadline_date` 同本地时间基准）。**fail closed**：`check()` 除 `BudgetExceededError` 外一律包装 `BudgetCheckError` 阻断（DB 故障不静默放行）；输入校验（limit 正整数/None、enabled 严格 bool、estimate 非负 int、tenant_id 归一）抛 `BudgetInputError` 直抛不包装。digit 字符串租户标识（Gateway ExecutionContext 形态）归一为 int；非数字标识不匹配预算行 → 不强制。`ai_infra/__init__.py` 导出预算面；模块禁导入 gateway（防环，依赖方向 budget ← gateway）。④ `gateway.execute` 预算闸：幂等早返回 / start_execution 之后、provider 之前；仅 db 模式强制（db=None 无预算存储 → 跳过而非伪造）；阻断与检查自身异常均经既有 `except → fail_execution` 落库（error_code = `BudgetExceededError` / `BudgetCheckError`，镜像 D-10/D-11 门禁失败落库范式）；幂等重放不受预算状态变化影响。**随闸修复 Phase B 存量缺陷族第三/四例**（与 ② 同源——services.py 按不存在的 ExecutionContext 形态编写、db 路径零调用方零测试）：`start_execution` 引用幽灵字段 `context.model_id` / `context.provider_id` / `context.idempotency_key`（`AIExecutionContext` 无此三字段）→ db 模式 `execute()` 自 Phase B 起必抛 AttributeError，且幂等「error 重试」分支对同 `request_id` 再插行必撞 UNIQUE。修复：路由决策前置，model/provider 坐标由 Gateway 显式传入 start_execution（执行记录自始准确；行为增量——路由失败不再落执行行，路由错误属执行前配置失败；幂等检查仍先于路由）、`idempotency_key` getattr 容缺、error 行改 `retry_execution` 同行复位（latest-attempt-wins 保审计行与唯一约束；started_at/created_at 刷为重试时刻防跨月重试把 token 记进已关闭窗口）。测试：`test_alembic_migration.py` 表数 132 + 144001 对称用例（含 40+80→120 回填实证）**17 passed**；budget 冒烟（三分语义/upsert 幂等/estimate 边界 1999 过 2000 阻断/跨月窗口隔离/fail-closed 包装）全过；gateway 闸冒烟 7 景（db=None 不强制 / 未配置放行且坐标准确 / 超限阻断落库 error_code / estimate 边界 / 幂等重放不受预算影响 / error 同行重试 / pending 重放 GatewayError）全过；既有 `tests/ai_infra/` **81 passed** 无回归。**分片三（scope ⑤⑥，1929cce）**：`GET/PUT /api/ai/budget` canonical 端点（租户经 `require_legacy_tenant`、身份经 `resolve_principal` 解析 TenantUser principal、两点均需 `ai.budget.manage`——治理面最小暴露 GET/PUT 同权；PUT 经 Phase 48 audit_ops 留痕，entity_type=`ai_tenant_budget`，detail 只记 limit/enabled 坐标；请求体全量显式契约禁半条状态；非法限额 400 `budget_invalid_input`；无 reset 端点——reset=删执行历史=毁审计+第二权威）；RBAC 新增 `ai.budget.manage`（SYSTEM + BIZ_ADMIN；platform_admin 不自动获得租户预算权限，同 analysis.confirm 范式）+ 附带修复 `mcp.read` 补入 BIZ_ADMIN（D-12 ⑥：C-5.1 起运行态缺口——biz_admin 调 `/api/mcp/compositions` 403，入集后启动期 provision 自动授予，根治手动授权不随新卷重建）；冒烟实证租户四态 + 跨租户隔离 + roundtrip + 400/422 + 用量窗口过滤。**分片四（scope ⑦）**：契约测试 `backend/tests/test_ai_budget_contract.py` **36 例**（服务层 16 例：日历月窗口跨年/date 入参/注入 now + upsert 校验与幂等 + 三分强制语义 + 全状态聚合与跨月/跨租户隔离 + `used+estimate>=limit` 边界与 remaining 钳零 + fail closed 包装（`__cause__` 不吞）与输入违例直抛不包装；Gateway 闸 8 例：db=None 跳过而非伪造 + 未配置放行且token 回写/坐标准确 + 超限阻断落库 `error_code=BudgetExceededError`（provider 未调用、记账不变）+ estimate 边界 1000 阻断/999 放行 + 幂等重放不受预算状态变化影响（缓存分支读 `existing.model_id`）+ error 行同 request_id 同行重试（UNIQUE 不冲突、latest-attempt-wins）+ pending 重放 GatewayError+ fail-closed 落库 `BudgetCheckError`；HTTP 面 12 例：租户四态 403/404/403/200 + `ai.budget.manage` GET/PUT 同权 403 + PUT→GET roundtrip 幂等一行 + 非法限额 400 + 缺键/非法类型 422 + pydantic lax 强转文档化（服务层 isinstance 严格校验为 defense in depth）+ 审计留痕（action=upsert、principal=TenantUser 主键、entity_id=预算行、detail 坐标）+ 跨租户隔离（404 + 视图独立）+ 当月用量聚合（种子按 `datetime.now()` 派生防日期漂移））。实测：本契约 **36 passed**（exit=0）；回归 `tests/ai_infra/` + `test_mcp_http_contract.py` + `test_alembic_migration.py` 合计 **114 passed / 0 failed**（收集计数 114 精确对账，exit=0）。计划面修正：`docs/wave2/C5-ARCHITECTURE-PLAN.md` §3.3/§6/§10/§11 同步（删 reset 端点、canonical 租户契约、新表与存量列条目）。**分片五（scope ⑧，本地优先模式收口）**：本地全量门禁矩阵实测——backend full 回归 **3074 passed / 0 failed**（exit=0；3037 基线 + 36 契约 + 1 迁移例 `test_c54_ai_tenant_budgets_upgrade_downgrade` 精确对账，点阵计数 3074 与收集计数三方一致）+ strict 模式（CI 同款 `-W error` + 三条既有忽略）**3074 passed**（954.30s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（132 表 schema/ORM 零漂移——131+1 `ai_tenant_budgets`，144001 upgrade/downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（零 `/api/ai/budget` 前端调用方，不受影响）+ 本地全量 Browser E2E **98 passed（5.6m）零失败**。local-prod 真实冒烟（从已提交源码 `2786370` 重建 api 镜像，PG 卷未动、启动期自动迁移 144001）：**biz_admin `mcp.read`/`ai.budget.manage` 根治实证**——预撤角色既有 `mcp.read`（模拟新卷状态，57→56 项）后容器重启，启动期 `provision_tenant_business_admin` 自动补授两项（56→58 项，日志 `startup.biz_admin_provisioned`）；经 nginx 18080 以 admin（tenant 3 biz_admin，Bearer token）实测 10 项全绿：ready 200 / login 200 / **mcp tools 200**（2 个已登记工具可见，mcp.read 根治）/ budget GET 未配置 → PUT 配置（1,000,000/enabled）→ GET 强制态（used=0、remaining=1,000,000、window=2026-10）/ 非法限额 400 `budget_invalid_input` / 非成员租户头 404 / 无头多成员 403 fail closed / 成员但未绑定身份主体 403 fail closed。远程 CI 核验按用户裁决（本地优先模式）暂缓，转任务 #648 待账单解除补跑。
- Wave2 C-5.5（D-13 授权，分片提交一~五：scope ①-⑧ 全部落地并已封）— **Multi-Provider Routing：多 Provider 有序候选链 + 有界 failover + 回退轨迹持久化 + 只读路由拓扑**。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1/2/3/4 已封，C5 计划 §3.3「AI Gateway Runtime Enhancement」剩余未实施域勘察确认 Multi-Provider Routing 为零实现——三项 diverged 实证：① `packages/config/routing.json` 已按 capability 声明 `primary`+`fallback[]` 有序链，但 `ai_infra/router.py` ModelRouter 是纯静态表（task_type → 单一 (provider, model)，`strategy="static"`），链语义零实现；② `GET /api/ai/providers` 每次新建 `build_default_registry()`，与 `_GATEWAY` 进程级单例 diverged（端点所见非网关所用）；③ `ProviderError` 无 retryable 分类，全仓 failover 概念零实现。D-13 裁决八项 scope（docs/authorization-decisions-v1.2.md）：① `backend/ai_infra/routing_profile.py`（新）：`RoutingProfile` 按 ai_infra task_type 命名空间声明有序候选链（primary 在前），构造期结构校验 fail-closed（空键/空链/非二元组/空元素/链内重复 → `RoutingProfileError`，error_code=`routing_profile_error`）；`chains` MappingProxyType 只读；与注册表一致性由运行期决策剔除（配置层与运行期分离，实现期显式修正）；② `ProviderError` 显式 `retryable: bool = False` 分类（位置参数构造向后兼容，4 个骨架 provider 零改）——回退判定唯一依据，禁按消息猜测；③ `AIGateway.execute()` 单次决策改有界 attempt 循环：`ModelRouter.candidates()` 产出有序有效候选（链模式逐个剔除未注册/停用/能力不匹配候选，全无效 RoutingError fail-closed；无链 task_type 维持静态单目标，Phase 4 错误消息逐字保持）；retryable `ProviderError` 或 provider 实例缺失 → 记 trail 后推进下一候选；非 retryable（含非 ProviderError 异常）→ fail fast 原错上抛；全链耗尽 → 末位异常上抛；**禁双计**（记账仅最终成功 attempt）；**预算闸循环前一次**（首 attempt、start_execution 后——每请求一次，禁每 attempt 重复检查防链长放大预算消耗假象）；幂等重放语义不变（success 早返回先于一切路由/尝试）；④ 持久化 trail：迁移 **144002** 给 `ai_executions` additive 补列 `failover_trail`（Text nullable；**加列非加表——业务表数 132 不变**；无回填，既有行天然 NULL；inspect 守卫幂等 + batch 模式对称 downgrade）；trail = 被回退的失败/跳过尝试列表（条目 `{provider_id, model_id, outcome, error_code}`，outcome ∈ provider_missing/retryable_error/fatal_error；**写过保即写**——发生过回退即写，单 attempt 无回退 → 响应 metadata 无键、DB 列 NULL，零行为变化）；db 模式经 `complete_execution(failover_trail=...)` 以 JSON（sort_keys、ensure_ascii=False）落库，与响应 `metadata["failover_attempts"]` 同源；候选切换经既有 `retry_execution` 同行复位（latest-attempt-wins 保 UNIQUE 审计行）；⑤ 端点：新增 `GET /api/ai/routing`（无鉴权只读拓扑：supported_task_types / static_routes 原样 / 每 task_type strategy + 有效候选序列；全无效链以 `strategy="unavailable"`+error 如实呈现，fail-closed 可观测）；**修正** `GET /api/ai/providers` 返 `_GATEWAY` 单例真实注册表（消除 diverged）；`ModelRouter.static_routes` 只读视图；⑥ 暂缓五项（D-13 ⑥，不虚构接通）：负载均衡（同输入须同路由才可复盘，与审计可复现性冲突）/ 成本自动排序（执行前 token 估计不可靠）/ 每租户配置表 + `POST /api/ai/routing/config`（运行期变更配置=第二权威，routing.json 是 git 锚定事实来源）/ degraded 自动降级 simulated（=静默伪造结果，违背 D-03）/ 真实生产调用迁入 gateway（TASK-002+，生产仍走 legacy `llm.py`）。测试：**分片四契约测试 `backend/tests/test_ai_routing_contract.py` 54 例**（路由层 28 例：profile 结构校验六态 + 链保序/剔除语义/全无效 RoutingError/静态逐字向后兼容/route()=candidates()[0]/supported_task_types 并集/static_routes 只读；Gateway 层 21 例：retryable 回退成功+trail+禁双计/非 retryable 与普通异常 fail fast/实例缺失推进与末位 GatewayError/全链耗尽末位原错/单 attempt 无 trail/预算闸每请求一次〔check 恰 1 次实证〕/超限先行阻断〔provider 零调用〕/幂等 cached 早返回/error 行同行重试坐标 m1→m2 切换/db trail JSON 落库与单 attempt NULL/路由失败不落执行行；HTTP 层 5 例：/routing 无鉴权 200 结构/链注入 fallback_chain 拓扑/unavailable fail-closed 可观测/providers 单例一致且无凭证/与 /health 的 supported_task_types 一致）；迁移对称例 `test_c55_ai_executions_failover_trail_upgrade_downgrade`（列存在性/表数 132 不变/存量 NULL/新写读回/降级）。**分片五（scope ⑧，本地优先模式收口）**：本地全量门禁矩阵实测——backend full 回归 **3129 passed / 0 failed**（exit=0，15m3s；3074 基线 + 1 迁移例 + 54 契约例精确对账）+ strict 模式（CI 同款 `-W error` + 三条既有忽略）**3129 passed**（14m44s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（132 表 schema/ORM 零漂移——144002 加列非加表；downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed** / vite build exit 0（前端零 `/api/ai/routing` 调用方，不受影响）+ 本地全量 Browser E2E **98 passed（3.7m）零失败**。local-prod 真实冒烟（从已提交源码 `0cc0e12` 重建 api 镜像 2m53s，PG 卷未动、启动期自动迁移 144001→144002）：api 容器内以已提交源码实证 failover 全链语义 **19/19 PASS**（retryable 回退 p1→p2 + trail 单条目 + 禁双计/非 retryable fail fast 零 fallback 尝试/实例缺失推进 provider_missing/全链耗尽末位原错 m2/全无效链 RoutingError fail-closed/静态单 attempt 无 trail/routing 拓扑/providers 单例一致）；经 nginx 18080 HTTP 面 `/api/ai/routing` 200 静态拓扑 + `/api/ai/providers` 单例无凭证 + `/api/ai/health` supported_task_types 一致全绿。计划面修正：`docs/wave2/C5-ARCHITECTURE-PLAN.md` §3.3「Multi-Provider Routing」D-13 修正注（五项暂缓 + 「No schema change」表述修正为 144002 加列）+ §6 D-13 修正注（fallback 落地形态 + POST /routing/config 暂缓 + LB/成本排序暂缓）。远程 CI 核验按用户裁决（本地优先模式）暂缓，转任务 #648 待账单解除补跑。
- Wave2 C-5.6（D-14 授权，分片提交一~四：六项 scope 落地 + Ranking 暂缓，已封）— **Context Intelligence 补完：孤儿 router repair-and-mount + context_cache 新表 + 读时过滤缓存服务 + 快照版本链 + 三端点 + RBAC**。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1/2/3/4/5 已封，C5 计划 §3.4 剩余域勘察确认（四项证据）：① `context_intelligence/`（Phase C-3）六模块齐备但 `api.py` 四端点**从未挂载 main.py**（零 HTTP 覆盖、零前端调用方），且四端点均为 `LegacyUserMembership.filter(user_id==...).first()` 无排序租户推导（D-06 同型：多成员用户取到任意租户）；② 模型未接主 metadata 链（`AgentContextSnapshot` 仅 `pg_smoke.py` 显式 import 收载）；③ Cache/Versioning/Ranking 三子能力零实现。D-14 裁决六项 scope + Ranking 暂缓（docs/authorization-decisions-v1.2.md）：① **孤儿 router repair-and-mount**（镜像 D-09/C-5.1 先例，不删除不裸挂）：删四端点歧义推导，改 canonical `require_legacy_tenant`（显式 X-Tenant-ID + 活跃成员校验 fail closed），挂载入 main.py `PROTECTED`；顺带修复 Phase C-3 遗留断裂（`snapshot.py _get_model()` 绝对导入 ImportError → `/snapshots` 端点恒 500，孤儿从未执行故未暴露）；Human Gate 语义（`is_ai_generated`/`requires_human_review`）原样保留；② 新表 `context_cache`（迁移 **144003**，**加表：业务表数 132 → 133**；`(id, tenant_id FK, project_id FK, context_hash String(40), cached_data JSON, created_at, expires_at)` + `UNIQUE(tenant_id, project_id, context_hash)` + 租户/项目/过期三索引；has_table 守卫幂等 + 对称 downgrade；无存量回填）；③ Cache 服务 `backend/context_intelligence/cache.py`（`get`/`get_latest`/`put`/`invalidate_project`；**tenant 构造注入强制**禁调用方传租户参数；`now`/`ttl_seconds` 可注入；**TTL 默认 3600s**；**过期 = 读时过滤不 purge**——到期即不存在、行仍在库，清理走显式 invalidate 或后续单独授权）；④ Snapshot Versioning additive（同迁移给 `agent_context_snapshots` 加 `version`/`previous_hash` 两 nullable 列，存量行 NULL 向前兼容；新入口 `create_versioned_snapshot`（同 execution 多版本，`snapshot_id=sha1(tenant:exec:vN)` 与存量入口不碰撞）+ `get_version_chain`（version asc 投影；`previous_hash` 与父版本 `context_hash` **完整 40 位量纲对齐**，返回体完整哈希 + `context_hash_short` display 键）；**存量 `create_snapshot` 同 execution 幂等拒绝语义不改**）；⑤ 三新端点（`GET /api/context/cache/{project_id}` **诚实空态**：无缓存/已过期一律 `hit=false` + 200 禁伪造命中；`POST /api/context/cache/invalidate` 写端点需 RBAC `context.cache.manage`，身份经身份桥解析 TenantUser principal（禁直传 legacy User.id，未绑定 403 fail closed）；`GET /api/context/history/{execution_id}` 版本链只读投影，空链 count=0 非 404）；⑥ **Ranking 暂缓**（不实现，理由显式）：计划 §3.4/§7 五步排名算法要求的客观信号源（用户反馈/历史采纳/人工评分）全仓为零，无信号源排名 = 虚构智能（承 D-03 约束 ①），数据基础就绪后再裁。测试：**契约测试 `backend/tests/test_context_intelligence_contract.py` 32 例**（服务层 10 例：诚实空态/put upsert 同键刷新/默认 TTL 3600/过期读时过滤不 purge/get_latest 过期回退次新/跨租户读写双向隔离/invalidate 计数语义/租户绑定会话 ORM 删除回归锁；versioning 7 例：首版本 previous_hash NULL/链对齐完整量纲/snapshot_id 不碰撞/存量幂等拒绝保持/链投影字段/空链/租户 scoped；HTTP 面 15 例：七端点 openapi 挂载静态锁（FastAPI `_IncludedRouter` 惰性挂载，禁扫 app.routes 假阴性）/多成员无头 403/非成员 404/cache 诚实空态与 hit=true 投影/过期经 HTTP 仍 miss/`context.cache.manage` 未授权 403 零删除/未绑定主体 403 fail closed/授权后 200+计数+行真删/非成员头 404/跨租户隔离/history 空链与版本链对齐/Phase C-3 断裂修复回归锁 snapshot 404 + execution 空 200）；迁移对称例 `test_c56_context_cache_and_snapshot_versioning_upgrade_downgrade`（表/列/三索引/UNIQUE/存量行 (None, None)/表数 133/downgrade 回 132）+ `EXPECTED_HEAD_TABLES` 132→133 + 老用例停自身 revision 144002 硬编码 132。**实现期纪律修复两处**（契约测试开发期实证）：① `invalidate_project` 禁 bulk delete——`query.delete()` 在租户绑定会话（require_legacy_tenant→bind_tenant）触发 `legacy_tenant_access` do_orm_execute 守卫（非 select → LegacyTenantDenied），曾使 `POST /api/context/cache/invalidate` 恒 500；改 ORM 对象级删除（项目既定范式），语义不变；② `create_versioned_snapshot` 版本号读写口径对齐——存量行 NULL 由「视为 0」改「视为 1」（与 `get_version_chain` 投影口径逐字一致），消除存量行+首个版本化行在链投影中双双显示 version 1 的矛盾。**分片四（本地优先模式收口）**：本地全量门禁矩阵实测——backend full 回归 **3162 passed / 0 failed**（exit=0，16m55s；3129 基线 + 1 迁移例 + 32 契约例精确对账）+ strict 模式（CI 同款 `-W error` + 三条既有忽略）**3162 passed**（15m25s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（**133 表** schema/ORM 零漂移 + 144003 downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（前端零 `/api/context` 调用方，不受影响）+ 本地全量 Browser E2E **98 passed（4.3m）零失败**（exit 0）。local-prod 真实冒烟（从已提交源码 `4de7b41` 重建，启动期自动迁移 144002→144003 + biz_admin provision）：Part B 容器内 **19/19 PASS**（链头 144003/表结构 UNIQUE+三索引/additive 两列/身份桥解析+biz_admin 持 `context.cache.manage`/服务层五语义含绑定会话 invalidate 计数 3/版本链 previous_hash 完整对齐/存量幂等拒绝保持）+ Part A 经 nginx 18080 pre+post **全 PASS**（admin 登录/多成员无头 403/invalidate 200/诚实空态 hit=false/snapshot 不存在 404/execution 空 200/history 可达/跨租户隔离/直埋后 hit=true+投影/版本链 count=2 对齐/失效闭环 invalidated=1 后再读 hit=false）。**新待裁项（D-15 候选，冒烟实证发现，不阻断封存）**：`context_cache`/`agent_context_snapshots` 的 `project_id` FK→legacy `projects.id`（后者 Phase C-3 存量设计，本片 schema 承袭），canonical 租户（`biz_projects`）无 legacy projects 行（local-prod 实测 tenant 3：biz_projects 2 行 vs legacy projects 0 行）→ cache/versioning 写路径生产不可达（PG 强制 FK 拒绝 insert；读/失效端点不受影响）；当前零生产写侧调用方（`put`/`create_versioned_snapshot` 无调用方，本片未接线 resolver）故不阻塞，resolver→cache 接线时须先裁坐标靶（legacy projects 行 vs canonical biz_projects.id，含 nullable/改 FK 迁移方案），承「禁虚构授权」另行裁决。计划面修正：`docs/wave2/C5-ARCHITECTURE-PLAN.md` §3.4 D-14 修正注 + §10 第 4 项 context_cache 落地标注（含 D-15 候选注记）+ §11 Context Intelligence 端点块标注。远程 CI 核验按用户裁决（本地优先模式）暂缓，转任务 #648 待账单解除补跑。
- Wave2 C-5.7（D-16 授权，分片提交一~四：三项 scope 落地 + 多级审批工作流暂缓，已封）— **Human Gate Evolution：批处理审批（批量不放松人工门禁）**。背景：D-09 授权框架「C-5 按能力域分片推进」下 C-5.1..C-5.6 已封，C5 计划 §3 剩余域逐项只读勘察确认**唯一零实现缺口 = §3.5 Human Gate Evolution**（四项证据：§3.1 Agent Runtime 存量齐备——`agent_runtime/` executor/gate/planner/selector + `agent_planner/` + `execution_graph/` + `execution_runtime/` + `agent_optimization/` 七端点已挂载；§3.2 Tool Marketplace 三端点形态全部落地——`GET /marketplace`、`GET|POST /tools/{name}/versions`、`GET /tools/{name}/audit` 实测存在；§3.3/§3.4 已完成含 D-13/D-14 显式暂缓；§3.5 `batch/approve`/`batch/reject`/`approval_workflow` 全仓 grep 零命中，现存人工门禁仅单条两端点）。D-16 裁决三项 scope + 一项暂缓（docs/authorization-decisions-v1.2.md）：① **批处理审批端点** `POST /api/agent/executions/batch/approve`、`.../batch/reject`——请求 `{execution_ids[], notes|reason}`；结构校验 400（空 / 重复 / 超 `MAX_BATCH=50` / 非法 id）；**预校验 fail closed 且零副作用**（全部 id 须在本租户存在→否则 404、全部须 WAITING_HUMAN→否则 409 携 `blocked` 逐条当前状态）；**执行逐条走 `HumanGate.approve/reject` 原生路径**（禁批量 UPDATE 绕过 Gate），**每条一条 `audit_write`**（禁批量汇总审计，detail 含 `by=` + `batch=` 批次标注）；响应 `{success, batch_id, requested, approved|rejected, failed, partial, items[]}`，执行期并发失败**如实标 `partial=true`** 并逐条给原因，禁伪报全成功；**不放松语义硬约束**——每条仍要求 WAITING_HUMAN、仍逐条审计、仍禁止自动写业务数据，`requires_human_review` 零变更；鉴权沿用单条端点形态（`require_password_current` + `require_legacy_tenant`），不新增权限点；② **服务层** `backend/agent_runtime/batch_gate.py`（`BatchHumanGate` **组合**既有 `HumanGate`，**不改动 C-4 既有组件**——C-5 计划 §2 约束；类型化异常 `BatchRequestError`/`BatchNotFoundError`/`BatchStateError` 对应 400/404/409；`prevalidate` 只读、`decide` 逐条执行并在循环内重断言租户作用域作纵深防御）；③ **端点落点** `routers/agent_execution.py` additive 追加，且**必须前置声明**于 `/executions/{execution_id}/...` 之前——否则 `batch` 被 int 路径参数吞成 422（陷阱已写成代码注释 + 回归测试）；④ **暂缓（不实现，理由显式）**：多级审批工作流（计划 §3.5 Approval Workflow：`approval_workflows` 表 + steps/approvers/roles + `agent_tasks.approval_workflow_id`）——全仓零流程定义数据、零 approver 角色配置、零前端入口、零需求载体，建流程引擎而无流程定义 = 虚构产品能力（同 D-14 Ranking 暂缓口径）。测试：**`backend/tests/test_human_gate_batch_contract.py` 33 例**（服务层 18 例：结构校验八态〔空/超上限/重复/0 与负/`True`/字符串/浮点/非法租户〕+ 预校验〔不存在/跨租户按找不到/状态不符 blocked 语义/**混合批次整批拒绝且合法条目零变更零审计**〕+ 执行〔批准/驳回全量/驳回必填理由/不支持动作/逐条审计 N=N 且批次可关联/**partial 诚实报告**（单条抛错 → 成功 1 失败 1 + 失败原因 + 仅成功条目留痕）/**批准后摘要保留 `APPROVED: AI_GENERATED:` 标记链**〕；HTTP 层 13 例：200 全量批准/200 驳回 + `batch/approve` **不被带参路由吞成 422** 回归锁/空 400/超上限 400/重复 400（且零状态变更）/跨租户 404（双方均未变更 + 零审计）/状态不符 409（`error_code=BATCH_NOT_WAITING_HUMAN` + blocked 精确）+ 零写入/驳回空白理由 400/未登录 401~403；语义不放松 2 例：已决策任务再次批处理 409 非静默幂等、批处理仅产生 N 条人工决策审计不触碰业务数据）。**审计覆盖守卫按正规扩展点处理**：`test_phase42_audit_coverage.py` 的 `SERVICE_LAYER_AUDIT` 登记「路由 → 服务方法 → action」三项断言链路（`batch_approve|reject_agent_executions` → `agent_runtime/batch_gate.py::decide` → `approve|reject`），**非豁免掩盖**；该登记自身新增 1 个参数化用例。**分片四（本地优先模式收口）**：本地全量门禁矩阵实测——backend full 回归 **3196 passed / 0 failed**（exit=0，16m09s；3162 基线 + 33 批处理契约 + 1 服务层链路参数化例精确对账）+ strict 模式（CI 同款 `-W error` + 三条既有忽略，**不追加 `-p no:warnings`**——那会禁用 warnings 插件使 `-W error` 失效成假绿）**3196 passed / 0 failed**（16m08s，exit=0）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（**133 表** schema/ORM 零漂移——本片零迁移零加表；downgrade base/re-upgrade 对称 + seed/飞轮 demo 幂等重建）+ 前端 tsc=0 / vitest **419 passed**（35 files）/ vite build exit 0（本片零前端改动）+ 本地全量 Browser E2E **98 passed（5.0m）零失败**（exit 0）。local-prod 真实冒烟（从已提交源码 `f48e2d5` 重建，PG 卷未动、启动期自动迁移幂等）：Part B 容器内置数 5 条 WAITING_HUMAN（tenant 3）+ 1 条 APPROVED + 1 条跨租户（tenant 1），Part A 经 nginx 18080 以 admin（tenant 3）全绿（空批 400 / 超上限 400 / 重复 400 / 未知 id 404 / 跨租户 404 / 状态不符 409 + blocked 且零写入 / 空白驳回理由 400 / 批量批准 3 条 200 `approved=3 partial=false` + `batch_id=batch-*` / 状态持久化 APPROVED×3 / 批量驳回 2 条 200 `rejected=2` / 状态持久化 REJECTED×2 / 已决策再批 409 / 未登录 401~403）。计划面修正：`docs/wave2/C5-ARCHITECTURE-PLAN.md` §3.5 D-16 修正注。远程 CI 核验按用户裁决（本地优先模式）暂缓，转任务 #648 待账单解除补跑。
- Wave2 C-5.8（D-17 授权，分片提交一~四：五项 scope 落地，已封）— **Tool Version Permission 分级：同一工具的不同版本可要求不同权限**。背景：D-09 授权框架下 C-5.1..C-5.7 已封，C5 计划 §3 只读复核确认 §3.2「Tool Permission Model Enhanced」中「Tool version permissions can differ」是**唯一有界、非自治的未实现项**——`mcp_tools.permission_required`（工具级，NOT NULL）自 Phase C-1 起已由 `executor._check_permission` 强制执行，但 `MCPToolVersion`（C-5.1 落地）只有 `version`/`changelog`/`deprecated`，版本级权限零实现；同节「per-tool permission per tenant」（工具行 tenant-scoped）与「dependency validation before execution」（C-5.2 传递闭包门禁）已满足。D-17 裁决五项 scope（docs/authorization-decisions-v1.2.md）：① 迁移 **144004** 加列 `mcp_tool_versions.permission_required`（String(100) **nullable**，**加列非加表 → 表数 133 不变**；无回填，存量 NULL = 继承，零行为变化；inspect 守卫幂等 + batch 对称 downgrade）；② **生效权限解析** `effective_permission(tool, version) = version.permission_required or tool.permission_required`——版本级为空是**显式继承**（工具级 `NOT NULL` 兜底，永不出现「缺失即放行」）；③ **登记期 fail closed**：`register_version(..., permission_required=)` 校验 RBAC `Permission.code` 存在，**未知/空白/非字符串一律拒绝**（新增 `UnknownPermissionError`）**且不留版本行**——防「登记成功但永久 403」的静默失效；路由须**先于** `ValueError → 409` 捕获并映射 400；④ **执行期**：`executor._check_permission` 由「只读工具级」改为「解析**本次执行将记录的版本**（`get_latest_version`，与 `_resolve_tool_version` 同坐标）后取生效权限」，错误消息展示生效码；`auth.user_id is None` 仍跳过（内部执行既有行为不变）；⑤ **端点 additive**：`POST /api/mcp/tools/{name}/versions` 请求体增可选 `permission_required`（未知码 400）；`GET .../versions` 增 `effective_permission` + 逐版本 `permission_required`；`GET /api/mcp/marketplace` 增 `effective_permission` / `latest_version_permission`（`permission_required` 仍是工具级，语义分离）。**零新权限点 / 零前端改动**。测试：**`backend/tests/test_mcp_version_permission_contract.py` 19 例**（服务层 9：NULL 继承 / 版本级覆盖 / 未知码拒绝且零版本行 / 空白与非字符串拒绝 / 无版本行工具级兜底 / 按版本标签解析 / 未知工具与未知版本返回 None / **latest 弃用回退次新版本**；HTTP 6：登记 200 回显 / **未知码 400 而非 409** / 重复版本仍 409 / `GET versions` 双键投影精确 / marketplace 三键投影 / 登记需 `mcp.manage` 403；执行期 4：**版本级权限收紧执行 → 403 且无成功执行行** / 补授版本级权限后恢复执行 200 / 版本级 NULL 时工具级照旧生效（向后兼容）/ 执行行 `tool_version` 与权限判定版本同坐标）+ `test_alembic_migration.py` 新增 144004 对称例（加列 / 存量行 NULL / 表数 133 / 降级删列）。**门禁（本地优先模式）**：backend full **3216 passed / 0 failed**（15m57s，3196 基线 + 19 契约 + 1 迁移例精确对账）+ strict（CI 同款 `-W error` + 三忽略）**3216 passed / 0 failed**（16m54s）+ compileall exit 0 + PG16 pg_smoke **ALL PASSED**（133 表零漂移，144004 downgrade/re-upgrade 对称）+ 前端 tsc=0 / vitest **419 passed** / vite build exit 0 + 本地全量 Browser E2E **98 passed（4.7m）零失败**。local-prod 真实冒烟（从已提交源码 `c2f881b` 重建 5m32s，PG 卷未动，启动期迁移至 head **144004**，`is_nullable=YES / character varying` 实证）：Part B 容器内服务层 **8/8 PASS**（继承/覆盖/latest 解析/标签解析/未知码拒绝/拒绝后不留行/空白拒绝/重复版本 ValueError）+ Part A 经 nginx 18080 真实 HTTP **8/8 PASS**（versions 双键投影 `{1.0.0: null, 2.0.0: mcp.manage}` + `effective_permission=mcp.manage` / marketplace 工具级 `mcp.read` 与生效 `mcp.manage` 分离可见 / 登记 403 `权限不足: 需要 mcp.manage` / 未知码请求 RBAC 先行 403 / 跨租户 fail closed / 未登录 401）。**如实记录**：跨租户读取在该租户内亦无读权限时返回 403 而非 404（权限检查先于存在性检查，同为 fail closed 且不泄露存在性）；tenant 3 `biz_admin` 当前不含 `mcp.manage`，故 HTTP 层到不了 400 分支（由服务层与契约测试证），生产侧自助登记版本需另行 RBAC 决策。计划面修正：`docs/wave2/C5-ARCHITECTURE-PLAN.md` §5「Tool Permission Model Enhanced」D-17 修正注。远程 CI 核验按用户裁决（本地优先模式）暂缓，转任务 #648 待账单解除补跑。

- Phase 64 — **Canonical 招标列表解析契约修复（三页招标下拉恒空缺陷族收口）** (frontend-only; zero migration / zero new endpoint / zero backend change). `GET /api/canonical/tenders` 的契约为 `{ tenant_id, count, items }`（`backend/routers/canonical.py`），且 `api.js` 的 `listCanonicalTenders` 零解包原样透传；Phase 38 曾按不存在的 `data.tenders` 解析导致 TimelineWorkspace 招标下拉恒空（Phase 63 修复并以 E2E 实测复现）。Phase 63 文档记录「InquiryCenter 同形态未动，建议单独立项」；本期按该线索全仓 `grep data.tenders` 盘点，实证同形态缺陷**实际波及 3 页**——`CommercialCenter`（/commercial 商务条款）、`InquiryCenter`（/inquiries 问询函）、`SourcingCenter`（/sourcing 寻源自动比对，**Phase 63 文档遗漏项**）——三页均实挂路由，招标下拉恒空使页面核心功能不可达。三页统一修复为 `data.items || data.tenders || []`（items 优先 + tenders 兼容回退，带契约注释，同 TimelineWorkspace 样板）；AnalysisCenter / BidAssemblyWorkspace / PricingWorkspace / SelectionWorkspace 四页本已正确（`.items`）。E2E 掩盖链分析（为何 CI 90 passed 未暴露）：sourcing spec 在 V1.0-42 已重写为「空态契约」断言（恒空下拉在空态下不可见）+ Commercial/Inquiry 零 UI 级覆盖。防回归三件套：① 契约测试 `phase64-canonical-tender-list-parse.test.js`（6 例，node:fs 实读）：后端契约真相 ↔ api 零解包 ↔ 调用页面集合锁定（8 页全账，新页面须显式入册）↔ 每页禁裸 `data.tenders` 主解析 ↔ 解析口径行为冒烟；② 新 E2E spec `commercial-tender-dropdown.spec.ts`（per-spec 隔离 backend）：UI 真实建招标 → /commercial 下拉按 `{items}` 契约真实填充并默认选中（`option[value=tenderId]` 存在即反证缺陷复萌）→ 条款 DRAFT → 服务端实读 → 提交 → 批准（真实 `window.prompt` 人工操作者）→ APPROVED 锁定态；③ sourcing spec 回归 3 passed。踩坑：侧边栏按钮 accessible name 含 emoji 前缀（`navItemExact` 失败，须用非 exact `navItem`）；Panel `hasText` 全文本过滤会误中「选择招标」面板（option 文案含招标标题），须用 `has: .panel-h > .t` 精确标题定位；`.js` 契约测试严禁 TS 类型注解。tsc=0，vitest 全量 35 文件 419 tests passed，vite build ok。见 `docs/phase-64-canonical-tender-list-parse.md`。

- Phase 63 — **Submission-time human gatekeeping prompts** (read-only projection on the submission-logistics panel + prompt prefacing; zero migration / zero new endpoint / zero writes / zero backend change). Phase 60–62 projected the abolition/disqualification self-check state onto the tender list (badges + totals banner + four-way filter + risk-first ordering + deadline countdown), but the moment of actual submission (packaging / e-upload receipt / final submit) still showed only the logistics panel itself — whether the self-check was complete, whether any clause was `unsatisfied`, whether the deadline was imminent all required switching back to the tender list. Phase 63 projects the same read-only overview onto the **last human gate before bidding**: the submission-logistics panel (`TimelineWorkspace` `LogisticsSection`) renders a three-tone gatekeeping bar on top of its toolbar (`is-risk` red / `is-pending` amber / `is-clear` green, plus a临期 deadline suffix only when `days_left <= 7` incl. overdue), and prefixes the `window.prompt` of the three in-window actions (`package` / `upload_receipt` / `final_submit`) with the current gate notice; `opening` (post-submission window) stays untouched. **Prompts only, never blocks**: answering the prompt submits exactly as before (E2E proves a final-submit record is created while the gate says risk). Because two pages (TenderCenter / TimelineWorkspace) need the identical gating口径, the five Phase 60–62 pure functions were extracted from `TenderCenter.tsx` into a new shared module `frontend/src/abolition.ts` (same precedent as `procurement.ts` / `timeline.ts`; behavior unchanged — TenderCenter now imports them) and two new pure functions were added: `abolitionGateView` (null when no summary / `total<=0` — "no self-check items" ≠ "cleared", no false sense of safety; risk > pending > clear severity; red line「系统仅提示，不自动判定废标，不阻断递交」) and `abolitionGatePromptNotice` (null when clear — fully-cleared tenders are never nagged). The overview is fetched by an independent effect with its own fault-tolerant catch (403 without `tender.read` → null → no bar, no prompt notice; the list/milestone/logistics chains are untouched), keyed by the current `tenderId` via three `useMemo` derivations; no page-level `new Date()` (single source of truth stays the backend `days_left`, locked by contract test). New styles `lg-abol-gate`(+`.is-risk/.is-pending/.is-clear`) / `lg-abol-gate-dl` in `styles.css` (zero inline styles; dynamic modifier classnames go through the module-level `lgGateCls` helper because the design-system guard's className collector regex is truncated by quotes inside `${}` template literals; the page is registered under both `tl-` and `lg-` prefixes in the CONVERGED manifest). Blocker fix discovered by the new E2E (pre-existing Phase 38 defect, outside the Phase 63 requirement but required to verify it): `GET /api/canonical/tenders` returns `{tenant_id, count, items}` (same口径 as AnalysisCenter / SelectionWorkspace) while `TimelineWorkspace.loadTenders` parsed the non-existent `data.tenders`, leaving the tender dropdown permanently empty — fixed to `data.items || data.tenders || []` with a new contract assertion pinning the shape (InquiryCenter has the same mis-parse and is intentionally left for a separate change). Tests: 21 module behavior cases (`src/abolition.test.ts`, full branch table), 12 frontend contract cases (module wiring, independent load + tolerance, three `useMemo`, bar rendering + gating, props, prompt-only-three-types with all four base prompts verbatim, classname-collection safety, CSS three tones, zero-new-endpoint via the abolition-domain api-call set = `{getAbolitionCheckOverview}` + no `AbolitionGate` in api.d.ts, zero inline, `items` contract), Phase 62 contract rewritten 13→9 (function-body regexes replaced by import-wiring assertions after the extraction), regression tsc=0 / full vitest 34 files / 413 tests / design-system 94, vite build ok; new isolated E2E spec `abolition-submission-gate.spec.ts` (authorized member → +2-day tender → 2 API-seeded items → human PATCH through risk→pending→clear → three-tone bar + deadline suffix with API-derived expectations → prompt notices for the three in-window actions vs plain opening prompt → non-blocking proof → request listener proving the abolition domain only ever calls the existing overview endpoint): **1 passed**. See `docs/phase-63-abolition-submission-gate.md`.

- Phase 61 — **Tender list filter by self-check status + risk-first ordering** (read-only view assist; zero migration / zero new endpoint / zero backend change). Phase 60 projected the three-state human verification status (`unchecked`/`satisfied`/`unsatisfied`) onto the tender list as per-tender badges + a totals banner, but the rows themselves stayed flat in creation order — answering "which tender should I handle first" / "show me only tenders with unsatisfied clauses" still required scanning every badge. Phase 61 layers a pure-frontend view assist on the same Phase 60 overview payload (re-keyed by `tender_id`, no new request): a four-way segmented filter (全部 / 有不满足项 / 有待核对 / 已全清, each with a live count of the full list, `aria-pressed` active state, `role="group"` + aria-label; rendered only when the overview loaded — a 403 member without `tender.read` sees no filter bar and the list keeps working) and risk-first stable ordering (`unsatisfied` > `unchecked` > `clear` > no-self-check `none`, ties keep original order via an index tiebreak, so the overview-unavailable degradation is a no-op reorder). Severity口径 is identical to the Phase 60 badge (`unsatisfied>0` → risk, else `unchecked>0` → pending, else clear; missing summary = `none`), so a tender with no self-check items matches **only** 全部 (zero items ≠ cleared — no false sense of safety), 全部 never hides anything, and risk rows always sit on top. Filtering is pure state — E2E proves zero `/api/` requests fire during filter clicks. Filter-empty gets its own explicit states (distinct from the list-empty state, which keeps the Phase 14.2 copy): `当前没有核对为「不满足」的废标/否决自查项（系统仅提示，不自动判定废标）` / `当前没有待核对的招标：所有废标/否决自查项均已人工核对（系统仅提示，不自动判定废标）` / `当前没有「已全清」的招标：有自查项的招标均还有未核或不满足项`. All logic lives in module-level pure functions (`abolishSeverityOf` / `matchesAbolitionFilter` / `ABOLISH_SEVERITY_RANK` / `sortTendersByAbolitionRisk`) and new styles are `tc-abol-filters` / `tc-abol-filters-label` / `tc-abol-filter(.is-active)` semantic classes (zero inline styles; design-system gate stays green — filter-button classNames are built via a helper function because the guard's className collector regex is truncated by quotes inside `${}` template literals). Governance unchanged: status remains human-set only, nothing auto-judges disqualification, no tender/bid state changes, no writes at all. 11 new frontend contract tests + 2 new E2E cases (tenders.spec.ts case 6: API-derived expected counts, risk-first relative order, per-filter visibility, zero-request proof; new isolated spec abolition-filter.spec.ts: deterministic empty-filter states + counts on a fresh backend). tsc=0, vitest green, vite build ok. See `docs/phase-61-abolition-check-filter.md`.

- Phase 62 — **Bid deadline countdown × abolition self-check deadline-risk projection** (read-only additive on the Phase 60 overview; zero migration / zero new endpoint / zero writes / zero push). Phase 60/61 answered "how far along is each tender's self-check and which to handle first" but never "how much time is left" — deadline pressure is the hard constraint of pre-bid preparation, and a tender whose self-check is still incomplete while the deadline is imminent is the classic disqualification trap, while a fully-cleared tender must not be nagged. Phase 62 extends `tender.abolition_check_overview(db, tenant_id, *, now=None)` additively with three per-tender fields (existing 8 fields + `totals` untouched, so the Phase 60 suite stays green): `bid_deadline` (raw `Tender.bid_deadline` echo, blank → None), `days_left` (calendar-day delta `(deadline_date - now.date()).days`; None = no/unparsable deadline), `pressure` (`overdue` <0 / `critical` 0–3 / `soon` 4–7 / `normal` >7 / `none`). Parsing reuses the exact `routers/home.py::_deadline_date` semantics (first 10 chars `%Y-%m-%d`, ValueError → None, fail closed); `now` is injectable for deterministic tests (default real clock, same local-time basis as the rest of the codebase); the route layer is untouched. TenderCenter projects the same payload in three read-only spots (single source of truth — the page forbids `new Date()` self-computation, locked by contract test): a list-level deadline banner (`.tc-abol-deadline`; `is-risk` red when the urgent set contains an overdue tender — "⏰ N 个招标临近或已过投标截止时间，其中 M 个已过截止…" — else `is-pending` amber "⏰ N 个招标将在 7 天内投标截止…", both restating 「系统仅提示，不自动判定废标」), a three-tier countdown chip beside the Phase 60 badge (`⏰ 已截止` red / `⏰ 今天`·`⏰ T-N` amber for 0–3 / `⏰ T-N` for 4–7, `title` = deadline + days + 未核/不满足 counts + red line), and a detail-panel countdown row (`.tc-abol-deadline-row`, `is-urgent` red frame only when 临期 × still-pending). Uniform gating: window `ABOLISH_DEADLINE_WINDOW_DAYS = 7` (临期 = days_left ≤ 7 incl. overdue), pending = `unchecked + unsatisfied` (fully cleared = no pending = no chip/banner — don't nag), and **no deadline ⇒ no warning and no invented day count** (explicit "未设置 / 无法解析，未纳入倒计时"). 403 degradation unchanged: `abolishOverview=null` hides the banner and nulls the chip/row while the list and the manual check flow keep working. In-app push/reminders are explicitly NOT wired (Phase 38's milestone-anchored, exactly-once reminder semantics don't match the dynamically-changing self-check pending count). Tests: 11 backend cases (pressure boundary table incl. today/3/4/7/8/overdue, date-only vs datetime parsing + raw echo, illegal-string fail-closed, blank/missing → none, `now` injection determinism, legacy field-key set + totals unchanged, read-only) — 23 passed with the Phase 60 suite; 13 frontend contract cases (`.js` + `node:fs` source reads, `checkJs:false` so tsc stays clean); regressions phase61 11 + design-system 90 + phase60 9 = 110, tsc=0, full vitest 32 files / 380 tests, vite build ok (7 new classes in dist CSS, 6 copy strings in dist JS); E2E tenders.spec.ts case 7 (four tenders via the real FormModal 投标截止时间 field: +2d/1 unchecked, −1d/1 unsatisfied, +30d/cleared, no-deadline/1 unchecked → API-derived expectations → chip three states, `is-risk` banner, detail rows, title red line, and a request listener proving zero `deadline|countdown|reminder` endpoints fire). See `docs/phase-62-abolition-check-deadline.md`.

- Phase 60 — **Abolition self-check per-tender verification overview at the list layer** (read-only aggregation, zero migration / zero writes). Phase 59 made each disqualification self-check item human-verifiable, but the three-state status (`check_status`) lived only inside a single tender's detail Panel — the tender list (/tenders, TenderCenter) had no aggregate signal, so "which tenders still have unchecked clauses / which clause is unsatisfied" required opening every tender. Phase 60 adds `tender.abolition_check_overview(db, tenant_id)`: filters `Requirement.category == "disqualification"` only, aggregates per tender `total/satisfied/unsatisfied/unchecked` (status normalized `check_status or "unchecked"`), `last_checked_at` = max non-empty `checked_at` (server-fixed `'%Y-%m-%d %H:%M'` so lexicographic order = chronological; all-unchecked → None), plus global `totals`; tenders with no self-check items are **excluded** (zero items ≠ cleared — no false sense of safety); pure read (no add/commit, no audit — a read projection must not add audit noise). New read-only endpoint `GET /api/tenants/{tenant_id}/tenders/abolition-check-overview` runs the canonical authorization chain (non-member 404 → unbound principal 403 → missing `tender.read` 403). TenderCenter gains a 9th table column 废标自查 between 状态 and 详情 (colSpan 8→9): per-tender badge button `核 {satisfied}/{total}` with severity priority unsatisfied(red is-risk) > unchecked(amber is-pending) > all-clear(green is-clear), a `title` tooltip restating all four counts + last check + 「系统仅提示，不自动判定废标」, click = expand that tender's detail (same link as 查看); tenders without self-check items fall back to a muted —. Above the table a `.tc-abol-summary` banner mirrors the same three-state priority over `totals` with the red-line disclaimer, and is **not rendered when `totals.total == 0`**. The overview request is loaded **independently** of `Promise.all([listTenders, listBidProjects])` with its own `.catch(() => setAbolishOverview(null))` — a member without `tender.read` gets 403 and must degrade to "no badge", never block the list; after a human check (Phase 59 `setAbolishCheck`) the overview is refreshed the same fault-tolerant way. `api.js`/`api.d.ts` add read-only `getAbolitionCheckOverview`. All new styles are `tc-abol-*` semantic classes (zero inline styles; design-system gate stays green). Governance: status remains **human-set only** (parser / `_simulate_analysis` / `doc_autofill` never write it), the overview is a human gatekeeping hint only and **never auto-judges disqualification/rejection** or changes any tender/bid state. 12 new backend tests + 9 new frontend contract tests; tender-domain suites 65 passed; the tenders E2E spec gains a fifth real-link case (authorized member → UI-create 4 tenders (risk/pending/clear/none) → API-seed different check states → API-read overview asserts the server contract → reload asserts badge three tones + title red line + summary banner + — fallback → click badge expands detail); `helpers.ts` `establishAuthorizedMember`/`provisionTenantUserViaGovernance` became idempotent (reuse an existing tenant identity + binding when re-assembling within the same per-spec isolated backend; first-call semantics unchanged). See `docs/phase-60-abolition-check-overview.md`.

- Phase 59 — **Abolition self-check items become a human-verifiable closed loop** (status persistence). Phase 58 rendered parser-produced disqualification clauses as a read-only red self-check Panel, but there was no way to record whether each clause had actually been verified before bidding. Phase 59 adds three columns to `requirements` — `check_status` (`unchecked` default / `satisfied` / `unsatisfied`, `server_default='unchecked'` so all pre-existing rows and every parser/simulated/doc_autofill-produced row stay unchecked), `checked_by` (nullable), `checked_at` (nullable) — via idempotent Alembic migration `142001` (inspect-guarded add, symmetric SQLite batch downgrade; verified baseline→head→downgrade→re-upgrade on a clean DB). New service `tender.set_requirement_check(...)`: tenant/tender guard fails closed, locks the row with `with_for_update`, **accepts only `category='disqualification'` rows** (normal qualification/technical/business/price requirements get 400 — the write surface is not widened), validates the three-value enum (else 400), derives `checked_by` from the identity-bridge principal and `checked_at` server-side (any client-supplied who/when is ignored), and clears who/when when reset to `unchecked`. New endpoint `PATCH /api/tenders/{tender_id}/requirements/{requirement_id}/check` (`{tenant_id, check_status}`) runs the full canonical authorization chain (non-member 404 → unbound principal 403 → missing `tender.write` 403), locates by `(id,tenant,tender)` so cross-tenant/other-tender items are 404, and writes a `tender_requirement/check` audit entry. The check status is **human-set only** — the parser, `_simulate_analysis`, and `doc_autofill._run_abolishments` never write it; an `unsatisfied` result only records the human verdict and **never auto-judges disqualification/rejection** or changes any tender/bid state. TenderCenter adds inline three-state buttons (满足/不满足/置为未核, `aria-pressed` current state, zero inline styles), a localized status tag (green/red/gray), `核对：{who} · {when}` provenance, a progress line (满足 X · 不满足 Y · 未核 Z / 共 N), a red "还有 Z 条尚未核对" reminder while pending, and a bolder red "有 Y 条核对为『不满足』…（系统仅提示，不自动判定废标）" risk banner. `api.js`/`api.d.ts` add `setTenderRequirementCheck` sending only `tenant_id`+`check_status`; all new styles are `tc-*` semantic classes (converged page, design-system gate stays green). 12 new backend tests (default-unchecked + GET echo; satisfied records server principal/time; unsatisfied triggers no verdict; reset clears who/when; client-supplied who/when ignored; normal-requirement 400; invalid status 400; missing `tender.write` 403; missing 404; cross-tenant 404; other-tender 404; parser-distributed rows stay unchecked) + 8 new frontend contract tests (`.tsx` imports no `node:*`); targeted regression phase55/56/bidops green. See `docs/phase-59-requirement-check-closure.md`.

- Phase 58 — **Abolition/disqualification clauses read-only self-check block** (zero-migration consumption). Phase 56 persisted disqualification clauses as `requirements` rows (`category='disqualification'`, `requirement_type='must'`, `source_ref='招标文件解析自动填充（废标/否决条款自查）'`), but the only consumer, TenderCenter (`/tenders`), flattened them into the generic "招标要求" table and rendered the raw English value `disqualification` with no Chinese semantics, red warning, or self-check meaning. Phase 58 is a **frontend-only, read-only** change (no schema, no migration, no write endpoint, no permission point): TenderCenter splits `detail.requirements` into `abolishItems` (`category==='disqualification'`) and `normalRequirements` (the rest); abolition items render in a dedicated red-bordered Panel `⚠️ 废标/否决条款自查（N）` shown only when non-empty, with an explicit "self-check only, **never auto-judge disqualification or rejection**" note, each item showing name, a red 强制条款 tag (for `must`), `content`, and the parser provenance `source_ref`; the generic 招标要求 table now excludes disqualification rows (its count and rows use only `normalRequirements`) and its category/type columns are localized via `CATEGORY_LABEL`/`REQ_TYPE_LABEL` instead of raw English. The manual add-requirement form still offers no `disqualification` option (that category is parser-produced only). New styles use `tc-abol-*`/`tc-*` semantic classes with zero inline styles (TenderCenter is a design-system converged page). 6 new frontend contract tests; the existing `tc-` convergence gate stays green; the TenderCenter E2E spec gains a third real-link case (UI-create tender → API-seed one disqualification + one technical requirement → assert the separate red block and the generic table count/separation). tsc=0, full vitest 339 pass (serial), vite build ok. Checkable self-check status (met/not-met/unchecked + who/when) is explicitly deferred (needs table/column + migration + PATCH + RBAC + audit). See `docs/phase-58-abolishment-self-check.md`.

- Phase 57 — **Inquiry-draft → formal clarification letter** one-click auto-fill (seventh distributable section `letters`). The Phase 55 `inquiries` section wrote lightweight `CanonicalInquiry` todos, but the clarification-letter workbench `/inquiries` (`InquiryCenter`) consumes only the formal Phase 39.2 `InquiryLetter`, so distributed drafts were invisible where users actually work and had to be re-typed. Phase 57 adds a SEVENTH section `letters` to the Phase 55 hub (`backend/doc_autofill.py`), with **no new table, no migration, no new permission point**. Each normalized `risks` item calls the existing `inquiry_service.create_letter(...)` to persist an **empty-body `DRAFT` `InquiryLetter`** anchored to the tender: `topic=`[type] desc (truncated to 60 chars with ellipsis), `question=`[type] desc (kept in full), `source_ref=NULL` (no fabricated page/section), `project_id=NULL`, `draft_body/ai_engine/ai_note/sent_*` all NULL, `created_by` server-derived. Permission is `inquiry.write` (shared with `inquiries`); fixed order `basic→score→abolishments→tasks→inquiries→letters→milestones`. Idempotency dedups ONLY against same-tender `status='DRAFT'` letters by `question` — SENT/REPLIED/CLOSED/CANCELLED are formal-flow history and are NOT treated as duplicates (a fresh DRAFT may be drafted for the same question). Non-dict/blank-desc risks are dropped; blank `type` falls back to "疑问". Governance: the hub **never batch-calls AI drafting and never auto-sends** — bodies are produced one letter at a time via the existing InquiryCenter "AI 起草" (advisory with honest engine/note fallback), and `send_letter` plus the `ck_inquiry_letter_sent_needs_body` constraint require a non-empty body before sending; `engine=simulated` stays blocked by default (HTTP 409 `SIMULATED_PARSE_REQUIRES_CONFIRM`) until explicit `allow_simulated=true`; per-section RBAC precheck fails closed (missing `inquiry.write` → whole-request 403 before any write); empty risks / missing tender anchor → section-level error isolation; `InquiryTenancyError` from the service-layer tender guard aborts as a security event (same as `CrossTenantError`), cross-tenant tender → 404; no implicit dual-write/sync between `CanonicalInquiry` and `InquiryLetter`. Frontend BidDocAnalysis adds the seventh section (`正式澄清函草稿`, count from `risks.length`, default-checked in BOTH the useState initializer and the `openFillModal` reset, zero inline styles); `DocAutofillSectionKey` gains `'letters'`; InquiryCenter is unchanged (DRAFTs surface automatically). 12 new backend tests (phase57) + phase55 moved six→seven sections and phase39 (33) no regression; tsc=0, vite build ok, frontend contract suite 9 pass; E2E closed-loop updated 6→7 sections with "正式澄清函草稿 2 封 / 不自动发函" assertions. See `docs/phase-57-inquiry-letters.md`.

- Phase 56 — Tender-file **abolition/disqualification clauses one-click auto-fill** (bid self-check list). The parser had long returned `abolishments: string[]` (shown read-only in the "废标条款预警" panel) but never persisted it. Phase 56 adds a SIXTH distributable section `abolishments` to the Phase 55 hub (`backend/doc_autofill.py`), with **no new table, no migration, no new permission point**. Clauses are written into the existing `requirements` table as `category='disqualification'` (a third semantic class, distinct from admission `qualification` and `technical`/`business`), `requirement_type='must'`, `name`=clause text, `section_id=NULL`, `source_ref='招标文件解析自动填充（废标/否决条款自查）'`. Permission is `tender.write` (same as basic/score); fixed order `basic→score→abolishments→tasks→inquiries→milestones`; idempotency dedups ONLY against same-tender `disqualification` rows by `(category,name)`, never touching manual qualification/technical requirements; non-string/blank clauses are dropped and in-batch duplicates counted as skipped; one commit per section. Governance is identical to Phase 55: items are a pre-bid **self-check list only — never auto-judge disqualification**, no tender/bid state change; `engine=simulated` built-in 4-clause SAMPLE is blocked by default (HTTP 409 `SIMULATED_PARSE_REQUIRES_CONFIRM`) and only persisted after explicit `allow_simulated=true` amber confirmation, recorded in the `doc_autofill` audit; per-section RBAC precheck fails closed (missing `tender.write` → whole-request 403 before any write); cross-tenant tender → 404; empty list / missing tender anchor → section-level error isolation. Frontend BidDocAnalysis adds the sixth section (`废标/否决条款自查`, default-checked, zero inline styles) to the same data-driven `AUTOFILL_SECTIONS`; `DocAutofillSectionKey` gains `'abolishments'`. 11 new backend tests (phase56) + phase55 suite moved five→six sections (20, no regression); tsc=0, full vitest 332 pass (serial), vite build ok; E2E closed-loop updated 5→6 sections with the "新增废标/否决自查项 4 条 / 不自动判定废标" assertions. Clause sub-typing/page numbers, qualification-condition extraction, and any auto-disqualification verdict stay out of scope. See `docs/phase-56-abolition-autofill.md`.

- Phase 55 — Tender-file parse results **one-click distribute / auto-fill hub**. New orchestration service `backend/doc_autofill.py` (no new parser, no new table/migration) reuses the existing `biddoc` LLM/rule parse and `project_basic_parser`, then distributes one parsed result into five human-checked sections, each mapped to a canonical target and permission: `basic` (BizProject+Tender, `tender.write`), `score` (draft ScoreCard+items, Chinese 技术/商务/价格→technical/business/price, weight normalized by max_score sum, `tender.write`), `tasks` (CanonicalBidTask, default 未开始, `task.write`), `inquiries` (CanonicalInquiry 待发函 drafts from risks, never auto-sent, `inquiry.write`), `milestones` (`milestone_service.backplan` seven nodes, default no overwrite, `milestone.write`). `POST /api/v11/doc-autofill` pre-checks permission for EVERY checked section and fails closed (any missing perm → 403 before any write); cross-tenant project/tender/doc → 404/400; natural-key idempotency per section; budgets normalized to 万元 (None instead of a guessed 0). `engine=simulated` built-in SAMPLE data is blocked by default — `SimulatedParseError` → HTTP 409 with top-level `error_code=SIMULATED_PARSE_REQUIRES_CONFIRM` + string `detail` (matches frontend `request()` error surface), and is only persisted after an explicit `allow_simulated=true` amber second-confirmation, recorded honestly in the audit (`action=doc_autofill`). Writes are editable drafts/todos only — never approve/freeze/send/submit. BidDocAnalysis page replaces the old "落库到项目" panel with a "一键分发自动填充" panel + human-confirm Modal (section checkboxes, target project, card name, replan toggle, per-section result/notes), zero inline styles (`bda-fill-*`). 20 backend + 7 frontend tests; tsc=0, design-system gate green, vite build ok. Offline disqualification/Requirement(must) extraction, qualification scoring split, and upgrade to formal InquiryLetter remain out of scope. See `docs/phase-55-doc-auto-fill.md`.

- Phase 54 — D-03 AI-vs-human decision **veto-rate report** (read-only). New `observability.ai_decision_veto_report()` aggregates existing audit events (`ai_suggestion` / `decide` with `ai_suggestion=` / `veto_ai_suggestion`) — no new table, no state change. `GET /api/v11/decision-veto-report` (requires `bid.decision`, tenant-isolated; project filter 404 cross-tenant). veto_rate denominator counts only human decisions that referenced an AI suggestion (independent decisions excluded to avoid dilution); returns null instead of a fake 0% when denominator is 0. Observability audit tab shows the four metrics + veto event detail (ai vs human) with the explicit note that final bid/no_bid stays a human decision. 6 backend + 4 frontend tests; backend 2859 collected exit 0; tsc=0, 324 frontend tests pass. Server-side draft decision remains out of scope. See `docs/phase-54-d03-veto-report.md`.

- Phase 53 — D-02 builtin official template pack **frontend entry** (P1). `/templates` (TemplatesCenter) switched from hardcoded mock templates (which contained fabricated project names/facts and non-functional buttons) to the real Phase 50 builtin pack: catalog cards (`GET /api/solution-templates/builtin`), chapter-structure + writing-guide detail modal (`.../builtin/{code}`), and adopt-to-tenant (`POST .../adopt`) with idempotent first-vs-repeat messaging and explicit PENDING "pending review" state (adoption is not review/approval). UI restates the no-fabrication rule (no scores/amounts/durations/client facts; tender doc + clarification + contract are authoritative), zero inline styles (tp-* classes), 6 new vitest cases; tsc=0, 320 frontend tests pass, vite build exit 0. No backend change. AI template-expansion remains out of scope (needs a no-fabrication validation chain). See `docs/phase-53-d02-builtin-template-ui.md`.

- Phase 38 — Project timeline control + reminders (P1). New `project_milestones`
  (seven fixed nodes: finalize → print → package → depart → arrive → upload → submit;
  planned vs actual, per-node buffer minutes, location/transport/lodging/CA-UKey) and
  `reminders` (in-app only; absolute `remind_at`; pending → sent exactly once) with
  migration `140001`. Deterministic back-planning from `tenders.bid_deadline`
  (`planned[m_i] = planned[m_{i+1}] − buffer[m_i]`), never overwriting manual edits
  unless an explicit `replan` is requested (completed/cancelled nodes stay frozen).
  RBAC adds `milestone.read/write` and `reminder.read/write` (in `BIZ_ADMIN_PERMISSIONS`).
  HTTP: `/api/milestones` (create/list/patch/complete/cancel/backplan) and
  `/api/reminders` (create/list/scan/cancel/dismiss); cross-tenant → 404, state-machine
  bypass (`status`/`actual_at` via PATCH) → 400, double-complete → 409. Frontend
  `/timeline` workspace (plan vs actual chain + notification panel). Details:
  `docs/phase-38-project-timeline-spec.md`.
- Phase 39 — Submission logistics + inquiry letters + indicator matching wiring (P1).
  New `submission_logistics` (package / upload_receipt / final_submit / opening; server-side
  `confirmed_by`; evidence + sequence validation so the whole submission is traceable) and
  canonical `inquiry_letters` (DRAFT → SENT → REPLIED → CLOSED with AI drafting as
  *advisory only* — never auto-sent; `ai_engine`/`ai_note` report `llm` vs `simulated`
  honestly) with migrations `140002`/`140003`. Indicator matching reuses the Phase 35
  `evaluate_match` authority and only follows explicit `requirement_id` links (no guessed
  mapping), returns suggestions without writing `product_requirement_matches`, and adds an
  `product_match` AI advisory. RBAC adds `logistics.*` / `inquiry.*`. HTTP:
  `/api/logistics/*`, `/api/inquiry-letters/*`, `/api/matches/evaluate|ai-assist`.
  Frontend: `/inquiries` rewritten to the canonical letter lifecycle (legacy read-only),
  `/sourcing` gains server-side auto-match, `/timeline` gains submission traceability.
  Details: `docs/phase-39-procurement-closure-spec.md`.
- Phase 40 — Cross-cutting governance closure (P1). Decision/submit/result endpoints
  (`/api/v11/...`) now require dedicated permissions (`bid.decision` / `bid.submit` /
  `bid.result`) and derive `decided_by` / `submitted_by` / `recorded_by` / `created_by`
  from the session only (forged body values are ignored), with audit rows on every write.
  Legacy `/api/crud/*` writes are fully audited; `inquiry` writes return
  `409 LEGACY_INQUIRY_WRITE_DISABLED` pointing to `/api/inquiry-letters`, and
  product/spec writes require `sourcing.write`. Result statistics now have a single
  caliber (`result_metrics.compute`): canonical `SubmissionEvidence` wins, unbridged
  legacy `BidResult` rows are disclosed but not counted, legacy is used only as an
  explicitly labeled `legacy_compat` fallback; `/api/stats` exposes `result_source`
  and separates pipeline activity (`trend_basis`) from result rates. `llm.py` is marked
  DEPRECATED with a frozen allowlist guard. Details:
  `docs/phase-40-cross-cutting-governance-spec.md`.
- Phase 41 — AI execution observability (P2 "status polling + logs"). `AITaskCenter` now
  polls every 10s **only while non-terminal work exists** (internal `AIJob` + external
  dispatch/attempt vocabularies normalized), skips hidden tabs, persists the toggle, and
  shows a sync bar with last-updated time plus pause/refresh. External dispatch `attempts`
  render as a detail table (state / executor / heartbeat / lease / error) instead of a
  one-line summary. No new backend API and no change to execution authority (AI Review /
  Human Accept untouched). Details: `docs/phase-41-exec-observability-spec.md`.
- Phase 42 — Business-write audit coverage, Wave A (engineering debt from Phase 40 §7).
  Adds `audit_ops.audit_write` as the single audit entry and closes **34** of the 135
  unaudited write endpoints: `scorestrategy` (13/13, decision actions `submit`/`approve`/
  `reject` kept distinct), `workspace` (10/10 incl. Human Review), `bidops` (9/9:
  enterprise, BizProject CRUD, project member, tender/section/requirement/document),
  `projects` (2 real writes — opening records; the two deterministic parse endpoints are
  proven read-only and exempt). Nine `workspace` handlers and two `projects` handlers gain
  the session-user dependency so `user_id` is traceable (request contract unchanged).
  New `test_phase42_audit_coverage.py` guard asserts **0 unaudited writes** in the eight
  covered modules and requires exempt endpoints to contain no DB writes. Global
  unaudited write endpoints: **135 → 101**. Details:
  `docs/phase-42-audit-coverage-spec.md`.
- Phase 43 — Business-write audit coverage, Wave B (29 endpoints). `external_dispatch`
  now audits 8/8 (claim / submit / process / deposit / retry / fail / dispatch, plus
  `heartbeat_start` **only** on the CLAIMED→RUNNING transition — renewal stays in
  `attempt.heartbeat_at` to keep `audit_logs` clean). `proposal_generation` adds 2
  route-level audits (`generate_outlines`; `save_outline` splits `outline_confirm` vs
  `outline_update`) while its other 10 writes were **already audited in the service layer**
  (orchestrator + assembler) — proven by a new `SERVICE_LAYER_AUDIT` chain test instead of
  duplicating rows. `external_agent_collaboration`'s 8 writes are likewise covered by
  `ExternalAgentGateway._write_audit`. Fixes a real defect found by regression:
  `AttributeError: 'Depends' object has no attribute 'id'` when routes are called directly
  — new `audit_ops.principal_of` tolerates non-`User` actors (records `user_id=None`
  rather than impersonating or 500-ing). Route-level audited writes: 118 → **128**;
  unaudited 91, of which 18 have service-layer proofs and 1 is read-only → **real gap 72**.
  Details: `docs/phase-43-audit-coverage-wave-b-spec.md`.
- Phase 44 — Audit coverage Wave C (tenant / organization / resource ownership +
  governance domain, 17 endpoints). Four distinct routes instead of one blanket write:
  tenant CRUD and organization/resource writes use `AuditLog` (update detail records
  **field names only**, never values); tenant **deletion** writes a `GovernanceEvent`
  with `tenant_id=NULL` + `target_id` **before** the cascade delete, because
  `AuditLog.tenant_id` is a NOT NULL FK and would be wiped with the tenant; the eight
  governance routes plus tenant's provision/assign forward to governance services that
  already emit `GovernanceEvent` (proved by chain tests, no duplicate rows); and the two
  permanent-403 endpoints are guarded as "no writes at all". New read endpoint
  `GET /api/governance/system/audit` (platform admin only) finally makes platform-level
  events (previously unreachable via the tenant-scoped audit endpoint) retrievable.
  Also fixes two guard defects: governance events now count as audit evidence, and
  DB-write detection uses `id='...'` so a `@router.delete` decorator is no longer
  mistaken for a write. Route-level audited writes 128 → **132**; unaudited 87, of which
  28 have service-layer proofs, 1 governance-event proof, 2 are non-writing 403s and 1 is
  read-only → **real gap 55**. Details: `docs/phase-44-audit-coverage-wave-c-spec.md`.
- Phase 45 — Audit coverage Wave D (accounts / sessions / AI config, 13 endpoints) with a
  **desensitization rule defined first**: audit details may only contain actions, field
  names and business coordinates — never passwords, hashes, session tokens or API keys.
  auth's seven writes (login/refresh/logout/change-password/user create·update·delete) emit
  `GovernanceEvent` (`auth.*`) because they happen *before* tenant context and
  `AuditLog.tenant_id` is NOT NULL; `logout` now resolves the user from the token before
  destroying it so "who logged out" is traceable. `PUT /api/ai/config` records
  `ai.config_updated` with **field names only** (sensitive keys become `<key>:changed`);
  AI review approve/reject write `AuditLog(ai_review)`; `ai.test` / `rewrite` / `strategy`
  are proven read-only. Tests assert **zero plaintext leakage across the whole event
  table** (init/reset/login passwords and a real-looking API key). Also fixes a guard
  false-negative: audit detection now expands module helpers **transitively** (up to 3
  levels), since the chain is handler → `_audit_account` → `_security_event` → `_event`.
  Route-level audited writes 132 → **143**; unaudited 76, of which 26 have service-layer
  proofs, 1 governance-event proof, 2 are non-writing 403s and 8 are read-only →
  **real gap 39**. Details: `docs/phase-45-audit-coverage-wave-d-spec.md`.
- Phase 46 — User authorizations recorded in `docs/authorization-decisions-v1.2.md`
  (D-01 platform built-in executor will be introduced with four constraints; D-02 built-in
  official template pack; D-03 AI may suggest bid/no_bid with human veto; D-04 this round =
  audit Wave E). Wave E closes 16 endpoints: `workflow/run` and both confirmation steps plus
  `knowledge/rag/sync` write `AuditLog` with **coordinates only** (never input text or tool
  arguments); RBAC role create / permission grant ride the governance event channel
  (`tenant.role_created` / `tenant.role_permission_granted`) with chain proofs; role delete /
  permission revoke are permanent 403s and guarded as "no writes"; `workflow/validate`,
  template instantiate and six knowledge endpoints are proven read-only. Those six are also
  flagged as **functional gaps** (feedback / experience / evaluation results are not persisted
  today) — the exemption must be removed the moment they start writing. The existing
  "trial run writes nothing" test is tightened rather than weakened: `audit_logs +1` is
  asserted explicitly while all business tables must still stay unchanged. Route-level
  audited writes 143 → **147**; unaudited 72 with 49 explained → **real gap 23**.
  Details: `docs/phase-46-audit-coverage-wave-e-spec.md`.
- Phase 47 — Audit coverage Wave F (agent execution / chat / confirmation, flywheel,
  business AI, capability, bid-doc parsing, canonical product specs; 20 endpoints audited +
  1 read-only exemption). Every record keeps coordinates and counts only — never task inputs,
  conversation text, tool arguments, rejection comments, document bodies or spec values.
  `flywheel` and `capability` write paths gain `get_optional_current_user` so `user_id` is
  traceable; `biddoc` deliberately **skips** the audit and logs a warning when the legacy
  tenant context is missing rather than attributing the write to a wrong tenant.
  Three self-inflicted defects were caught by regression and fixed (file truncated by
  `open(path,'w')` before reading it, a multi-line signature replacement that missed, and
  reusing a new helper signature where the module already had one). Route-level audited
  writes 147 → **161**; unaudited 58 with 50 explained → **real gap 8**, all of them
  platform/ops-facing (whether they belong in *business* audit is an open governance
  question recorded in the spec, not decided unilaterally). Details:
  `docs/phase-47-audit-coverage-wave-f-spec.md`.
- Phase 48 — Audit coverage Wave G (final): identity binding, platform AI-config writes,
  commander advisory runs, knowledge-asset reviews, MCP tool execution and ops backups
  (7 audited + 1 read-only probe). Security/platform-level actions go to `GovernanceEvent`
  (`identity.bound`/`identity.revoked`/`platform.ai_config_updated`/`ops.backup`), tenant-scoped
  business writes to `AuditLog`; none of them record credentials, params, review notes or
  server paths. This also closes a long-standing TODO in `bid_knowledge_center` that skipped
  audit because "the model doesn't exist yet" — `AuditLog` already existed.
  **Real gap is now 0**: 168/219 writes audited at route level, and all 51 remaining are
  accounted for (30 service-layer chain proofs, 1 governance event, 4 permanent-403
  non-writes, 16 individually-registered read-only exemptions), locked by a 23-module guard.
  Details: `docs/phase-48-audit-coverage-wave-g-spec.md`.
- Phase 49 — D-01 authorized decision implemented (first slice): a real platform-side
  executor. New `ExternalExecutionAttempt.executor_kind` (`platform` | `external`, migration
  `141001`), `platform_executor.execute_dispatch_platform` and
  `POST /api/external-dispatch/{id}/execute-platform` (control-plane, human-triggered only).
  All four constraints from the authorization record hold: results stop at
  `AWAITING_REVIEW` (`external_result_is_final=false`), the attempt is honestly labelled
  `platform`, auditing uses `execute_internal` (never `submit`), and the existing lease plus
  `RetryPolicy` are reused — with one documented exception: a **platform** attempt may be
  retried from a human session (otherwise a failed platform run would be unrecoverable),
  while external attempts still reject human retry. Unavailable capability is an honest 422
  that leaves the attempt untouched; an externally claimed attempt is a 409 (no double
  execution). **Not** implemented: automatic fallback scheduling and any UI — the trigger
  policy needs its own decision. Details: `docs/phase-49-d01-platform-executor.md`.
- Phase 50 — D-02 authorized decision implemented (first slice): a built-in official template
  pack shipped as read-only code data (no table, no seed, no migration) with three skeletons
  — technical (8 chapters), commercial (6), ops/service (5) — each chapter carrying a writing
  guide that points at the tender document, contract or verifiable evidence. Adoption creates
  a **tenant-owned copy** in the existing `solution_templates` table (idempotent, audited once,
  `human_approval_state=PENDING` so "adopted" never masquerades as "reviewed"). Content red
  lines are enforced by test regexes: no scores, no money, no fabricated durations, no client
  names; an initial eight guides lacked a "whose rule applies" pointer and were **rewritten**
  rather than having the lint relaxed. Not included: UI and AI text expansion from templates
  (the latter needs a non-fabrication validation chain first). Details:
  `docs/phase-50-d02-builtin-template-pack.md`.
- Phase 51 — D-03 authorized decision implemented (first slice): AI may now produce a
  bid/no_bid **suggestion** that humans can veto. Suggestions live in the existing `AIJob`
  (`job_type=decision.suggest`, `awaiting_review`) — no new table, no migration — and reuse the
  already-wired `strategy_suggest` capability rather than inventing an unverified one. Every
  suggestion carries its source (capability, job id, generated_at, basis fields) plus
  `is_decision=false`; a human decision that contradicts a **parseable** suggestion writes
  `audit action=veto_ai_suggestion` with both values, so AI/human disagreement is measurable.
  Honesty guards: unparseable model output yields `suggestion=null` with `parse_state` and the
  raw text retained (never a guessed verdict), an unparseable suggestion is never counted as a
  veto, unavailable capability is a 422 with zero rows, and cross-tenant suggestion ids 404.
  Not included: persisting a server-side draft decision and any UI prefill. Details:
  `docs/phase-51-d03-ai-decision-advice.md`.
- Phase 52 — D-01 fallback policy implemented as authorized: the user fixed three parameters
  (10-minute threshold equal to the existing lease, **mark-only + human trigger**, and
  "no takeover while the external lease is still live"). `platform_fallback` classifies
  attempts into `unclaimed_timeout` / `lease_expired`, `POST /api/external-dispatch/fallback-scan`
  returns a candidate list (read-only, one `fallback_scan` audit so "when did we notice the
  external executor went dark" stays traceable), and `execute-platform` may now take over an
  external attempt **only when its lease has expired**, recording a separate
  `fallback_takeover` action because replacing a dead executor is an incident-recovery event,
  not routine platform execution. Phase 49's blanket "externally claimed → 409" guard is
  refined accordingly and its test now seeds a live lease. Not included: any scheduler that
  executes automatically, alerting, or batch takeover. Details:
  `docs/phase-52-d01-fallback-scan.md`.

## [1.2.1] - 2026-10-23

> Post-`v1.2.0` local delivery wave closure + V1.2.1 delivery security items
> D2①–③ (user-adjudicated 2026-10-23). The `v1.2.0` tag pointed 94 commits
> behind master (immutable release artifact — never re-tagged); per release
> strategy decision A the version is bumped to `1.2.1` and re-released.
> Covers the 95 commits `v1.2.0..2b09fb1` by theme.

### Added

- Frontend full Chinese localization (i18n): command IDs rendered with Chinese
  names, fail-closed reason codes mapped (underscore/hyphen dual compatibility),
  evidence traces no longer surfaced, development-state traces removed
  (`ef4cbd2`~`99f766b`).
- AI engine & configuration baseline: LLM config persistence under Docker with
  loopback address hints (`e93db83`); cross-project competitive-unit analysis;
  proposal AI drafting (score points / writing approach / framework outline)
  with rule-based fallback (`783e306`, `131ef7b`, `d114565`); project basics
  intelligent parsing from tender text + bid-result registration (`9eb27bb`,
  `1d1abed`); custom AI Provider support with per-provider connectivity probe
  (`9b38db0`); formal configuration baseline anchored in git (`5835fdf`
  ~`35d8195`).
- Wave-2 AI Gateway runtime: provider dual-channel configuration
  (starsea/volcark), knowledge traceability + quality evaluation runtimes,
  external AI runtime extended to module_rewrite / bid_doc_parse capabilities
  (`fc732ed`~`93f22dd`).
- Proposal center: section-writing task packages as unified input for multiple
  executors (`ef390b2`) + external-executor result return via staging area
  (`d9ea7c4`).
- Deployment self-coherence: local production deployment config + route
  examples committed so deployment is reproducible from HEAD (`62f92eb`,
  `31f0df9`).

### Security

- bidops tenant member enforcement on ALL endpoints (D2③, `2b09fb1`): service
  layer cross-tenant assertions only proved "resource belongs to the declared
  tenant", not "caller belongs to that tenant" — any authenticated user could
  read/write across tenants by passing an arbitrary tenant_id. All endpoints
  (including GET) now enforce `resolve_tenant_for_user` (fail-closed; requested
  tenant_id is only a selector, membership derives from the server session;
  non-member → 404 without existence disclosure). Detail endpoints without
  tenant_id validate against the resource's own tenant. `_err` now passes
  HTTPException through unchanged (404/403 never degraded to 500).
  Regression: 6 new cases (path/query/body/detail/multi-member positive/
  members endpoints); full backend suite 2550 passed / 0 failed.
- V1.0-42 legacy→canonical write gate (user decision A, `7a488b2`): legacy
  collection writes targeting canonical BizProject now return 409
  `LEGACY_PROJECT_CANONICAL` + frontend error surface (`e4ae47d`) + e2e
  alignment (`86148ea`, `8e5e751`); CI browser-e2e baseline 6 failed → 0.
- Multi-tenant convergence fixes: default tenant unified to delivery tenant 3
  with 11 hardcoded TENANT=1 eliminated (`f168d9f`); request() globally
  injects X-Tenant-ID fixing 403s (`e787bae`); product retrieval converged to
  canonical + cross-tenant leak fixed (`1468954`); three residual
  multi-tenant defects fixed (`014f21f`).

### Fixed

- Cross-tenant / 500-class defects: home KPI no longer always zero
  (`0f932e5`); `/api/home` 500 from string bid_deadline (`5b3de54`);
  bid-knowledge identity/tenant resolution (`5cb8755`, `4d1814e`); dashboard
  converged to canonical BizProject eliminating 404 downgrades (`b67ba68`);
  commander workspace wired to canonical data source (`db066f9`).
- Mock removal: proposal center / project agent center / knowledge assets
  consume real APIs (`0a0d05b`, `8c05619`); sidebar fake count badge removed
  (`c122cfc`); unimplemented tender_ops steps no longer fake success —
  fail closed (`93b9672`).
- utcnow deprecation debt cleared repo-wide (`86a307d`); pg_smoke structure
  and relative assertions hardened (`6146958`); AI drafting 500 and duplicate
  score points fixed from production exposure (`783e306`); probe route moved
  ahead of `/ai-config/{kind}` shadowing (`9ee16d7`); backup image ships
  pg_dump 16 client and no longer returns 200 on failure (`e9a6b88`);
  unified boolean env parsing fixing observability never taking effect
  (`7993181`).

### Changed

- TD-13 inline-style convergence: CommanderWorkspace / CommercialCenter /
  BidAssemblyWorkspace route pages moved inline styles to `cw-*` / `cc-*` /
  `baw-*` semantic classes (`b3dc29a`, `20fa5ea`); zero-reference dead code
  and dev scaffolding removed, tsc full-pass for the first time (`3cf1cd3`).
- Legacy diagnostic entry hidden by default with admin toggle (`e42daa4`).

### Removed

- Orphan dead-code cluster (7 files) + import-broken
  `routers/api_bid_workflow.py` module (D2①②, user-adjudicated, `5c4fdca`):
  AIReviewCenter.jsx / AIAuditTimeline.jsx + AIReviewCard / AIOutputViewer /
  ApprovalDialog / RejectDialog / AuditTimeline components (no route, no
  reference, importing uninstalled `@arco-design/web-react`, absent from the
  build graph); `api_bid_workflow.py` imported a nonexistent `require_permission`
  symbol from auth (module crashed on import) and was never mounted —
  superseded by the V1.0-45 workflow engine.

## [1.2.0] - 2026-10-07

> Phase 32–37 — Canonical Business Domain Convergence (local delivery wave). Version
> frozen at `1.2.0`; `v1.2.0` tag present. Release covers canonical write-authority
> convergence of the core bid journey; legacy domains remain read-compatible.

### Added

- Phase 32 — Canonical entity bridge (`canonical_entity_links`) + legacy write-cutover
  switch (`LEGACY_WRITE_DISABLED`, reversible, endpoints preserved) + lightweight
  canonical domains (product / task / inquiry) (`133001`).
- Phase 33 — Structured Tender Analysis persistence: `tender_analysis` /
  `tender_analysis_versions` (CONFIRMED+TECHNICAL gate) + analysis→score/strategy links (`134001`).
- Phase 34 — Pricing & Quote Engine persistence: `quotes` / `quote_versions` /
  `quote_items` (server-side deterministic calculation, lock/snapshot) (`135001`, `135002`).
- Phase 35 — Product Selection & Indicator Matching: `product_selections` /
  `product_selection_versions` / `selection_candidates` (`source` carries `sourcing`) /
  `selected_product_snapshots` (immutable) (`136001`).
- Phase 36 — Bid Document Assembly: `bid_assemblies` / `bid_assembly_versions`
  (FROZEN) / `bid_artifacts` (hash) / `bid_package_snapshots` (`137001`).
- Phase 37 — Commercial Terms (minimum canonical commercial domain): `commercial_terms`
  (per-tender, DRAFT→SUBMITTED→APPROVED, server-derived approver, content digest)
  (`139001`); RBAC `commercial.read` / `commercial.write` added to `BIZ_ADMIN_PERMISSIONS`.
- Identity bridge security hardening + `biz_admin` minimal canonical authorization
  (tenant-scoped, no system-only permissions).

### Security

- Canonical write authority enforced through Identity Bridge → TenantUser → RBAC chain
  (fail-closed); legacy dual-write eliminated; cross-tenant access returns 404
  (existence non-disclosure).

## [1.1.0] - 2026-09-23

> Phase 22–28 + Local Runtime & Data Convergence + Phase 29 V1.1 RC Closure.
> Formally released as `v1.1.0` under explicit Release Authorization (code release
> only: version bump, release commit, annotated tag, GitHub Release). Production
> deployment, production DB migration, image publish, secrets/DNS and cloud changes
> are NOT authorized and were NOT performed.

### Added

- Phase 22 — Bid Execution Document Workspace backed by `bid_document_artifacts` (API `/api/v11`).
- Phase 23 — Formal Bid/No-Bid decision history and submission/result evidence.
- Phase 24 — Product/quote facts and immutable submission snapshots (migration `128001`).
- Phase 25 — External dispatch, lease claim, attempt/retry, idempotent submission contract (`129001`).
- Phase 26 — Submitted external result into Review → Simulation → Human Accept → Final chain.
- Phase 27 — Human-Accept/Final-gated knowledge deposit with external-attempt provenance.
- Phase 28 — Real WorkBuddy Desktop integration (claim → context → submit, Attempt #1 SUBMITTED),
  `ExternalDispatchCenter` page, 10 MCP tools, knowledge deposit provenance + `uq_kb_accepted_final` (`132001`).
- Local Runtime & Data Convergence — canonical local runtime `:18080` / PostgreSQL (single head `132001`),
  SQLite retired to read-only archive; auditable `scripts/migrate_sqlite_to_pg.py`.

### Security

- Phase 29 — `/api/v11` tenant guard hardening: server-derived tenant via `resolve_tenant_for_user`
  (client-supplied `tenant_id` is now only a selection hint, fail-closed).
- Phase 29 RC — External Dispatch identity boundary (Control Plane / Executor Data Plane):
  executor data-plane operations (`claim`/`heartbeat`/`submit`/`process`/`deposit`/`retry`) now
  reject human HTTP sessions (403); the only executor entry is the MCP authenticated executor
  contract (server-fixed `executor=WorkBuddy` + tenant/task scope). Control-plane `create`/`list`
  derive tenant server-side. 15 new identity-boundary security tests.

### Fixed

- Phase 29 RC — Removed fabricated business scores: `SelectionCenter` no longer shows a
  hardcoded `75 + compared_count*4` score or fixed selection reasons; `ProjectDashboard`
  no longer shows hardcoded AI advice scores. With no formal scoring data source these now
  render "待评估" (score unavailable). Guard test: `frontend/tests/no-hardcoded-score.test.tsx`.

### Accepted V1.1 Limitations (V1.2 product-depth candidates)

- `AnalysisCenter` is read-only (no write actions) — accepted V1.1 limitation; no fabricated
  data, no dead buttons, no broken routes.
- Price Analysis reuses the shared analysis implementation — accepted V1.1 limitation.
- Selection/AI-advice scoring data source is not yet integrated — surfaces render "待评估"
  until a real data source is wired (no fixed/placeholder numbers).

## [1.0.0] - 2026-09-19

### Added

- Tenant-isolated bidding operations, scoring, strategy, solution, result, and retrospective workflows.
- Provider/model-separated AI Gateway, Agent tools, workflow orchestration, RAG, and server-verified citations.
- Human confirmation gates for final results, knowledge deposit, and write-capable Agent tools.
- PostgreSQL/Alembic migration support, real backup/restore workflow, structured observability, and browser E2E coverage.

### Security

- System-level `platform_admin` isolation, tenant RBAC, identity bridge fail-closed behavior, and MCP task scope enforcement.
- Production password lifecycle, session expiry, login brute-force protection, secret references, least-privilege CI, and non-root containers.

### Verification

- Blocking backend, PostgreSQL, frontend, browser E2E, and Docker runtime CI gates.

[1.1.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.1.0
[1.0.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.0.0
