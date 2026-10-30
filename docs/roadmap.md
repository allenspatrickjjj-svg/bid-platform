# 演进路线图 — 从投标业务应用到 AI Platform Core

## V1.2.0 RC Governance Seal (2026-10-06)

- Technical baseline `34a1acaf1fc94a595e48906d1d2cb94464014814`; previous governance baseline `4912bf7cb8b285fa96febf2a8dad9515fad495a4`.
- Correction baseline is E2E/test-only; production source/backend/backend tests/migrations/dependencies/lockfiles/tracked Docker/new tables changed: `0`.
- Gates PASS: backend `1608/1608` by exact equivalence; frontend `243/243`; typecheck/build; PostgreSQL `16.15`; migration graph/apply/schema at `138001_business_ai_idempotency`; backup/restore; MCP dynamic `88/88`; architecture `210/210`; security.
- Browser initial `93 collected / 50 passed / 15 failed / 28 not run / exit 1`; all 15 E2E fixture, stale-expectation, locator, and load-race failures resolved without production changes. Affected specs `53/53`; final `93/93`, 0 failed/skipped, exit 0.
- Docker PASS on fresh isolated `bid-platform-rc-correction-001` at port 18081. Original `bid-platform-local-prod-pgdata` preserved with stale local credential state; original 18080 deployment not repaired or accepted.
- Security C1 sealed by `f17cdfbbf2dc19c457b57124cbb48be74e6dde35`, `0da831b27537c49299df44387bddf139a10e12b2`, and `4912bf7cb8b285fa96febf2a8dad9515fad495a4`; isolation `9/9`, tenant auth `27/27`, focused `51/51`: PASS.
- RC governance baseline `1c8080606bc43f842379f84061cb53938942bea6`.
- V1.2.0 release commit `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- Version `1.2.0`; `v1.1.0` unchanged/immutable.
- Local tag `v1.2.0` targets exactly `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- **V1.2.0 RC = SEALED / LOCAL RELEASE GATE GREEN; RC blockers = NONE.**
- **V1.2.0 RELEASE = RELEASE SEALED — LOCAL; release blockers = NONE.**
- Push and remote sync deferred; GitHub Release not published; production/cloud not deployed and not authorized.

The chronological roadmap below is retained as history; earlier blocked snapshots do not supersede this seal.

> 目标形态：**AI Platform Core + 投标业务应用**
> 核心纪律：**先增加新的平台层，再逐步迁移旧业务**
> 当前位置：**Phase 17 / V1.0 已正式发布并封存**。`v1.0.0` 指向 `5203cc97c54e65db02feeb5322b31e1417394e88`，Phase 0~17 已完成。
> 17.1 仅建立源码发布契约、tag 门禁、GitHub Release 自动化与发布文档；
> 不部署云资源、不发布容器镜像、不涉及 TLS/域名/生产密钥。

---

## 总览

| Phase | 主题 | 状态 | 风险 |
| --- | --- | --- | --- |
| **Phase 0** | 基线保护与文档 | ✅ 完成 | 无 |
| Phase 1 | AI Provider 抽象 | ✅ 完成（`ai/adapters/`，零硬绑定） | 低 |
| Phase 2 | AI Gateway | ✅ 完成（`ai/gateway.py`：鉴权/限流/日志/降级） | 低 |
| Phase 3 | Model Router | ✅ 完成（`ai/router.py` + Provider/Model Registry，配置驱动） | 中 |
| Phase 4 | 配置中心与安全 | ✅ 完成（4.3 集中配置由 V1.0-37 完成，验收见 V1.0-37-settings.md） | 中 |
| Phase 5 | PostgreSQL + Alembic | ✅ 完成（V1.0-31 baseline；V1.0-38 为 53 表并完成 legacy 租户迁移链） | **高** |
| Phase 6 | Docker | ✅ 完成（V1.0-33：多阶段全栈镜像 + compose 持久化） | 中 |
| Phase 7 | 组织 / 租户 | ✅ 完成（V1.0-38：legacy 身份成员映射、10 表 tenant_id、请求/ORM 隔离） | **高** |
| Phase 8 | RAG | ✅ 完成（8.1~8.4：legacy 索引、VectorStore、授权增强、服务端引用溯源） | 中 |
| Phase 9 | AI Agent | ✅ 完成（9.1~9.4：工具注册、投标工具集、对话助手、人工确认机制含前端面板，V1.0-43~85） | 中 |
| Phase 10 | Workflow | ✅ 完成（10.1 引擎 V1.0-45、10.2 可视化编排 V1.0-47、10.3 投标流程模板 V1.0-48、10.4 Agent 联动 V1.0-50~54） | — |
| Phase 11 | Observability | ✅ 完成（11.1 JSON 日志 + TraceID；11.2 指标；11.3 告警；11.4 测试体系） | 低 |
| Phase 12 | **策略中心深化（Strategy Center Deepening）** | ✅ 12.1~12.6 完成（V1.0-86.5~92） | 中 |
| Phase 13 | 前端平台化 | ✅ 完成（13.1 TS 迁移 31 页全 `.tsx`；13.2 状态管理、13.3 配置台含写入、13.4 组件库、13.5 单测） | 中 |
| Phase 14 | **Browser E2E Test System** | ✅ 14.1 Discovery / 14.2 P0 Foundation / 14.3 P1 作战域（Scoring 4/4、Strategy 5/5、Solution 6/6）/ 14.4 隔离硬化（per-spec 独立 backend；27/27）/ P2-A 跨域闭环（6/6）/ **P2-B 本地真实写闭环（B1/B2/B3/B4/B5/B7/B9，累计 63 用例）** / blocking gate | 中 |
| Phase 15 | **Production Hardening** | ✅ 15.1 CI 最小权限 / 15.2 Actions commit SHA 固定 / 15.3 CI 有界执行 / 15.4 容器非 root 运行（真实 runner 全绿） | 低 |
| Phase 16 | **V1.0 Release Readiness & Final Acceptance** | ✅ 16.1 Read-Only Discovery（docs/v1-release-readiness.md，无架构 blocker）+ 16.2 Final Acceptance 收口全部完成（部署 RUNBOOK+根 README / PG 真实备份 pg_dump / 迁移文档一致性 52→58 / 登录防爆破限流 / 商机·风险·能力匹配浏览器 E2E） | 低 |
| Phase 17 | **Release Automation** | ✅ SEALED（17.1/17.2；V1.0.0 已发布） | 低 |
| Phase 18 | **Production Readiness & Operations Hardening** | ✅ 18.1~18.5 工程项完成（真实 CI 全绿） / 18.6 回滚·DR·RPO-RTO 边界完成；RPO/RTO、灾备环境与生产演练待外部授权 | 高 |
| Phase 19 | **Production Governance & Deployment Authorization** | 🔄 19.1/19.2✅ / 19.3 备份与 RPO/RTO 合同✅ / 19.4 Staging/DR dry-run 与 Go-Live 清单✅；云厂商、region、资源、人员与生产授权待决策 | 高 |

> 本表于 2026-09-09（V1.0-36）按代码实况校准：此前 13 个 Phase 全部误标为「⬜ 未开始」。

---

## Phase 0 — 基线保护 ✅ 本阶段

**目标**：冻结现有成果，建立架构边界与开发规范，**零业务改动**。

| 任务 | 内容 | 状态 |
| --- | --- | --- |
| 0.1 | 全项目只读检查（backend / frontend / DB / Git / LLM 链 / 路由 / 权限） | ✅ 完成 |
| 0.2 | 建立 `/docs/` 五份基线文档 | ✅ 完成 |
| 0.3 | 识别核心业务文件与临时文件边界 | ✅ 完成 |
| 0.4 | 创建 Git 基线提交 `chore: establish bid-platform v0.1 baseline` | ✅ 完成 |
| 0.5 | 固化开发纪律（七项禁止） | ✅ 完成 |

**约束**：不修改业务逻辑 / 数据库结构 / 前端 UI，不引入任何新基础设施。

**产出**：`architecture.md` / `ai-architecture.md` / `development.md` / `current-status.md` / `roadmap.md`

---

## Phase 1 — AI Provider 抽象

**目标**：消除 OpenAI 协议硬绑定，建立适配器层。**首选下一步。**

**原则**：只新增，不改业务。业务 Router 与 3 处 `chat_json()` 调用**保持不动**。

| 任务 | 内容 |
| --- | --- |
| 1.1 | 新建 `backend/ai/` 包与 `types.py`（`UnifiedRequest` / `UnifiedResponse`） |
| 1.2 | 新建 `adapters/base.py` — `BaseAdapter` 抽象接口 |
| 1.3 | 新建 `adapters/openai_compat.py` — 承载现有 5 个 PRESETS |
| 1.4 | `llm.py` 内部改为调用 `openai_compat`，**对外函数签名完全不变** |
| 1.5 | 回归验证：3 处 AI 调用点行为与改造前一致 |

**新增文件**：`backend/ai/__init__.py`、`types.py`、`exceptions.py`、`adapters/{__init__,base,openai_compat}.py`
**修改文件**：`backend/llm.py`（**仅限内部实现，不碰对外 API**）

**验收**：`llm.chat_json()` 调用方零感知；`llm.py:115/128/141` 三处硬绑定移入 Adapter。

---

## Phase 2 — AI Gateway

**目标**：统一鉴权、限流、日志、缓存、降级入口。

| 任务 | 内容 |
| --- | --- |
| 2.1 | 新建 `ai/gateway.py`，暴露 `complete(request)` |
| 2.2 | 调用日志落库（新增 `ai_call_logs` 表 — 注意：需评估是否违背「不改数据库」约束，属新增表，可接受） |
| 2.3 | 进程内 LRU 缓存（key = 能力 + 入参哈希） |
| 2.4 | 熔断降级：**Fallback → `engine=simulated` 规则引擎** |
| 2.5 | `llm.py` 接入 Gateway（仍不改对外签名） |

**验收**：AI 全链路失败时业务不 500，自动降级；调用可追溯。

---

## Phase 3 — Model Router

**目标**：按能力 / 成本 / 健康度选择模型，支持 fallback 链。

| 任务 | 内容 |
| --- | --- |
| 3.1 | 新建 `ai/registry.py` — Provider 注册与元数据 |
| 3.2 | 新建 `ai/router.py` — 路由策略 `primary → fallback → degraded` |
| 3.3 | 配置驱动：新增模型只需加配置，不改业务代码 |
| 3.4 | 新增适配器：`anthropic.py` / `gemini.py` / `doubao.py` |
| 3.5 | 补充 `lingxi.py` / `relay.py`（AI 中转站） |

**验收**：在配置中切换模型，业务模块无需任何改动即可生效。

---

## Phase 4 — 配置中心与安全

**目标**：密钥治理与配置集中化，修复 P0 安全隐患。

| 任务 | 内容 | 优先级 |
| --- | --- | --- |
| 4.1 | CORS 收紧：`allow_origins=["*"]` → 白名单 | **P0** | ✅ V1.0-33（环境驱动白名单，prod 默认同源） |
| 4.2 | 默认密码治理：首次登录强制改密 / 启动告警 | **P0** | ✅ V1.0-33 env 注入+随机口令+演示账号不建；**V1.0-35 首登强制改密已做完**（`must_change_password` 字段+Alembic 增量迁移+业务路由 403 门禁+`POST /change-password`+全屏强制界面；prod 新建 admin / admin 新建用户 / admin 重置他人密码三类置强制，dev 演示三账号豁免） |
| 4.3 | 引入 `.env` + `pydantic-settings`，密钥移出代码 | P1 | ✅ V1.0-37（统一 Settings、稳定 .env 路径、生产校验；631 回归通过） |
| 4.4 | Registry 只存 `api_key_ref`，不落明文 | P1 | ✅ 已达（`ai/adapters/secrets.py` 解析 `env:NAME`，运行时取环境变量） |
| 4.5 | Token 过期与刷新机制 | P2 | ✅ V1.0-36（`SESSION_TTL_HOURS` 默认 12h、`expires_at`/`last_seen_at` + 增量迁移、过期即删并 401、滑动续期节流、`POST /api/auth/refresh`、启动与登录清理；`=0` 可关闭以便长时演示） |

---

## Phase 5 — PostgreSQL + Alembic ⚠️ 高风险

**前置条件**：Phase 1–4 全部完成且稳定；Docker 环境就绪。

| 任务 | 内容 |
| --- | --- |
| 5.1 | 引入 Alembic，为现有 12 张表生成**初始迁移**（先只做基线迁移，不改结构） |
| 5.2 | 确认 ORM 层无 SQLite 方言依赖（重点排查 `ensure_columns()`） |
| 5.3 | 双写验证期：SQLite 与 PostgreSQL 并行运行，比对数据一致性 |
| 5.4 | 切换 DataSource，保留回滚开关 |

**风险**：SQLAlchemy 方言差异、手工 `ensure_columns()` 与 Alembic 冲突、数据迁移丢失。
**必须**：完整备份 + 回滚演练 + 灰度切换。

---

## Phase 6 — Docker

| 任务 | 内容 |
| --- | --- |
| 6.1 | 编写 `backend/Dockerfile` |
| 6.2 | 编写 `frontend/Dockerfile`（多阶段构建） |
| 6.3 | 编写 `docker-compose.yml`（backend + frontend + 数据库） |
| 6.4 | 编写 `.dockerignore` |
| 6.5 | 引入 Redis（仅当 Gateway 缓存需要分布式时） |

---

## Phase 7 — 组织 / 租户 ⚠️ 高风险

| 任务 | 内容 |
| --- | --- |
| 7.1 | ✅ 新增 `Organization` / `Tenant` 模型（TASK-007） |
| 7.2 | ✅ 10 张 legacy 业务表增加租户维度；User 保留身份并补成员关系，Session 继承 User |
| 7.3 | ✅ 权限模型升级：RBAC → 组织级 RBAC（TASK-008） |
| 7.4 | ✅ 请求租户解析 + ORM 查询拦截 + 写入归属校验（V1.0-38） |

**建议**：放在 Phase 5（PostgreSQL）之后，利用其迁移能力降低风险。

---

## Phase 8 — RAG

| 任务 | 内容 |
| --- | --- |
| 8.1 | ✅ 文档切片与稳定向量化（`BidDocument` / `SchemeModule` / `Product`，V1.0-39） |
| 8.2 | ✅ 向量存储选型：当前 `json_exact`，VectorStore 可替换，暂不绑定扩展（V1.0-40） |
| 8.3 | ✅ 检索增强：招标解析、方案生成接入显式 allowlist 知识召回（V1.0-41） |
| 8.4 | ✅ 引用溯源：服务端校验 `[cite:chunk_id]` + 可定位 citations + 前端展开（V1.0-42） |

---

## Phase 9 — AI Agent

| 任务 | 内容 |
| --- | --- |
| 9.1 | ✅ Agent 框架：工具注册（Tool Registry，V1.0-43） |
| 9.2 | ✅ 投标场景工具集：查项目 / 查产品库 / 算成本 / 生成任务（V1.0-44） |
| 9.3 | ✅ 对话式投标助手（V1.0-81 工具目录 / V1.0-82 服务端对话闭环 / V1.0-83 前端 `/assistant`：服务端授权任务选择、Recommendation 非 Final、工具调用审计；点击级浏览器验收为 `REAL INTEGRATION BLOCKED`） |
| 9.4 | ✅ 人工确认机制（V1.0-84：服务端确认凭据签发/执行——绑定主体/工具/Task Scope/参数快照，TTL+单次使用，append-only 审计；对话内写操作维持 fail closed，确认走显式两步 HTTP 流程。V1.0-85：`/assistant` 前端「写工具人工确认」面板，两步签发/执行 UI，客户端只回传 confirmation_id） |

---

## Phase 10 — Workflow

| 任务 | 内容 |
| --- | --- |
| 10.1 | ✅ 工作流引擎（节点 / 条件 / 并行，V1.0-45） |
| 10.2 | ✅ 可视化流程编排（服务端权威校验 + 确定性试运行 + 编排画布，V1.0-47） |
| 10.3 | ✅ 投标流程模板：立项 → 解析 → 选型 → 报价 → 出稿 → 复核 → 定稿交付（V1.0-48，含免复核快流程；阶段动作真实确定性，工具绑定仅声明待 10.4） |
| 10.4 | 与 AI Agent 联动（节点可挂 AI 能力 / 工具动作）——**身份桥裁决已批准（兼容性优先）：User 保留登录身份、TenantUser 保留 RBAC 身份，桥建于 `LegacyUserMembership.tenant_user_id`**。**10.4-C schema（V1.0-50）→ 10.4-D 解析器 + 绑定签发审计（V1.0-51/52）→ 10.4-E 注入 Workflow（V1.0-53）→ 10.4-F 节点调用 Agent 工具（V1.0-54）+ 编排画布节点参数 UI（V1.0-59）全部完成**；遗留 discovery 已完成；**模板参数绑定与编排写确认的三项架构裁决已于 2026-09-14 批准（ADR `docs/adr-phase-10.4-workflow-confirmation.md`，阻塞解除）**：真实 `AITaskPackage` run scope / 扩展 `AgentConfirmation` 三列（表数 58 不变）/ 缺确认整跑失败；实现为 Phase 10.4-G：**G1 run scope `4dd0e19` / G2 三列扩展 `ff12015` / G3 绑定 DSL `cd8731f` / G4 写工具两步确认（本批）四小批全部完成（本地）**，待真实 CI 四道门禁复核（GitHub 网络 REAL INTEGRATION BLOCKED，仅阻塞 push/CI）。discovery 事实见 `docs/phase-10.4-template-confirmation-discovery.md` |

---

## Phase 11 — Observability

| 任务 | 内容 |
| --- | --- |
| 11.1 | ✅ 结构化日志（JSON）+ TraceID 全链路（V1.0-49） |
| 11.2 | ✅ 指标采集（V1.0-55 后端 `GET /api/tenants/{id}/ai/metrics`：时间窗口 + 分桶序列 + p50/p95 + 错误率 + provider/model/agent 分解；V1.0-56 前端 `/observability` 时间序列面板） |
| 11.3 | ✅ 健康检查与告警（V1.0-57 `GET /api/tenants/{id}/ai/alerts`：错误率 / P95 延迟 / 成本三规则 + warning·critical 分级 + 小样本抑制；前端 `/observability` 告警面板。`/api/ops/status` 为既有进程级健康检查） |
| 11.4 | ✅ 测试体系（pytest 968 后端 + vitest 71 前端 + CI 四道门禁 test / test-postgres / frontend-test / docker-build；浏览器 E2E 按需补充） |

---

## Phase 12 — 策略中心深化（Strategy Center Deepening）

> 2026-09-13 用户裁决：Phase 12 = 策略中心深化（原「云端部署」按约定仅余
> GitHub Actions + 镜像，已基本收口，不再单列）。拆分依据真实 gap（见
> docs/phase-12-strategy-discovery.md）。

| 任务 | 内容 | 状态 |
| --- | --- | --- |
| 12.1 | Read-Only Discovery（能力矩阵 / 数据流 / gap 清单） | ✅ V1.0-86.5（docs/phase-12-strategy-discovery.md） |
| 12.2 | Strategy Provenance（五表 source_type/source_ref/created_by，迁移 122001） | ✅ V1.0-87（后端 1032 passed，CI 全绿） |
| 12.3 | Score-driven Strategy（SWOT score_item_id 接线 + 评分卡一键生成，确定性规则） | ✅ V1.0-88（后端 1042 passed，CI 全绿） |
| 12.4 | Capability Matching（企业能力 → 策略：enterprise_capabilities + 事实/推断硬分界） | ✅ V1.0-89（业务表 56→57，后端 1058 passed，CI 全绿） |
| 12.5 | Strategy Versioning / Human Approval（tender_strategy_versions + 状态机 + 批准须人工） | ✅ V1.0-90（业务表 57→58，后端 1071 passed，CI 全绿） |
| 12.5b | Strategy → Solution / Agent 消费（仅已批准策略可进 AI 上下文；solutions.strategy_id 前端透传） | ✅ V1.0-91 |
| 12.6 | Strategy → Review / Score Simulation 策略维度 | ✅ V1.0-92（已批准快照只读消费；Recommendation ≠ Final） |

---

## Phase 13 — 前端平台化

| 任务 | 内容 |
| --- | --- |
| 13.1 | ✅ TypeScript 渐进迁移完成（V1.0-64~80：theme+store、API 契约 `api.d.ts`、组件契约 `components.d.ts`、**全部 31 个页面 `.tsx` / 0 个 `.jsx`**、tsconfig 收紧 `noUncheckedIndexedAccess`） |
| 13.2 | ✅ 状态管理（zustand，V1.0-61） |
| 13.3 | ✅ AI 平台管理界面（V1.0-58 只读配置台 `/platform`：Provider / Model / Routing 装配现状 + 密钥引用状态；**V1.0-69 配置写入收口**：merge-by-id 写回 + 密钥红线递归扫描 + 原子写 + 热重载 + Gateway 拓扑 SVG） |
| 13.4 | ✅ 组件库与设计系统统一（V1.0-62/63） |
| 13.5 | ✅ 前端单测体系（Vitest + CI，V1.0-60；浏览器 E2E 按重要功能持续补充） |

---

## 阶段依赖关系

```
Phase 0 ──► Phase 1 ──► Phase 2 ──► Phase 3 ──► Phase 4
（基线）    （Adapter）  （Gateway）  （Router）   （安全）
                                                    │
                    ┌───────────────────────────────┤
                    ▼                               ▼
            Phase 6（Docker）              Phase 5（PG+Alembic）⚠️
                    │                               │
                    └───────────┬───────────────────┘
                                ▼
                        Phase 7（租户）⚠️
                                │
        ┌───────────┬───────────┼───────────┐
        ▼           ▼           ▼           ▼
   Phase 8      Phase 9     Phase 10    Phase 11
   （RAG）      （Agent）   （Workflow）（可观测）
        └───────────┴───────────┴───────────┘
                        │
                        ▼
              Phase 12（云部署） ──► Phase 13（前端平台化）
```

**建议执行顺序**：`0 → 1 → 2 → 3 → 4 → 6 → 5 → 7 → 8 → 9 → 10 → 11 → 12 → 13`
（Docker 先于 PostgreSQL，为数据库切换提供可复现环境）

---

## 下一步推荐（历史项已完成）

### Phase 9.3 — 对话式投标助手（✅ 已完成）

Phase 9.1/9.2 已完成（Tool Registry + 投标场景工具集）。Phase 9.3 曾因
「legacy User 会话无法安全映射到 TenantUser/RBAC 主体」阻塞（见
[phase-9.3-identity-blocker.md](phase-9.3-identity-blocker.md)）；该阻塞已由身份桥
（V1.0-50~54：schema → `resolve_principal` 解析器 + 绑定签发审计 → 注入 Workflow →
节点调用 Agent 工具）解除。

9.3 已使用「`resolve_principal` 解析出的 TenantUser 主体」调用 Agent 工具；**仍然禁止**
按 id/名称猜测、等同或静默创建成员关系（见 roadmap Frozen Boundaries）。Phase 9.4
人工确认机制已基于同一身份链落地。Phase 13 前端平台化已经完成
（13.1~13.5 全部 ✅）。

---

## Phase 20 — Local Production-Like Deployment & Acceptance

> Phase 19 的云生产路线暂缓；本阶段只建立 Windows + Docker Desktop 的本地生产形态验证，不接触云资源、生产数据库、DNS、生产 secrets 或客户数据。

| 任务 | 状态 | 交付 |
|---|---|---|
| 20.1–20.8 Local Deployment, Persistence, Backup/Restore, Recovery, Runbook | ✅ | 独立 Compose stack、真实 PostgreSQL `127001`、HTTP acceptance、SHA-256 backup/isolated restore；见 `docs/PHASE-20-RUNBOOK.md` 与 `docs/phase-20-local-production-like.md` |

结果：`LOCAL DEPLOYMENT READY / CLOUD MIGRATION DEFERRED`。

---

## Phase 21 — V1.1 Product Gap Discovery & Roadmap

✅ Discovery complete. See [phase-21-v1.1-product-gap-discovery.md](phase-21-v1.1-product-gap-discovery.md).

Result: `V1.1 ROADMAP READY / PRODUCT REVIEW REQUIRED`.
No V1.1 implementation is authorized by discovery alone. Hard pointers are:
document execution workspace, bid/no-bid/result evidence, product/indicator/quote
snapshots, external dispatch contract, callback-to-review/simulation/human accept,
knowledge deposit, and real external integration operations.

## Phase 22–24 — V1.1 Internal Bid Execution Foundation

| Phase | Scope | Status |
|---|---|---|
| 22 | Real Bid Execution Document Workspace backed by `bid_document_artifacts`, reusing Solution references | ✅ Implemented |
| 23 | Formal Bid/No-Bid decision history and submission/result evidence | ✅ Implemented |
| 24 | Product/quote facts and immutable submission snapshots | ✅ Implemented |

Shared migration `128001` creates the five execution/snapshot tables. External AI
dispatch and callback product contracts remain the next review boundary.

Phase 22–24 acceptance: `ACCEPTED / SEALED` after CI run for `b851e12` (all five
blocking jobs green).

| Phase | Scope | Status |
|---|---|---|
| 25 | External dispatch, lease claim, attempt/retry and idempotent submission contract | ✅ ACCEPTED / SEALED (`a542133`, all blocking gates green) |
| 26 | Submitted result into existing Review → Simulation → Human Accept → Final chain | ✅ ACCEPTED / SEALED (`2ecda47`) |
| 27 | Human-Accept/Final-gated knowledge deposit with external-attempt provenance | ✅ ACCEPTED / SEALED (`2ecda47`) |

## Phase 28 — Real WorkBuddy Integration Operations

> Phase 0–27 SEALED (baseline `d6d77a4`). Goal: integrate **real WorkBuddy Desktop** as the External Executor into the Phase 25–27 contract and obtain ≥1 reproducible real end-to-end evidence (DISPATCHED → CLAIMED → RUNNING → SUBMITTED → AI Review → Score Simulation → Human Accept → Final → Knowledge Deposit) with `executor=WorkBuddy`, `simulated=false`.

| Task | Scope | Status |
|---|---|---|
| 28.1 Real Integration Discovery | Inventory MCP server, External Dispatch API, auth, task scope, local capabilities | ✅ Done |
| 28.2–28.5 WorkBuddy MCP tools / contract / claim-lease-heartbeat / context / submit / process / recovery / audit / UI | Extend `external_dispatch.py` (DISPATCHED + lease recovery); add 10 MCP tools reusing sealed routers; 10 schemas; `ExternalDispatchCenter` page | ✅ Implemented + committed (`0507eea`); CI running |
| 28.6 Full gates + commit + push + blocking CI | backend strict, frontend tsc/vitest/build, pg_smoke, browser-e2e, docker-build | ✅ Done (`V1.0-<closure>`) |
| 28.7 Governance docs + USER ACTION REQUIRED handshake | ACTIVE_WRITER / HANDOFF / roadmap; exact launcher-mode MCP connector config | ✅ Docs updated; handshake emitted |
| 28.8 Knowledge Deposit closure (authorized) | `knowledge.deposit` permission + 132001 migration (provenance + uq_kb_accepted_final) + fail-closed `deposit_accepted_final` + HTTP endpoint + 10 tests; deposit doc id=19 from accepted Final (solution 5 v1 / job 23) with full provenance; read-only verification all green | ✅ Done (2026-09-23) |

Security boundaries frozen: WorkBuddy → MCP → Authentication → Authorization → Tenant → Task Scope → Business Service. WorkBuddy never directly accesses PostgreSQL, never receives the whole project DB, never bypasses tenant/RBAC/task-scope, never self-produces Human Accept / Final / Knowledge Deposit.

**Acceptance gate (MET, 2026-09-23):** Real WorkBuddy Desktop ran a real claim → context → submit cycle (Attempt #1 = SUBMITTED, executor=WorkBuddy, simulated=false). Human Accept executed by authenticated tenant1-user2 (ResultReview id=5). Knowledge Deposit executed from the accepted Final (doc id=19, full provenance, digest chain cc783f5a… end-to-end). Phase 28 is **ACCEPTED / SEALED**. Local runtime caveat: authoritative Phase 28 dataset lives in `backend/bid_platform.db` (host dev SQLite); local-prod PostgreSQL does not contain it — environment unification is a separate future task (see WORK_HANDOFF 2026-09-23).

## Phase 29 — V1.1 Release Candidate Readiness & RC Closure

| Item | Scope | Status |
|---|---|---|
| RC inventory + product/architecture/DB/UI/version audit | Traceability matrix Phase 22–28; release gates | ✅ Done |
| `/api/v11` tenant-guard hardening | server-derived tenant (fail-closed) | ✅ Fixed (`d30345b`) |
| A. External Dispatch identity boundary | Control Plane (`create`/`list`) vs Executor Data Plane (`claim`/`heartbeat`/`submit`/`process`/`deposit`/`retry`); human HTTP → executor ops = 403; executor entry = MCP only; 15 security tests | ✅ Fixed |
| B. Hardcoded business score removal | `SelectionCenter` `75+compared_count*4` + fixed reasons, `ProjectDashboard` hardcoded AI advice → 「待评估」 | ✅ Fixed |
| C. Accepted V1.1 limitations | `AnalysisCenter` read-only; Price Analysis shared impl | ✅ Recorded (V1.2 candidates) |
| D. Version | VERSION/package = `1.0.0`, tag `v1.0.0`; no v1.1.0 tag/Release/deploy | ✅ Held (deferred to Release Authorization) |

**V1.2 product-depth candidates（不在 V1.1 RC 范围）：** `AnalysisCenter` 写操作深度、Price Analysis 独立实现、Selection/AI-advice 正式评分数据源接入（接入前一律「待评估」，不得用固定数字替代）。

## Phase 31 — V1.2 Product Planning & Gap Discovery（READ-ONLY，FROZEN 2026-09-23）

READ-ONLY gap discovery：能力矩阵（24 闭环阶段）+ P0/P1/P2/P3 优先级 + Phase 32–40 提案。
分类：COMPLETE=0 / PARTIAL=15 / PLACEHOLDER=5 / MISSING=1（阶段20 递交/开标）/ LEGACY=1 组（双轨并存）。
Roadmap 决策 A1–A4 / P1–P4 已批准。详见 [phase-31-v1.2-product-gap-discovery.md](phase-31-v1.2-product-gap-discovery.md)。

## Phase 32 — Canonical Business Domain Convergence（✅ CLOSED 2026-10-29 — PASS）

**架构冻结**：Legacy = read compatibility；Canonical = single future write authority；
NO dual-write / NO guessed mapping / NO ID-equality inference / NO third Project·Tender aggregate。
第一动作 = READ-ONLY inventory + Entity Mapping Matrix（Legacy/Canonical 项目业务实体逐项映射）。
Mapping Matrix 完成前：NO migration / NO table deletion / NO legacy write removal / NO navigation deletion / NO bulk data rewrite。
Phase 32 SPEC 冻结前不实施 migration；无法安全映射的 legacy entity 标记 UNRESOLVED（不猜测、不自动迁移）。
停止点：PHASE 32 SPEC READY；仅仓库事实无法解决的归属冲突报 ARCHITECTURE DECISION REQUIRED。

**CLOSURE（2026-10-29，报告 `PHASE-32-CLOSURE-FINAL-REPORT.md`，九项判据全 PASS）**：
Slices 32.2–32.5（bridge 基础 → 读收敛 → canonical 写闸 409 `LEGACY_PROJECT_CANONICAL` → 轻量
Product/BidTask/Inquiry 域）+ 前端写路径错误面收敛 + 6 个 legacy 闭环 E2E 按交付契约重写（用户裁决
「选项 A 产品侧完整收敛」）。门禁：本地 backend 2936 passed / 1 skipped（存量口径，根因已定位）
/ 0 failed；CI run 40854831379 六 job 全 success + docker-build success；迁移单头 142001。
唯一披露项：`test_phase47_wave_f_audit.py` 1 例存量条件性 skip（服务端租户推导 vs 测试夹具
platform-admin 跨租户口径错位，非产品缺陷，建议单独立项修正）。

后续提案：Phase 33 分析三域 → 34 定价引擎 → 35 Selection 评分 → 36 投标组装 → 37 AI Task UX → 38 时间控制+提醒 → 39 递交+问询+匹配 → 40 横切治理收口。
**（Phase 33–64 已全部交付，见文末「Phase 33–64 交付实录与当前基线」。）**

## 已知技术债

| 编号 | 债务 | 关联 Phase | 状态 |
| --- | --- | --- | --- |
| TD-01 | `llm.py` OpenAI 协议硬绑定（3 处） | Phase 1 | 已由 Provider Adapter Runtime 消解 |
| TD-02 | CORS `*` + `allow_credentials=True` | Phase 4 | ✅ V1.0-33 已清（环境驱动白名单，prod 默认同源） |
| TD-03 | 默认弱口令 `123456` 自动写入 | Phase 4 | ✅ V1.0-33 已清（prod 仅建 admin + `ADMIN_PASSWORD`/随机兜底，演示账号不建） |
| TD-04 | 无 DB 迁移工具，靠 `ensure_columns()` 手工 ALTER | Phase 5 | ✅ V1.0-31 已清（Alembic 52 表 baseline + 状态机） |
| TD-05 | 依赖全部未锁版本 | Phase 4 | ✅ V1.0-33 已清（`requirements.lock` 精确锁定，镜像用锁安装） |
| TD-06 | 无测试框架 | Phase 11 | ✅ 已建（pytest，**610 全过**，V1.0-36 基线） |
| TD-07 | 临时探针脚本散落（早期 `_smoke.py`/`_fake_llm_server.py` 等） | Phase 0 之后清理 | ✅ V1.0-34（审计：git 仓本就干净、这两个从未入 D 盘仓；外层工作区 73 项 `_*` 杂物送回收站（可恢复），11 个真实跑通过的 CDP/MCP/审计脚本去机器化后归档 `scripts/`） |
| TD-08 | 无远程仓库，代码仅存本地 | Phase 12 | ✅ V1.0-30 已清（GitHub 私有仓 + Actions） |
| TD-09 | 无容器化，环境不可复现 | Phase 6 | ✅ 已清（多阶段全栈镜像 + compose，V1.0-33 前端入镜像） |
| TD-10 | 无结构化日志与监控 | Phase 11 | ◑ 部分（Observability trace/audit + /api/ops 已建） |
| TD-11 | 相对 `base: './'` 致子路径白屏（深链接 / 子路径刷新 / 过期回登录） | Phase 13 | ✅ V1.0-36 已清（vite `base: '/'` + `gotoLogin` 回根路径；CDP 实测 `/project/1` 正常渲染） |
| TD-12 | 会话 token 永久有效，无过期与续期 | Phase 4 | ✅ V1.0-36 已清（见 4.5） |
| TD-13 | 前端内联 style 约 410 处（V1.0-86 已确立收敛范式：页面语义类前缀 + design-system 守卫两件套） | Phase 13 | ◑ 独立技术债，按页小批专项推进，**不占用 Phase 12 主线**（用户裁决 2026-09-13）。**进度：Assistant 31→0（V1.0-86）→ 首批 RC 10 + EC 9（`b43c6de`）→ 第二批 8 页 34 处（`538fd98`）→ 第三批 5 页 44 处（`1fb9719`）→ 第四批 5 页 70 处（`d3f36a3`）→ 第五批 3 页 64 处（`5644666`）→ 第六批 3 页 99 处（本批：StrategyWorkspace/BidDocAnalysis/Observability）**；守卫参数化为 `CONVERGED` 页面清单（已 27 页），后续每收敛一页只需加一行 + 追加语义类到 styles.css。余 0 页 —— **31 页全部收敛完毕（2026-09-14 收尾批 `29ef3b5`）**：末批 5 页 71 处纯静态内联转语义类、9 处含运行时计算值的动态块（宽度百分比/三元背景/canvasW/p.x）整块保留；design-system 守卫升级 `allowInline` 计数，含动态页断言「内联数 ≤ 保留动态块数」 |

---

## Phase 16 — V1.0 Release Readiness & Final Acceptance

> 目标：在不新增任何业务功能的前提下，完成 V1.0 发布就绪盘点与收口，输出最终验收结论。

### 16.1 Read-Only Discovery（✅ 完成）
- 范围：生产配置、默认账号、环境变量、Docker、数据库迁移、备份恢复、CI/CD、健康检查、安全门禁、部署文档、完整业务验收链。
- 交付：[docs/v1-release-readiness.md](v1-release-readiness.md)，按 READY / PARTIAL / MISSING / BLOCKER 分类。
- **结论：无架构级 Blocker**。所有缺口为运维文档与 PostgreSQL 备份实现，及 E2E 覆盖面扩展，均可在 16.2 收口。

### 16.2 Final Acceptance（✅ 完成，未新增业务功能）
收口项（源自 16.1 发现）：
1. **部署/运维文档** ✅（`5217ccf`）：新增 [docs/DEPLOYMENT-RUNBOOK.md](DEPLOYMENT-RUNBOOK.md)（env 清单、Docker/compose 一键、PG 切换、健康、备份恢复、升级回滚、安全自检）+ 根 [README.md](README.md)。
2. **PostgreSQL 真实备份** ✅（`5217ccf`）：`backend/config/backup.py` 的 `backup_snapshot()` / `restore_snapshot()` 对 PG 走真实 `pg_dump` / `psql`（密码经 `PGPASSWORD` 环境变量，列表参数无 shell）；补充 `tests/test_backup.py`（mock subprocess，不触真实库）。
3. **迁移文档一致性** ✅（`5217ccf`）：`docs/DB-MIGRATION-RUNBOOK.md` 表数 52→58（与测试守卫/PG 链路一致）。
4. **登录端点独立防爆破限流** ✅（`3d801f5`）：`backend/login_rate_limit.py` 进程内存滑动窗口，按 (IP+用户名) 窗口内失败超 `LOGIN_FAIL_MAX`(默认5)/`LOGIN_WINDOW_SECONDS`(默认300) → 429 + Retry-After，成功清零；7 项新测试，全量回归 1134 passed。
5. **商机/风险/能力匹配浏览器 E2E** ✅（`9d89842`，测试资产）：新增 `opportunity-closed-loop.spec.ts`（商机：企业→作战项目→跨页回流，4 例）+ `risk-closed-loop.spec.ts`（风险：高风险项目→首页风险雷达回流，3 例）+ `strategy.spec.ts` 能力匹配用例（企业能力计数真实加载，1 例）。商务（pricing.spec）与投标（商机 spec 覆盖作战项目 CRUD）已覆盖不重复。E2E 用例 63→71。

> 约束：以上均未改变业务行为，符合「不再新增业务功能」。各项均经真实 CI 五道门禁逐 job 验证全绿。

---

## TASK-AI-CORE-006A-R — Bid Commander 架构规范恢复（2026-09-28）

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
- 006B-R1C = EXACT CONTRACT RESTORATION（Controller 受控重建采用并冻结精确 13 命令 ID，非 bid-platform 先前 Git 历史）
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

V1.2.0 RC = FROZEN-BLOCKED（security blocker 已修复，等待剩余 security gates）-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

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

---

## Phase 33–64 交付实录与当前基线（2026-09-24 ~ 2026-10-29，校准补录 2026-10-29）

> 本节为 roadmap 校准补录：Phase 32 已 closure；Phase 33–64 已全部交付、提交并推送，每项均有
> 真实 CI 门禁证据（run 级 + job 级 conclusion 实读）。各 Phase 详细设计见 `docs/phase-*.md`；
> 治理/安全现场见根目录对应 REPORT。以下提交号均为 master 真实祖先（`git log` 可证）。

### 已完成阶段总表

| Phase | 主题 | 代表提交 | 状态 |
| --- | --- | --- | --- |
| 33 | 结构化招标分析（READ-ONLY audit + spec 冻结，未实施） | `d76c170` | ✅ SPEC FROZEN |
| 34 | 定价/报价引擎（Quote 聚合 + 共享确定性定价 + 生命周期/锁定/不可变修订 + 快照 + 单一写权威 + `/pricing` 工作区，迁移 135002） | `58300a1` `8fc9a93` `f84c2a2` `fa320a3` `67aa14f` `7b4f109` | ✅ |
| 35 | 产品选型与指标匹配（canonical Product + 指标匹配引擎 + 人工复核 + 选型版本生命周期 + 快照 + SelectionWorkspace，迁移 136001） | `92ea892` `311452a` `24aacb1` `c81c9cb` | ✅ |
| 36 | 投标文件组装（来源解析/校验/冻结 + DOCX 制品 + 36.9 最终制品封存，迁移 137001） | `48cdcdf` `09a8af9` `87f7a7e` `6c7e4b1` | ✅ |
| 37 | 业务 AI 执行 UX（Task Registry + Context Builder/Preview + Launcher + WORKBUDDY 作业联动 + 幂等） | `ee971bb` `a149c03` `c235994` `3f41d06` + 37.3.2 系（`58917c8` 等） | ✅ |
| — | Commander 重建 006A-R~006E-R（13 命令契约 + project-scoped API + HOME/INTAKE/ANALYSIS） | 见上文专段（`0df77d29` 等） | ✅ SEALED |
| — | 租户授权安全清偿（`projects.py` 列表泄露/dashboard 解析误用 + 身份绑合 + 安全回归套件） | `430a7fd` `f17cdfb` `0da831b` `4912bf7` | ✅ |
| — | V1.2.0 RC 封印（本地发布门禁全绿，release commit `d65836f`） | `d65836f` | ✅ SEALED |
| — | sole-admin 身份引导恢复 CLI（break-glass 口令重置 + 重新登录实证） | `6c08077` | ✅ |
| — | Wave-1 canonical 权威收敛（BizProject 写权威 + biz_admin 最小供给 + Commercial Terms + Result 血缘入终版 DOCX） | `987283b` `99640da` `6e9f793` `a1d51ec` `70ecdd9` | ✅ |
| — | WAVE2-002 AI Provider Runtime / Gateway / B01-B03 / C01 知识溯源 / C02 质量评估（迁移 139002） | `fc732ed`~`4135b1f` | ✅ |
| — | TASK-AI-BID-005 外部 Agent MCP 协作运行时（18080 真实联调至 dispatch；Gate B 待在线外部 Agent） | `35a4880` | ✅（外部依赖项如实记录） |
| — | R1 审计清偿 + 配置基线（starsea/volcark 双通道 + 模型映射修正 + json_mode） | `8ae4c78` `8f9a52d` `bdaf45e` `ea376e6` `5835fdf` `1ef7208` | ✅ |
| — | 前端 canonical 收敛 + 租户口径统一（X-Tenant-ID 全局注入）+ 去 mock + 全面中文化 + 可观测性布尔解析修复（10-20~21 治理批） | `f168d9f` `e787bae` `0f932e5` `3cf1cd3` `ef4cbd2` 等 | ✅ |
| — | V1.0-42 legacy→canonical 写收敛（409 闸 + 前端错误面 + 6 spec 重写 + E2E 剥离 AI 密钥）+ TD-13 内联样式收尾 | `7a488b2` `e4ae47d` `8e5e751` `b3dc29a` `20fa5ea` | ✅ |
| — | 孤儿死代码清理 + bidops 全端点租户成员校验（用户裁决 D2） | `5c4fdca` `2b09fb1` | ✅ |
| 38 | 项目时间控制（里程碑/提醒持久化 140001 + 倒排计划服务 + 定时扫描通知 + 驾驶舱 Timeline 面板） | `20ea463`~`d7aa6f2` | ✅ |
| 39 | 递交/封装/开标物流留痕 + 问询函产品化（AI 起草/发函/回函跟踪）+ 寻源指标自动比对 | `e79bcab`~`4398262` | ✅ |
| 40 | 横切治理收口（legacy 写点审计补齐 + 「409 路由可用性先于 403」+ llm 弃用收口） | `787fbf2`~`00db7b9` | ✅ |
| 41 | 执行可观测性（AI 执行状态轮询 + 尝试日志，P2/P3 裁决披露） | `98d99c5` `517b9a1` | ✅ |
| 42–48 | 业务写审计清偿 Wave A–G（评分/策略/方案/企业项目/开标 → 飞轮/业务 AI → 租户归属 → 账号会话/AI 脱敏 → 工作流 RAG → Agent 执行 → 收口，真实缺口收敛至 0） | `53680e3`~`995c271` | ✅ |
| 49–52 | D-01 平台内置 executor（Human Gate 不变）/ D-02 内置官方模板包 / D-03 AI 投与否建议+人工否决留痕 / 兜底候选扫描 | `eaeedd7`~`79c0b8d` | ✅ |
| 53–55 | 模板库 UI / AI 建议 vs 人工决策分歧率报表 / 招标文件解析结果一键分发自动填充中枢 | `408594a`~`81e88fd` | ✅ |
| 56–64 | 废标/否决自查闭环族（条款自动填充 → 只读区块 → 人工核对状态持久化 142001 → 列表汇总/筛选/倒计时 → 递交前人工把关 → canonical 招标下拉契约修复） | `7261d3b`~`9b6aff4` | ✅ |

### 当前基线（2026-10-29 实测）

- **Git**：HEAD = `9b6aff4b17b231d2a3d882a9e8db4a08e57f7280`（= origin/master，tracked 树干净，untracked 仅为历史 REPORT 工件）。
- **版本**：四元组 v1.2.1（tag `a10f337`，GitHub Release id=421677159）；`scripts/verify_release.py` = `release contract valid: v1.2.1`；`v1.1.0` annotated tag 未动（immutable）；CHANGELOG [1.2.1] 在位。
- **CI（真实 runner，HEAD exact-SHA 逐 job 实读）**：run **40854831379** 六 job 全 success（classify / docs-gate / frontend-test / test-postgres 真实 PG16 / test 全量 + Strict `-W error` + compileall / browser-e2e retries=0）；docker-build run **40854831382** success。
- **迁移**：`alembic heads` 单头 **142001**（Phase 59 自查状态列），无多头/分叉。
- **回归**：backend 全量 2936 passed / 1 skipped（存量口径，根因已定位并披露）/ 0 failed；frontend vitest 419 passed（35 文件）+ tsc 0 + build ok；本地生产容器 `bid-platform-local-prod-api-1` healthy（与 HEAD 同周期）。
- **Phase 32 closure**：`PHASE-32-CLOSURE-FINAL-REPORT.md`（九项判据全 PASS）。

### 已知未决项（不阻断当前基线）

- ~~`test_phase47_wave_f_audit.py` reject 用例租户口径错位条件性 skip~~ → **已修复（`7c3a009`，2026-10-29）**：测试侧造「仅绑属于 tid」的单一成员账号消除 `get_tenant_id()` 推导歧义，条件性 skip 守卫移除；聚焦 2 passed / 0 skipped，agent+audit 族 452 tests 全绿，CI `test` job 真实 runner 全绿。**遗留产品侧未决项（另行立项，不代改）**：`routers/agent_execution.py` 5 处端点（approve/reject 等）共用「当前用户首个 LegacyUserMembership」推导租户，多成员用户（如种子账号均预建 legacy-default 成员）语义歧义——fail-closed 方向正确（不信任客户端 tenant_id、绝不跨租户），仅过约束；契约改为「显式租户上下文 + 成员校验」需 Architecture Controller 裁决。
- Gate B（外部 Agent import-draft 真实闭环）待在线外部 Agent 集成依赖。
- 弱 legacy 路由（`/api/projects/{project_id}` 族）安全债已由 Wave-1 canonical 收敛绕避；legacy 集合页写路径已有 409 canonical 闸。

### Architecture Controller 裁决批（2026-10-30，用户显式授权自主裁决）

授权依据：用户本轮对话「你作为 Architecture Controller，去自主裁决，做下一步的任务」。裁决全文（授权人/背景/依据/影响面/状态）见 `docs/authorization-decisions-v1.2.md` D-05~D-08。

- **D-05（#470 收集范围，Option B）**：`agent_governance/__tests__`（36 例，policy_engine fail-closed 租户隔离 + provider config 安全约束）纳入标准收集范围——`pytest.ini testpaths` 与 `ci.yml` 两处 pytest 调用同扩。依据：tests/ 对该包 grep 零覆盖实证；36 例 hermetic；考古证实三文件从未在 tests/（0b7521c 直入 __tests__ 路径），「迁回」前提不成立；排除则安全代码永久无门禁（违红线）。**根因修复**：本地 strict 预跑暴露 `config/ai_provider_config.py` V1 `@validator` 导入期弃用告警（此前 strict 从未覆盖该模块）→ 迁移 V2 `@field_validator`（语义逐字不变），未加 ignore 掩蔽。合并范围门禁 **2973 passed**（normal + strict 双跑，exit 0）。
- **D-06（agent_execution 租户契约）**：`routers/agent_execution.py` 5 处 + `agent_optimization/api.py` 7 处（已挂载 live router，同型缺陷并案）端点租户上下文改用 canonical `require_legacy_tenant`（显式 X-Tenant-ID + 活跃租户成员校验，fail closed 403/404），删除两模块本地 `get_tenant_id()`；auth 依赖升格 `require_password_current`。新增 `tests/test_agent_execution_tenant_contract.py` 4 例锁定接线；改写 optimization 集成测试两处结构断言；受影响文件 strict 72 passed。
- **D-07（#408 R3 §13 seal）**：R3 §13 报告+seal artifact 从未落盘（全历史 0 命中）→ 产出 `R3-SEC13-WAVE1-CANONICAL-SEAL-2026-10-30.md`，三字段（COMMERCIAL DOCX CONTENT / WAVE-1 READY TO SEAL / LOCAL DELIVERY READY=YES）逐字段附可核验证据（70ecdd9 ANCESTOR + 35 例实证跑测 + 五提交链 ANCESTOR + CI run 40854831379 + R3-SEC10 94/94 + 2973 门禁 + 三容器 healthy）。
- **D-08（Gate B）**：维持 **BLOCKED（外部依赖）**——需在线外部执行器实例，本地无满足条件，不虚构完成；触发条件满足前不销项。
- **当前树态基线（2026-10-30 本批实测）**：backend 合并收集范围（tests + agent_governance/__tests__）**2973 passed / exit 0**（normal 966.14s + strict 1042.94s）；CTL-2 受影响文件 normal 18 + strict 72 passed；本地生产三容器 healthy；HEAD==origin/master。**真实 runner CI 已核验**：commit `1a31e75` → run **41026989871** 六 job 全 success（test Full regression 2977 passed / Strict 2977 passed / frontend-test 419 passed / browser-e2e 98 passed / test-postgres / docs-gate / classify），docker-build run 41026989886 success；D-05~D-07 状态已更新为「已封」（docs/authorization-decisions-v1.2.md）。
