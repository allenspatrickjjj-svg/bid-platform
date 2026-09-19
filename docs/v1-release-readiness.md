# V1.0 Release Readiness & Final Acceptance — 16.1 Read-Only Discovery

> 阶段：Phase 16.1（只读盘点，无代码改动）
> 基线 HEAD：`06692ba29ecb2e7e0f047412082b2951f2c311ea`（master，远端同步，工作树 clean）
> 方法：仅读取源码 / 配置 / CI / Docker / 文档与历史 CI runner 结论；未运行任何写库或部署操作。
> 分类口径：`READY`（生产可用）／`PARTIAL`（可用但有缺口）／`MISSING`（缺失，需补）／`BLOCKER`（阻塞发布）
> 结论：**无架构级 Blocker**，可进入 16.2 收口。
>
> 后续状态（2026-09-19）：16.2 建议的五项已全部完成；本文以下
> PARTIAL/MISSING 为 16.1 时点的发现快照。发布自动化已转入 Phase 17.1，
> 范围仅为 tag-driven 源码 GitHub Release，不包含云部署。

---

## 0. 概要

平台已完成 Phase 0–15 全部 16 个阶段，AI 平台核心 + 投标业务全链路可用，CI 五道门禁（test / test-postgres / frontend-test / browser-e2e / docker-build）在 `06692ba` 全部 success（已实读 GitHub Actions runner 结论）。本盘点复核发布就绪度，覆盖：生产配置、默认账号、环境变量、Docker、数据库迁移、备份恢复、CI/CD、健康检查、安全门禁、部署文档、完整业务验收链。

---

## 1. 十维度盘点

### 1.1 生产配置（Production Config） — READY
- 配置层：`backend/config/__init__.py`（pydantic-settings `BaseSettings`），OS 环境变量 > `backend/.env` > 默认值。
- 集中化：V1.0-37 完成，631 回归通过；密钥零硬编码（`starsea_api_key` 仅作字段声明，真实密钥经 `api_key_ref: env:NAME` → `SecretResolver` 取 OS 环境）。
- AI Provider/Model/Routing：`packages/config/*.example.json` 仅含 `env:` 引用；真实 `providers.json` 列入 `.gitignore`，仓库不落明文。
- 启动校验：`APP_ENV=prod` 且 `SECRET_KEY` 为空 → `model_validator` 抛 `ValidationError` 拒绝启动（安全门禁）。
- 配置后端：`RAG_VECTOR_BACKEND=json_exact`（当前小规模语料选定，未知后端在 `vector_store.py` 中 fail-closed）。
- 参见 `backend/config/README.md`、`packages/config/README.md`。

### 1.2 默认账号（Default Accounts） — READY（生产路径安全）
- 生产 `APP_ENV=prod`（`docker-compose.yml` 已设 `APP_ENV: prod`）：`seed.ensure_default_users()` **仅建 `admin`**；口令来自 `ADMIN_PASSWORD` 注入，未注入则生成**一次性随机口令**并打印一次日志，且 `must_change_password=True`（首登强制改密）。**绝不创建 manager/member 演示账号**。
- 开发/演示（`APP_ENV≠prod`）：补齐 `admin/manager/member`，统一口令 `123456`（测试基线依赖，已在代码注释中标明勿改；docker-compose 生产路径不受影响）。
- 风险点：历史文档 `docs/architecture.md:298` 标注「默认密码弱口令」——该描述仅针对 demo 模式，生产路径已被 1.2 机制缓解，非发布阻塞。

### 1.3 环境变量（Environment Variables） — READY
- 完整清单见 `backend/.env.example`（35+ 项）与 `config/__init__.py` 字段定义。
- 关键项：`APP_ENV`、`DATABASE_URL`、`SECRET_KEY`、`SESSION_TTL_HOURS`、`CORS_ORIGINS`、`BID_AUTO_MIGRATE`、`BID_SKIP_DEMO`、`ADMIN_PASSWORD`、`AI_PROVIDERS_FILE` 等、`STARSEA_API_KEY`（经 env 引用）、MCP 系列、Redis/Worker/对象存储（预留，默认关）。
- 生产必填：`SECRET_KEY`、`ADMIN_PASSWORD`（或接受一次性随机）、`DATABASE_URL`（PG 时）。

### 1.4 Docker — READY
- `Dockerfile`：多阶段（node:22-slim 构建前端 → python:3.13-slim 运行时），单端口 8000 同时托管 API 与 `frontend/dist`。
- **非 root**：固定 UID/GID `10001`（`bid-platform`）；`container_entrypoint.py` 仅在 PID 1 为 root 时 chown `/data` 后永久降权（不跟符号链接、仅处理固定 `/data`）。docker-build CI 已实读校验 PID uid=10001 且 db 归属 10001。
- `HEALTHCHECK` 走 `/api/health`；`ENTRYPOINT container_entrypoint.py` + `CMD uvicorn`。
- `docker-compose.yml`：SQLite 默认（卷 `appdata` 持久化）；`--profile pg` 启 PostgreSQL（scram-sha-256，默认强密码）；`healthcheck` 复用 `/api/health`。
- 配置分层：仅 `packages/config`（`env:` 引用，无明文）随镜像分发。

### 1.5 数据库迁移（DB Migration） — READY
- Alembic 状态机 `database.init_db()`：全新库 `created`／旧库 `stamped`（不删数据）／受管库 `upgraded`／`BID_AUTO_MIGRATE=0` `skipped`。
- 迁移资产：`alembic.ini`（URL 留空不写死凭据）、`alembic/env.py`（从 `database` 模块取 URL）、`alembic/versions/` 增量迁移链：
  - `c7b88dfaf62e_baseline_schema`（基线业务表，测试守卫为 58 张）
  - `3f1c0b7a9d24_session_expiry_columns`、`72a001/72a002/72a003_legacy_*`（legacy 租户迁移链）
  - `81a001_legacy_knowledge_sources`、`94a001_agent_confirmations`
  - `104c001_identity_bridge_schema` + `104c002_identity_binding_events`（身份桥）
  - `122001_strategy_provenance`、`124001_capability_matching`、`125001_strategy_versions`、`126001_strategy_review_simulation`、`127001_workflow_confirmation_binding`
  - `e7d3a91c4b2f_user_must_change_password`
- PG 链路：`backend/pg_smoke.py` 在真实 `postgres:16` 验证 created→upgraded→零漂移→downgrade/re-upgrade→种子重建，CI `test-postgres` job 实跑。
- 文档：`docs/DB-MIGRATION-RUNBOOK.md`（详尽）。**文档不一致**：RUNBOOK 多处写「52 张表」，而测试守卫与 pg_smoke 为「58 张」——RUNBOOK 数字已过时，建议修订（非阻塞）。

### 1.6 备份 / 恢复（Backup / Recovery） — PARTIAL
- SQLite：`backup.config.backup_snapshot()` 真实拷贝 `bid_platform.db` 到 `backups/` 时间戳目录 → **READY**。
- PostgreSQL：`backup_snapshot()` 对 PG 仅返回占位提示（无真实 `pg_dump`）→ **MISSING（PG 生产备份不可用）**。
- 恢复流程：SQLite 为「拷回文件」；PG 无文档化恢复步骤 → **PARTIAL**。
- 影响：若生产选 PG，当前备份链路是空壳。需在 16.2 实现 `pg_dump` 真实备份 + 恢复说明。

### 1.7 CI/CD — READY（含一项 PARTIAL）
- 五道门禁（ci.yml: test / test-postgres / frontend-test / browser-e2e；docker-build.yml: docker-build）在 `06692ba` 全部 success（已实读 runner jobs）。
- **browser-e2e 已为 blocking gate**：提交 `b9150e8`（`continue-on-error` 已移除，retries=0 不以重试掩盖 flake），`06692ba` 本身即在 blocking 下通过。
- 权限最小化：`permissions: contents: read`，Actions 步骤 `checkout@v7` 固定 commit SHA，`persist-credentials: false`。
- `GITHUB_TOKEN` 不写任何仓库权限。
- **PARTIAL**：无发布自动化（无 git tag / 无 release / 无 changelog / 无 staging 环境）。按 roadmap Phase 12 约定，云部署/CD/TLS/反向代理**明确不在本期范围**，故此项非阻塞，建议作为后续独立 track。

### 1.8 健康检查（Health Check） — READY
- `GET /api/health`（免鉴权）聚合 `status` / `database` / `env` / `checks`（DB SELECT 1 + worker + observability）。
- Dockerfile `HEALTHCHECK` 与 compose `healthcheck` 均复用 `/api/health`，含 start_period/retries。
- docker-build CI 冒烟轮询 `/api/health==200` 至超时（~60s）。

### 1.9 安全门禁（Security Gates） — READY
- **认证**：`pbkdf2_sha256` 12 万次迭代哈希；会话为不透明随机串（`SECRET_KEY` 仅生产必填，不参与会话签名）；`SESSION_TTL_HOURS` 默认 12h + 滑动续期节流 + 过期即删并 401。
- **强制改密**：`must_change_password`——prod 新建 admin / admin 新建用户 / admin 重置他人密码三类强制；业务路由 403 兜底；`POST /change-password` + 全屏强制界面。
- **CORS**：环境驱动白名单；prod 未设 `CORS_ORIGINS` 时**不放行任何跨域**（同源前端不受影响）。
- **RBAC**：`ensure_system_rbac()` 启动装配；`require_password_current` / `require_legacy_tenant`（404 fail-closed）。
- **身份桥**：`resolve_principal` 纯只读、全 fail-closed；解析 ≠ 授权，仍须 `rbac.has_permission`。
- **容器**：非 root UID 10001；`/data` 所有权隔离、不跟符号链接。
- **密钥治理**：Registry 只存 `api_key_ref`，运行时取 OS 环境；`platform_console` 路由递归过滤 key/secret/token/password/credential 字段。
- **Admin 口令**：prod 注入或一次性随机 + 首登改密，无弱口令演示账号。
- **建议项（非阻塞）**：登录防爆破速率限制未显式发现（AI 网关有调用级限流，但登录端点缺独立限流），建议 16.2 评估加固。

### 1.10 部署文档（Deployment Docs） — PARTIAL / MISSING
- 现有：`docker-compose.yml`（含注释）、`Dockerfile`、`docs/DB-MIGRATION-RUNBOOK.md`、`backend/config/README.md`、`packages/config/README.md`、各 Phase 文档。
- **MISSING**：仓库根目录**无 `README.md` / 无统一运维 RUNBOOK**（根仅有 `PROJECT_CONTEXT.md`、`WORK_HANDOFF.md`）；部署步骤散落多文件，运维无单一入口。
- **MISSING**：无「从零到生产」的 consolidated 部署/运维手册（含 env 清单、健康检查、备份恢复、升级、回滚、安全自检清单）。
- 云部署/CD/TLS/反向代理：roadmap Phase 12 约定**不在本期** → 非阻塞，列为后续 track。

---

## 2. 完整业务验收链（17 模块 → 页面 / 路由 / E2E / 测试）

| # | 业务模块 | 前端页面 | 后端路由 | 浏览器 E2E | 后端测试 | 状态 |
|---|---|---|---|---|---|---|
| 1 | 知识库 | KnowledgeBase.tsx | knowledge.py | knowledge-reuse-closed-loop | ✅ | READY |
| 2 | 商机发现 | EnterpriseCenter/ProjectCenter/Home | projects.py/home.py | —（仅单元/集成） | ✅ | PARTIAL |
| 3 | 投标分析 | BidDocAnalysis.tsx / TenderCenter.tsx | biddoc.py | tenders / biddoc-score-closed-loop | ✅ | READY |
| 4 | 评分 | ScoreCenter / ScoringWorkspace | scorestrategy.py | scoring | ✅ | READY |
| 5 | 风险 | （嵌于评分/策略） | — | — | ✅(集成) | PARTIAL |
| 6 | 能力匹配 | （嵌于策略/方案） | capability.py | — | ✅ test_capability_api | PARTIAL |
| 7 | 策略 | StrategyCenter / StrategyWorkspace | scorestrategy.py | strategy | ✅ | READY |
| 8 | 技术方案 | SolutionWorkspace / SchemeCenter | （方案模块） | solution / scheme-closed-loop | ✅ | READY |
| 9 | 商务 | CostCenter / DocumentsCenter | （商务/成本） | — | ✅ | PARTIAL |
| 10 | 定价 | （定价模块） | — | pricing | ✅ | READY |
| 11 | AI 评审 / 对话助手 | Assistant / AITaskCenter | agents.py | assistant-smoke / assistant-forward | ✅ | READY |
| 12 | 评分仿真 | （策略仿真） | — | （strategy 覆盖） | ✅ | READY |
| 13 | 人工复核 / 工作流 | WorkflowDesigner | workflow.py | （closed-loop 覆盖） | ✅ | READY |
| 14 | 投标 | BidProjectCenter | bidops.py | — | ✅ | PARTIAL |
| 15 | 结果 | ResultsCenter | results.py | results-closed-loop | ✅ | READY |
| 16 | 复盘 | RetrospectiveCenter | （复盘） | retrospective | ✅ | READY |
| 17 | 知识反馈闭环 | （知识库复用） | knowledge.py | knowledge-reuse-closed-loop | ✅ | READY |

- 前端页面共 **32 个 `.tsx`**（覆盖全部 17 模块），后端路由 **24 个**。
- 浏览器 E2E：**18 个 spec / 63 个用例**，覆盖登录、RBAC、项目、招标、评分、策略、方案、定价、结果、复盘、知识闭环、助手、身份桥绑定等。
- 后端测试：CI `test` job 全量回归（1100+ 用例，最后一次全量 1120 passed @ 06692ba）。
- **结论**：业务全链路功能可用、主流路径有真实浏览器 E2E 守护；缺口为「商机发现 / 风险 / 商务 / 投标 / 能力匹配」无独立浏览器 E2E（后端逻辑已被单元/集成测试覆盖）。属 PARTIAL，建议 16.2 后续扩展 E2E，非发布阻塞。

---

## 3. 风险与待办（按优先级）

| 优先级 | 项 | 类别 | 建议处置 |
|---|---|---|---|
| P1 | PostgreSQL 备份为占位空壳 | 备份/恢复 | 16.2 实现 `pg_dump` 真实备份 + 恢复文档 |
| P1 | 缺统一部署/运维 RUNBOOK 与根 README | 部署文档 | 16.2 新增 `docs/DEPLOYMENT-RUNBOOK.md` + 根 `README.md` |
| P2 | DB-MIGRATION-RUNBOOK 表数（52）与实测（58）不一致 | 文档 | 16.2 修订 RUNBOOK 数字 |
| P2 | 登录端点缺独立防爆破限流 | 安全 | 16.2 评估加固（建议项） |
| P3 | 商机/风险/商务/投标/能力匹配无独立 E2E | 验收链 | 后续扩展浏览器 E2E |
| P3 | 无发布自动化（tag/release/changelog） | CI/CD | 后续独立 track（云部署不在本期） |

---

## 4. 架构 Blocker 结论

**无架构级 Blocker。**
- 应用可构建、可启动、通过 `/api/health`；容器非 root；密钥零硬编码；认证/RBAC/身份桥 fail-closed；生产无弱口令演示账号；迁移状态机健全且 PG 链路 CI 验证；五道 CI 门禁全绿且 browser-e2e 已 blocking。
- 所有 PARTIAL/MISSING 均为**运维文档与 PG 备份实现缺口**，以及 E2E 覆盖面扩展，均可在 16.2（不新增业务功能）收口。

---

## 5. Phase 16.2 建议范围（Final Acceptance，不新增业务功能）

1. **部署/运维文档收口**：新增 `docs/DEPLOYMENT-RUNBOOK.md`（env 清单、Docker/compose 一键启动、PG 切换、健康检查、备份恢复、升级/回滚、安全自检清单）+ 根 `README.md`（快速上手 + 文档索引）。
2. **PostgreSQL 备份实现**：`backup_snapshot()` 对 PG 走真实 `pg_dump`；补充恢复说明与最小单测（mock subprocess，无需真实 PG）。
3. **文档一致性**：修订 `DB-MIGRATION-RUNBOOK.md` 表数（52→58）。
4. **（建议）登录防爆破限流**：评估在认证层加独立速率限制。
5. **（可选）E2E 扩展**：商机/风险/商务/投标/能力匹配补独立浏览器 E2E（不新增业务功能，仅测试资产）。

> 以上均不改变业务行为，符合「不再新增业务功能」约束。
