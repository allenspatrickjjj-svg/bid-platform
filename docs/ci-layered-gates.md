# CI 分层门禁（CI-OPT-001 — Layered GitHub Actions Gates）

> 状态：FROZEN / ACCEPTED-LOCAL GATE（LOCAL-FIRST 模式，REMOTE CI DEFERRED）
> 范围：`.github/workflows/{ci,docker-build,release}.yml` + `scripts/ci_classify.py`
> 目标：减少**不必要**的昂贵 CI，**不降低任何质量门禁**。

---

## 1. 质量红线（不可协商）

| 判定 | 值 | 含义 |
|---|---|---|
| QUALITY_GATE_REDUCTION | **0** | 不删测试、不永久 skip E2E/PG/Docker/security、不改 assertion 减时、不用 `continue-on-error` 掩盖 |
| FAKE_CI_SUCCESS | **0** | 不把 failure/cancelled/timed_out 当成功；分层 skip 是「合法未要求」，不是「掩盖失败」 |
| SECURITY_CHANGE_FULL_GATE | **1** | security/RBAC/identity/MCP/WorkBuddy/AI execution authority 变更 → 强制 FULL |
| MIGRATION_CHANGE_FULL_GATE | **1** | alembic/pg_smoke/DB 运行时变更 → 强制 FULL |
| PHASE_SEAL_FULL_GATE | **1** | workflow_dispatch 显式 FULL（Phase Seal），即使 docs-only 也跑全量 |
| RELEASE_FULL_GATE | **1** | tag/release 不降级，5 个 required check 仍逐一校验，failure 永不放行 |

---

## 2. 分层结构

```
                ┌─────────────────────────────────────────────┐
   push / PR ──▶│  classify  (deterministic path classifier)  │◀── workflow_dispatch
   / dispatch   │  scripts/ci_classify.py · 纯 stdlib · 秒级   │    (Phase Seal: gate=FULL)
                └──────────────────┬──────────────────────────┘
                                   │ gate ∈ {DOCS, FAST, FULL, RELEASE}
        ┌──────────────────────────┼───────────────────────────┐
        ▼                          ▼                           ▼
   ┌─────────┐              ┌────────────┐              ┌───────────────┐
   │ DOCS    │              │ FAST GATE  │              │ FULL GATE     │
   │ GATE    │              │ 按域       │              │ 全部          │
   │ docs-   │              │ test       │              │ test          │
   │ gate    │              │ frontend-  │              │ frontend-test │
   │ (轻量)  │              │ test       │              │ test-postgres │
   └─────────┘              └────────────┘              │ browser-e2e   │
                                                        │ docker-build* │
                                                        └───────────────┘
                                          * docker-build 在独立 workflow，同 classifier
```

**RELEASE GATE**（`release.yml`，tag `v*.*.*`）独立于上述，永不分层降级。

---

## 3. Change Classification（deterministic，基于 git changed paths + event facts，**不看 commit message**）

分类器：`scripts/ci_classify.py`（纯 stdlib，CI 用裸 `python3` 直跑，无需装包）。

| 输入路径 | 域 | Gate |
|---|---|---|
| 仅 `docs/**`、`*.md`、`.agent/**`、`PROJECT_CONTEXT.md`、`WORK_HANDOFF.md` | DOCS_ONLY | **DOCS** |
| 仅 `backend/**`（无高风险） | BACKEND | **FAST**（跑 `test`） |
| 仅 `frontend/**`（无高风险） | FRONTEND | **FAST**（跑 `frontend-test`） |
| backend + frontend，或共享契约 | CROSS_LAYER | **FULL** |
| `backend/alembic/**`、`backend/pg_smoke.py` | DATABASE | **FULL** |
| `backend/{rbac,identity_bridge,identity_binding,tenant*}.py` 等 | SECURITY_CRITICAL | **FULL** |
| `backend/mcp_*`、`backend/workbuddy*` | SECURITY_CRITICAL | **FULL** |
| `backend/ai_task_registry.py`、`ai_execution_view.py`、`routers/business_ai.py`、`packages/config/**`、`external_*`、`artifact_store.py` | AI execution authority | **FULL** |
| `Dockerfile`、`.dockerignore`、`docker-compose.yml`、`deploy/**` | DOCKER | **FULL** |
| `.github/workflows/**` | WORKFLOW | **FULL** |
| `scripts/verify_release.py`、`VERSION`、`CHANGELOG.md`、requirements/package | INFRA | **FULL** |
| push tag `v*.*.*` | — | **RELEASE**（不分类，不降级） |

**Escalate-only**：workflow_dispatch 的 `gate` 输入只能**升级**（DOCS→FAST→FULL），绝不降级。路径已要求 FULL 时，请求 FAST 不会降级。

---

## 4. 各 Gate 跑什么

### DOCS GATE（docs-only，DOCS_ONLY_EXPENSIVE_CI=0）
- `docs-gate`：`git diff --check` 等轻量治理。**不**启动 backend/frontend/postgres/e2e/docker。

### FAST GATE（域内）
- backend 域 → `test`：全量 pytest + strict(`-W error`) + compileall
- frontend 域 → `frontend-test`：tsc --noEmit + vitest（含 ci-security 静态扫描）

### FULL GATE（高风险/跨层/Phase Seal）
- `test`（backend 全量 + strict + compile）
- `frontend-test`（tsc + vitest）
- `test-postgres`（真实 PG：alembic up/down/re-upgrade + schema↔ORM 零漂移 + seed/flywheel FK）
- `browser-e2e`（真实浏览器 89 用例，retries=0，证据上传）
- `docker-build`（独立 workflow：镜像可构建 + 容器冒烟 `/api/ready=200` + UID 10001 校验）

### RELEASE GATE
- `release.yml`：版本/tag 校验 → 必须指向 master HEAD → 5 个 required check 逐一校验（success 或合法 skipped/neutral，**failure 永不放行**）→ 建 immutable Release。

---

## 5. Concurrency（SUPERSEDED_BRANCH_CI_WASTE=0）

- `ci.yml` / `docker-build.yml`：`concurrency.group = <workflow>-<ref>`，`cancel-in-progress: true`。
  同一分支连续 push 时，过时的普通 CI 被取消，不再空烧 runner 分钟。
- `release.yml`：**无** concurrency 取消 —— tag/release 不可被打断或降级。

---

## 6. Cache（secondary，安全）

- `setup-python` 加 `cache: pip`（key=`backend/requirements.txt`）。
- `setup-node` 已有 `cache: npm`（key=`frontend/package-lock.json`）。
- `docker/build-push-action` 已有 `cache-from/to: type=gha`。
- 缓存仅加速依赖安装，不含 secret，不缓存会过期的构建产物判定逻辑。

---

## 7. 供应链纪律

- 所有第三方 action 均 pin 到完整 SHA（checkout@v7、setup-python@v7、setup-node@v4、docker/*、upload-artifact@v4）。
- 分类器为**自有脚本**（`scripts/ci_classify.py`），**不引入** `dorny/paths-filter` 等新第三方 action。

---

## 8. 测试与校验

- `backend/tests/test_ci_classifier.py`：**11 CASE** deterministic 分类矩阵（含 parametrize 展开为 25 用例）+ JSON 形状/严格布尔 + escalate-only + fail-closed。
- `backend/tests/test_ci_workflow_structure.py`：**13 用例**静态校验三个 workflow 的分层结构（classify 存在、昂贵 job 仅 FULL、域 job FAST+FULL、needs classify、concurrency、无 continue-on-error 掩盖、release 不降级、支持 workflow_dispatch）。
- YAML 可解析性（PyYAML `safe_load`）。
- `git diff --check` / `git diff --cached --check`。

---

## 9. LOCAL-FIRST 语义

本优化在 LOCAL-FIRST 模式下交付：本地修改 workflow/classifier/测试 + 本地静态校验 + local commit。
**不** push、**不**触发 Actions、**不**用空 commit 伪装 CI GREEN。REMOTE CI = DEFERRED；
恢复 push 后，分层门禁在真实 runner 上按上述语义生效。

---

## 10. 不变量（未来修改不得破坏）

1. 任何「非 classify」job 必须 `needs: classify`（不能绕过门禁）。
2. `test-postgres` / `browser-e2e` / `docker-build` 只在 `run_full_gate == 'true'` 跑。
3. `test` / `frontend-test` 在 FAST 或 FULL 跑。
4. 任何门禁 job 不得 `continue-on-error: true`。
5. release.yml 永远校验全部 5 个 required check，failure 永不放行。
6. 高风险域（security/migration/AI execution authority/docker/workflow/infra/跨层）永远 FULL。

以上不变量由 `test_ci_workflow_structure.py` 强制，随 backend 测试套件在 CI 运行。
