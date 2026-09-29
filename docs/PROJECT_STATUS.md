# PROJECT STATUS — 双执行器运行状态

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
- V1.2.0 RC = FROZEN（VERSION = 1.1.0，不 tag / 不 push / 不 CI / 不 Release）

### V1.2 TASK-AI-CORE-006B-R1C — Bid Commander 精确 13 命令契约恢复（2026-09-29）

- canonical baseline = ca076317f5cc9f2e2d633fb494ad540c97289401（006A-R commit）
- 006A-R = SEALED；006B-R1 = AUDIT COMPLETE / PROPOSED NEW REGISTRY NOT FROZEN
- 006B-R1C = EXACT CONTRACT RESTORATION（Controller 受控重建采用并冻结精确 13 命令 ID，非 bid-platform 先前 Git 历史，非 006B-R1 候选 ID）
- 契约文件：docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md
- CMD-01..CMD-13 精确冻结；AVAILABLE=YES(9): 01,02,03,04,05,09,11,12,13；PARTIAL(1): 06（Inquiry 权威存在但 candidate-materialize 缺失）；UNAVAILABLE(3): 07,08,10
- PERMISSION CATALOG VERIFIED=YES / PERMISSION GAPS=NONE（project.read/tender.read/analysis.read/selection.read/quote.read/quote.write/bid_assembly.read/bid_assembly.review 均存在于 backend/rbac.py SYSTEM_PERMISSIONS）
- WEAK ROUTER SECURITY DEBT = RECORDED（projects.py / scorestrategy.py 弱授权面，PRE-EXISTING，V1.2.0 RC 前发布阻塞；本任务不修复）
- solution.generate_section 不在注册表（COMMAND COUNT=13）；006C-R = 3 API
- NEW TABLES=0 / MIGRATIONS=0 / NEW AI AUTHORITY=0 / DEP-001=CANCELLED
- next = 006B-R2 IMPLEMENTATION（仅 Architecture Controller 接受 006B-R1C 之后）
- V1.2.0 RC = FROZEN（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）
