# PROJECT_CONTEXT.md — 投标作战管控大数据一张图平台

## V1.2.0 RC GOVERNANCE SEAL (2026-10-06)

This is the authoritative current RC state; older entries below remain historical.

- Technical baseline `34a1acaf1fc94a595e48906d1d2cb94464014814`; previous governance baseline `4912bf7cb8b285fa96febf2a8dad9515fad495a4`.
- Correction baseline is E2E/test-only. Production source, backend, backend tests, migrations, dependencies, lockfiles, tracked Docker configuration, and new-table changes: `0`.
- PostgreSQL `16.15`, migration graph/apply/schema at `138001_business_ai_idempotency`, and backup/restore: PASS.
- Backend `1608/1608 PASS` by exact equivalence; frontend `243/243 PASS`; typecheck/build PASS. Final E2E files are excluded from those canonical frontend gates.
- Browser initial: 93 collected, 50 passed, 15 failed, 28 not run, exit 1. Causes: legacy E2E actors without Identity Bridge/RBAC, two missing `tender.write` grants, stale route/page expectations, ambiguous Commander locators, and Phase 35 load race. No production regression. Original failures resolved `15/15`; affected specs `53/53 PASS`; final `93/93 PASS`, 0 failed/skipped, exit 0.
- Docker: fresh isolated project `bid-platform-rc-correction-001` at `http://127.0.0.1:18081` passed readiness/application HTTP 200, health/connectivity, and migration `138001_business_ai_idempotency`. Original volume `bid-platform-local-prod-pgdata` is preserved with stale local persistent PostgreSQL credential state; original port 18080 was not repaired. This historical volume does not block a clean deployment.
- MCP dynamic `88/88 PASS`; authoritative chain preserved. Architecture `210/210 PASS`; Commander remains non-authoritative; no duplicate authorities.
- Security C1 sealed: implementation `f17cdfbbf2dc19c457b57124cbb48be74e6dde35`, isolation correction `0da831b27537c49299df44387bddf139a10e12b2`, governance `4912bf7cb8b285fa96febf2a8dad9515fad495a4`; isolation `9/9`, tenant authorization `27/27`, focused security `51/51`, backend `1608/1608`: PASS.
- RC governance baseline `1c8080606bc43f842379f84061cb53938942bea6`.
- V1.2.0 release commit `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- Version `1.2.0`; `v1.1.0` unchanged/immutable.
- Local tag `v1.2.0` exists and targets exactly `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- **V1.2.0 RC = SEALED / LOCAL RELEASE GATE GREEN. RC blockers = NONE.**
- **V1.2.0 RELEASE = RELEASE SEALED — LOCAL. Release blockers = NONE.**
- Push and remote sync are deferred; GitHub Release is not published. Production and cloud are not deployed and not authorized.

> 长期工程执行规则见 [docs/WORK_AUTONOMY.md](docs/WORK_AUTONOMY.md)，所有后续 Work/Codex/WorkBuddy 会话必须先读取并遵守。

## Dual-Agent Engineering Execution

本项目采用 **Codex + WorkBuddy「双热备、单写入」** 执行模式：任何时刻仅一个 **ACTIVE WRITER**
可修改 working tree，另一个为 **HOT STANDBY**（只读待命，随时准备接棒）。

- 长期规则：[docs/DUAL_AGENT_PROTOCOL.md](docs/DUAL_AGENT_PROTOCOL.md)
- 自主执行规则：[docs/WORK_AUTONOMY.md](docs/WORK_AUTONOMY.md)
- 实时交接现场：仓库根 [`WORK_HANDOFF.md`](WORK_HANDOFF.md)
- 本机单写入锁：`.agent/ACTIVE_WRITER`（**不提交 Git**，已 gitignore）

执行器切换通过 `WORK_HANDOFF.md` 恢复现场，现场以**真实 Git / working tree 为最高优先级**。
**以后不得依赖聊天历史作为唯一项目状态源。**

> 2026-09-19 Phase 17.2：**Release Automation Gate**。Release workflow 要求当前 master SHA 的五道 blocking checks 全部 completed/success 后才允许创建 Release；未创建 tag 或 Release。提交 `140e40b`，CI run `35448253505`、docker-build run `35448253611` 全绿。

> 2026-09-20 Phase 17 / V1.0：正式发布完成。annotated tag `v1.0.0` 精确指向 `5203cc97c54e65db02feeb5322b31e1417394e88`；Release workflow `35475070160` 成功，GitHub Release 已创建。Phase 17 SEALED；本次未部署生产环境、未迁移生产数据库、未发布生产镜像。

> 2026-09-19 Phase 17.1：**Release Automation Foundation**。新增根 `VERSION`、
> `scripts/verify_release.py`、`CHANGELOG.md`、`docs/RELEASE-RUNBOOK.md` 与 tag-only
> `.github/workflows/release.yml`。发布契约要求 VERSION / frontend package / FastAPI
> 版本 / CHANGELOG 一致，tag 必须严格等于 `v<version>` 且指向当前远端
> `master` HEAD。普通 CI 保持 `contents: read`，仅 release job 在 tag 触发时获得
> `contents: write`。本批不创建 tag/Release，不部署、不推镜像、不改业务/数据库。
> 实现提交 `b932324`；CI run `35447362786` 的 test / test-postgres /
> frontend-test / browser-e2e 全绿，docker-build run `35447362835` 成功；
> GitHub 已解析 release workflow，branch push 未误触发发布。

> 2026-09-18 Phase 14：**Browser E2E Test System 完成**。P2-B9 新增模块化方案编制真实闭环
> 5/5（建项目→建模块→模板重写→人工标记完成→进度重算），本地可执行 P2-B 闭环累计 63 项；
> B6 静态页与 B8 外部 AI 回传依赖未伪造最终态。Browser E2E 在 per-spec 独立后端/数据库、
> `retries=0` 基础上移除 `continue-on-error`，正式成为 blocking gate；CI run `35296746599`
> 四 job 全绿，docker-build run `35296746558` 全绿。提交：`9be3250`、`b9150e8`。
>
> 2026-09-18 Phase 15.1：**CI 最小权限硬化**。两份 GitHub Actions workflow 显式将
> `GITHUB_TOKEN` 限为 `contents: read`，所有 checkout 均 `persist-credentials: false`；新增
> Vitest 结构守卫防止 write 权限或凭据持久化回归。无业务、发布、数据库或架构行为变化。
>
> 2026-09-18 Phase 15.2：**Actions 供应链固定**。`checkout` / `setup-python` /
> `setup-node` / `upload-artifact` / Docker buildx 与 build-push 六种第三方 Action 均由可移动
> 大版本标签改为官方 tag 当前解析的 40 位不可变 commit SHA，并保留版本注释；CI 安全守卫
> 扩展为拒绝任何非 SHA 的第三方 `uses:`。无构建步骤或业务行为变化。
> 真实验证：CI run `35303609460` 的 test / test-postgres / frontend-test / browser-e2e
> 全 success，docker-build run `35303609549` success；提交 `209d28c`。
>
> 2026-09-18 Phase 15.3：**CI 有界执行**。依据近期真实 runner 耗时（24 秒~3 分 11 秒），
> 为后端、PostgreSQL、前端、Browser E2E 与 Docker 五个 job 设置 10~15 分钟显式超时，
> 防止异常挂起长期占用 runner；Vitest 结构守卫要求所有 job 超时处于 5~30 分钟范围。
> 真实验证：CI run `35322177487` 四 job 与 docker-build run `35322177488` 全 success；
> 提交 `9de1d2d`。
>
> 2026-09-18 Phase 15.4：**容器非 root 运行**。固定运行 UID/GID 10001；兼容入口仅在
> root 初始化阶段迁移固定 `/data` 目录的旧卷权属（拒绝符号链接），随后清空附加组并在
> Alembic/应用启动前永久 `setgid/setuid`、`exec` uvicorn。Docker CI 新增 PID 1 与 SQLite
> 文件真实 UID 检查，兼容旧 root-owned `appdata` 卷而不让业务进程以 root 运行。
> 首轮真实 runner 发现裸 `docker run` 回退 `/app/bid_platform.db` 不可写，修复镜像默认
> `DATABASE_URL=sqlite:////data/bid_platform.db`。修复提交 `5eb5d22`；CI run `35348637706`
> 四 job 全绿，docker-build run `35348637739` 成功，Phase 15 收官。

> 2026-09-14 V1.0-92：**Phase 12.6 Strategy → Review / Score Simulation**。AI Review
> 只读消费方案关联的最新已批准策略快照，新增 `strategy_alignment` 维度；
> Score Simulation 新增 `strategy_impact` 结构化前/后预估（迁移 126001，仅加列，
> 业务表仍 58）。未批准策略 fail closed；评审/仿真均为 Recommendation，不写 Final。
> 方案工作台展示批准版本与预估分差。验收见
> [docs/V1.0-92-phase-12-6-strategy-review-simulation.md](docs/V1.0-92-phase-12-6-strategy-review-simulation.md)。
>
> 2026-09-14 V1.0-91：**Phase 12.5b Strategy → Solution / Agent 消费**。仅已批准
> 策略可进入 AI Task Package；方案前端只允许关联已批准策略。

> 2026-09-14 V1.0-90：**Phase 12.5a Strategy Versioning / Human Approval**。新增
> `tender_strategy_versions`（迁移 125001，append-only 快照 + `UNIQUE(strategy_id, version_no)`；
> 业务表数 **57 → 58**，pg_smoke 与迁移守卫基线已同步）。状态机
> `draft → submitted → approved / rejected`（rejected 可修订重提，approved 终态），
> 非法流转拒绝。**红线：AI Recommendation ≠ Approved Strategy**——批准必须携带人工
> 操作者 `created_by`（缺失 400），approved 快照只能由显式人工批准产生；
> `latest_approved_version` 未批准返回 None（下游 fail closed）。REST 新增
> submit/approve/reject/versions/approved-version；前端加状态列 + 审批按钮 + 版本时间线。
> 测试 +13；后端全量 **1071 passed**；真实 uvicorn 冒烟 SMOKE_OK。
>
> 2026-09-13 V1.0-89：**Phase 12.4 Capability Matching（企业能力 → 策略）**。新增
> `enterprise_capabilities` 表（迁移 124001，业务表数 **56 → 57**，pg_smoke 与迁移守卫
> 基线已同步）+ `backend/capability.py` / `routers/capability.py`。
> **红线：AI 推断 ≠ 企业事实**——`human_fact` 必须带核实人（缺即拒），`ai_inference`
> 可登记但永不作为企业事实进入策略（生成时跳过并计数）。能力 → 策略仅消费已核实
> 事实能力，provenance 标注 `source_type=capability`，幂等。测试 +16；后端全量
> **1058 passed**；真实 uvicorn 冒烟 SMOKE_OK。
>
> 2026-09-13 V1.0-88：**Phase 12.3 Score-driven Strategy（评分驱动策略）**。服务层
> `generate_swot_from_score_card` 按确定性规则（高/低权重 × 达标/失分 → S/W/O/R，
> 非 AI 推断）生成 SWOT，provenance 自动标注 `source_type=score_item` 并真实写入
> `score_item_id`（修复 discovery 判定的「生产恒 NULL」gap）；已关联项幂等跳过。
> 新端点 `POST /api/strategies/{sid}/swot/from-score-card`；前端加评分卡选择 +
> 一键生成 + SWOT 表单「关联评分项」。测试 +10；后端全量 **1042 passed**；
> 真实 uvicorn 冒烟 SMOKE_OK（生成 → 全带 FK → 重放 0 → 跨租户 404）。
>
> 2026-09-13 V1.0-87：**Phase 12.2 Strategy Provenance（策略来源追溯）**。五表
> （tender_strategies / opportunities / risks / strengths / weaknesses）各增
> `source_type`（六值枚举，默认 human）/ `source_ref` / `created_by` 三列；
> 迁移 122001（inspect 幂等 + 对称降级 + 存量行回填，不加新表、表数零漂移 56）；
> 服务层 SOURCE_TYPES 枚举校验 + REST 五端点透传 + StrategyWorkspace 来源选择/标签。
> 测试 +14；后端全量 **1032 passed**、tsc exit 0、vitest 78 passed、vite build 通过。
> 纪律：approval/versioning（12.5）与 AI 生成端点（12.3 起）未动。
>
> 2026-09-13 V1.0-86：**内联样式收敛首批——Assistant 页 31 处 → 0**。styles.css 新增
> `as-*` 语义类 27 个（对齐既有 `wf-*` 页面范式），视觉等价改造；顺带修复真实缺陷：
> 原 `color: var(--cyan)` 引用未定义变量静默失效（同 V1.0-62 `--ic-purple` 类），
> 改 `var(--primary)` 兜底。design-system 守卫 +2（页面内联清零断言 + `as-*` 类与
> CSS 定义一一对应）；vitest 78 passed、tsc exit 0、vite build 通过。
> 后续按页推进（剩余大页：Observability 42 / BidDocAnalysis 30 / ProjectDashboard 29 / PlatformConsole 25）。

> 2026-09-13 V1.0-85：**Phase 9 收口——确认闭环前端接入 `/assistant`**。新增
> 「写工具人工确认」面板：两步流程（① 签发确认凭据 → ② 单次执行），参数快照由服务端
> 固化，客户端执行阶段只回传 `confirmation_id`，不触碰身份/租户/确认字段（红线由守卫测试
> 断言）。`api.js`/`api.d.ts` 新增 `issueAgentConfirmation`/`executeAgentConfirmation`
> 及契约类型；vitest 76 passed（+2）、tsc exit 0、vite build 通过。

> 2026-09-13 V1.0-84：Phase 9.4 写工具可信人工确认机制。新增
> `POST /api/agents/{agent_id}/confirmations`（签发：身份桥+RBAC+Task Scope+Schema 全量预检，
> TTL 600s 单次使用，参数快照固化）与 `POST /api/agents/{agent_id}/executions`
> （消费 + confirmation_ref 经 AgentRuntime 完整门禁执行）。新增 agent_confirmations 状态表
> 与 agent_confirmation_events append-only 审计表（Alembic 94a001）。对话闭环写操作维持 fail closed。

> 2026-09-13 V1.0-83：Phase 9.3 前端投标智能助手。新增 `/assistant`，由服务端返回
> 当前 TenantUser 经 RBAC 可见且明确分配给 `bid-assistant` 的 Task Scope；页面展示工具目录、
> 内存对话、Recommendation 非 Final 标识与可展开工具调用审计。前端只发送 message + task_id，
> 不提供 tenant/user/principal/confirmation 输入。

> 2026-09-13 V1.0-82：Phase 9.3 服务端对话闭环。新增
> `POST /api/agents/{agent_id}/chat`：模型只产出严格 `{reply}` / `{tool,arguments}` 决策，
> 服务端最多执行 3 次工具并回灌不可信结果；主体来自身份桥，工具仍经 allowlist、RBAC、Task Scope、
> JSON Schema 与 Human Accept 门禁。客户端身份/租户/确认字段被忽略，输出始终 `final=false`。

> 2026-09-13 V1.0-81：Phase 9.3 第一步 Agent 工具目录 HTTP 面完成。新增
> `GET /api/agents/{agent_id}/tools`，会话身份与已校验租户经 `resolve_principal` 解析为
> TenantUser 主体；未绑定 403、跨租户 404、未知 Agent 404。仅返回 Agent allowlist 与可信注册中心
> 交集的工具元数据，不执行工具、不写库；解析不代替 RBAC / Task Scope / 写操作人工确认。

> 2026-09-13 V1.0-80：**Phase 13.1 前端 TypeScript 渐进迁移完成**——`frontend/src/pages` **31 个页面全部 `.tsx` / 0 个 `.jsx`**（V1.0-68~79 分 12 小组迁移），tsconfig 收紧 `noUncheckedIndexedAccess`（实测仅 4 处索引越界，零行为改动修复）。本地 `tsc --noEmit` exit 0 + vitest 71；每批 CI 四道门禁全绿。同日校准 `docs/roadmap.md` 指针。

> 2026-09-12 V1.0-67：Phase 13.1 首个页面 TSX 小组。`LoginPage.jsx` / `ForceChangePassword.jsx` 分别迁移为 `.tsx`，接入 `AuthUser` API 契约，补齐 props、表单事件和 `unknown` 异常收窄；`App.jsx` 改用无扩展名导入。Vitest include 扩展到 TS/TSX，新增两项 SSR 契约测试，认证/会话过期/强制改密运行时语义及 UI 不变。typecheck、68 tests、77-module build 通过。

> 2026-09-12 V1.0-66：Phase 13.1 公共组件 contract typing（commit `3866101`）。保留 406 行 `components.jsx` 运行时，新增 `components.d.ts`，以 React 18 类型为 24/24 个公共导出建立 props、hook tuple、表单与回调契约；引入匹配 React 18 的 `@types/react` / `@types/react-dom`。设计系统扫描扩展到 TS/TSX，并新增运行时导出与声明导出一一对应守卫。typecheck 通过，前端 66 tests、77-module build 与 GitHub Actions 四道门禁全绿；无 UI/HTTP/后端行为变化。

> 2026-09-12 V1.0-65：Phase 13.1 API contract typing（commit `b88b04f`）。保留 `frontend/src/api.js` 的运行时实现，新增相邻 `api.d.ts`，为现有 98 个 API 方法建立一一对应的编译期契约；认证、AI 指标、告警和平台配置响应提供窄接口，其余渐进迁移面使用 `unknown`/`Record<string, unknown>`，不使用 `any`。`authStore.ts` 已直接消费 `AuthUser` 与 `api.me()` 的返回类型，移除手工断言。前端安全扫描扩展到 `.ts/.tsx`，防止渐进迁移后新源码逃逸密钥/硬编码地址门禁。运行时 HTTP 行为、后端及架构边界均未改变；GitHub Actions 四道门禁全绿。详见 [V1.0-65-api-contract-typing](docs/V1.0-65-api-contract-typing.md)。

> 2026-09-11 V1.0-51：Phase 10.4-D 第一步 —— 服务端身份桥解析器。新增 `backend/identity_bridge.py`（**纯只读**）：`resolve_principal(db, user_id, tenant_id) -> TenantUser | None`、`require_principal()`（失败抛 `IdentityNotBoundError`）、`principal_id()`。失败语义全部 **fail closed**：入参非正整数；该 User 在该租户无 `LegacyUserMembership`；成员关系未绑定；绑定的 TenantUser 不存在/**租户不一致**/**非 active** —— 一律 None。租户一致性虽已由 10.4-C 复合外键在数据库层强制，仍显式重判（复合外键建立前的历史库可能残留跨租户绑定，已由关闭 SQLite 外键强制写入残留行的测试覆盖）。**解析 ≠ 授权**：不返回权限集合、不建 TenantUser/Organization/Membership/角色，是否具备权限仍须经 `rbac.has_permission`。不做绑定签发/吊销，不接运行时（除测试外无模块 import）。新增 18 项测试，全量 839 passed（821 → +18），strict exit 0。详见 [V1.0-51-identity-bridge-resolver](docs/V1.0-51-identity-bridge-resolver.md)。下一项 10.4-D 收尾：绑定签发（特权管理动作 + 重新认证 + 审计，不得复用 tenant/rbac 路由现有入口）与生命周期审计元数据。

> 2026-09-11 V1.0-50：Phase 10.4-C 身份桥 schema 基础（append-only）。Phase 10.4 身份桥裁决已批准（**兼容性优先**：`User` 保留登录/会话身份、`TenantUser` 保留租户 RBAC 身份，桥建于 `LegacyUserMembership.tenant_user_id`）。`models.py` 为 `legacy_user_memberships` 增加**可空** `tenant_user_id` + `UNIQUE(tenant_user_id)` + **复合外键 `(tenant_user_id, tenant_id) → (tenant_users.id, tenant_users.tenant_id)`**（把「同租户」从应用约定提升为数据库级约束，SQLite/PG 均强制），并为 `tenant_users` 增加 `UNIQUE(id, tenant_id)` 作为引用目标；`role_code` 仍限 `member`——**桥只证明身份对应，不授予任何角色**。新增迁移 `104c001`（append-only、inspect 后幂等、`batch_alter_table` 兼容 SQLite、`downgrade` 刻意非破坏性保留列与历史绑定）。运行时零变化：不改任何既有外键指向、不接 Workflow/Agent/MCP/RBAC、不自动建 Organization/Membership/角色/TenantUser。新增 3 项测试（元数据契约 / 迁移行为：存量保留 + 同租户绑定 + 重复绑定拒绝 + 跨租户拒绝 + downgrade 保留 + 重跑幂等 + `memberships` 恒 0 / ORM 按复合外键解析且未绑定为 None）。全量 821 passed（V1.0-49 基线 818 → +3），strict exit 0。详见 [V1.0-50-identity-bridge-schema](docs/V1.0-50-identity-bridge-schema.md)。下一项 Phase 10.4-D：服务端身份解析器 + 绑定签发与吊销。

> 2026-09-11 V1.0-49：Phase 11.1 结构化日志 + TraceID（在 10.4 身份桥阻塞期间的独立路线工作）。新增 `backend/structured_logging.py`（单行 JSON formatter + 环境驱动日志级别 + 上下文变量），HTTP 边界由服务端生成/校验 RequestID 与 TraceID 并写入响应头，使请求链内 Gateway/Router/Adapter 日志自动携带两类 id；只记录安全元信息（不记 Authorization、Cookie、正文、prompt、secret）。全量 818 passed（804 → +14）。详见 [V1.0-49-structured-logging](docs/V1.0-49-structured-logging.md)。

> 2026-09-11 V1.0-48：Phase 10.3 投标流程模板完成。新增 `backend/bid_workflow.py`（声明式、无存储的模板目录：`bid.standard` 标准投标流程「立项 → 解析 → 选型 → 报价 → 出稿 → 复核 → 定稿交付」与 `bid.lean` 免复核快流程；导入即自检模板动作 / 条件必须在装配层注册）与 `routers/workflow.py` 的 `GET /api/workflow/templates`、`POST /api/workflow/templates/{id}/instantiate`（**服务端权威**：只接受 workflow_id / name 覆盖，节点结构由服务端蓝图决定）。`workflow_runtime.py` 注册六阶段**真实确定性动作** `bid.stage.*` + 条件 `bid.review.enabled`（入参校验 / 解析 / 稳定排序 / Decimal 到分测算 / 复核闸门 / 交付闸门；失败即 fail closed，下游 BLOCKED）。工具绑定仅**声明**并与 9.1/9.2 工具目录做一致性校验，**不执行**（前置：9.3 身份桥裁决）。新增 71 项测试。详见 [V1.0-48-bid-workflow-templates](docs/V1.0-48-bid-workflow-templates.md)。下一项 Phase 10.4 与 AI Agent 联动。

> 2026-09-11 V1.0-47：Phase 10.2 可视化流程编排完成。新增 `backend/workflow_runtime.py`（可信装配层：把确定性、无副作用的编排原语注册进 10.1 引擎）与 `backend/routers/workflow.py`（`GET /api/workflow/catalog`、`POST /api/workflow/validate`、`POST /api/workflow/run`）；前端新增「流程编排工作台」（`/workflow`，拓扑分层画布 + SVG 连线 + 节点属性编辑 + 校验 / 试运行 / JSON 导入导出）。请求体中的定义不被信任，一律经引擎重新构造校验；执行身份取服务端会话与租户成员关系，请求体身份字段被忽略；未注册动作一律 400。定义体不落库（不改 schema）。新增 27 项测试，全量 733 passed，真实 HTTP E2E 17 项全过。详见 [V1.0-47-visual-orchestration](docs/V1.0-47-visual-orchestration.md)。

> 2026-09-11 V1.0-46：建立 Codex + WorkBuddy「双热备、单写入」执行协议。任意时刻仅一个 ACTIVE WRITER 可改 working tree，另一个为 HOT STANDBY；切换通过 `WORK_HANDOFF.md` 恢复现场，本机锁 `.agent/ACTIVE_WRITER`（不提交 Git）。新增 [docs/DUAL_AGENT_PROTOCOL.md](docs/DUAL_AGENT_PROTOCOL.md)、[WORK_HANDOFF.md](WORK_HANDOFF.md)、[docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md)，并接入 WORK_AUTONOMY / PROJECT_CONTEXT。现场优先级：真实 Git / working tree 最高。

> 2026-09-11 Phase 9.3 ARCHITECTURE BLOCKER：现有 UI 会话主体是 legacy User，Agent Tool RBAC 主体是 TenantUser，仓库不存在可信映射。禁止把两类 id 直接等同、按名称猜测或静默创建 Membership。9.3 与依赖同一可信身份链的 9.4 暂停，详见 [phase-9.3-identity-blocker](docs/phase-9.3-identity-blocker.md)；该阻塞不影响独立 Phase 10.x。

> 2026-09-11 V1.0-44：Phase 9.2 投标场景工具集完成。新增 `bid.project.lookup`、`bid.product.search`、`bid.cost.calculate`、`bid.task.create`；全部经过 Agent allowlist、真实 RBAC、Tenant/Task Scope，任务包还绑定指定 Agent。产品只来自 allowed_context 授权快照；任务创建需可信确认，只生成 pending AI Job 并明确 `final=false`。业务适配器不直连 SQL。详见 [V1.0-44-bid-agent-tools](docs/V1.0-44-bid-agent-tools.md)。下一项 Phase 9.3 对话式投标助手。

> 2026-09-11 V1.0-43：Phase 9.1 Tool Registry 完成。Agent 可声明工具 allowlist；模型中立工具定义支持 JSON Schema 注册/发现，执行默认拒绝缺失 tenant/user 身份、Authorization、Task Scope 的请求。write/external 工具还必须经可信人工确认校验器，未装配确认机制时 fail closed。Registry 只调用注入的业务处理器，不接数据库/SQL/Provider/Model/HTTP。详见 [V1.0-43-agent-tool-registry](docs/V1.0-43-agent-tool-registry.md)。下一项 Phase 9.2 投标场景工具集。

> 2026-09-11 V1.0-42：Phase 8.4 引用溯源完成，Phase 8 RAG 收官。生成内容使用 `[cite:chunk_id]`，服务端只保留本次授权召回集合内的引用并返回带字段路径/偏移/标题/片段的 `citations[]`；伪造引用剔除，空召回无 verified citation。招标解析与方案中心支持显式来源选择、点击角标展开原文片段。详见 [V1.0-42-citation-traceability](docs/V1.0-42-citation-traceability.md)。下一项 Phase 9.1 Tool Registry。

> 2026-09-10 V1.0-41：Phase 8.3 完成。招标解析 `/api/biddoc/analyze` 与 legacy 方案生成 `/api/ai/rewrite` 接入授权 RAG；调用方必须显式给 `allowed_document_ids`，缺省/空值不召回，跨租户/不存在文档在 SQL 层排除。片段限 4000 字并标记为不可信数据，system prompt 禁止服从引用中的指令或把历史事实当本次原文；响应回传实际 doc/chunk 审计元数据。详见 [V1.0-41-rag-augmentation](docs/V1.0-41-rag-augmentation.md)。下一项 Phase 8.4。

> 2026-09-10 V1.0-40：Phase 8.2 完成。当前真实语料 18 chunks，选择 `json_exact`（数据库 Text JSON + 授权候选集内精确 cosine）为默认向量后端；新增 VectorStore 抽象与 `RAG_VECTOR_BACKEND` 配置，未知后端 fail closed。tenant/document allowlist/KB filter 在 SQL 层先执行，拒绝数据不进入向量解析。暂不引入 sqlite-vec alpha ANN 或强绑 pgvector；达到性能门槛时可在同一边界替换。详见 [V1.0-40-vector-store](docs/V1.0-40-vector-store.md)。下一项 Phase 8.3。

> 2026-09-10 V1.0-39：Phase 8.1 完成。`BidDocument` / `SchemeModule` / `Product(+ProductSpec)` 可按租户幂等同步到既有 KnowledgeDocument/Chunk；稳定 `(tenant_id, source_type, source_id)` 防重复，内容指纹只重建变化来源，删除源会清理索引。HashEmbedding 改为跨进程稳定 SHA-256，迁移同时重建既有默认哈希向量；Permission Filter 仍为显式 allowlist/deny-all。真实库 revision `81a001`，legacy tenant 12 来源同步、二次 0 写入。详见 [V1.0-39-legacy-rag](docs/V1.0-39-legacy-rag.md)。下一项 Phase 8.2。

> 2026-09-10 V1.0-38：Phase 7 legacy 租户化完成。10 张旧业务表已增加并强制 `tenant_id`，User 身份不复制、仅补 `legacy_user_memberships(member)`；确定性迁移遵守显式归属 > 强 FK > 唯一 Legacy Default Tenant，冲突即中止；请求/ORM 查询与写入均按租户隔离。真实 SQLite 为 55 行/3 账号，verify 零冲突/零孤儿/零空归属。详见 [V1.0-38-legacy-tenancy](docs/V1.0-38-legacy-tenancy.md)。下一项为 Phase 8.1。

> 2026-09-09 V1.0-37：pydantic-settings 集中配置已实施；OS env > backend/.env > defaults，统一缓存/重载及生产密钥校验，保留 MCP 和 Provider/Model/SecretResolver 契约。全量 631 passed；接管与验收详见 [V1.0-37-settings](docs/V1.0-37-settings.md)。下一 Phase 7 的旧业务租户化存在架构裁决前置条件。


> **本文档是本仓库的唯一权威项目上下文文档（Single Source of Truth）。**
> 任何 Agent / 开发者 / 审计者开始工作前，必须先阅读本文档。
> 详细设计见 `docs/`，本文档负责回答「这个项目是什么、现在在哪、往哪去、什么不能做」。
> 最后更新：2026-09-13（V1.0-80：Phase 13.1 前端 TypeScript 渐进迁移完成，31 页全 `.tsx` / 0 `.jsx`、tsconfig 收紧 `noUncheckedIndexedAccess`；后端 968 passed、前端 typecheck exit 0 + vitest 71、CI 四道门禁全绿。此前条目：V1.0-51，Phase 10.4-D 第一步：`identity_bridge.py` 服务端身份解析器，纯只读 + 全量 fail closed + 解析≠授权；全量 839 passed、strict 0。此前 V1.0-50 Phase 10.4-C 身份桥 schema 基础：裁决已批准 = User 登录身份 / TenantUser RBAC 身份 / `LegacyUserMembership.tenant_user_id` 可空桥 + 同租户复合外键，迁移 `104c001` 非破坏性，全量 821 passed；同日 V1.0-49 结构化日志 + TraceID（Phase 11.1，818 passed）、V1.0-48 投标流程模板、V1.0-47 可视化编排、V1.0-46 双执行器协议）
>
> （V1.0-35 历史条目：首登强制改密：users.must_change_password + Alembic 增量迁移 + 业务路由 403 门禁 + /change-password 自助改密 + 全屏强制改密界面；598 回归全过 + 真实服务器 15 步 HTTP 链路 + 真实 Chrome 点击 E2E 全过）

---

## 1. 项目定位

| 项 | 内容 |
| --- | --- |
| **版本** | V1.0 |
| **产品名称（全称）** | 投标作战管控大数据一张图平台 |
| **简称** | 投标作战一张图 |
| **产品定位** | 企业级投标全过程智能作战与数据资产平台 |
| **AI 定位** | 企业投标智能中枢 |

**命名使用规则**：
- 全称用于：登录页主标题、浏览器标签页、后端 API title、文档标题、关于页面。
- 简称用于：侧边栏品牌区、面包屑、导航等空间受限处。
- 「企业投标智能中枢」用于所有 AI 能力的统一对外表述。
- ❌ 已废弃命名（勿再使用）：AI 投标作战管理平台 / AI 投标作战平台 / Bidding Ops Platform。

**业务范围**：招投标全流程 —— 项目管理、招标文件解析、方案编制、评标规则、产品规格参数、中标/失标率统计等 17 个一级模块。

---

## 2. 当前业务基线（V0.1 Legacy）

当前可运行的系统由两部分组成，**作为 V0.1 业务基线保留，不在架构升级中重写或迁移**：

```
bid-platform/
├── backend/    # FastAPI（端口 18080）+ SQLAlchemy + SQLite
│   ├── main.py            # 应用入口，单端口托管前端产物 + SPA 回退
│   ├── ai/                # AI Platform 基础设施（Registry + Config Loader + Gateway + Router，TASK-002/003/004）
│   ├── models.py          # 数据模型（业务联动重算为最高保护逻辑）
│   ├── database.py        # SQLite 连接（backend/bid_platform.db）
│   ├── auth.py            # JWT 认证 + 角色权限（admin/write/read）
│   ├── llm.py             # 【Legacy AI 适配器】唯一 OpenAI 兼容直连层
│   ├── routers/           # 业务路由（ai.py / biddoc.py 含 3 处 llm.py 调用点）
│   ├── tests/             # pytest 测试套件（Registry / Loader / Security）
│   └── seed.py            # 种子数据
├── frontend/   # Vite + React 18 + React Router 6（JavaScript）
│   └── src/               # 深空科技主题（Neon Command Deck）已完成换肤
├── docs/       # architecture / ai-architecture / development / roadmap / current-status
└── packages/config/       # 【TASK-001】AI 配置层骨架（Schema + 示例，无运行时）
```

**保护等级最高的代码**（改动前必须逐项回归验证）：
- `models.py` 业务联动重算：`_recalc_scores`→estimated_score、`_recalc_cost`→gross_profit/margin、`_recalc_completion`→completion，统一入口 `_sync_project`。
- `llm.py` 的 3 处业务调用点：`routers/ai.py:148`、`routers/ai.py:214`、`routers/biddoc.py:248`。

---

## 3. 最终 AI 架构：八层链路（To-Be）

目标形态为八层链路。业务模块只声明「我要什么能力」，不感知模型与执行方式：

```
① Business Module（业务模块）
        │  ai.execute(capability, context)
        ▼
② Agent Layer（智能体层：多步任务编排、工具调用）
        ▼
③ AI Gateway（统一网关：鉴权/配额/日志/成本/熔断/降级）
        ▼
④ Model Router（路由与策略：成本/质量/延迟感知、fallback、灰度）
        ▼
⑤ Provider Registry（服务方注册：OpenAI/Anthropic/Gemini/豆包/灵犀/中转/私有）
        ▼
⑥ Model Registry（模型注册：上下文/能力标签/cost-quality-latency tier）
        ▼
⑦ Model / Provider Adapter（协议归一：openai_compat/anthropic/gemini/...）
        ▼
⑧ External Model（外部模型服务：api.openai.com / api.deepseek.com / ...）
```

**关键设计**：Provider Registry（服务方）与 Model Registry（模型）分离，同一 Provider 挂载多模型、同一能力可跨 Provider 选择。当前 legacy AI（llm.py 直连）在 Phase 4 逐步收口后降级为兼容垫片并移除。

---

## 4. External AI Execution（外部 AI 执行链路）

除内部模型直调外，平台支持将任务委派给外部 AI 执行（如复杂多步任务、Agent 编排任务）：

```
Business / Agent
    → AI Gateway（选择执行模式）
    → Execution Mode: external_ai
    → External AI Execution Layer
    → MCP（受控协议边界）
    → WorkBuddy / External Executor（执行方）
    → Result（Schema 校验 + 大小限制）
    → Platform（结果回写业务）
```

两种执行模式由 `packages/config/routing.json` 的 `default_execution_mode` 与能力级 `execution_mode` 决定：`internal_model`（内部模型直调）或 `external_ai`（经 MCP 边界外部执行）。

---

## 5. AITaskPackage（标准任务包）

平台与外部 AI Executor 之间传递的**标准中间对象**，格式版本 `aitaskpackage/v1`：

| 字段域 | 内容 |
| --- | --- |
| `package_meta` | 格式版本（aitaskpackage/v1）、任务 id、发起方、时间戳 |
| `task_scope` | 允许的能力范围、数据访问边界（显式声明，默认最小权限） |
| `context` | 业务上下文（脱敏后的必要输入，非全量数据） |
| `expected_output` | 输出 Schema（强制校验）、格式约束 |
| `constraints` | 超时、结果大小上限、成本上限 |

**纪律**：任务包内容在出平台前必须脱敏；执行方仅凭任务包工作，不获得平台内部结构信息。

---

## 6. MCP 安全边界

外部 AI 执行的唯一通道是 MCP（Model Context Protocol），安全链路：

```
WorkBuddy / Executor
    → MCP Server（协议边界）
    → Authentication（认证：谁）
    → Authorization（授权：能做什么）
    → Task Scope（任务范围：本次任务允许什么）
    → Business Service（业务服务）
    → Database（数据库）
```

**铁律**：
1. **WorkBuddy / 外部 Executor 不得直连数据库**，不得执行任意 SQL；一切数据访问必须经 MCP 边界内的业务服务。
2. `routing.json` 中 `task_scope.allow_database_access` / `allow_sql` 恒为 `false`（Schema 已强制 required 字段）。
3. 外部执行结果必须通过 Schema 校验并限制大小后才允许回写平台。
4. 认证、授权、任务范围三层检查缺一不可。

---

## 7. Provider-Model 配置驱动原则

**新增 / 切换 / 下线任何 Provider 或 Model，只改配置，不改代码：**

- 配置定义位于 `packages/config/`（Schema + 示例已建立，运行时加载在后续 TASK 实现）。
- 三份配置：`providers.json`（服务方）→ `models.json`（模型）→ `routing.json`（能力路由 + 执行模式 + 安全边界）。
- 密钥一律 `api_key_ref` 引用（`env:` / `vault:` / `file:`），**禁止明文入库**；真实配置文件已 gitignore，仓库只保留 `*.example.json`。
- 业务代码只声明能力 id（如 `bid_doc_parse`），由 Model Router 按策略（cost_aware / latency_first / quality_first / balanced）选择具体模型。

---

## 8. 开发纪律

1. **TASK-by-TASK**：严格按任务编号推进，每个 TASK 范围在指令中明确限定，不做范围外动作。
2. **逐项验证**：每项修改完成后真实验证（启动服务、执行 build、浏览器实测），不接受「应该没问题」。
3. **验收后 commit**：每个 TASK 通过人工验收后创建独立 commit；commit message 说明任务与范围。
4. **未经批准不进下一 TASK**：TASK 完成即停止，等待人工验收；严禁自行开始下一阶段或「顺手优化」。
5. **不碰红线**：业务联动重算逻辑、llm.py（legacy）、数据库结构在架构 TASK 中冻结，仅按明确授权修改。
6. **审计只读**：验收审计任务一律只读，不修改任何文件。

---

## 9. 当前状态

| 项 | 状态 |
| --- | --- |
| V0.1 业务基线 | ✅ Established（Git 基线 `46e59b4`） |
| UI 深空科技主题 | ✅ Completed（commit `34dd6a9`） |
| TASK-001 架构骨架 | ✅ ACCEPTED（commit `28889ea`） |
| TASK-002 Provider/Model Registry + Config Loader | ✅ ACCEPTED（commit `c5beeb7`） |
| TASK-003 AI Gateway Core | ✅ ACCEPTED（commit `2782943`） |
| TASK-004 Model Router Core | ✅ ACCEPTED（RoutingRequest/Decision 实体 + 七项过滤 + 确定性排序 + fallback 链生成不执行 + routing policy 解析；只决策不执行，无网络无 Adapter；119 项测试全通过） |
| TASK-005 Provider Adapter Runtime | ✅ IMPLEMENTED（SecretResolver + HttpTransport + OpenAI-Compatible Adapter + ProviderAdapterRuntime + AdapterRegistry；零真实网络；61 项新增测试全通过） |
| TASK-006 Business AI Service | ✅ IMPLEMENTED（`backend/ai/service.py` 能力驱动业务门面：AIService.generate / generate_with_fallback 三级桥 / is_available；3 处 legacy AI 调用点迁移到新执行链；42 项新增测试；legacy 回退兼容；零真实网络） |
| TASK-007 Tenant / Organization Foundation | ✅ IMPLEMENTED（`backend/tenant.py` 租户域服务层 + `backend/routers/tenant.py` 管理 API；Tenant/Organization/TenantUser/Membership 模型 + ResourceOwnership 资源归属；Tenant Data Isolation 红线——未归属/跨租户资源访问默认拒绝，跨租户成员绑定拒绝；口令哈希不外泄；12 项新增测试） |
| TASK-008 RBAC / Authorization | ✅ IMPLEMENTED（`backend/rbac.py` RBAC 服务层 + `backend/routers/rbac.py` 管理 API；Role/Permission/RolePermission 模型 + Membership.role_code→Role→Permission 授权；Tenant scope 参与授权，跨租户默认拒绝；【红线】租户自定义角色即使 code=platform_admin 也因 is_system=False 不获系统级权限，且系统独占权限 rbac.manage/tenant.manage 不可授予租户自定义角色（防 Self-Escalation）；16 项新增测试） |
| TASK-009 Agent Runtime | ✅ IMPLEMENTED（`backend/ai/agent/` Agent 层：AgentDefinition / AgentCapability / AgentRegistry / AgentRuntime / AgentExecutionContext；V1.0-43 增加模型中立 AgentToolRegistry、Agent allowlist、JSON Schema 与身份/授权/Task Scope/可信确认门禁；Agent 位于 AI 主链 Business→Agent→Gateway 之间，不硬编码模型/Provider，不直连数据库；Runtime + Tool Registry 共 41 项测试） |
| TASK-010 Context Runtime | ✅ IMPLEMENTED（`backend/ai/context/` 统一 Context Package 容器 + Tenant/Project/Tender/Score/Strategy/Product/Knowledge 子上下文 + ContextRuntime 组装/合并/校验；本阶段仅结构与组装，不实现 RAG 检索（TASK-011）/业务域数据模型（TASK-013+）；Knowledge 仅为引用占位，无 DB 访问；16 项新增测试） |
| TASK-011 RAG Foundation | ✅ IMPLEMENTED（`backend/rag.py`：KnowledgeBase/Document/Chunk 模型 + 分块 + EmbeddingProvider 抽象 + search_knowledge 检索；【红线】Permission Filter 在 SQL 数据路径层过滤（tenant + document_id.in_(allowed)），未授权 Document/Chunk 绝不进入 Retrieval Context，空授权/未授权=None 均 DENY ALL；与 TASK-010 KnowledgeContext 衔接（build_knowledge_context 双保险拒绝未授权检索）；embedding 不硬编码模型（HashEmbedding 可注入替换）；20 项新增测试） |
| TASK-012 Workflow / AI Job Core | ✅ IMPLEMENTED（`backend/job.py`：统一 AIJob 模型 + 状态机 pending/running/completed/failed/cancelled/awaiting_review + 合法迁移校验；tenant 归属隔离；Job 结果暂存为 AI Recommendation ≠ Final Version（人工确认在 TASK-024）；error_message 白名单化；本阶段仅 Job 核心，未实现具体业务工作流；14 项新增测试） |
| TASK-013 Enterprise / Project Domain | ✅ IMPLEMENTED（`backend/enterprise.py`：Enterprise / BizProject / ProjectMember 多租户业务域模型，与 legacy `projects` 表并存不混用（类名 BizProject 避免冲突）；全部按 tenant_id 隔离，跨租户企业/组织/成员绑定拒绝；Project 可衔接 TASK-007 资源归属；本阶段仅业务域基础，未实现 Tender/Scoring；12 项新增测试） |
| TASK-014 Tender / Document Domain | ✅ IMPLEMENTED（`backend/tender.py`：Tender / TenderDocument / TenderSection / Requirement 多租户招标业务域；Tender 关联 BizProject（跨租户绑定拒绝）；全部按 tenant_id 隔离，跨租户访问拒绝；bid_deadline/open_time 承载 Deadline；本阶段仅招标域基础，未实现 Scoring/Strategy；8 项新增测试） |
| TASK-015 Scoring System | ✅ IMPLEMENTED（`backend/scoring.py`：ScoreCard（关联 Tender）/ BizScoreItem（含 Weight 权重，关联 Requirement）/ Evidence 多租户评分域；实现 招标文件→评分项→得分条件→证明材料 链路；权重校验（>1.0 拒绝）+ 加权得分计算（current_score×weight）；跨租户绑定/访问拒绝；类名 BizScoreItem 避免与 legacy ScoreItem 冲突；评分结果为 AI 推荐 ≠ 人工最终确认（TASK-024）；10 项新增测试） |
| TASK-016 Tender Strategy | ✅ IMPLEMENTED（`backend/strategy.py`：TenderStrategy（关联 Tender，含 competitive_strategy 竞争策略）+ Opportunity/Risk/Strength/Weakness SWOT 要素；承接 TASK-013/014/015（策略归属 Tender、SWOT 关联 BizScoreItem，跨租户绑定拒绝）；SWOT 聚合 get_strategy_swot；competitive_strategy 白名单校验；全部 tenant_id 隔离；【边界】未侵入 TASK-017 Solution Workspace；9 项新增测试） |
| TASK-017 Solution Workspace | ✅ IMPLEMENTED（`backend/solution.py`：Solution→Chapter→Section→Requirement Mapping→AI Draft/Human Edit→Version 方案工作区；【Requirement Mapping 真实关联 TASK-014 Requirement，不复制】；Solution 继承 Tenant/Tender 边界；AI Draft/Human Edit/Final 由 content_type 区分；Version 用 SolutionVersion+SolutionContent 快照表达演进，不覆盖正文；final 仅人工确认产生（AI Draft≠Final）；人工修改不被后续 AI 无条件覆盖（AI 草稿遇 human_edit 追加新版本+warning）；只读引用 ScoreItem/Strategy 不反向修改；类名 Solution* 独立，不破坏 legacy SchemeModule；未实现 TASK-018/019/020、未触碰 MCP/WorkBuddy；14 项新增测试） |
| TASK-018 AI Tender Operations Loop | ✅ IMPLEMENTED（`backend/tender_ops.py`：TenderOpsLoop 编排器，DoD 步骤序列 Project→Tender Analysis→Scoring→Risk→Capability→Strategy→Solution→AI Optimize→Review→Simulation；复用 TASK-012 AIJob 承载执行状态（pending→running→completed/failed）；每步骤可注入执行器，默认走 AIService 能力驱动+simulated 兜底；【边界】ai_review/score_simulation 为可注入占位（完整能力归 TASK-019/020）；跨租户建循环/运行拒绝；不触碰 MCP/WorkBuddy/External；10 项新增测试） |
| TASK-019 AI Review | ✅ IMPLEMENTED（`backend/review.py`：ReviewResult/ReviewIssue 结构化、可定位、可持久化 AI Review；ReviewResult 绑定 tenant/tender/solution/solution_version；ReviewIssue 含 severity/category/location/requirement_id/evidence/suggestion/status；10 维度覆盖（要求覆盖率/评分项覆盖率/参数符合度/完整性/一致性/缺项/风险/禁限项/格式/商务）；Review 是 Recommendation 不写 Final Solution；不覆盖历史 review；AI 走 AIService+simulated 兜底记录 execution_mode；跨租户拒绝；【边界】不实现 TASK-020 评分模拟；9 项新增测试） |
| TASK-020 Score Simulation | ✅ IMPLEMENTED（`backend/simulation.py`：ScoreSimulation 基于 Solution+ScoreItems+ReviewResult→评分模拟；输出 expected_score/score_range/loss_items/risk_items/improvements；Re-score 生成新 Simulation 不覆盖历史；expected_score 是 AI 预估 Recommendation 不写 Final；跨租户拒绝；【边界】不实现 TASK-021 AI Task Package；7 项新增测试） |
| TASK-021 AI Task Package | ✅ IMPLEMENTED（`backend/task_package.py`：AITaskPackage 模型（task_id/tenant_id/project_id/agent/objective/allowed_context/input/constraints/output_schema）；【最小权限】allowed_context 只含授权引用非 DB dump，敏感字段黑名单递归拒绝（password/api_key/secret/authorization/token）；build_allowed_context 打包授权 tender/solution/score/strategy/knowledge 引用；跨租户拒绝；【边界】Phase E 起点，不实现 TASK-022 MCP/023 WorkBuddy；10 项新增测试） |
| TASK-022 MCP Server | ✅ IMPLEMENTED（`backend/mcp_tools.py`：MCP 业务工具层 + 安全边界（Business Service Boundary）；9 个工具 get_task_package/get_project_context/get_score_items/get_strategy/get_products/get_indicators/get_knowledge_context/submit_result/update_job_status；全部走业务服务层【禁止任意 SQL】；MCPAuthContext（Authentication）+ RBAC 校验（Authorization）+ Tenant Scope（跨租户拒绝）+ Task Scope（最小权限，knowledge 只含授权 doc id）；【边界】未引入外部 mcp SDK transport，未实现 TASK-023 WorkBuddy Executor；12 项新增测试） |
| TASK-023 WorkBuddy External Executor | ✅ IMPLEMENTED（`backend/workbuddy.py`：WorkBuddyExecutor 外部 AI 执行节点适配器，实现 Platform→AI Task→WorkBuddy→MCP→Authorized Context→AI Execution；只经注入的 MCP dispatch 交互，【不直接访问平台 DB】/无 SQL；经 MCP 强制执行 Tenant/Task Scope 与认证；执行结果=Recommendation 回写 AIJob（awaiting_review 非 Final）；【边界】不实现 TASK-024 External Result Pipeline；6 项新增测试） |
| TASK-024 External Result Pipeline | ✅ IMPLEMENTED（`backend/result_pipeline.py`：ResultReview 人工确认模型 + process_result（AIJob 结果→AI Review→Score Simulation 编排）+ human_review（Accept 生成 Final Version 经 TASK-017 write_content final+source=human / Reject 丢弃 Job→failed / Revise 记录标记不改 TASK-012 状态机）；【核心】AI Recommendation ≠ Final Version，final 只由人工 accept 产生；跨租户拒绝；【边界】不实现 TASK-025 Tender Operations Flywheel；9 项新增测试） |
| TASK-025 Tender Operations Flywheel | ✅ IMPLEMENTED（`backend/flywheel.py`：TenderFlywheel 编排全生命周期 Project Opportunity→Tender Analysis→Strategy→Solution→AI Execution→AI Review→Score Simulation→Human Confirmation→Tender→Result→Retrospective→Knowledge；复用 TASK-018 Ops Loop/019 Review/020 Simulation；【闭环】Retrospective 把复盘经验沉淀到 RAG 'bid-experience' 知识库（复用，不重复创建）形成更强 Context；跨租户拒绝；【边界】不实现 TASK-026 Observability/Audit/Cost；5 项新增测试） |
| TASK-026 Observability / Audit / Cost | ✅ IMPLEMENTED（`backend/observability.py`：AITrace（request_id/trace_id/agent/project/provider/model/token/cost/latency/failure/result_summary）+ AuditLog（谁修改/谁最终确认）；追溯 谁→项目→Agent→Model/Provider→AI 结果→修改→确认；Provider/Model 可注入 resolver 不硬编码；【边界】记录层不侵入 AI 主链（Gateway/Router/Adapter 零改动），不实现 TASK-027 Production；9 项新增测试） |
| TASK-027 Production / SaaS | ✅ IMPLEMENTED（生产化配置骨架：`backend/config/`（settings 环境管理 DATABASE_URL 可切换 SQLite→PostgreSQL 但默认 SQLite 保留可运行）+ `healthcheck.py` + `/api/health` 端点（已真实验证 HTTP 200）+ `Dockerfile` + `docker-compose.yml`（PostgreSQL/Redis/Worker 骨架默认注释）+ `.github/workflows/ci.yml` + `config/backup.py`（备份/监控骨架）；Environment Management / Health Check / Backup / Monitoring / CI/CD / Docker 方向交付；【边界】保留 SQLite 可运行，不强制切换生产基础设施、不破坏现有架构；10 项新增测试） |
| Git Remote | 未配置（纯本地仓库） |

**AI Platform 实现状态（如实）**：

| 组件 | 状态 |
| --- | --- |
| Provider Registry | ✅ IMPLEMENTED（内存型） |
| Model Registry | ✅ IMPLEMENTED（内存型） |
| Config Loader（连接 packages/config） | ✅ IMPLEMENTED |
| AI Gateway Core（统一入口 Runtime 边界） | ✅ IMPLEMENTED |
| Model Router（决策核心：过滤→排序→决策+fallback 链） | ✅ IMPLEMENTED（不执行模型调用 / 不执行 fallback / 不触发 external_ai） |
| Provider Adapter Runtime（执行协调：SecretResolver + HttpTransport + OpenAI-Compatible Adapter） | ✅ IMPLEMENTED（零真实网络；61 项新增测试） |
| Real Model Execution | ✅ IMPLEMENTED（通过 Gateway → Runtime → Adapter → Transport 链路，Fake Transport 验证全链路正确性） |
| Business AI Service（能力驱动业务门面） | ✅ IMPLEMENTED（`backend/ai/service.py`：generate / generate_with_fallback / is_available；业务只声明能力，不感知模型厂商；平台优先→legacy 其次→simulated 兜底） |
| MCP | ❌ NOT IMPLEMENTED |
| WorkBuddy Executor | ❌ NOT IMPLEMENTED |
| External AI Execution | ❌ NOT IMPLEMENTED |
| Agent / RAG / Workflow | ❌ NOT IMPLEMENTED |

进度详情见 `docs/current-status.md` 与 `docs/roadmap.md`。

---

## 10. 基础设施事实（如实记录）

**当前已建立：**

| 组件 | 事实 |
| --- | --- |
| 数据库 | **SQLite**（`backend/bid_platform.db`，文件级，已 gitignore） |
| 后端 | FastAPI + SQLAlchemy，**单端口 18080**（同时托管前端构建产物 + SPA 回退；18080 因 8123 被系统占用） |
| 前端 | Vite + React 18 + React Router 6（**页面已全量 TypeScript 化**：`src/pages` 31 个 `.tsx` / 0 `.jsx`；`src` 根保留 App/main/components/CitationText/GlobalSearch/KnowledgeSourcePicker 的 JS + `.d.ts` 契约；tsconfig `strict` + `noUncheckedIndexedAccess`），构建产物 `frontend/dist/` |
| Python 环境 | venv 位于 `~/.workbuddy/binaries/python/envs/default`（Windows 结构，用 `Scripts/` 目录） |
| Node 环境 | `~/.workbuddy/binaries/node/versions/22.22.2-2` |

**尚未建立（保留在规划中，当前仓库不含）：**

| 组件 | 状态 |
| --- | --- |
| Docker / docker-compose | ❌ 尚未建立（仓库中无 Dockerfile / compose 文件） |
| PostgreSQL | ❌ 尚未建立（当前用 SQLite，迁移至 PostgreSQL + Alembic 属后期规划） |
| Redis | ❌ 尚未建立（限流/缓存当前为进程内实现，Redis 为 Phase 6+ 规划） |

> **注意**：任何涉及 Docker / PostgreSQL / Redis 的设计文档描述均为「目标规划」，不代表当前已存在。请勿在任务中假设这些设施可用。

---

## 11. Post-TASK-006 Proposed Roadmap（拟定路线基线）

TASK-001 ~ TASK-006 为 **Historical Confirmed Baseline（历史已确认基线）**，已完成并冻结。

TASK-007 ~ TASK-027 中：
- **TASK-007 已实现**（Tenant / Organization Foundation，见第 9 章）。
- **TASK-008 已实现**（RBAC / Authorization，见第 9 章）。
- **TASK-009 已实现**（Agent Runtime，见第 9 章）。
- **TASK-010 已实现**（Context Runtime，见第 9 章）。
- **TASK-011 已实现**（RAG Foundation，见第 9 章）。
- **TASK-012 已实现**（Workflow / AI Job Core，见第 9 章）。
- **TASK-013 已实现**（Enterprise / Project Domain，见第 9 章）。
- **TASK-014 已实现**（Tender / Document Domain，见第 9 章）。
- **TASK-015 已实现**（Scoring System，见第 9 章）。
- **TASK-016 已实现**（Tender Strategy，见第 9 章）。
- **TASK-017 已实现**（Solution Workspace，见第 9 章）。
- **TASK-018 已实现**（AI Tender Operations Loop，见第 9 章）。
- **TASK-019 已实现**（AI Review，见第 9 章）。
- **TASK-020 已实现**（Score Simulation，见第 9 章）。
- **TASK-021 已实现**（AI Task Package，见第 9 章）。
- **TASK-022 已实现**（MCP Server，见第 9 章）。
- **TASK-023 已实现**（WorkBuddy External Executor，见第 9 章）。
- **TASK-024 已实现**（External Result Pipeline，见第 9 章）。
- **TASK-025 已实现**（Tender Operations Flywheel，见第 9 章）。
- **TASK-026 已实现**（Observability / Audit / Cost，见第 9 章）。
- **TASK-027 已实现**（Production / SaaS，见第 9 章）。
- 全部 roadmap TASK 完成（TASK-001~027）。

```text
TASK-001 ~ TASK-006 = ACCEPTED（历史事实）
TASK-007 ~ TASK-027 = IMPLEMENTED（本阶段交付，已全部完成）
```

**注意**：拟定路线沿用本项目自己的 TASK 编号体系；其他项目（如提交 `611652d`）的 TASK-005 ~ TASK-028 不得继承到本仓库。

---

## 12. V1.0 加固与真实集成（TASK-027 之后）

| 编号 | 内容 | 状态 |
|---|---|---|
| V1.0-01 | 全局架构与工程审计（只读） | PASS WITH FINDINGS（无架构阻塞项） |
| V1.0-02 | ResultPipeline 幂等 + Flywheel 知识闸门 | 完成 |
| V1.0-03 | 真实 AI Provider 运行时 + 真实 MCP stdio 传输 + 可观测性接线 | 完成 |
| V1.0-03-R | 实环境验证（starsea/deepseek-v4-flash，execution_mode=real）+ **External AI E2E 全链路真实验收** | **ACCEPTED（2026-09-07）** |
| **V1.0-04** | **修复 MCP stdio 认证通道：新增 launcher 进程级受信通道，打通标准 MCP Client（WorkBuddy）真实工具调用** | **完成** |
| **V1.0-05** | **修复测试清空真实库的严重缺陷（test_tenant/test_rbac drop_all）+ 新增测试隔离红线** | **完成** |
| **V1.0-06** | **测试健壮性加固：消除环境变量依赖（test_ai_service 显式 example 配置）** | **完成** |
| **V1.0-07** | **投标作战新域 REST API 面（`routers/bidops.py`）：Enterprise / BizProject / Tender / 章节 / 要求 / 文档 HTTP 端点，挂 main 认证保护、租户隔离（跨租户 404）** | **完成（7 项测试 + 真实 HTTP 验证）** |
| **V1.0-08** | **投标作战域产品化前端（Phase A）：投标企业中心 / 作战项目 / 招标作战中心三页面，真实消费 bidops REST（非假 UI），深空主题一致** | **完成（vite build 59 modules + 真实 HTTP CRUD E2E）** |
| **V1.0-09** | **评分 + 策略域 REST（`routers/scorestrategy.py`）：评分卡/评分项/证据/加权得分 + 投标策略/SWOT HTTP 端点，租户隔离** | **完成（6 项测试 + 全量 528）** |
| **V1.0-10** | **方案工作台 + AI Review + Score Simulation + Result Pipeline REST（`routers/workspace.py`）：打通方案→评审→模拟→人工确认→Final 闭环；final 仅经 human_review accept（source=human）** | **完成（8 项测试 + 全量 536）** |
| **V1.0-11** | **评分+策略域产品化前端（Phase B1）：评分拆解中心 / 投标策略中心（SWOT），真实消费 V1.0-09 REST** | **完成（vite build 62 modules + 真实 HTTP E2E）** |
| **V1.0-12** | **方案工作台前端（Phase B2）：方案/章节/小节/版本化内容 + AI 评审 + 评分模拟，真实消费 V1.0-10 REST** | **完成（真实 HTTP E2E 全链路）** |
| **V1.0-13** | **AI 任务（Job）REST（`routers/jobs.py`）：列出/详情/结果（Recommendation）读取，租户隔离；人工确认仍走 workspace human_review（幂等）** | **完成（3 项测试 + 全量 539）** |
| **V1.0-14** | **AI 任务与结果确收前端（Phase C）：列出 AI Job、Recommendation 预览、人工 accept/reject 生成 Final，补全 §22 用户闭环最后一环** | **完成（vite build 63 modules）** |
| **V1.0-15** | **Observability REST（`routers/traces.py`）：AITrace 多维过滤（tenant/project/agent/provider/model/execution_mode/success）+ Cost·Token 聚合（trace_summary）+ AuditLog 查询；跨租户 404，输出无敏感字段** | **完成（6 项测试 + 全量 545）** |
| **V1.0-16** | **可观测性前端页（`/observability`）：KPI（调用数/Token/成本/成功失败/平均延迟）+ 三维分组 + Trace 明细表 + 审计日志 + 过滤器，真实消费 V1.0-15 REST** | **完成（vite build 64 modules + 真实 HTTP E2E）** |
| **V1.0-17** | **真实浏览器验证（Chrome 152 headless + CDP）与登录跳转缺陷修复**：11/11 路由真实渲染并加载实时数据；修复「登录成功但界面停留登录页需手动刷新」（authState 仅挂载时校验一次） | **完成（真实浏览器 E2E 通过）** |
| **V1.0-18** | **容器配置路径缺陷修复 + 镜像分发补齐**：`ai/config_loader` 固定 `parents[2]` 在容器 `/app` 布局下必然缺失 packages/config（AI 装配失败）；改为 环境变量 `BID_CONFIG_DIR` + 向上查找；Dockerfile 补 `COPY packages/`、新增 `.dockerignore` | **完成（3 项新测试 + 容器布局模拟验证）** |
| **V1.0-19** | **生产化缺口修复：DATABASE_URL 真实生效 + CI 严格步骤修正**：`database.py` 原硬编码 SQLite，docker-compose 宣称的 DATABASE_URL 注入实际不被采纳；改为环境变量优先（未设保持 SQLite 零配置）；CI `-W error` 补第三方基线告警过滤 | **完成（2 项新测试 + CI 三步本地实测 exit=0）** |
| **V1.0-20** | **Docker 镜像运行时修复 + PostgreSQL 驱动分发**：`.dockerignore` 的 `**/_*` 误排所有 `__init__.py`（build 成功但运行时 ImportError）；修正排除规则并加防护测试；`requirements.txt` 补 `psycopg2-binary`（否则 DATABASE_URL=postgresql:// 在全新安装 import 即失败）。**真实镜像+容器+PG 联调**：health 200、零宿主机挂载、11 provider/13 model 装载、容器内 DATABASE_URL→PG 生效、52 张表、未登录 401 | **完成（2 项防回归测试 + 回归 552）** |
| **V1.0-21** | **Ops 运维 REST（admin 门禁）**：`backup_snapshot()`/`monitoring_metrics()` 服务层补 HTTP 面（`routers/ops.py`）—— `GET /api/ops/status`（健康）、`GET /api/ops/metrics`（监控指标）、`POST /api/ops/backup`（备份快照）；仅 admin（member 403 / 未登录 401） | **完成（4 项测试 + 回归 556 + 真实 HTTP）** |
| **V1.0-22** | **CI 增 Docker 镜像构建 Job**：每次 push/PR 用 build-push-action（push:false）构建镜像，守住「build 成功但镜像运行时损坏」类回归（如 .dockerignore 误排 `__init__.py`） | **完成（CI 配置）** |
| **V1.0-23** | **飞轮复盘→知识回流 REST（`routers/flywheel.py`）**：`POST /flywheel/run`（编排 Ops/Review/Simulation，**不沉淀**）、`POST /tenders/{id}/deposit-knowledge`（须显式 `confirmed=true`，缺省/false 一律 400，Knowledge Gate）、`GET /knowledge/bases`（含文档/复盘计数）、`GET /knowledge/bases/{id}/documents`（跨租户 404） | **完成（8 项测试 + 回归 564 + 真实 HTTP）** |
| **V1.0-24** | **飞轮复盘回流前端页 `/retrospective`**：KPI（在库招标/经验库/复盘文档/知识库）+ 每招标「飞轮编排」与「人工确认并沉淀」+ 经验库复盘文档列表；内联标注 Knowledge Gate（编排不沉淀、人工确认才回流） | **完成（vite build 65 modules + 真实浏览器）** |
| **V1.0-25** | **修复孤立代理字符导致接口 500**：外部 AI/历史 job 结果含 lone surrogate（U+D800-DFFF），FastAPI 默认 JSONResponse UTF-8 编码抛 `UnicodeEncodeError`，`GET /jobs` 500、AI 确收页取不到数据。新增 `safe_json.SafeJSONResponse`（正常路径与默认零差异，仅编码失败时递归替换 U+FFFD 重试），设为 FastAPI 默认响应类全局生效。**真实验证 `/jobs` 500→200（8 jobs）** | **完成（2 项测试 + 回归 566 + 真实 HTTP）** |
| **V1.0-26** | **复盘页 CDP 点击级全链路 E2E（验证型，无代码改动）**：CDP 驱动真实 headless Chrome 在 `/retrospective` 上点「飞轮编排」（计数不变=不沉淀）→「人工确认并沉淀」（自动过 confirm 弹窗，复盘文档 4→5，经验库新增 flywheel-retrospective 文档）。Knowledge Gate 三重印证：UI 计数不变、API 无 confirmed→400、跨租户→404。编排真实执行（ops completed/job12、逐阶段 step_results）。脚本 `_retro_click.mjs`（调试端口 9878 避开保留段） | **完成（真实浏览器点击 PASS；无 commit）** |
| **V1.0-27** | **飞轮编排自动挂接方案，打通 Ops→评审→仿真产物链**：复盘页只传 `tender_id`，而编排阶段2/3 硬性 gate 在 `solution_id 非 None`，导致 UI 路径 review/simulation 恒 None。`run()` 在 `solution_id` 缺省时自动解析该招标最新方案（同租户/同招标/max id）：有方案→Ops+评审+仿真全跑返回真实 id；无方案→退化为仅 Ops（None，零回归）；显式 solution_id 优先。评审/仿真仍为确定性 10 维规则检查（无额外 LLM 成本），Knowledge Gate 不变。**真实 HTTP：只传 tender_id 时招标1 返回 solution_id=2/review=6/sim=6；招标2 无方案全 None 但 ops 仍 completed。前端零改动**（toast 本就渲染 review/sim id） | **完成（3 项测试 + 回归 569 + 真实 HTTP，commit `db8ac0f`）** |
| **V1.0-28** | **复盘页点击级印证「自动挂接方案」产物链（验证型，无代码改动）**：CDP headless Chrome（端口 9879）在 `/retrospective` 真实点击「飞轮编排」，toast 高频轮询捕获（toast 仅存活 2.6s，V1.0-26 脚本 sleep 5s 抓空的根因）→ 实时显示 **`飞轮编排完成：评审#8 · 模拟#8 · 未沉淀知识（待人工确认）`**，计数 5→5（Gate 守住）；确认沉淀后 toast `文档 #6`、计数 5→6、经验库出 flywheel-retrospective 文档。7/7 判定全绿。脚本 `_retro_chain.mjs`、报告 `_retro_chain_report.txt` | **完成（真实浏览器点击 PASS；无 commit）** |
| **V1.0-29** | **飞轮评审/仿真富数据示范种子**：demo 方案 sol1/2 是空壳（无正文/无映射），评审只产占位 issue、仿真 expected_score=0。新增 `backend/demo_flywheel.py`（幂等 `ensure_flywheel_demo()`，接线 main 启动，`BID_SKIP_DEMO=1` 可关）：在 mcp-demo 租户造自包含示范招标（招标+6 要求+评分卡/5 权重评分项 current_score+方案 3 章 5 节真实正文+要求/评分项映射）。内容诚实不人为造高危：正文覆盖 5/6 要求名、独缺业绩要求 → 评审**恰 1 条 medium**（业绩未体现）；自主可控/售后两个低分评分项 → 仿真 **expected=15.0、区间[13,17]、2 失分项、2 提升建议**（分数可核对 Σmin(cur,max)×weight=15.0）。全部走服务层 + 租户隔离；核心为 `build_flywheel_demo(db)`，测试注入内存 SQLite 不碰真实库。**真实 HTTP（重启后）：招标3 启动自动出现，编排 review/sim 非空、评审 1 medium、仿真 15.0/2 失分** | **完成（3 项测试 + 回归 572 + 真实 HTTP，commit `7786a76`）** |
| **V1.0-30** | **CI 生产化 — GitHub Actions docker-build 真实 runner 验收**：新增专用 `.github/workflows/docker-build.yml`（checkout@v4 → setup-buildx@v3 → build-push-action@v6，`push:false`/`load:true`/gha cache → **起容器轮询 `/api/health`=200 的运行时冒烟**，30×2s，失败打 logs 并 exit 1）；从 `ci.yml` 移除 V1.0-22 内嵌的重复 docker-build job（只 build 不 run，拦不住 .dockerignore 误排 `__init__.py` 那类「build 成功但镜像不可用」回归），镜像验证归一单一入口。push(master)/PR 触发；**零密钥**（packages/config 仅 `api_key_ref:env:`，build/启动不调外部 AI）。**本地真实复现**：docker build exit=0、容器 /api/health=200；**真实 GitHub Actions runner（ubuntu-latest）双 workflow 全绿**：CI（Python 全量回归）success、docker-build 全步骤 ✓（日志 `health attempt 2: HTTP 200` + `Smoke test PASSED`）。远程私有仓 `github.com/allenspatrickjjj-svg/bid-platform`，分支 master | **完成（真实 Actions RUNNER 验收 success，commit `fa832b8`）** |
| **V1.0-31** | **数据库迁移落地 — SQLite+create_all 演进为 PostgreSQL+Alembic**：新增 Alembic（`alembic.ini` URL 留空零硬编码、`alembic/env.py` 从 `database.SQLALCHEMY_DATABASE_URL` 取连接串且 `import models` 注册 52 表、`versions/0001_baseline_schema.py` baseline **52 表，与 ORM metadata 零漂移**，upgrade/downgrade 各 52 表）；`database.init_db()` 启动迁移状态机（全新库 `upgrade`→created / 旧库补列后 `stamp head` 不删数据→stamped / 受管库 `upgrade`→upgraded / `BID_AUTO_MIGRATE=0` 退回 create_all→skipped），`main.py`/`seed.py`/`demo_flywheel.py` 三处裸 `create_all` 统一改接。env.py `fileConfig(..., disable_existing_loggers=False)` 修复迁移在应用进程内跑会禁用 ai.gateway 等应用 logger 的副作用。新增 `tests/test_alembic_migration.py`（9 项：upgrade/downgrade/零漂移/状态机四分支/无硬编码密钥）、`pg_smoke.py`（PG 全链路冒烟）、CI `test-postgres` job（postgres:16 service）、docker-compose `pg` profile、`docs/DB-MIGRATION-RUNBOOK.md`；requirements 补 `alembic>=1.19`。**真实 docker postgres:16 联调**：`pg_smoke.py` ALL PASSED（created 52 表→upgraded 幂等→schema 零漂移→downgrade base 清空+re-upgrade→**PG 强制 FK 下 seed+飞轮 demo 幂等重建 projects=6**）；应用连 PG 启动 `init_db→upgraded`、`/api/health` 200 database:ok、52 表；SQLite 全量回归 exit=0 零失败（572+9=581） | **完成（SQLite 回归 + 真实 PG 全链路双验证，commit 见 git log）** |
| **V1.0-32** | **CI action 升级到原生 Node 24，关闭 Node 20 deprecation 待办**：V1.0-30/31 起 runner 每轮给 `Node.js 20 is deprecated` 警告（旧版 action 被强制跑在 Node 24）。升级四个 action 到大版本：`actions/checkout v4→v7`、`actions/setup-python v5→v7`（ci.yml 两个 job）、`docker/setup-buildx-action v3→v4`、`docker/build-push-action v6→v7`（docker-build.yml）。job 逻辑/触发/零密钥冒烟均不变。**真实 runner 验证**：CI（581 回归+strict+compile）✓ 1m28s、docker-build（build+容器冒烟）✓ 34s、test-postgres（PG-SMOKE ALL PASSED）✓；**升级后两 run 零 Node 20 annotation**（对照升级前每轮必有警告） | **完成（真实 runner 全绿 + 警告消除，commit `5779ba6`）** |
| **V1.0-33** | **本地生产部署 + 上线前安全红线（TD-02 / TD-03 / TD-05 + 前端入镜像 + compose 持久化）**。目标是"本地一键安全上线"，暂不做云服务器/域名/HTTPS。① **CORS（TD-02）**：`main.py` 从 `allow_origins=["*"]`+credentials 改为环境驱动 `_cors_origins()`——`CORS_ORIGINS` 逗号分隔白名单优先；prod 默认空（同源，不发任何跨域许可）；dev 仅放行本机 Vite/HMR 端口；methods/headers 收敛。② **默认口令（TD-03）**：`seed.ensure_default_users()` 按环境分流——**prod 只建 admin**（`manager`/`member` 演示账号绝不创建），口令取 `ADMIN_PASSWORD` 环境变量，未注入则 `secrets.token_urlsafe(16)` 生成一次性随机口令、仅在账号首次创建时日志打印一次（重启不重复、不重置既有 admin）；dev/默认严格保留 admin/manager/member + `123456`（测试基线依赖）。新增 `tests/test_seed_users.py` 7 例（注入/随机/跨部署不同/既有 admin 不重置不重打/PRODUCTION 别名，全内存库+StaticPool+monkeypatch，守 V1.0-05 隔离红线；注意静态扫描禁字面量 `bind=engine`，局部变量须命名 `tmp_engine`）。③ **依赖锁（TD-05）**：从干净镜像 `pip freeze` 导出 `backend/requirements.lock`（42 包精确版本，12 个直依赖全覆盖、无 editable），Dockerfile 改 `pip install -r requirements.lock`（CI test job 仍装 requirements.txt 验证前向兼容）。④ **多阶段全栈镜像**：Dockerfile Stage1 `node:22-slim` 跑 `npm ci && npm run build` 产 dist，Stage2 `python:3.13-slim` 拷后端 + `COPY --from=frontend /build/dist /frontend/dist`，单容器 8000 端口同时出 UI+API（main.py 同源托管，SPA 回退）；`.dockerignore` 放开 `frontend/` 源码但仍排除宿主 `node_modules`/`dist`，并排除 `vite.config.js.timestamp-*`。⑤ **compose 一键部署**：默认 SQLite 落命名卷 `appdata:/data`（容器删除重建数据不丢），补 `APP_ENV/DATABASE_URL/SECRET_KEY/CORS_ORIGINS/ADMIN_PASSWORD` 注入点，保留 `pg` profile（postgres:16 + pgdata 卷 + healthgate）。**真实验证（本地 docker，legacy builder 多阶段；buildx 本机缺失，CI 仍走 buildx）**：镜像 364MB 内含 index.html+2 assets+main.py+lock，`pip show` 版本与锁一致；全新卷 prod 容器 health 200，`GET /`=200（UI）、`/assets/*.js`=200、`/retrospective`=200（SPA 回退）、恶意 `Origin: evil.example.com` 无 `Access-Control-Allow-Origin` 回显；SQLite 落 `/data`（删容器同名卷重建后 DB 286720 字节仍在，持久化成立）；**口令 prod 实测：admin/123456、member、manager 三登录均 HTTP 401（弱口令拒绝+演示账号不建）**；全量回归 **588 passed exit=0**（581+7，含测试隔离红线静态扫描）。**诚实 pending**：(a) 「注入 ADMIN_PASSWORD 的容器级 HTTP 200 登录」本会话因沙箱对"命令携带明文口令做登录"连续 SENSITIVE_APPROVAL 超时未执行（不绕过）；其哈希逻辑已由 7 个单元测试用真实 `verify_password` 覆盖、登录端点为未改动既有代码、prod 分支已在真实容器确认生效，建议你本地 `docker run -e ADMIN_PASSWORD=...` 自行点验一次；(b) **首登强制改密（roadmap 4.2 后半）仍未做**，当前靠强随机/注入口令；(c) 云部署/CD/域名/HTTPS/生产 secrets 管理按约定不在本期 | **完成（本地真实容器 + 588 回归双验证；首登改密与上云为后续待办，commit 见 git log）**；2026-09-09 推送后真实 Actions runner 三道门禁全绿：CI `588 passed`、test-postgres `PG-SMOKE ALL PASSED`、**docker-build 多阶段全栈镜像首次在 ubuntu+buildx 构建成功**（node npm ci+vite 前端构建、requirements.lock 安装、容器内 Alembic baseline 迁移 + `/api/health`=200 冒烟通过），远程 master=`f111bc2` |
| **V1.0-34** | **仓库整洁化 — TD-07 临时脚本治理（审计 + 归档，非删除式清理）**。用户选 TD-07 项，先只读审计：**git 仓库内部本就干净**——`git ls-files` 零 `_` 前缀脚本/文本，TD-07 原始点名的 `_smoke.py`/`_fake_llm_server.py` 在 D 盘仓库 git 全历史中从未被跟踪（C 盘 Phase0 旧副本的历史遗留）；唯一含 "smoke" 的 `backend/pg_smoke.py` 是 V1.0-31 正式 PG 冒烟（CI 在用）。真正杂物全在 git 外层工作区 `D:\bid-platform\`（不属版本库）：**73 项 `_*`（44 文件 + 29 目录，约 280MB）**——pytest basetemp、一次性 Chrome 调试画像、构建/回归日志、CDP 运行报告、11 个可复用 CDP/MCP/审计脚本。**处理（用户拍板：脚本归档、mockup 保留）**：① 11 个真实跑通过的验证脚本（V1.0-04/15/18/26/27/28）去机器化后**归档进版本库**：`scripts/e2e/`（5 个 CDP 浏览器 E2E）+ `scripts/verify/`（MCP 全链路自检 ×2、配置路径验证、示范数据只读审计 ×2、MCP 连接器重信任），加 `scripts/README.md`（用途/前置/环境变量/CDP toast 高频轮询约定/`mcp_retrust` 会改写 `~/.workbuddy` 的安全警示）；安全审计确认**无密钥**（MCP token 运行时从 `HKCU\Environment` 读），仓库根按 `parents[2]` 推导（`BID_REPO_ROOT` 可覆盖）、Chrome/CDP 端口/BASE/画像/报告全参数化（默认落系统临时目录）、子进程 Python 用 `sys.executable`，移除全部 `D:\bid-platform`/`C:\Users` 硬编码。② 外层其余 62 项一次性产物经 **Windows 回收站**（ctypes `SHFileOperationW` + `FOF_ALLOWUNDO`，可恢复；非永久删除）清理，最终外层仅剩 `.ghcfg`/`.workbuddy`/`ai-bid-platform.html`（用户保留的静态 mockup）/`bid-platform` 四项。**真实验证**：`node --check` 5 mjs + `py_compile` 6 py 全过；`audit_demo.py` 从新位置连真实 backend 只读审计通过、`verify_config_path.py` 子进程模拟容器布局 LOAD_OK/`BID_CONFIG_DIR` 覆盖/仓库布局回归三项 exit 0；`pytest.ini testpaths=tests` + CI 显式 `pytest tests` + scripts 无 test_ 前缀 → 零收集污染。正式回归仍是 `backend/tests`，scripts 是半手工验收工具 | **完成（脚本归档 commit `06a4b75`；外层清理仅文件系统、不产生 git 变更）** |
| **V1.0-35** | **首登强制改密（roadmap 4.2 最后一块）**。目标：初始口令（prod 注入/随机、admin 重置）不得长期使用，登录人必须自设新密码才能进入业务界面。① **数据层**：`User` 新增 `must_change_password`（Boolean, NOT NULL，`server_default=sa.false()`，存量用户零回填、默认不强制）；新增**首个增量 Alembic revision `e7d3a91c4b2f`**（down 指向 baseline `c7b88dfaf62e`，upgrade `add_column` / downgrade `drop_column`）；**关键坑**：`database.py::_LEGACY_PATCH_COLUMNS` 必须同步补 `users: {"must_change_password": "BOOLEAN NOT NULL DEFAULT 0"}`——历史裸 SQLite 走「补列 → `stamp head`」路径，若不补列会被 stamp 到新 head 却缺列而炸。② **后端门禁**：`auth.py` 加 `require_password_current()`——已登录但处于强制态时业务 API 一律 **403**（用 403 而非 401，避免前端 401 拦截器跳登录形成死循环）；`main.py` PROTECTED 循环的统一依赖由 `get_current_user` 换成它，**一行覆盖全部业务路由**；`/me`、`/logout`、`/change-password` 不在受限集合，改密通道始终可达。③ **自助改密**：新增 `POST /api/auth/change-password`（`get_current_user` 依赖，不要求"密码已是最新"否则自锁），校验原密码正确、新密码 ≥8 位、新旧不同（用 `verify_password` 比较哈希而非字符串，避免误判），成功后清标记 + **踢掉该用户全部会话并签发新 token**（旧 token 立即 401，改密后以新会话继续；前端 `api.changePassword` 落新 token）。④ **联动（用户拍板）**：prod seed 新建 admin、admin `POST /users` 新建、admin `PATCH /users/{id}` 重置他人密码 → 三类均置 `must_change=True`；**dev 演示三账号（123456）保持 False**，一键演示与既有 CDP E2E 基线不受影响。⑤ **前端**：`App.jsx` authState 增 `force-change` 态——`me()` 返回标记时分流，渲染 `pages/ForceChangePassword.jsx` 全屏遮罩（不可关闭、不进 Sidebar/路由，仅"改密进入"或"退出登录"两个出口），原生 setter + input 事件驱动受控输入，成功后换 token 回 ready。⑤ **真实验证（四层，非仅语法）**：(a) 迁移链——临时库 `upgrade head` 建列（nullable=False/default 0/插入默认 0/version=`e7d3a91c4b2f`）→ `downgrade -1` 删列回 baseline → 再 upgrade 恢复；**真实库 `backend/bid_platform.db` 已在跑回归时随 `import main` 的顶层 `init_db()` 自动增量升级到新 head**（3 用户 must_change=0、业务表 tenders3/projects6/enterprises1/solutions3 完整无损，属既有非破坏行为）；(b) 真实 uvicorn + HTTP（独立临时库 18089，避开 8000 compose 旧镜像栈）15 步全绿——dev admin 不强制 →200、新建用户 forced=True → 其业务 403、`/me` 200、改密四种错误校验 400、失败后仍 403、正确改密清标记+token 轮换、旧 token 401、新 token 200、admin 重置 member 后置 True 且其业务 403；(c) **真实 Chrome 点击级 E2E**（headless CDP 9891，`--proxy-server=direct://` 绕系统代理）5 步全过——登录页 → 登录后仅见强制改密页（主界面零泄漏）→ 两次新密码不一致前端拦截 → 正确改密进入主界面 → 刷新保持登录不重复强制；(d) `vite build` 66 模块成功 + 全量回归 **598 passed exit=0**（588 + 新增 10）。新增 `tests/test_password_change.py`（独立内存库 + `dependency_overrides[get_db]`，守 V1.0-05 隔离红线）。**范围边界**：`TenantUser`（多租户域独立模型/服务）未纳入本次强制改密，属后续项 | **完成（598 回归 + 真实服务器 HTTP 链路 + 真实浏览器点击三重验证）**；2026-09-09 推送后真实 Actions runner 三道门禁全绿：CI **598 passed**（test）、test-postgres **PG-SMOKE ALL PASSED**（**新迁移 `e7d3a91c4b2f` 在 PostgreSQL 上 upgrade→downgrade→re-upgrade 全过**，验证 `sa.false()` 跨方言成立；52 表零漂移、FK 下 seed+飞轮 demo projects=6）、docker-build 多阶段镜像构建+容器 `/api/health`=200 `Smoke test PASSED`，远程 master=`a9888dc` |
| **V1.0-36** | **会话过期与刷新（roadmap 4.5，凭据生命周期收官）**。背景：`SessionToken` 原只有 token/user_id/created_at，**token 一经签发即永久有效**（除登出/改密外无任何失效机制），是 4.2 之后唯一真实安全缺口。① **数据层**：`session_tokens` 增 `expires_at`、`last_seen_at`（String 存 ISO，可空，避免方言差异、存量零回填）；新增 Alembic revision **`3f1c0b7a9d24`**（down → `e7d3a91c4b2f`）；`_LEGACY_PATCH_COLUMNS` 同步补 `session_tokens` 两列。② **TTL 策略**：`SESSION_TTL_HOURS`（默认 12，**≤0 = 不限制**，便于长时演示/自动化脚本）；`session_expiry()` 对历史会话按 `created_at + TTL` 兜底，升级前签发的老 token 也会失效而非永久有效。③ **后端**：`create_session` 写 expires_at；`get_current_user` 过期即删会话并 **401（detail「会话已过期，请重新登录」）**；**滑动续期带节流**——每次成功认证刷新 `last_seen_at`，仅当剩余寿命 < TTL/2 才顺延 `expires_at`（避免每请求写库），续期异常只回滚不影响本次请求；新增 `POST /api/auth/refresh` 显式顺延一个完整 TTL；`purge_expired_sessions(db, user_id=)` 在启动与登录时清理（失败不阻断）。④ **优先级**：过期（401）先于首登强制改密（403）——`require_password_current` 依赖 `get_current_user`，已由测试锁定。⑤ **顺带修掉 TD-11 白屏**（真实浏览器验证时暴露的预存在生产缺陷）：vite `base` 由 `'./'` 改 `'/'`——相对 base 在子路径（如 `/project/1`）会把 `assets/index-*.js` 解析成 `/project/assets/...`，被后端 SPA 回退成 HTML，触发严格 MIME 检查 → 白屏；同时 `gotoLogin` 由「写 hash + reload」改为 `window.location.href = '/'`（项目是 BrowserRouter，写 hash 不切路由且会在子路径白屏）。前端登录页依 `sessionStorage.sessionExpired`（一次性消费）显示「会话已过期，请重新登录」。⑥ **真实验证（四层）**：(a) 迁移链——临时库 upgrade 建两列（存量插入默认 NULL）→ downgrade 删列回 `e7d3a91c4b2f` → 再 upgrade 恢复；(b) 真实 uvicorn（**`SESSION_TTL_HOURS=0.0006`≈2.2s**，独立临时库 18089）+ HTTP 10 步全绿——TTL 内 200、refresh 顺延、静默 3s 后 `/home` 401「会话已过期」、过期 refresh 401（会话已删）、`/me` 401、重登 200、新会话 200；(c) **真实 Chrome 点击级 E2E 7 项全过**——UI 登录进主界面 → 静默等待自然过期 → 点击侧边栏导航触发受保护请求 → 自动回登录页并显示「会话已过期」→ token 已清除 → 重新登录可再次进入；(d) `vite build` 通过 + 全量回归 **610 passed exit=0**（598 + 新增 12）。新增 `tests/test_session_expiry.py`（内存库隔离，含极小 TTL 真实 sleep 过期用例，守 V1.0-05 红线） | **完成（610 回归 + 真实 HTTP + 真实浏览器点击三重验证）** |
| **V1.0-38** | **Phase 7.2 legacy 业务租户化**：三段 Alembic revision 实现 Expand→Backfill/Verify→Enforce；10 张旧业务表增加 tenant_id 与同租户父子 FK，55 行按显式归属/强 FK/default 确定性回填；3 个历史 User 保留身份并各获一个 member 成员关系，不复制 TenantUser、不授予 system role；Legacy 路由统一解析 X-Tenant-ID/唯一成员关系，ORM loader criteria 隔离读取、flush guard 校验归属和父子一致性；修复 main import 顶层迁移副作用，数据库初始化移入 ASGI lifespan，守住测试隔离。 | **完成（验收见 docs/V1.0-38-legacy-tenancy.md）** |
| **V1.0-39** | **Phase 8.1 legacy 知识源切片与向量化**：KnowledgeDocument 增稳定 source_type/source_id/content_hash；`legacy_rag.sync_legacy_sources()` 按 tenant 显式读取 BidDocument/SchemeModule/Product+ProductSpec，幂等创建、差量重建、源删除清理；`POST /api/knowledge/rag/sync` 受 legacy membership scope + manager 写权限保护；修复 add_document 可跨租户挂 KB 的缺口；HashEmbedding 从进程随机 hash 改 SHA-256 稳定向量，81a001 迁移重建既有 6 chunks 并保留 metadata。 | **完成（验收见 docs/V1.0-39-legacy-rag.md）** |
| **V1.0-40** | **Phase 8.2 向量存储选型**：新增 `vector_store.VectorStore`/`JsonExactVectorStore`，`rag.search_knowledge` 委托可注入 backend；集中配置 `RAG_VECTOR_BACKEND=json_exact`，未知值明确失败而非静默降级；JSON exact 在 SQL 层先做 tenant + document allowlist + KB filter，再解析/精确 cosine，保留安全边界与确定性排序。基于真实 18 chunks 与跨 SQLite/PostgreSQL 部署，暂不增加 native extension。 | **完成（验收见 docs/V1.0-40-vector-store.md）** |
| **V1.0-41** | **Phase 8.3 检索增强接入**：新增 `rag_augmentation`，严格解析/去重 document allowlist（最多 100），只在当前 tenant 检索 top-k，prompt context 限 4000 字；`biddoc/analyze` multipart 与 `ai/rewrite` JSON 契约均支持 allowed_document_ids，空值 deny-all；system prompt 把知识片段定义为不可信参考，输出 `rag` 审计 doc/chunk ids；前端 API 保持旧调用兼容并支持可选 allowlist。 | **完成（验收见 docs/V1.0-41-rag-augmentation.md）** |
| **V1.0-42** | **Phase 8.4 引用溯源**：模型按 `[cite:chunk_id]` 标注；服务端递归净化结构化输出，只验证实际进入本次 prompt 的授权 chunk，伪造/格式错误引用剔除；`citations[]` 回传 document/chunk/title/excerpt/field_path/start/end。simulated 同路径覆盖；两个前端页面显式选择知识来源并可点击角标展开片段。 | **完成（验收见 docs/V1.0-42-citation-traceability.md）** |


### V1.0-07 / V1.0-08 要点（2026-09-07）

- **V1.0-07**：TASK-007~017 投标作战域此前只有服务层 + MCP 工具暴露，缺 HTTP 访问面。
  新增 `backend/routers/bidops.py`（纯新增，main.py 注册，全部登录保护）：企业 / 作战项目 /
  招标 / 招标章节 / 要求 / 文档 CRUD；租户隔离沿用服务层 CrossTenantError，跨租户读资源 404、
  list 跨租户返回空集（不泄漏存在性）。7 项测试通过。
- **V1.0-08**：前端新增 3 页面（`EnterpriseCenter.jsx` / `BidProjectCenter.jsx` /
  `TenderCenter.jsx`）+ api.js bidops 方法 + 路由 + 侧边栏「投标作战域」分组。
  页面真实调用 bidops REST（企业→作战项目→招标→章节/要求/文档），FormModal 表单可写、
  列表可读、租户隔离。`vite build` 成功（59 modules）。
- **真实 HTTP E2E 验证**：登录后经 REST 真实创建企业→作战项目→招标→章节→要求→文档并读回，
  跨租户 tenant_id=999 读招标章节返回 404。
- **测试隔离加固**：`test_gateway_defaults_when_not_configured` 在宿主设了真实
  DEEPSEEK_API_KEY 时 example 链路真实出网 401；改为测试内清除 example 路由链 provider env（hermetic）。
- 全量回归 **522 passed**；后端本阶段 V1.0-08 零改动（纯前端）。

### V1.0-09 / V1.0-10 要点（2026-09-07）

- **V1.0-09**：TASK-015/016 评分与策略域此前只有服务层 + MCP 工具，缺 HTTP 面。
  新增 `routers/scorestrategy.py`：评分卡/评分项/证据/加权得分（AI 推荐口径≠人工确认）、
  投标策略/SWOT（机会/风险/优势/劣势）。租户隔离，跨租户读资源 404。6 项测试。
- **V1.0-10**：TASK-017/019/020/024 方案工作台 + AI 闭环 REST（`routers/workspace.py`）：
  方案/章节/小节/要求映射/版本化内容；AI Review（规则分析 + AIService 兜底）；
  Score Simulation / Re-score；Result Pipeline（process_result + human_review accept/reject/revise）。
  【红线】内容写入端点仅允许 ai_draft/human_edit，final 只能经 human_review(accept)
  由人工确认产生（source=human）；幂等（终态不可重复确认）；跨租户 404。
- 全量回归 **536 passed**（522 → 528 → 536），compileall OK，严格模式历史 522 基线。

### 架构红线自查（V1.0-09/10，均通过）

- Business → HTTP/SDK = 0（REST 仅调服务层；服务层不直接出网）
- 新增 REST 无任意 SQL 注入面（参数绑定到服务层，服务层复用 CrossTenantError）
- final 不可由 AI 直接写（write_content REST 层 + 服务层双重拦截，human_review accept 才 source=human）
- MCP 安全边界零改动（不追加/不降级 MCP 工具）

### V1.0-03-R 验收要点（2026-09-07）

- **核心**：证明 WorkBuddy Desktop 作为真实 External AI Executor 接入 bid-platform，
  而非仅 MCP Server 可工作。E2E 全链路真实验收 **ALL PASS**。
- **全链路**：WorkBuddy → MCP dispatch(认证/授权/Task Scope) → get_task_package +
  上下文(project/knowledge/products/indicators) → AI 执行(execution_mode=ai) →
  submit_result → AIJob(awaiting_review) → process_result(AI Review + Score Simulation)
  → human_review(accept) → **Final Version(source=human, content_type=final)**。
- **Recommendation ≠ Final**：submit 不产生 final；仅 human accept 才 +1。
- **幂等**：第二次 accept → ResultNotReadyError 拒绝；ResultReview=1。
- **Knowledge Gate**：deposit_knowledge(confirmed=False)→0；confirmed=True→1 入 bid-experience。
- **Observability**：AITrace(provider=starsea, model=deepseek-v4-flash, mode=ai, tokens/cost/latency)
  + AuditLog 落库；跨租户 get_trace 拒绝；tenant A 自查 OK。
- **安全/架构**：代码零硬编码密钥与模型；Provider/Model 全部经 packages/config 配置化。

### V1.0-06 要点

- `test_gateway_defaults_when_not_configured` 依赖宿主环境变量 AI_PROVIDERS_FILE 默认值；
  escalated/宿主模式下可能注入真实 providers.json 触发真实 Provider 401 而非预期的
  AIServiceUnavailableError。修复：显式传 providers/models/routing example 配置，消除环境依赖。

### V1.0-04 要点

- **真实缺陷**：标准 MCP Client 只能经 `arguments` 传参，而工具 `inputSchema`
  `additionalProperties: false`，无法提供 `_meta.credential` → 所有 `tools/call`
  返回 `-32001 unauthenticated`（协议连得上、工具调不动）。
- **修复（additive，默认行为零变更）**：`MCP_AUTH_MODE=token|launcher`。
  launcher 通道以【进程边界】为信任边界，身份取自服务端环境变量
  （`MCP_LAUNCHER_TENANT_ID` / `USER_ID` / `TASK_ID`），缺 `MCP_AUTH_TOKEN`
  或非法 tenant 一律 deny；客户端无法自声明 tenant/task 扩权。
- **真实验证**：真实库 52 表 + 真实多租户数据，经与 WorkBuddy 相同的 stdio 入口
  完成 initialize → tools/list(9) → get_task_package → update_job_status →
  submit_result → get_knowledge_context 全链路；负向（无 token / token 通道）
  均正确 -32001。
- **遗留待用户操作**：改完 `~/.workbuddy/mcp.json` 后需**完全退出 WorkBuddy
  再启动**，MCP 进程才会注入新 env（详见 `docs/MCP-WORKBUDDY-SETUP.md`）。

### V1.0-05 测试隔离修复（2026-09-07）

- **真实缺陷**：`backend/tests/test_tenant.py` / `test_rbac.py` 原实现对
  `database.engine`（真实 `bid_platform.db`）执行 `Base.metadata.drop_all(bind=engine)`
  —— **跑一次完整回归就把真实库清空**。这解释了历史现象「真实 db 一直是 0 表」。
- **修复**：两文件全部改用独立临时 SQLite `:memory:` + `StaticPool`（强制单连接
  共享，否则 FastAPI 端点用新连接查不到 seed 数据），API 测试经
  `app.dependency_overrides[get_db]` 指向临时库，绝不触碰真实引擎。
- **新增红线** `backend/tests/test_test_isolation.py`：
  静态扫描（测试不得把真实 engine 绑到 create_all/drop_all、不得 import 真实
  engine）+ 运行期断言（回归结束后真实库必须仍有表）。
- **新基线**：严格模式 `-W error` **515 passed**（511 + 4 修复项）；compileall exit 0。
- **真实验证复核**：真实库重新 seed 后 52 表 / 6 项目 / 3 用户；MCP launcher
  通道 initialize → tools/list(9) → get_task_package → submit_result(真实回写)
  全链路 OK，负向（无 token / token 通道）均 -32001。
- 提交：`99d805d fix: prevent tests from wiping the real bid_platform.db (V1.0-05)`

### TASK-AI-CORE-006A-R — Bid Commander 架构规范恢复（2026-09-28）

- canonical recovery baseline = 85d42d4f68a7636ea775832cb7c80079644d654f
- lost 006A-006E implementation line = not present in canonical Git（历史 commit dd0232f1 / a89151dd / 59cc8e4 均 NOT current Git truth，不声称其真实）
- 006A-R = spec restoration（仅规范，不实现）：docs/architecture/TASK-AI-CORE-006A-R-SPEC.md
- Commander = NON-AUTHORITATIVE ORCHESTRATION；project placement = /projects/[projectId]/commander
- 006B-R = 13 命令应用基础（无 public API / 无前端 / 无表 / 无迁移）；006C-R = 3 API；006D-R = workspace；006E-R = project-scoped home
- NEW TABLES = 0 / MIGRATIONS = 0 / NEW AI AUTHORITY = 0
- DEP-001 = CANCELLED for current baseline（GREENLET DECLARED = NO）
- next authorized implementation = 006B-R only after Architecture Controller accepts 006A-R
- V1.2.0 RC = FROZEN-BLOCKED（VERSION = 1.1.0，不 tag / 不 push / 不 CI / 不 Release）

---

## TASK-AI-CORE-006B-R1C — Bid Commander 精确 13 命令契约恢复（2026-09-29）

- canonical baseline = ca076317f5cc9f2e2d633fb494ad540c97289401（006A-R commit）
- 006A-R = SEALED；006B-R1 = AUDIT COMPLETE / PROPOSED NEW REGISTRY NOT FROZEN
- 006B-R1C = EXACT CONTRACT RESTORATION（Controller 受控重建采用并冻结精确 13 命令 ID，非 bid-platform 先前 Git 历史，非 006B-R1 候选 ID）
- 契约文件：docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md
- CMD-01..CMD-13 精确冻结；AVAILABLE=YES(9) / PARTIAL(1:06) / UNAVAILABLE(3:07,08,10)
- PERMISSION CATALOG VERIFIED=YES / PERMISSION GAPS=NONE
- WEAK ROUTER SECURITY DEBT = RECORDED（projects.py / scorestrategy.py，V1.2.0 RC 前发布阻塞）
- solution.generate_section 不在注册表；006C-R = 3 API；NEW TABLES=0 / MIGRATIONS=0 / DEP-001=CANCELLED
- next = 006B-R2 IMPLEMENTATION（仅 Architecture Controller 接受 006B-R1C 之后）
- V1.2.0 RC = FROZEN-BLOCKED（VERSION=1.1.0）
---

## TASK-AI-CORE-006B-R2 — Bid Commander 13 命令应用基础实现（2026-09-29）

- authorization baseline = a4320e79572fc01bd5a3311a6df385894c7a6373
- provenance correction commit = 61001b00e9715dcb0435459987e40cd1b7ff1dc9（contract §3 + 4 治理文件同步）
- 006B-R1C = SEALED（13 命令精确契约 docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md）
- 006B-R2 candidate = d95fd7a36b97b57de951604201ececdc726d497c（feat(commander): restore 13-command application foundation）
- 006B-R2 candidate parent = 61001b00e9715dcb0435459987e40cd1b7ff1dc9

实现位置 = backend/commander/（__init__.py / contracts.py / registry.py / orchestrator.py / ports.py）+ backend/tests/test_bid_commander.py

纯应用层边界 = VERIFIED（源码 grep：真实 import fastapi/sqlalchemy/httpx/werkzeug/mcp = 0；真实路由 APIRouter/@app./@router./Flask = 0；ORM 写 .commit/.add/.execute/Session = 0；迁移/create_table/alembic = 0；"provider" 仅为抽象 SourceProvider Protocol 注入点，非真实 provider SDK 调用）

精确注册表 = 13 命令（CMD-01..CMD-13，command_base_ids 冻结，无别名/重命名/第 14 命令）；validate_registry() 于 import 时强制；未知命令/未知版本 → FailClosedError

可用性冻结 = AVAILABLE(9): 01,02,03,04,05,09,11,12,13；PARTIAL(1): 06（Inquiry 权威存在但 candidate-materialize 缺失）；UNAVAILABLE(3): 07,08,10（resolve_command 对 PARTIAL/UNAVAILABLE 返回 executable=False + fail_closed_reason，无伪造成功）

服务端访问上下文 = AccessContext（tenant_id / project_tenant_id / project_id / permissions）；缺失 tenant / project scope / 权限 → FAIL CLOSED；不接受客户端 tenant_id / role / actor
权限模型 = 仅用 backend/rbac.py 既有 SYSTEM_PERMISSIONS，无新权限；权限失败 FAIL CLOSED
源可用性契约 = SourceAvailability(AVAILABLE/EMPTY/DEGRADED/UNAVAILABLE)；DEGRADED/UNAVAILABLE 不得转为 0/complete/ready/safe
Situation 维度 = project/tender/scoring/strategy/selection/pricing/bid_assembly/ai/external/workflow/deadlines/milestones/results；Deadline=Project.deadline + Tender.bid_deadline；Milestone=BidTask/Project.tasks（均为 Situation 维度，非命令）
Attention = 可解释 + 源关联 + 保留 provenance；NextAction = 计划/推荐，含 command_id/reason/owner/availability/human_gate/result_authority
human-final 不可自动执行；05 非 Human Accept；12/13 非直接定稿；无 fake automated-bid/reminder

静态架构复核（§15）= PASS：COMMAND COUNT=13 / PUBLIC API=0 / FASTAPI ROUTER IMPORTS=0 / DIRECT PROVIDER CALLS=0 / WORKBUDDY CALLS=0 / ORM WRITES=0 / NEW TABLES=0 / MIGRATIONS=0 / NEW AI AUTHORITY=0 / NEW WORKFLOW ENGINE=0 / NEW REMINDER INFRA=0；CMD-06=PARTIAL / CMD-07=UNAVAILABLE / CMD-08=UNAVAILABLE / CMD-10=UNAVAILABLE

BACKEND FULL GATE（CANONICAL `python -m pytest`，isolated temp dir）:
- 006B-R2-GATEFIX 阶段（同机旧临时目录）：collected=1548 / passed=1548 / failed=0 / errors=0 / skipped=0 / **pytest exit=1**（Bash 沙盒 SAFE_DELETE_BULK_CONFIRM_REQUIRED 守卫在 teardown 批量清理 257 个历史垃圾临时目录时中止进程；JUnit 实证测试全绿，但进程退出码非 0 → GATE NOT GREEN；分类 EXTERNAL_ENVIRONMENT_FAILURE）
- 006B-R2-ENV-GATE 阶段（仓库外新建专用空临时目录，TEMP/TMP/TMPDIR 指向它，旧 46 个垃圾目录未触碰）：**collected=1548 / passed=1548 / failed=0 / errors=0 / skipped=0 / pytest exit=0**
- SAFE-DELETE BLOCKER = RESOLVED（干净专用临时目录隔离，SAFE_DELETE 触发计数=0）
- 证据日志 = /d/bid-platform/gate-evidence/006B-R2-20260929-213321/backend-full.log
- BACKEND FULL GREEN = YES（FAILED=0 / ERRORS=0 / EXIT=0；JVM/进度条非权威，以进程退出码为准）

COMMANDER FOCUSED = backend/tests/test_bid_commander.py（A-AJ，34 passed / 0 failed / 0 errors / exit 0）

006B-R2 = IMPLEMENTED CANDIDATE（pending Architecture Controller 最终封印）

WEAK LEGACY ROUTER SECURITY DEBT = OPEN / RELEASE-BLOCKING（backend/routers/projects.py、backend/routers/scorestrategy.py 既有弱路由，本任务不修）

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，TASK-SECURITY-001-C1 已完成 / 所有 gates 全绿，等待 Architecture Controller 最终裁决）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

HARD STOP：治理提交后不实现 006C-R / 不加 API / 不启动 006D-R / 不修弱路由 / 不恢复 RC / 不 push。等待 Architecture Controller 最终裁决。

## TASK-AI-CORE-006C-R — Bid Commander 专用 project-scoped API 恢复（2026-09-30）

- authorization baseline = 893b0f9ef60d6aab594f5a4a1dd9e24dd0c397a3
- 006B-R2 = SEALED（13 命令应用基础；精确契约 docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md）
- 006C-R candidate = 164895f751369b0e95373cf428df195d5731db63（feat(commander): restore dedicated commander api）
- 006C-R candidate parent = 893b0f9ef60d6aab594f5a4a1dd9e24dd0c397a3

实现位置 = backend/routers/bid_commander.py（3 端点）+ backend/main.py（PROTECTED 接线）+ backend/tests/test_bid_commander_api.py（33 例）

COMMANDER API COUNT = 3（恰好）：
- API-01 = GET /api/projects/{project_id}/bid-commander/situation（CMD-01）
- API-02 = GET /api/projects/{project_id}/bid-commander/actions（CMD-02 + CMD-03）
- API-03 = POST /api/projects/{project_id}/bid-commander/advisory-runs（CMD-04）
- 无第 4 端点；无通用 /commands/{id}/execute；无通用任务启动端点

抽象层分离（006C-R-C1 纠正核心）：
- Commander 命令 ID = advisory.reanalyze.v1（CMD-04，006B 冻结 13 命令之一，未重命名）
- 服务端映射的既有 Business AI 任务 = analysis.suggest（既有 8 个内置任务类型之一）
- advisory.reanalyze.v1 **未**注册为 Business AI 任务类型；命令与任务是不同抽象层
- BUSINESS AI BUILTIN TASK COUNT = 8（未新增第 9 个）；COMMANDER COMMAND COUNT = 13（未改 006B 注册表）
- COMMANDER-SPECIFIC BUSINESS AI TASK TYPES = 0

服务端认证与作用域 = Fail Closed 401（PROTECTED 自动挂 require_password_current）；Identity Bridge（User.id≠TenantUser.id 显式绑定）；项目优先租户解析（跨租户 DENY/404 不泄露）；独立强制 RBAC/租户/项目作用域（不复用弱路由授权）；服务端构造 006B AccessContext，客户端不得上送 tenant/role/actor

权限强制 = Commander 命令权限（analysis.read，006B 冻结）+ 映射任务权限（analysis.suggest 的 tender.read）一并强制，避免 Commander 成为绕过既有能力权限的后门

客户端权威字段 fail closed = task_type / business_refs / requested_by / tenant_id / actor / formal_target / provider / model / context_builder 出现即 422，绝不静默采信

权威输入推导 = tender 由服务端从项目状态推导（Tender.biz_project_id + 租户双作用域），不信任客户端 tender 归属；无权威招标 → 404 fail closed（不推导、不伪造分析上下文）

Advisory 委派既有权威 = 仅委托 business_ai_launcher：
- WORKBUDDY → 复用 AITaskPackage + ExternalDispatch + Attempt（analysis.suggest 在既有注册表中已声明支持 WORKBUDDY，非 Commander 新增）
- PLATFORM_AI → 走既有受治理 Platform AI 路径（analysis.suggest 的 PLATFORM_AI capability 未配置 → 诚实拒绝 422，绝不伪造 ExternalDispatch）
- 无 Commander AI Gateway / Model Router / 第二 AIJob authority / 直接 Provider 或 WorkBuddy 调用

静态架构复核（§16）= PASS：COMMANDER COMMAND COUNT=13 / BUSINESS AI BUILTIN TASK COUNT=8 / COMMANDER-SPECIFIC BUSINESS AI TASK TYPE=0 / COMMANDER API COUNT=3 / GENERIC COMMAND EXECUTION API=0 / NEW AI GATEWAY=0 / NEW MODEL ROUTER=0 / NEW AIJOB AUTHORITY=0 / NEW EXTERNAL EXECUTION AUTHORITY=0 / DIRECT PROVIDER CALL=0 / DIRECT WORKBUDDY CALL=0 / NEW TABLES=0 / MIGRATIONS=0 / CLIENT TRUSTED TENANT=0 / CLIENT TRUSTED TASK TYPE=0 / CLIENT TRUSTED ACCEPT ACTOR=0 / HUMAN ACCEPT BYPASS=0 / KNOWLEDGE AUTO-DEPOSIT=0

CORRECTED FOCUSED TESTS（§15）= 150 passed / 0 failed / 0 errors / exit 0（test_bid_commander.py + test_bid_commander_api.py + test_phase37_business_ai.py + test_phase37_2_context.py + test_business_ai_launcher.py）

FINAL BACKEND FULL（§17）= 仓库外新建专用空临时目录（D:/pytest-006C-R-C1-FINAL；TEMP/TMP/TMPDIR 指向它，tempfile.gettempdir() 已验证解析到该目录；未用 -p no:logging；未排除测试；未关闭 safe-delete；未删旧 pytest 垃圾）：**collected=1581 / passed=1581 / failed=0 / errors=0 / skipped=0 / pytest exit=0**（006B-R2 baseline=1548；+33 全为 006C 新增测试，未移除无关测试）
- 证据日志 = D:/pytest-006C-R-C1-FINAL/backend-full.log + junit.xml
- BACKEND FULL GREEN = YES（FAILED=0 / ERRORS=0 / EXIT=0；以进程退出码为准）

PRE-CORRECTION BACKEND FULL = DIAGNOSTIC ONLY（纠正前实现含未授权的 advisory.reanalyze.v1 第 9 个任务类型；exit=0，不作最终验收证据）

006C-R = IMPLEMENTED CANDIDATE（pending Architecture Controller 最终封印）

WEAK LEGACY ROUTER SECURITY DEBT = OPEN / RELEASE-BLOCKING（backend/routers/projects.py、backend/routers/scorestrategy.py 既有弱路由，本任务不修）

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，TASK-SECURITY-001-C1 已完成 / 所有 gates 全绿，等待 Architecture Controller 最终裁决）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

HARD STOP：治理提交后不实现 006D-R / 不加第四 Commander API / 不创建第 9 个 Business AI 任务类型 / 不修弱路由 / 不恢复 RC / 不 push。等待 Architecture Controller 最终裁决。

## TASK-AI-CORE-006D-R — Project Commander Workspace 重建（前端聚焦，2026-09-30）

- 006C-R = SEALED（3 端点冻结；GOVERNANCE = 1dda66e39823f3d43dfdddbc4605715607c0e07f）
- 006D-R candidate = fcbf455d67052897a82e76a86dfbbf2e4c3f8f21（feat(commander): restore project commander workspace）
- 006D-R candidate parent = 1dda66e39823f3d43dfdddbc4605715607c0e07f
- ROLE = ACTIVE_WRITER；MODE = 前端实现 + 测试 + 本地门禁 + 提交（后端零改动）

前端交付（消费 006C 冻结 3 API，不新建后端权威）：
- 规范路由 = /projects/:projectId/commander（canonical：006D-R-C1 纠正，原 /project/:id/commander 为 frozen-contract deviation，已修正）
- legacy Commander 单数路由 = 0（不保留 /project/:id/commander 作为第二公开 Commander 路由）
- projectId = 动态（从 canonical 路由参数读取，杜绝硬编码 /project/1）
- 修复硬编码 /project/1 导航 → 动态当前项目；新增「作战指挥台」入口
- 新增恰好 3 个 Commander client 函数（GET situation / GET actions / POST advisory-runs）；无通用 /commands/{id}/execute
- 新增 commanderContract.ts：只读消费契约 + 纯视图助手；无前端权威、不复制 13 命令注册表
- 新增 CommanderWorkspace 页：SITUATION / ATTENTION / NEXT ACTIONS / ADVISORY 四板块
  - 源状态语义 AVAILABLE / EMPTY / DEGRADED / UNAVAILABLE 诚实透传，不伪造成 ready
  - 仅 advisory.reanalyze.v1 经 advisory-runs 提交（request-only + human-gated）；其余命令 display-only
  - 无 fake AI 进度 / 伪造在线指示 / Token 成本；PLATFORM_AI 当前诚实 fail-closed（analysis.suggest capability 未配置），WORKBUDDY 已支持
  - readOnly 属性支持归档项目（不开放提交）

永久不变量（前端侧同样适用）：
- CLIENT_TRUSTED_TENANT / TASK_TYPE / ACCEPT_ACTOR = 0
- FAKE_AI_PROGRESS / FAKE_WORKBUDDY_ONLINE / FAKE_TOKEN_COST = 0
- GENERIC_COMMAND_EXECUTION / DIRECT_PROVIDER / WORKBUDDY_CALL / NEW_AI_AUTHORITY = 0

门禁（本地）：
- BACKEND CHANGES = 0（backend/ 未触碰；无新表 / 迁移 / 新 AI 权威）
- tsc --noEmit = 0
- vitest run = 17 files / 219 tests passed（含 006D 新增 3 个 src 套件 + 1 个 e2e spec）
- vite build = exit 0
- 静态架构门禁（§31）= PASS：规范路由 / 无硬编码 /project/1 用于 Commander / API 数=3 / 无通用 execute UI / 无直连 provider 或 WorkBuddy / client-trusted=0 / fake=0 / 后端=0
- BROWSER E2E = NOT EXECUTED（Windows Playwright worker 内 spawn 子进程/HTTP 导致 300s 强杀 exit 1；spec 已提交供 Linux CI；以 CI 真实 runner 为最终门禁）

006D-R = IMPLEMENTED CANDIDATE（pending Architecture Controller 最终封印）

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，TASK-SECURITY-001-C1 已完成 / 所有 gates 全绿，等待 Architecture Controller 最终裁决）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

HARD STOP：006D-R-C1 治理纠正完成；006E-R 已由 Architecture Controller 授权并实现（见下）。其余硬约束仍生效：不加后端 API / 不修弱路由 / 不恢复 RC / 不 push。等待 006E-R 最终验收与 V1.2.0 RC baseline 决策。

## TASK-AI-CORE-006D-R-C1 — Canonical Route Correction（2026-09-30）

- 006D-R-C1 candidate = 1ddfd3ea75b585aeceb1c80d9a3b84b3197d1b61（fix(commander): restore canonical project commander route）
- 纠正项：Commander canonical 浏览器路由由 /project/:id/commander 修正为 /projects/:projectId/commander（006D-R frozen-contract deviation）
- legacy Commander 单数路由 = 0；projectId = 动态（从 canonical 路由参数读取，杜绝硬编码 /project/1）
- 后端改动 = 0（backend/ 未触碰）；Commander API 数 = 3（不变）
- 前端测试 = 18 files / 225 passed（EXIT=0）；tsc --noEmit = 0；vite build = exit 0
- 静态路由门禁（§15）= PASS：canonical 路由 / 无 legacy singular / 无硬编码 /project/1 / API 数=3 / 无通用命令执行
- BROWSER E2E = NOT EXECUTED（Windows Playwright 同前 blocker；spec URL 已更新为 /projects/{projectId}/commander，供 Linux CI）
- weak legacy router security debt = OPEN / RELEASE-BLOCKING（/api/projects/{project_id} 路由无 tenant 隔离）
- V1.2.0 RC = FROZEN-BLOCKED
- 006D-R = IMPLEMENTED CANDIDATE — CORRECTED

- 006D-R = SEALED / ACCEPTED — LOCAL GATE（经 006D-R-C1 纠正，canonical 路由 = /projects/{projectId}/commander）

## TASK-AI-CORE-006E-R — Project Commander HOME / INTAKE / ANALYSIS（2026-09-30）

 - 006E-R = SEALED / ACCEPTED — LOCAL GATE CANDIDATE（AUTHORIZED；起始 HEAD = eec7c001a6a0f6753205b2f6d2de2900c43c150c）
- implementation commit = 0df77d297b25a30ca9375cb87acb17e6eb51f5da（feat(commander): restore project home intake analysis）
- 006E 在 sealed canonical 路由 /projects/:projectId/commander 内新增三种前端体验模式：HOME（默认）/ INTAKE（资料入口）/ ANALYSIS（分析中心）；均为前端编排/导航视图，不新增全局 Commander 路由。
- 006E modes = HOME / INTAKE / ANALYSIS；Home scope = project-scoped（动态 projectId）
- Commander canonical route = /projects/{projectId}/commander（不变）
- Intake authority = 既有 Tender/Documents/BidDoc 权威（TenderCenter / DocumentsCenter / BidDocAnalysis），仅 SUMMARY+STATUS+NAVIGATION，不判定资料完整度、不建第二资料权威
- Analysis authority = 既有 Tender Analysis 权威（AnalysisCenter 商务/技术/价格），Commander 不持有分析确认/评分/版本权威；draft≠confirmed，AI 建议≠正式分析
- Advisory 仍仅经 advisory-runs（advisory.reanalyze.v1 → analysis.suggest），禁上送 task_type 等 9 个服务端权威键；ANALYSIS 仅「呈现」该能力
- Commander APIs = 3（不变）；new backend APIs = 0；backend source changes = 0；new tables = 0；migrations = 0；new AI authority = 0
- targeted tests = 5 files / 56 passed（EXIT=0）；006D regression = PASS；frontend full = 19 files / 243 passed（EXIT=0）
- typecheck = tsc --noEmit EXIT=0；production build = vite build EXIT=0（仅非阻塞 chunk-size 提示）
- BROWSER E2E = NOT EXECUTED（Windows Playwright 同前 blocker；spec 已更新覆盖 HOME→INTAKE→ANALYSIS，供 Linux CI）
- static architecture gate（§38）= PASS：无全局/legacy Commander 路由、无硬编码 /project/1、API 数=3、无通用命令执行、无前端 provider/WorkBuddy 直连、无客户端 tenant/task/actor、无浏览器分析/项目权威、无伪造进度/在线/成本/评分
- weak legacy router security debt = OPEN / RELEASE-BLOCKING（/api/projects/{project_id} 路由无 tenant 隔离）
- V1.2.0 RC = FROZEN-BLOCKED
- next = ARCHITECTURE CONTROLLER 006E-R FINAL ACCEPTANCE AND V1.2.0 RC BASELINE DECISION

HARD STOP：006E-R 实现提交后不修弱路由 / 不恢复 RC / 不 push。等待 Architecture Controller 最终裁决（006E-R 验收 + V1.2.0 RC baseline 决策）。
