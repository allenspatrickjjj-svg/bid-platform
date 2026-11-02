# PROJECT STATUS — 双执行器运行状态

## Current Authority — V1.4.0 Seal (2026-11-01)

- Technical baseline `34a1acaf1fc94a595e48906d1d2cb94464014814`; previous governance baseline `4912bf7cb8b285fa96febf2a8dad9515fad495a4`.
- Correction baseline: E2E/test-only; production/backend/backend-test/migration/dependency/lockfile/tracked-Docker-config/new-table changes: `0`.
- PostgreSQL `16.15`, migration graph/apply/schema at `138001_business_ai_idempotency`, backup/restore, backend `1608/1608` by exact equivalence, frontend `243/243`, typecheck, and build: PASS.
- Browser initial `93 collected / 50 passed / 15 failed / 28 not run / exit 1`; causes were legacy E2E identity/RBAC fixtures, two missing `tender.write` grants, stale route/page expectations, ambiguous Commander locators, and Phase 35 load timing. No production regression. Resolved `15/15`; affected specs `53/53`; final `93/93`, 0 failed/skipped, exit 0.
- Fresh isolated Docker `bid-platform-rc-correction-001` on port 18081: PASS. Original `bid-platform-local-prod-pgdata` preserved with stale credential state; port 18080 not repaired or used as acceptance evidence.
- MCP dynamic `88/88 PASS`; architecture `210/210 PASS`; Commander non-authoritative; authority/security boundaries preserved; no duplicate authority.
- Security C1: `f17cdfbbf2dc19c457b57124cbb48be74e6dde35` + `0da831b27537c49299df44387bddf139a10e12b2` + `4912bf7cb8b285fa96febf2a8dad9515fad495a4`; isolation `9/9`, tenant auth `27/27`, focused `51/51`: PASS.
- RC governance baseline `1c8080606bc43f842379f84061cb53938942bea6`.
- V1.2.0 release commit `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- Version `1.2.0`; `v1.1.0` unchanged/immutable.
- Local tag `v1.2.0` targets exactly `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- **V1.2.0 RC = SEALED / LOCAL RELEASE GATE GREEN. RC blockers = NONE.**
- **V1.2.0 RELEASE = RELEASE SEALED — LOCAL. Release blockers = NONE.**
- Push and remote sync deferred; GitHub Release not published; production/cloud not deployed and not authorized.

Historical status sections below do not override this authority.

本文件**只记录执行状态与指针**，不承载详细进度（详细进度见 `docs/roadmap.md`、
`PROJECT_CONTEXT.md`、`docs/current-status.md`）。

Dual-Agent Protocol:
ENABLED

Protocol:
docs/DUAL_AGENT_PROTOCOL.md

Current Handoff:
WORK_HANDOFF.md

Autonomy Contract:
docs/WORK_AUTONOMY.md

Current Roadmap State:
Phase 0–20 SEALED; V1.0.0 released; Phase 20 local Production-like deployment accepted. Phase 21 discovery is complete with `V1.1 ROADMAP READY / PRODUCT REVIEW REQUIRED`; Cloud Migration remains deferred.

### V1.2 Phase 31 — Product Planning & Gap Discovery (READ-ONLY, FROZEN 2026-09-23)

READ-ONLY gap discovery complete and FROZEN. Capability matrix (24 closed-loop stages) +
P0/P1/P2/P3 + Phase 32–40 proposal in `docs/phase-31-v1.2-product-gap-discovery.md`.
COMPLETE=0 / PARTIAL=15 / PLACEHOLDER=5 / MISSING=1 (stage 20 submission/opening) /
LEGACY=1 group (dual-track legacy↔canonical coexistence). Roadmap decisions A1–A4 / P1–P4 approved.

### V1.2 Phase 32 — Canonical Business Domain Convergence (IN PROGRESS)

Architecture freeze: Legacy = read compatibility; Canonical = single future write authority;
NO dual-write / NO guessed mapping / NO ID-equality inference / NO third Project·Tender aggregate.
First action = READ-ONLY inventory + Entity Mapping Matrix. No migration before the Mapping
Matrix and the Phase 32 SPEC are frozen; unresolvable legacy entities are marked UNRESOLVED.
Next stop: PHASE 32 SPEC READY.

## 规则要点

- 任意时刻只有一个 ACTIVE WRITER 修改 working tree，另一个为 HOT STANDBY（只读）。
- 接棒者必须先读 `WORK_HANDOFF.md` → `docs/DUAL_AGENT_PROTOCOL.md` → `docs/WORK_AUTONOMY.md`
  → `PROJECT_CONTEXT.md` → `docs/roadmap.md`，再执行 `git status` / `git diff` / `git log`。
- 现场优先级：**真实 Git / working tree > WORK_HANDOFF.md > roadmap > PROJECT_CONTEXT.md >
  本文件 > 聊天记忆**。
- 本机锁 `.agent/ACTIVE_WRITER` 属于临时本机状态，**不写入本文件、不提交 Git**。
- 只有 `ARCHITECTURE BLOCKER` / `USER ACTION REQUIRED` / `REAL INTEGRATION BLOCKED`
  三种状态允许暂停对应任务；其余独立工作继续自主推进。
### V1.1 Phases 22–24

Internal bid execution foundation implemented: API-backed document artifacts,
formal Bid/No-Bid decisions, result evidence, product/quote snapshots and
immutable submission digests (`128001`). External AI dispatch remains a separate
product-contract review item.

### V1.1 Phases 25–27

External dispatch/attempt/lease contract, existing Review → Simulation → Human
Accept → Final integration, and Final-gated knowledge deposit are accepted and
sealed at `2ecda47`. Contract and simulated paths are tested; a real WorkBuddy
executor ran a real claim → context → submit cycle (Attempt #1 = SUBMITTED).

### V1.1 Phase 29 — RC Readiness & RC Closure (2026-09-23)

V1.1 RC audit + closure complete. Fixed: `/api/v11` tenant guard (server-derived,
fail-closed); External Dispatch identity boundary (Control Plane vs Executor Data
Plane — human HTTP → executor ops = 403, executor entry = MCP authenticated
contract only); removed fabricated business scores (`SelectionCenter`/`ProjectDashboard`
now render "待评估" with no formal data source). Accepted V1.1 limitations recorded
as V1.2 product-depth candidates: `AnalysisCenter` read-only, Price Analysis shared
implementation. Version held at `1.0.0` / tag `v1.0.0`; no v1.1.0 tag/Release/deploy
(deferred to explicit Release Authorization). All blocking gates green.

### V1.1 Phase 28 — Real WorkBuddy Integration Operations (ACCEPTED / SEALED, 2026-09-23)

Happy Path executed by real principals: WorkBuddy Desktop as real External
Executor; Human Accept by authenticated `tenant1-user2` (ResultReview id=5);
Final = SolutionContent #11 (content_type=final, source=human, version_no=1);
Knowledge Deposit executed from the accepted Final via fail-closed
`deposit_accepted_final` → KnowledgeDocument id=19 (full provenance, digest
chain `cc783f5a…` end-to-end). Governance gap closed: `knowledge.deposit`
permission, migration `132001` (provenance + `uq_kb_accepted_final`), 10 tests.
Phase 28 is **ACCEPTED / SEALED** (V1.1 RC). Local runtime caveat: authoritative
Phase 28 dataset lives in `backend/bid_platform.db` (host dev SQLite); local-prod
PostgreSQL does not contain it — environment unification is a separate task.

### V1.2 TASK-AI-CORE-006A-R — Bid Commander 架构规范恢复（2026-09-28）

- canonical recovery baseline = 85d42d4f68a7636ea775832cb7c80079644d654f
- lost 006A-006E implementation line = not present in canonical Git（历史 commit dd0232f1 / a89151dd / 59cc8e4 均 NOT current Git truth，不声称其真实）
- 006A-R = spec restoration（仅规范，不实现）：docs/architecture/TASK-AI-CORE-006A-R-SPEC.md
- Commander = NON-AUTHORITATIVE ORCHESTRATION；project placement = /projects/[projectId]/commander
- 006B-R = 13 命令应用基础（无 public API / 无前端 / 无表 / 无迁移）；006C-R = 3 API；006D-R = workspace；006E-R = project-scoped home
- NEW TABLES = 0 / MIGRATIONS = 0 / NEW AI AUTHORITY = 0
- DEP-001 = CANCELLED for current baseline（GREENLET DECLARED = NO）
- next authorized implementation = 006B-R only after Architecture Controller accepts 006A-R
- V1.2.0 RC = FROZEN-BLOCKED（VERSION = 1.1.0，不 tag / 不 push / 不 CI / 不 Release）

### V1.2 TASK-AI-CORE-006B-R1C — Bid Commander 精确 13 命令契约恢复（2026-09-29）

- canonical baseline = ca076317f5cc9f2e2d633fb494ad540c97289401（006A-R commit）
- 006A-R = SEALED；006B-R1 = AUDIT COMPLETE / PROPOSED NEW REGISTRY NOT FROZEN
- 006B-R1C = EXACT CONTRACT RESTORATION（Controller 受控重建采用并冻结精确 13 命令 ID，非 bid-platform 先前 Git 历史，非 006B-R1 候选 ID）
- 契约文件：docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md
- CMD-01..CMD-13 精确冻结；AVAILABLE=YES(9): 01,02,03,04,05,09,11,12,13；PARTIAL(1): 06（Inquiry 权威存在但 candidate-materialize 缺失）；UNAVAILABLE(3): 07,08,10
- PERMISSION CATALOG VERIFIED=YES / PERMISSION GAPS=NONE（project.read/tender.read/analysis.read/selection.read/quote.read/quote.write/bid_assembly.read/bid_assembly.review 均存在于 backend/rbac.py SYSTEM_PERMISSIONS）
- WEAK ROUTER SECURITY DEBT = RECORDED（projects.py / scorestrategy.py 弱授权面，PRE-EXISTING，V1.2.0 RC 前发布阻塞；本任务不修复）
- 【2026-11-02 复核订正：该项已修复，不再是发布阻塞】`projects.py` 与 `routers/scorestrategy.py` 的弱授权面已由后续任务 #299（projects.py 租户授权修复：list 泄漏 + dashboard 误用 resolver）与 #300（scorestrategy.py 补齐 User→Tenant→TenantUser→RBAC→scope 完整链）收敛。复核证据：① `scorestrategy.py` **23/23 端点**均调用 `_authorize()`（租户归属 → 身份桥 principal → `has_permission`）；② `projects.py` 由 main.py 以 `require_legacy_tenant` 路由级挂载（内含 `require_password_current`，认证全覆盖），且资源型端点另有「资源权威 tenant_id + `resolve_principal` + `has_permission`」判定；③ 唯一无 `has_permission` 的 `POST /parse-basic-info` 为**纯文本解析工具**（不读库、不触碰租户资源），无资源可授权，不构成缺口。本行原为 006B-R 期记录，保留以存史，**不得再作为发布阻塞引用**。
- solution.generate_section 不在注册表（COMMAND COUNT=13）；006C-R = 3 API
- NEW TABLES=0 / MIGRATIONS=0 / NEW AI AUTHORITY=0 / DEP-001=CANCELLED
- next = 006B-R2 IMPLEMENTATION（仅 Architecture Controller 接受 006B-R1C 之后）
- V1.2.0 RC = FROZEN-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）
---

### V1.2 TASK-AI-CORE-006B-R2 — Bid Commander 13 命令应用基础实现（2026-09-29）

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

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，等待剩余 security gates）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

HARD STOP：治理提交后不实现 006C-R / 不加 API / 不启动 006D-R / 不修弱路由 / 不恢复 RC / 不 push。等待 Architecture Controller 最终裁决。

### TASK-AI-CORE-006C-R — Bid Commander 专用 project-scoped API 恢复（2026-09-30）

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

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，等待剩余 security gates）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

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

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，等待剩余 security gates）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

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
