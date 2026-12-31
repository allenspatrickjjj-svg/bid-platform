# AUTONOMOUS_DEVELOPMENT_BACKLOG

> 长期任务队列。**每次完成一项就重排**：P0 → P1 → P2 → P3 → P4，同级别按"后端就绪度"优先。
> 状态：`TODO` / `WIP` / `BLOCKED` / `DONE`
> 更新：2026-12-04 17:20 · HEAD `f41e77c`

---

## 当前队列

| 序 | 任务 | 级别 | 状态 | 后端就绪 | 依赖 |
|---|---|---|---|---|---|
| 1 | **TASK-REPAIR-02 PricingCenter 真实接入** | P0 | **DONE** | ✅ `/api/pricing/*` | — |
| 2 | TASK-REPAIR-03 ProposalCenter 真实接入 | P1 | **DONE（复核）** | ✅ 已接 `/api/proposal-generation/plans` + `/quality` | 另一会话已完成，本轮实测 200 |
| 3 | TASK-REPAIR-04 BidAgentCenter | P1 | **DONE** | ✅ 真接口 + 23 死按钮禁用并注明原因 | 6/6 通过 |
| 4 | TASK-REPAIR-05 SelectionCenter 列表服务 + 前端 | P1 | **DONE** | ✅ 新增 `GET /api/selections`（租户+项目+分页），6 pytest + 6 浏览器 |
| 5 | TASK-REPAIR-06 BidAICenter | P0 | **DONE** | ✅ `/api/bid-knowledge/cases|failures` | 推荐能力显式未接入 |
| 6 | TASK-REPAIR-05 SelectionCenter（列表接口） | P1 | BLOCKED | ❌ 缺列表接口 | 需补后端 |
| 7 | TASK-REPAIR-07 项目上下文统一 | P1 | **DONE** | ✅ 5 页接入，8/8 通过 | 剩余页面按需推进 |
| 7b | TASK-REPAIR-08 DocumentsCenter | P1 | **DONE** | 5 个按钮为表单提交，实测 5 次写库 7/7 | 误判已纠正 |
| 7c | TASK-REPAIR-13 14 模块深度闭环（第一轮） | P1 | **PARTIAL** | 交付/可观测/治理已闭环；其余 11 模块静态复核通过 | 写操作闭环待补 |
| 8 | TASK-REPAIR-14 跨模块端到端串联 | P1 | **DONE** | 链路全通，Chromium 11/11，集成 6 passed | 修复导出不可复现 |
| 8b | TASK-REPAIR-16 分析条目评审入口 | P1 | **DONE** | 前端加通过/驳回，Chromium 4/4，pytest 2 passed | confirm 由 409 → 200 |
| 8c | TASK-REPAIR-17 报价绑定分析版本 | P1 | **DONE** | 前端绑定入口 + 后端约束复用；4 pytest + 5 浏览器 |
| 9 | TASK-REPAIR-15 治理员引导流程设计 | P0 | **BLOCKED(需裁决)** | — | 首个 TenantGovernanceGrant 无创建入口 |
| 10 | TASK-REPAIR-18 AI Provider 配置闭环 | P1 | **DONE** | 6/6 浏览器；SSRF/密钥约束实测 |
| 10b | TASK-REPAIR-21 飞轮复盘回流 | P1 | **PARTIAL** | 回流链路真实 + 幂等已修；缺结构化复盘记录（需建模） |
| 10c | TASK-REPAIR-22 三台指标同源 | P2 | **DONE** | ADR-B 实施：dashboard 改读 V2，项目12 0→18 条；source 标注 |
| 10d | TASK-REPAIR-22A 评分契约 | P2 | **DONE** | `TASK-REPAIR-22A-SCORING-CONTRACT.md`；无迁移无双写 |
| 10e | TASK-REPAIR-23 工作台 NotWired | P1 | **DONE** | 两分区接通真接口，Chromium 6/6 |
| 10f | TASK-REPAIR-24 飞轮复盘数据模型 | P1 | **DONE** | 迁移 144029；6 pytest；Chromium 9/9；ADR-D |
| 10g | TASK-REPAIR-25 三台指标统一 | P2 | **DONE** | tasks_open 同源 + `metrics` 块（完成度/预计得分）+ 指标字典；风险/时间窗显式 null+原因 |
| 10i | TASK-REPAIR-24A 复盘案例联动 | P1 | **DONE** | 迁移 144030；6 pytest；Chromium 4/4 |
| 10j | TASK-REPAIR-28 项目关联统一 | P1 | **DONE** | 迁移 144031（ai_jobs 归属）；5 pytest；jobs 过滤 20→2/12→5 |
| 10k | TASK-REPAIR-25A 风险模型调查 | P2 | **DONE** | 9 类 risk_signals；3 类 null+原因；ADR-G 阈值待产品定 |
| 10l | TASK-REPAIR-30 全平台总验收 | P0 | **PARTIAL PASS** | 链路 31 项/18 路由/54 回归全过；并发与断连 NOT_RUN |
| 10m | TASK-REPAIR-31 AI 任务列表分页 | P2 | **DONE** | limit/offset，6 pytest，页面兼容 |
| 10n | TASK-REPAIR-32 并发建项压测 | P0 | **DONE** | 修复 500→409；8×3 轮 1 成功+7×409；59 回归 |
| 10o | TASK-REPAIR-33 断连恢复 | P2 | **DONE** | 终止 5 后端后 10 并发全 200，数据无损 |
| 10p | TASK-REPAIR-34A 流程持久化设计 | P0 | **DONE (DESIGN_ONLY)** | 4 实体+状态机+API+迁移+测试矩阵；ADR-A=PROPOSED |
| 10q | **TASK-REPAIR-34B 流程持久化实施** | P1 | **NEEDS_APPROVAL** | 未授权：不得建 144032 迁移/建表 |
| 10r | TASK-REPAIR-35 治理员 CLI 安全设计 | P2 | **DONE (DESIGN_ONLY)** | 四参数+幂等+审计，禁止实施 |
| 10s | TASK-REPAIR-36 风险规则设计 | P2 | **DONE (DESIGN_ONLY)** | 规则版本化，阈值仍缺产品定义 |
| 10t | TASK-REPAIR-37 收敛实施计划 | P2 | **DONE (DESIGN_ONLY)** | S1–S5，不双写不 DROP |
| 10h | **TASK-REPAIR-26 流程编排持久化** | P2 | **BLOCKED(等 ADR-A 审批)** | 需建 4 张表并破 Phase 10.4 gate |
| 11 | TASK-REPAIR-19 流程编排工作台 | P1 | **BLOCKED(需决策)** | 校验/试运行真实（6/6）；无 workflow 表，持久化需新迁移 + Phase10.4 gate |
| 11b | **TASK-REPAIR-20 AI 任务确收** | P1 | **DONE** | 5/5；accept→`ai_jobs.completed` |
| 8 | TASK-REPAIR-11 导入页挂载 403（环境权限） | P2 | BLOCKED | — | 需生产口径的 import 权限或页面改为按需建会话 |
| 9 | TASK-REPAIR-12 治理中心 /members 404 | P2 | BLOCKED | — | 本库无治理成员；需治理引导数据 |
| 7 | TASK-REPAIR-08 60 控件处置闭环 | P2 | PARTIAL | — | 随页面接线推进 |
| 8 | TASK-REPAIR-09 未使用 API 处置闭环 | P3 | PARTIAL | — | 需产品判定"内部接口 or 补入口" |
| 9 | TASK-REPAIR-10 全平台业务链验收 | P3 | TODO | — | 依赖 2–8 |

## 已完成

| 任务 | 完成时间 | 证据 |
|---|---|---|
| REPAIR-01 路由 + QualityAlerts + BidDashboard | 2026-12-04 15:10 | Chromium 11/11；`docs/tasks/TASK-PLATFORM-INTEGRATION-REPAIR-01.md` |
| **REPAIR-02 PricingCenter** | 2026-12-04 17:15 | Chromium 11/11；DB：`quote_versions` 1→2、新分项净额 3600.00、`calculation_digest` 非空 |

## 已知阻塞与风险

| 项 | 说明 | 处置 |
|---|---|---|
| SelectionCenter 无列表接口 | 只有 `GET /api/selections/{id}` | 需新增列表端点（含租户+项目过滤+测试），属"补服务"授权范围内 |
| BidAICenter 无聚合接口 | 现有 `ai/*` 为执行侧，非"AI 中心"语义 | 需产品确认聚合口径，暂不造假 |
| 租户默认值 | 前端 `tenantStore` 默认 3，本隔离库业务数据在 tenant 1 | 环境差异，不视为缺陷；验收时切换租户 |
| B′ 迁移链未落地 | `144026` 仍在主链 | 单独立项，需授权 |

## 排队中的技术债（非页面）

1. `/quality-alerts` 之外的 503 页面（若有）统一错误态 → 扫码确认
2. 分析版本确认链路（confirm/submit）无 UI 入口 → 补入口或标内部接口
3. `applyAnalysis` / `batchTasks` 重复定义 → 合并
4. 项目级端点未覆盖的租户级详情接口（getSolution 等）→ 明确去留

## 验收口径

每项完成必须附：命令、用例数、PASS/FAIL、浏览器截图或断言输出、DB 查询结果、文档更新清单。

## 执行引擎（2026-12-05）

| 项 | 值 |
|---|---|
| 引擎 | `tools/autonomous/engine.py` |
| 状态 | READY/CLAIMED/EXECUTING/VERIFYING/COMPLETED/BLOCKED/NEEDS_AGENT/YIELDED |
| 演练 | 自动推进 PASS · 阻塞跳过 PASS · 预算让出+恢复+去重 PASS |
| 单元测试 | 8 passed |
| 当前队列 | REPAIR-16 COMPLETED / REPAIR-17 READY / REPAIR-18 READY |
| 跨会话续跑 | 需 automation 定时唤起（当前未创建，待授权） |

## 2026-12-05 续跑（33A / 38）

| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-33A 连接池耗尽 | DONE | 修复 500→503；36 并发 35×503；无泄漏；40 回归 |
| REPAIR-38 AI任务项目筛选 | DONE | Chromium all=11 / p20=2 / p12=5 |
| 全平台 20 模块复核 | PASS (渲染级) | 20/20 路由无 5xx/JS 异常 |
| 跨模块闭环重跑 | PASS | 31 断言 30 过 + 1 项复核为幂等设计 |
| REPAIR-34B / 35 / 36 / 37 实施 | NEEDS_APPROVAL | 设计完成，未实施 |


## 2026-12-05 REPAIR-39

| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-39 SAFE_EXTRA_FIELDS 核验 | DONE | 修复 6 处 500 回显；7 pytest + 39 回归；浏览器 PASS |
| REPAIR-40 AI任务-分析-方案-交付闭环 | NEXT | 需先检查队列（当前无重复项） |


## 2026-12-05 REPAIR-40

| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-40 AI 任务链路闭环 | DONE | `/api/jobs/{id}/chain` + UI 链路面板；3 pytest + 83 回归；Chromium PASS |
| REPAIR-41 入口与后端能力一致性 | NEXT | 先查队列 |


## 2026-12-06 REPAIR-41

| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-41 入口一致性审计 | DONE（PARTIAL 范围已标注） | 20/20 模块真实 API；B 类 1 项已修；17 回归 |
| REPAIR-42 API 契约与异常状态统一 | NEXT | 候选 |


## 2026-12-06 REPAIR-42
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-42 API 契约统一 | DONE | 9 类错误码 + field_errors；7 pytest；20/20 路由；全量映射 NOT_RUN |
| REPAIR-43 Provider-任务-飞轮协同 | NEEDS_AGENT | 已领取 |


## 2026-12-06 REPAIR-43
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-43 Provider-任务-飞轮 | DONE | 修复停用绕过；5 pytest+24 回归；真实 HTTP 全链 |
| REPAIR-44 项目上下文一致性 | NEEDS_AGENT | 已领取 |


## 2026-12-06 REPAIR-44
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-44 项目上下文一致性 | DONE | 修复顶栏切换失效；7/7 Chromium；5 vitest |
| REPAIR-45 权限与租户隔离 | NEXT | — |


## 2026-12-06 REPAIR-45
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-45 权限与租户隔离 | DONE | 9 pytest + 跨租户 Chromium PASS |
| REPAIR-46 流程持久化 | NEEDS_APPROVAL | ADR-A 未批，不建表 |
| REPAIR-47 平台综合验收 | NEXT | — |


## 2026-12-06 REPAIR-47A
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-47A API 反向映射 | COMPLETED（范围 PARTIAL） | 559 条全表含证据列；A52/C50/F1/U456 |
| REPAIR-48 数据完整性治理 | NEXT | 已领取 |


## 2026-12-06 REPAIR-47A-02
| ID | 状态 | 证据 |
|---|---|---|
| 47A-02 第一批人工核验 | COMPLETED（60 条） | A22/U38；429 更正；无 P0/P1 |
| 47A-03 第二批（写/审批） | NEXT | — |
| REPAIR-48 数据完整性 | NEEDS_AGENT | 已恢复 |


## 2026-12-06 REPAIR-48
| ID | 状态 | 证据 |
|---|---|---|
| REPAIR-48 数据完整性 | COMPLETED（只读审计） | 162 表；0 悬空/0 跨租户；3 条归属缺失保留 |
| REPAIR-47A-03 写/审批接口 | NEXT | — |


## 2026-12-06 REPAIR-47A-03
| ID | 状态 | 证据 |
|---|---|---|
| 47A-03 写/审批接口 | COMPLETED（范围 PARTIAL） | 118 条 A17/U101；三类写入实测+DB |
| 47A-04 项目/招标/分析/报价/方案/选型 | NEXT | — |


## 2026-12-06 REPAIR-47A-04
| ID | 状态 | 证据 |
|---|---|---|
| 47A-04 写入闭环 | COMPLETED（部分） | 6 类写入落库；审批 accept/重复 400；A 52→57 |
| 47A-05 AI/Provider/交付/复盘 | NEXT | — |


## 2026-12-06 REPAIR-47A-05
| ID | 状态 | 证据 |
|---|---|---|
| 47A-05 AI/Provider/交付/复盘 | COMPLETED（交付已验，复盘 NOT_RUN） | 冻结/导出 SHA256/409 边界 |
| 47A-06 六领域缺口补齐 | NEXT | — |


## 2026-12-06 REPAIR-47A-06
| ID | 状态 | 证据 |
|---|---|---|
| 47A-06 六域缺口 | COMPLETED（分析/报价/评分已验） | 状态机 409、跨招标 404、lock 403、合计校验 400 |
| 47A-07 选型/方案/项目招标 | NEXT | — |


## 2026-12-06 REPAIR-47A-07 / 47A-08
| ID | 状态 | 证据 |
|---|---|---|
| 47A-07 选型/方案/项目招标 | COMPLETED | 选型版本 id=1 DRAFT、方案章节 id=4、项目改名 200、跨租户 PATCH 404 |
| 47A-08 复盘链路 | COMPLETED | won→bid_cases#5 / lost→failure_cases#3 / abandoned→failure_cases#4 / unknown→0 案例；沉淀幂等；溯源双向 |
| 47A-08 越权修复 | FIXED | flywheel run/deposit 补成员校验：tenant5 404 且零写入（原 200 写入 ai_jobs#13） |
| 47A-08 知识库编码 | FIXED | (tenant_id, code) 唯一 + 迁移 144032；跨租户同名库可共存 |
| 47A-08 案例中心入口 | ADDED | listCases/getCase + CaseCenterPanel，浏览器 8/4/4 与详情实测 |
| 47A-08 迁移断言 | FIXED | EXPECTED_HEAD_TABLES 159→161（REPAIR-24 未同步） |
| 遗留：144029 幂等 | BLOCKED（他人未提交迁移） | test_legacy_db_stamped_without_data_loss：create_all 与 144029 建表冲突 |
| 遗留：Provider/确收/calculate | NEXT | 独立待办，不继承历史 PASS |


## 2026-12-06 REPAIR-47A-14 / 47A-15 / 47A-16 / 47A-17（连续推进，均未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-14 运行时验收 | **COMPLETED** | 独立实例 18113（独立 SQLite，`BID_AUTO_MIGRATE=0`）；13 项全 PASS（A1–A6/B1–B2/C1–C3 + A/B 对照）；A/B 对照：18097 旧码 `500 retryable:true` vs 18113 新码 `403`；每次 200 均查库确认落库，非法流转后确认 DB 未改写；18097 全程未动 |
| 47A-15 缺口 1 | **FIXED** | `update_asset_status` 的 APPROVED 分支写 `asset.last_verified_at`，`BidCase` 无该列 → `approved_at` 恒 NULL。改写真实列 `approved_at`（零迁移）；实测 `approved_at=2026-12-06 13:55:41` 与 `approved_by=1` 成对落库 |
| 47A-15 缺口 2 | **FIXED** | `asset_type` 能力判定前置：`FailureCase+不存在 id` 由 404 改为 400，与"存在 id"一致，四组合契约确定化；`_get_asset_query` 的 `KeyError` 改 `ValueError` |
| 47A-16 `RETRYABLE` | **COMPLETED** | `{429,500,502,503,504}` → `{429,502,503,504}`；5xx/429 恒下发显式布尔（前端缺字段时按 `status>=500` 自判可重试，省略=允许）；`is_transient_exception()` 白名单刻意排除 `DBAPIError` 基类；`main.py` 4 个 handler 统一走 `error_body`；新增 35 例含 2 条静态守卫；宽回归 62 例全绿。局限：无自然可达 500，TCP 级凭证缺失 |
| 47A-17 异常映射收口 | **COMPLETED（局限已标注）** | 新增 `backend/router_errors.py`（`domain_error` + `authorization_status` + 按模块精确解析）；7 个 `_err` 保留名称/签名改为委托；三条独立权限分支（rbac / identity_bridge / 内置 `PermissionError`）；500 回显异常串 AST 普查 29 处 → 余 1 处（`safe_errors` 常量，合规）；`quality_governance_api` 因须保留 503/500 业务码只插授权前置分支 |
| 静态守卫 | **ADDED** | 2 条守卫 + 3 处自检：500 回显扫描（含自检）、三段式无授权分支扫描、手写三段式全集==allowlist（含僵尸条目检测）、合法修法不被误伤的反向自检 |
| 守卫价值证明 | **有效** | 守卫真实抓红 1 次，发现第 8 处复制 `routers/quality_governance_api.py:_err`（非装饰性测试） |
| 测试 | — | 异常映射 183 例 / 权限与租户隔离 135 例 / 全局相关 612 例（1 失败为他会话 WIP）—— 失败 0 除下述归属项 |
| HTTP 验收 | **PASS 14/14** | 7 router×404、ValueError×3→400、零权限租户×4→403（HTTPException 原样透出）、quality_governance×3→403 未落 500 且正常语义不变、14 条 4xx 均不带 `retryable` |
| 前端 | — | 本轮零前端改动；`tsc --noEmit` exit=0；`vite build` 首次失败为沙箱 safe-delete 清理 `dist` 超时（非代码），改仓外 `--outDir` 后 exit=0 |
| 唯一红灯归属 | **他会话 WIP** | `test_phase42_audit_coverage[ai.py]`：工作树 `backend/routers/ai.py` 被其他会话未提交回退 APPLY-01C，`apply_review` 消失（HEAD 8 个写路由 / 工作树 7 个）。本轮未改该文件、未修他人 WIP |
| 新发现缺口（未修，另立） | — | `routers/agent_execution.py:787` 未知异常 → `400 + str(e)` 回显（非 500，故不在本轮扫描范围） |
| 工作树 | — | 未 stage / 未 commit / 未 push；`git diff --cached` = 0；HEAD `f41e77c` |


## 2026-12-06 REPAIR-47A-18（承接 47A-17 发现的新缺口，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-18 兜底 4xx 降级与回显收口 | **COMPLETED（局限已标注）** | AST 普查 14 处「`except Exception` → 4xx + 回显异常串」；修 12 处，`ai.py` 2 处因他会话未提交回改 APPLY-01C 而豁免并登记理由 |
| 修前实测 | — | `POST /api/price-eval/curve` 零权限租户 → `400 BAD_REQUEST` + `{"detail":"403: 缺少 project.read 权限"}`（授权拒绝降级 + `HTTPException.__str__` 回显） |
| 修后实测 | — | 同一请求 → `403 FORBIDDEN`，detail 干净；区间非法仍 `400`「报价区间上界必须大于下界」 |
| 修法 | — | 保留已声明域分支（`ValueError→404`/`PriceRuleError→400`/`ResultPipelineError→400`/`MCPError→400`），只把兜底改为 `internal_error()` / `domain_error()`；新增 `MCPScopeError→403` |
| 新增测试 | — | `test_repair47a18_fallback_4xx.py` **19 例**（静态守卫 + 3 自检 + 真实 HTTP 契约：context 500/403/400、curve 500/400/403、xlsx 500、mcp 500/403/400） |
| 回归 | — | 19 例全绿；相关域 19 套件 **347 例 0 失败 0 错误 0 skip**；47A-12/13/16/17/18 合并 **247 例 0 失败** |
| 顺带修复 | — | `test_repair33a_pool_timeout.py` 移除 `from database import engine` + 恒真断言（收集期即绑真实库，违反隔离红线）→ `test_tests_do_not_import_engine` 转绿 |
| 隔离守卫剩余红灯 | **PRE-EXISTING** | `test_no_test_binds_real_engine`：`test_repair43_provider_chain.py:29`、`test_repair45_permission_matrix.py:37` 仍 `Base.metadata.create_all(bind=engine)`（真实库建表）。两文件为他会话未跟踪 WIP，本轮未动 → 另立 47A-19 |
| 新发现：孤儿 router | — | `routers/knowledge_flywheel.py`（`auth` 无 `require_permission`）与 `routers/knowledge_quality.py`（**无 `security` 模块**）**不可导入**、`main.py` 未挂载、全仓无导入方。兜底已同样脱敏，但**只能静态成立**；已用断言钉住"未挂载"，一旦挂载即变红 → 处置需裁决（47A-20） |
| 工作树 | — | 未 stage / 未 commit / 未 push；`git diff --cached` = 0；HEAD `f41e77c` |


## 2026-12-07 REPAIR-47A-19（隔离守卫余红清零）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-19 | **COMPLETED** | 真问题：`test_repair33a_pool_timeout.py` 模块级 `from database import engine` + 恒真断言 → 已删；假阳性：`test_repair43/45` 的内存库局部变量名为 `engine`（守卫纯文本匹配，连注释也命中）→ 按 `tmp_engine` 约定改名，行为零变化 |
| 结果 | — | `test_test_isolation.py` + 43 + 45 **23 例 0 失败 0 错误 0 skip**（此前 2 红） |
| 47A-20 孤儿 router 处置 | **NEEDS_APPROVAL** | `knowledge_flywheel.py`（auth 无 `require_permission`）/ `knowledge_quality.py`（无 `security` 模块）不可导入、未挂载；接线或删除需裁决 |

## 2026-12-07 REPAIR-47A-21（审计失败静默吞异常，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-21 审计写入失败可观测性 | **COMPLETED（局限已标注）** | 普查 `def _audit` 31 个：28 个无 `try`（fail loud 可见）、**2 个 `except Exception: pass`**、1 个 `raise`。修 2 处：`routers/import_intel.py:_audit`、`routers/scoring_workbench.py:_audit` |
| 缺陷性质 | — | ①`import_intel` 注释承诺「会在结构化日志里留下异常」，实际 `pass`（注释与实现不符）；②`test_phase42_audit_coverage` 全为 AST 静态断言，证明不了运行时写入，静默吞异常让守卫全绿而审计全丢；③调用点之前 service 已 commit，`audit_write(commit=True)` 是第二次 commit，失败时业务在库、审计行不在、响应仍 200 |
| 修法 | — | 只加可观测性、不改控制流：保留不抛（改抛会让**已成功**的写返回 5xx → 客户端重试产生重复数据），补 `logger.error(extra={"event":"audit.write_failed","error_code":类名})`。`event`/`error_code` 已在 `SAFE_EXTRA_FIELDS` 白名单，无需放宽序列化；`detail`（sha/项目号）与异常原文（SQL/DSN/路径）不落日志 |
| 新增测试 | — | `test_repair47a21_audit_swallow.py` **9 例**（静态守卫 + 4 自检 + 行为契约：不抛 / 必留 ERROR / 日志不含 `deadbeef`·`SELECT 1`·`audit_log`·`db is gone`） |
| 决定性 A/B | — | 同一守卫跑 HEAD blob → `import_intel:30`、`scoring_workbench:39` 各抓红 1 处；跑工作树 → 0 命中 |
| 回归 | — | **80 例 1 失败 0 错误 0 skip**，唯一红仍为 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（他会话未提交回退 APPLY-01C，`ai.py` diff 仍 6/64） |
| 未处理（另立） | — | 「审计失败是否应阻断业务」策略未裁：`audit_write` 的 `commit=True` 是否应与业务同一事务；28 个「无 try」的 `_audit` 未动（风险方向相反） |

## 2026-12-07 REPAIR-47A-22（状态迁移死常量，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-22 状态迁移常量 | **COMPLETED（局限已标注）** | `analysis_service.py:40` / `quote_service.py:40` 的 `_ALLOWED_TRANSITIONS` 全仓零引用，却像权威策略；且集合**内容与实际不符** |
| 内容漂移 | — | `analysis` 漏登 `CONFIRMED→SUPERSEDED`（`confirm_version` 事务内原子 supersede，源码 `:349`）；`quote` 漏登 `LOCKED→SUPERSEDED`（`lock_version` 事务内 atomic supersede，源码 `:628`）。两处旧注释都写了该机制——**注释里有、集合里没有** |
| 修法 | — | 改名 `_DOCUMENTED_TRANSITIONS`（名字即表明文档性，全仓零残留引用）+ 补全两条迁移 + 注释显式写「不参与任何运行时判定」。**运行时行为零变化** |
| 新增测试 | — | `test_repair47a22_transition_contract.py` **14 例**：集合必须与逐条登记表**相等** + 每条迁移需源码取证（目标赋值 + 来源比较，含 `filter(status==)`）+ 目标状态合法 + **常量不得在函数体内被 Load**（接线即红）+ 4 条取证自检 |
| 决定性 A/B | — | 对 HEAD blob 提取旧集合：各漏登 1 条，**空头承诺 0**（问题全在漏登，不在谎言） |
| 回归 | — | **74 例 0 失败 0 错误 0 skip**（2m29s）：`phase33_analysis` / `phase34_quote` / `repair16` / `repair17` / `repair47a09` 全绿 |
| 未处理（另立） | — | 未改为强制策略（集中到服务层统一校验属重构，会动确认/锁定事务路径）；取证依赖「赋值+比较」AST 模式 |

## 2026-12-07 REPAIR-47A-23（审计写入与业务事务一致性，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-23 审计事务一致性 | **COMPLETED（代码 + SQLite + PostgreSQL 全部 PASS）** | 28 个无 try 的 `_audit`：27/28 不转发 `commit`；`record_audit` = `db.add+commit+refresh`，提交**整个 Session**，无独立连接；调用点 172；「先 commit 后审计」修复前 52 |
| 核心判据 | — | 安全边界是「审计与业务是否同一次 commit」，不是「有没有 try/except」。业务只 flush → 一次提交（500 真失败）；业务先 commit → 两次提交（500 假失败，重试重复写入） |
| 修法 | — | **19 处**只做位移：`_audit` 移到 `db.commit()` 之前并留在 `try` 内。未加 try/except、未吞异常、未改 `record_audit` 语义 |
| 修法前提核实 | — | `milestone_service` 0 commit/5 flush；`submission_service` 0/3；`inquiry_service` 0/7 且无外部 I/O → 端点 `db.commit()` 是唯一业务提交 |
| 新增测试 | — | `test_repair47a23_audit_transaction.py` **19 例**：5 类故障注入（成功 / 审计失败 / 提交失败 / 重试 / 连续写入）+ 8 条静态守卫（三模块专项 0 命中 + 余 26 站点带理由 allowlist） |
| PG 真实数据 | — | PG 16.15 隔离库 `r47a23`，每例前 `DROP SCHEMA public CASCADE`；**19 例全绿 200.8s**（milestones 5 + inquiries 3 + logistics 3 个 DB 场景）；独立 psycopg2 连接直查结束态 `submission_logistics=1` / `audit_logs=1(entity_id=3)` 且集合相等 |
| 回归 | — | **264 例 / 1 失败 / 0 错误 / 0 skip / 96s**；唯一红为已知 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（工作树缺 `apply_review`、HEAD 有、`ai.py` diff 6/64，他会话 WIP） |
| 负面发现（重要） | — | `selection_service`(4 commit) / `quote_service`(10) / `canonical_bridge`(2)+`cutover`(1) **在服务内部提交**，路由层位移审计**完全无效**；必须先把服务改成「只 flush、端点提交」 |
| 未处理（另立） | — | 余 33 站点：`commercial`(3)/`sourcing`(1) 属可修未修（业务口径待定）；`selection`(8)/`pricing`(3)/`canonical`(4)/`v11`(6) 需服务层或兼容层改造；`biddoc`(1)/`agent_confirmation`(4)/`platform_executor`(3) 有外部副作用，需 outbox/补偿 |
| 门禁 | — | `47A-24`(D3)/`47A-25`(D4)/`47A-26`(D5) = NEEDS_APPROVAL；`47A-27` PG 复跑 = **COMPLETED**（22:47，Docker 恢复后 19/19 通过）；`47A-28` 守卫扩面 = **COMPLETED**（23:26，见下方台账） |

## 2026-12-07 REPAIR-47A-28（审计事务守卫扩面，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-28 守卫扩面 | **COMPLETED** | 7 站点（`agent_confirmation` 4 + `platform_executor` 3）从「文档登记」升级为「自动守卫」；R1 范围内命中**恰好 7**；`tests/audit_guard.py` 328 行纯 AST（不连库、不 import 业务） |
| 决定性事实 | — | **同形不同义**：`agent_confirmation._audit` 只 `db.add`（`helper_commits=False`）、`platform_executor._audit` 走 `audit_write` 默认 `commit=True`（`True`）。调用点一模一样，判断口径必须分模块 |
| 四条规则 | — | R1 顺序（`_audit` 之前已有提交）、R2 静默吞（`except` 体只剩 `pass`/`...`）、R3 服务层内部提交（按 import 解析一层调用图）、R4 权限异常降级 500；另有 `audit_helper_commits` 语义探测与 `scan_tree`/`scan_file` 复用入口 |
| 负向控制抓出的真问题 | — | ①R3 原用「函数内首个审计点」作基准 → `execute_dispatch_platform` L173/L178 整段漏检（0 命中却测试全绿）；②R4 原只查位置参数 → 真实写法 `HTTPException(status_code=500)` 全漏检（测试用的是位置参数形态）。两处均已修复并补用例 |
| 新增测试 | — | `test_repair47a28_audit_guard_scope.py` **28 例**：范围覆盖 5 / 登记质量 8 / 守卫自检 14 / 与 47A-23 交叉验证 1 |
| 计数 | — | 47A-28 28 + 47A-23 19 = **47 / 0 失败 / 0 错误 / 0 skip / 23.0s**；相关回归 **332 / 1 失败 / 0 错误 / 0 skip / 100.3s**（唯一红为已知 `ai.py::apply_review`，他会话 WIP） |
| 风险分类 | — | 7 站点**全部 D 类**：外部副作用已发生、不可回滚 → 不能按 C 类失败关闭（会造假失败）；L173/L178 因 `job.set_job_result`/`transition_job` 内部提交，**路由层无法修** |
| 未处理（另立） | — | 7 站点审计丢失风险仍在线 → `REPAIR-47A-25`（outbox/补偿）待批；服务层改「只 flush」→ `REPAIR-47A-24`（D3）待批。守卫局限：R3 只解析一层、嵌套函数重复计数、R2 不认「形式上有语句」的静默 |
| 门禁 | — | `47A-24`/`47A-25`/`47A-26` 维持 **NEEDS_APPROVAL**（本任务未改任何审批状态）；未引入双写/补偿队列、未改人工确认机制、未开放 Phase 10.4 |

## 2026-12-07 REPAIR-47A-29（`knowledge_traceability` 五处审计原子性，D1 实施，未提交）

| ID | 状态 | 证据 |
|---|---|---|
| 47A-29 五处原子性 | **COMPLETED** | `backend/knowledge_traceability.py` 五处由「业务 `db.commit()` → 再 `record_audit`」改为「`db.flush()` 取 ID → `record_audit(..., commit=False)` → 末尾单次 `db.commit()`」；`git diff --numstat` = **36/19** |
| 助手真实语义（决定性） | — | `observability.py::record_audit` 签名 `commit: bool = True`；`commit=True` → `db.commit(); db.refresh(log)`；`commit=False` → `db.flush()`。**提交的是入参 `db` 这个 Session 的全部待提交变更，无独立连接/Session/事务**。故「只把调用位置前移、不传 `commit=False`」不构成修复——那只是把提交边界反过来，仍是两次提交 |
| 修改前后结构 | — | 修复前 5 处：业务提交已落库后才写审计，审计失败时调用方收到异常但业务已在库，重试产生重复业务数据。修复后 5 处：审计与业务同一次提交；审计失败 → 同事务回滚 → 业务不落库 → 失败是真失败，重试安全；提交失败 → 两者一起消失，无「有业务无审计」的部分成功 |
| `create` 的 ID 来源 | — | `db.flush()`（L192）发 INSERT 取自增主键、**不结束事务**，随后审计 `entity_id=trace.id` 指向真实行。其余四处（`update`/`approve`/`reject`/`link`）操作已存在行，无需 flush |
| 业务语义未变 | — | PENDING 才能 approve/reject、仅 ACCEPTED 可 link、version 递增等状态机全部原样；`reject` 的 `detail` 计算语句仅前移到审计之前，取值逻辑不变 |
| 新增测试 | — | `test_repair47a29_knowledge_trace_atomicity.py` **31 例**（532 行）：正常 5 / 审计故障回滚 5 / 业务故障审计不落库 5 / commit 故障 5 / flush 取 ID 1 / 重复请求 1 / 审计失败后重试 1 / 守卫 3 / 负向控制 4 / 嵌套去重 1。**全部按独立连接读库核对最终状态，不看 HTTP 码** |
| 计数（SQLite） | — | **31 / 0 失败 / 0 错误 / 0 skip / 44.4s** |
| 计数（PostgreSQL 16.15） | — | **31 / 0 失败 / 0 错误 / 0 skip / 407.459s**（一次性库 `r47a29`，模块级重建 schema + 函数级 `TRUNCATE ... RESTART IDENTITY CASCADE`） |
| PG 独立核对 | — | 用 psycopg2 另开连接读库：`knowledge_traces=1(id=2)`、`audit_logs=1(action=knowledge_trace.create, entity_id=2)`。**`id=2` 而非 1 是回滚真实发生的证据**——审计失败回滚后重试，业务行被回滚但 sequence 不回退 |
| 守卫扩面 | — | `AUDIT_ENTRY_NAMES = ("_audit", "record_audit")`（R1 认两个入口）；新增 **R5** `self_committing_audit_entries`：`record_audit`/`audit_write` 未传 `commit=False` 且同函数另有 `db.commit()` 即命中。**刻意不含 `audit_write` 入 R1**：`routers/` 实测 2 处「先提交后 audit_write」未登记，纳入会让 47A-23 交叉验证立刻失配 |
| 守卫有效性（HEAD 原版 vs 当前） | — | 同一份 HEAD 代码：R1=**5** / R5=**5** / `scan_tree`=**10**（命中 184/250/289/319/360，与历史行号完全一致）；修复后当前模块 R1=**0** / R5=**0** / `scan_tree`=**0**。**不是靠 allowlist 变绿**，是代码真的改了 |
| 负向控制 | — | 三项真实注入全部抓红：①`db.commit()` 移回审计前 → R1 命中 `create_knowledge_trace`；②审计改独立提交（删 `commit=False`）→ R5 命中；③审计异常处静默吞错 → R2 命中。注入用**代码锚点 + `assert mutated != text`**，防止改到注释里的同名字符串造成「注入了但代码没变」的假测试 |
| 被推翻的收紧（记录） | — | 曾把 `commit=False` 豁免收紧为「仅当后续无提交时豁免」→ 47A-28 交叉验证当场失配：`routers/external_dispatch.py::submit:380`/`retry:478` 是**合法两段式**（抢占先提交，业务+审计后统一 `_commit_operation`）。**AST 层无法区分「更早那句提交是抢占还是业务落库」**，故恢复原豁免；延迟提交的正确性由 R5 反向把关（没传 `commit=False` 就一定被抓） |
| 相关回归 | — | **342 / 1 失败 / 0 错误 / 0 skip / 86.7s**；唯一红 = `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（`ai.py::apply_review` 路由已不存在，他会话未提交回退：工作树 `grep`=0、HEAD=1、diff 6/64）。**本轮未触碰 `ai.py`，也未改测试消除该红灯** |
| 退出码 artifact | — | PG 单跑 31 点全绿但 `exit=1`：`[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":120,"threshold":50}` 拦下 pytest 临时目录批量清理。以 JUnit XML 复核 `failures=0 errors=0 skipped=0`；报告 §7 已显式标注，**不作为失败也不作为通过依据** |
| 已知限制 | — | ①五处函数**当前无生产调用方**（全仓仅 tests 调用），故本轮证明的是服务层语义，不是 5 个写端点；②SQLite 不能证明 PG 行锁/schema 行为，故另跑 PG；③守卫是纯 AST，不覆盖运行时；④R3 只解析一层调用图；⑤`id=2` 依赖 PG sequence 语义，SQLite 下不可复现 |
| 门禁 | — | `47A-24`(D3)/`47A-25`(D4)/`47A-26`(D5) 维持 **NEEDS_APPROVAL**，本轮未改任何审批状态；未引入双写/补偿队列/独立审计 Session，未改人工确认机制，未开放 Phase 10.4，未触碰 `ai.py` |

### 47A-29 的 §十一 只读普查（同一轮完成，结果另立任务）

纯 AST 分类全仓 **258 个**审计写入调用点（`_audit` / `record_audit` / `audit_write` / `_write_*audit`），
不连库、不改文件。结论：

| 分类 | 数量 | 处置 |
|---|---|---|
| 扩面守卫 R1（`_audit`+`record_audit`，提交后审计） | **33** | 与 47A-23 §2 的「余 33」**逐一对应**（`agent_confirmation` 4 / `platform_executor` 3 / `v11` 6 / `selection` 8 / `canonical` 4 / `pricing` 3 / `commercial` 3 / `sourcing` 1 / `biddoc` 1）；归 `47A-24/25/26`，不重复登记 |
| 服务层 `record_audit` 形态提交后审计 | **0**（已清） | 47A-29 已修 5 处 |
| R5（入口自提交 + 同函数另有 `db.commit()`） | **2** | `routers/projects.py::create_opening_record:543` / `delete_opening_record:579` → 登记 **`REPAIR-47A-30`（NEEDS_APPROVAL）** |
| 误报（已排除，写进 47A-30 evidence） | 4 | `external_agent_gateway::dispatch_task:475`、`import_result_as_draft:790`、`proposal_generation_orchestrator::execute_section_internal:436`、`advance_section_external:735`：`_write_audit` 只 `db.add+db.flush` 不自提交，且审计之后另有 `db.commit()` |
| 误报（已排除） | 51 | 粗分类把「审计在提交之前」一律算可疑；实际 `milestones`/`logistics`/`inquiries` 的 `_audit` 是「add→flush→审计即提交」的**一次提交**，原子成立，47A-23 的 19 处不是假修复 |

**`REPAIR-47A-30` 处置**：只登记不实施 —— `projects.py` 不在本轮授权范围，**我对该文件的改动为 0**
（mtime 仍是 `2026-12-05 20:00:27`）。但**必须订正一处我先写错的说法**：该文件并非「干净」，
它**已有他会话未提交 WIP**（`git diff --numstat` = **164/13**，三个 hunk 全部落在
`project_dashboard` 区域，**未触及开标结果两个函数**）。因此 47A-30 的行号需区分口径：

| 口径 | `create_opening_record` | `delete_opening_record` |
|---|---|---|
| 工作树（当前代码，普查/守卫实际跑的就是它） | commit **540** → `audit_write` **543** | commit **576** → `audit_write` **579** |
| `HEAD:backend/routers/projects.py` | commit **388** → `audit_write` **392** | commit **426** → `audit_write` **428** |

两版**缺陷完全相同**（`db.commit()` → `audit_write`），WIP 只造成 +151/+152 的行号位移。
按引擎 `pick_next` 规则，`NEEDS_APPROVAL` 不会被自动拾取，故未领取；获批后再 claim 并实施，
且实施前必须先确认该文件 WIP 归属，避免覆盖他会话成果。

---

## 2026-12-08 REPAIR-47A-30B 台账（`projects.py` 开标结果审计跨平面 + 事务原子性）

> 30A 只做审批材料（413 行，`DESIGN_COMPLETE / NEEDS_APPROVAL`）；30B 为获批后的实施与验收。
> 授权范围：方案 A（审计与业务同一事务）+ 方案 B1（精确 canonical 映射优先，无映射降级写 detail）。

| 项 | 值 | 证据 |
|---|---|---|
| 修改文件 | **仅** `backend/routers/projects.py` | `git status` 仅此 1 个 M |
| numstat | 164/13 → **251/19** | `git diff --numstat` |
| 新增符号 | `AuditProjectMappingError`(L512)、`_audit_project_ref`(L519–565) | 47 行助手 + 6 行异常类 |
| 根因一 | `audit_logs.project_id` → `biz_projects.id`（canonical）；路由 id 属 `projects.id`（legacy） | `models.py:1478` / `models.py:2755` / 实际 DDL 三方一致 |
| 实测数据形态 | `projects` 1~6 → tenant 3；`biz_projects` 1/2 → tenant 1 | `mode=ro` 只读直查 |
| 根因二 | 业务 `db.commit()` 早于 `audit_write`（默认 `commit=True`） | `audit_ops.py:42` → `observability.py:196-198` |
| 修复后语义 | 歧义/目标缺失/跨租户 → 500 + 零写入；无桥接 → `project_id=None` + detail 首位 legacy id | 19 例专项 + 端到端脚本 |
| 守卫 | R1 **0** / R5 **0**（原 `create:543`、`delete:579`）/ R2 0 / R3 0 | `tests/audit_guard.py` 逐规则直调 |
| routers 目录 | 112 处既有站点，**无新增** | 与 47A-29 §十一 普查逐条对应 |
| `diff --check` | exit **0** | —— |
| SQLite | **19/19**，0/0/0，341.582s，exit **0** | JUnit `r47a30_sqlite2.xml` |
| PostgreSQL 16.15 | **19/19**，0/0/0，432.668s，exit **0** | 一次性库 `r47a30`，模块级 `DROP SCHEMA` + 函数级 `TRUNCATE ... RESTART IDENTITY CASCADE` |
| 端到端独立连接 | 双后端一致：S1 200/1/1/`None`；S2 500 且零残留；S3 `project_id=2`（≠legacy 1≠他租户同号 1）；S4 delete 审计 entity_id 对上；**孤儿 0 / 跨租户 0** | 仓库外脚本 `D:/r47a30_verify.py` |
| 回归 | **104 / 0 失败 / 0 错误 / 0 skip / exit 0 / 394.990s** | 9 个文件（47A-28 28 + 47A-29 31 + 其它 45） |
| 已知红（非本轮） | `test_phase42_audit_coverage::[ai.py]` 1 例 | 工作树 `apply_review`=0 / HEAD=1 / `ai.py` numstat 6/64 未变 |
| 边界 | 未改 models/迁移/外键；未动 `project_dashboard` WIP；未跑全量；并发未测；500 未细化业务码 | —— |
| 计数口径 | R1 余量仍 **33**（本轮修的是 R5 形态，不进 R1 分母）；R5 由 2 → **0** | 与 ADR §8.2/§8.3 对应 |
| 工作树 | `M backend/routers/projects.py`、`?? tests/test_repair47a30_...py`、`?? docs/API_BATCH7_REPAIR47A30.md`；HEAD `f41e77c` 未变、staged 0、未 commit/push | —— |

### REPAIR-47A-31 全仓审计写入覆盖率与自动守卫盲区治理（2026-12-09）

| 项 | 结论 | 证据 |
|---|---|---|
| 审计存储面 | **7 个写入位置**，其中 2 个不落库（`AgentAuditCenter` 内存、`_log_checkpoint_to_audit` 为 `pass`） | 源码直读 + R7 |
| 审计入口 | **48 个**（原守卫只认 `_audit`/`record_audit`） | `D:/r47a31_scan2.json` |
| 审计调用点 | **322**（裸名 256 / 属性 66） | 同上 |
| R1 可见性 | 可见 **190**、**不可见 132**（13 个入口名 + 全部属性形式） | `D:/r47a31_r1.py` |
| 分类 | **A 44 / B 14 / C 23 / D 32 / E 0 / U 209** | `D:/r47a31_matrix.json` |
| 新规则命中 | R6 **14**（D 4 + C 10）、R7 **2** | `audit_guard.unregistered_entry_post_commit` / `audit_entry_without_write` |
| 本轮修复 | `tests/audit_guard.py`：属性形式可见 + R2 扩面 + R6/R7；`AUDIT_ENTRY_NAMES` 不变 | 改动 2 个未跟踪文件 |
| 新增测试 | `tests/test_repair47a31_audit_coverage_matrix.py` **32 例** | JUnit `r47a31_new.log` |
| 负向控制 | **10 项**，副本 sha256 变化、仓库 sha256 不变；4 正控抓到 / 6 盲区确认漏检 | `D:/r47a31_negctl.py` |
| 回归 | **128 / 0 / 0 / 0 / 80.961s / exit 0**；`diff --check` exit 0 | `D:/r47a31_reg.xml` |
| 已知红（非本轮） | `test_phase42_audit_coverage::[ai.py]` 1/56 | 工作树 `apply_review` 0 / HEAD 1 / numstat 6/64 |
| 新登记 | `REPAIR-47A-32` / `REPAIR-47A-33` / `REPAIR-47A-34` | `engine.py add` 2026-12-09T22:39 |
| 未运行 | PG 实库、全量 pytest、U 类逐点定性、盲区⑩ 规则 | 按指令只用静态守卫验证 |
| 工作树 | 未 stage / 未 commit / 未 push；HEAD `f41e77c` 未变 | `git status` |

## REPAIR-47A-32 审计空实现持久化治理（2026-12-10）

| 项 | 内容 | 证据 |
|---|---|---|
| 缺陷 F-1 | `AgentAuditCenter.record_event` 只 append `_pending_records`，`AgentAuditCenter` 每请求新建 → 记录随请求丢弃 | `git show HEAD:backend/agent_governance/audit_center.py` |
| 缺陷 F-2 | `_log_checkpoint_to_audit` 函数体为注释 + `pass` | 同上（checkpoint.py） |
| 存储面选型 | 复用 `ai_execution_events` + `persist_audit_event`（零迁移、脱敏、sha256 哈希）；否决 `audit_logs` / `governance_events` / 新建表 | `docs/adr-phase-47a-32-audit-persistence.md` |
| 本轮修复 | `audit_center.py` +185/−51（落库 + 读路径查库 + 哈希复算校验）；`checkpoint.py` +71/−6（`CHECKPOINT_SAVED` 事件，双向关联） | `git diff --numstat` |
| 新增测试 | `tests/test_repair47a32_audit_persistence.py` **22 例** | JUnit `D:/tmp_r47a32_junit.xml` |
| SQLite | **22/22**，0/0/0，exit 0 | 同上 |
| PostgreSQL 16 | 隔离实例定向冒烟 **17/17 PASS**，事务内 ROLLBACK，无残留 | `D:/tmp_r47a32_pg.py` |
| 合并回归 | **263 / 0 失败 / 0 错误 / 0 skip / exit 0 / 16m05s** | `D:/tmp_r47a32_junit.xml` |
| 守卫 | 全仓 `audit_entry_noop` **2 → 0**；47A-31 `R7_LEDGER` 收缩为空 + `R7_FIXED` 防复活 | `test_repair47a31_audit_coverage_matrix.py` |
| 已知红（非本轮） | `test_phase42_audit_coverage::[ai.py]` 1/56 | 工作树 `apply_review` 0 / HEAD 1 / numstat 6/64 |
| 新登记 | `REPAIR-47A-35`（检查点本体持久化）、`REPAIR-47A-36`（agent 审计写入点） | `engine.py add` 2026-12-10T23:05 |
| 未运行 | 全量 pytest；PG 侧 pytest 全套；47A-33/34 未动 | 按授权边界 |
| 工作树 | 未 stage / 未 commit / 未 push；HEAD `f41e77c` 未变 | `git status` |

## REPAIR-47A-35 检查点本体持久化（2026-12-11）

| 项 | 内容 | 证据 |
|---|---|---|
| 缺陷 | `ExecutionCheckpoint` 四方法全桩：保存在内存、加载返回伪检查点、列表恒空、删除恒 True | `git show HEAD:backend/execution_runtime/checkpoint.py` |
| 无调用方取证 | 生产构造点仅 `performance_analyzer.py:149`，构造后不再使用；全仓无 checkpoint 表 | `grep -rn "ExecutionCheckpoint" backend/` |
| 选型 | 新建 `execution_checkpoints` 表 + 迁移 `144034`（幂等探测） | ADR `docs/adr-phase-47a-35-checkpoint-persistence.md` |
| 本轮改动 | `models.py` +151/−3（含他会话既有 WIP，本次仅追加 `ExecutionCheckpointRow`）；`checkpoint.py` +185/−104；迁移 `144034` 新建；`EXPECTED_HEAD_TABLES` 161 → 162 | `git diff --numstat` |
| 契约 | 对外 dict 键集合不变；`save`/`delete` 增加末位 `commit` 参数 | 源码 docstring |
| 新增测试 | `tests/test_repair47a35_checkpoint_persistence.py` **31 例** | JUnit `D:/tmp_r47a35_junit.xml` |
| SQLite | **31/31**，0/0/0，exit 0 | 同上 |
| PostgreSQL 16 | 隔离 schema 定向 **16/16 PASS**，结束 DROP SCHEMA，public 零污染 | `D:/tmp_r47a35_pg.py` |
| 合并回归 | **163 / 162 passed / 1 failed / 0 error / 0 skip / exit 1 / 86.31s** | `D:/tmp_r47a35_junit.xml` |
| 已知红（非本轮） | `test_legacy_db_stamped_without_data_loss`：`retrospectives` 已存在，错在 `144029`（他会话 `??` 文件、零幂等探测），执行顺序早于 `144034` | 迁移日志 + `git status` |
| 未运行 | 全量 pytest；PG 侧 pytest 全套；47A-33/34/36 未动 | 按授权边界 |
| 工作树 | 未 stage / 未 commit / 未 push；HEAD `f41e77c` 未变 | `git status` |
## REPAIR-47A-37 迁移 144029 幂等性（2026-12-11）**COMPLETED**

| 项 | 内容 | 证据 |
|---|---|---|
| 授权 | MANUAL，用户明确批准修改 `144029` 的 `upgrade()`/`downgrade()` + docstring | 本轮指令 |
| 修复 | 表/索引存在才操作；表存在则核验必要列，缺列 `RuntimeError` 明确失败；索引列不匹配同样失败；downgrade 存在才删 | `144029` 186 行 / 8295 B / sha256 `3b72a7ce…` |
| 零变更 | 列定义 29=29 逐字同、约束 7=7 逐字同、被移除行中列/约束定义 **0**；`revision`/`down_revision` 未变 | `D:/tmp_r47a37_patch.diff` + 去缩进比对 |
| A/B 因果 | A（原始）**FAIL `already exists` exit 1**；B（仓库）**PASS `144034` / 163 表 exit 0** | `D:/tmp_r47a37_ab2.log` |
| init_db 全断言 | A **1/1 FAIL**；B **7/7 PASS**（`stamped`、`biz=162`、唯一约束、FK） | `D:/tmp_r47a37_initdb_ab2.log` |
| SQLite 验收 | **10/10 PASS** exit 0（含缺索引补建、缺列明确失败、索引列不匹配失败） | `D:/tmp_r47a37_sqlite2.log`、`D:/tmp_r47a37_sqlite2_results.json` |
| 回归 | **53 / 0 failures / 0 errors / 0 skipped / 100.112 s / exit 0**（修复前 53 / 1 / 0 / 0 / 236.251 s / exit 1） | `D:/tmp_r47a37_after.xml` |
| 严格模式复跑 | **53 / 0 / 0 / 0 / 446.822 s / exit 0**（`-W error`，与 CI 一致） | `D:/tmp_r47a37f_after.xml` |
| 审计 144030–144034 | 144032/33/34 幂等；**144031 upgrade 不幂等**；**144030/144031 downgrade 重复执行失败** | `D:/tmp_r47a37_audit.json` |
| 新登记 | `REPAIR-47A-38`（144031 索引探测）、`REPAIR-47A-39`（144030/144031 downgrade 幂等）= **NEEDS_APPROVAL** | queue 74 |
| PG16 | **PASS 13/13**（PostgreSQL 16.15、`55445`、独立 schema `r47a37f_*`）：旧库预建表 / 真实数据 / legacy stamp / head / `144034` / 重复 upgrade / 缺索引补建 / 缺列失败 / 索引列不匹配失败 / 数据零丢失 / 结构终态 / schema 清理 / public 零变化 | `D:/tmp_r47a37f_pg_final.log`、`D:/tmp_r47a37f_pg_results.json` |
| public 零污染 | 表 **162→162**、名→OID 一致、revision **144033→144033**、`retrospectives` **11→11**、`findings` **19→19**（前后实时读取） | 同上 |
| `local-prod` | **只读** PASS：三容器 `healthy`、`restarts=0`，未停止/重启/修改 | `docker inspect` |
| 未完成 | 全量 pytest（~50 min）、47A-33/34/36 未动、Phase 10.4 未开放 | 按授权边界 |
| Git | HEAD `f41e77c` 未变；`144029` 仍 `??`；**未 stage / 未 commit / 未 push**；CI 未触发 | `git status` |
| 文档 | `docs/API_BATCH7_REPAIR47A37.md` + `docs/adr-phase-47a-37-migration-idempotency.md` | — |

## REPAIR-47A-38 144031 upgrade 索引幂等（2026-12-13）**VERIFYING（PG16 待补）**

| 项 | 内容 | 证据 |
|---|---|---|
| 授权 | 本轮指令明确「不需要重复申请上述限定范围内的实施授权」 | — |
| 缺陷 | 重复执行 `upgrade()` → `OperationalError: index ix_ai_jobs_project already exists`（`create_index` 无探测） | 上轮审计 `D:/tmp_r47a37_audit.json` |
| 修复 | 新增 `_index_definition()` / `_assert_index_compatible()` / `_ensure_index()`：索引不存在才建；已存在则核验**列 + 顺序 + 唯一性**，不符抛 `RuntimeError`（不自动重建） | `144031` 1956B/54 行 → **5172B/128 行**，sha256 `5ae5ff36…`，全 LF |
| 零变更 | `revision="144031"` / `down_revision="144030"` 未变；列定义、回填 SQL 逐字保留 | AST 校验 |
| 回填语义 | 只填 `*_id IS NULL`；来源为 `input_json` 已有 `tender_id` 与 `tenders` 既有归属；不按 id 猜、不覆盖已有来源 | S38-9 / P11 |
| SQLite 验收 | **10/10 PASS**：空库全链、重复 upgrade×3、缺索引补建、列不匹配失败、唯一索引不匹配失败、部分状态补齐、重复 downgrade、索引缺失降级、往返、数据不被覆盖 | `D:/tmp_r47a3839_sqlite_results.json` |
| PG16 验收 | **UNVERIFIED**：Docker Desktop 未运行（`docker info` 无法连接、0 进程、pipe 不存在） | 本轮实测 |
| 四维状态 | 代码已实现 ✅ / 本地 SQLite 已验证 ✅ / 隔离环境（PG）未验证 ⚠️ / 生产未部署 ✅（未部署） | — |
| 引擎 | `REPAIR-47A-38` = **VERIFYING**（2026-12-13 09:30） | `engine.py mark` |

## REPAIR-47A-39 144030/144031 downgrade 幂等与安全（2026-12-13）**VERIFYING（PG16 待补）**

| 项 | 内容 | 证据 |
|---|---|---|
| 缺陷 | 144030 重复降级 `ValueError: No such constraint: uq_bid_cases_source_retro`；144031 重复降级 `no such index` | 上轮审计 |
| 修复 144030 | `_constraint_columns()` + `_assert_constraint_compatible()`：约束缺失才建/才删；已存在则核验列；`downgrade()` 按表/约束/列逐个探测，对象缺失跳过 | 1827B/49 行 → **4982B/121 行**，sha256 `6020b6b2…` |
| 修复 144031 | `downgrade()` 先探测索引（含定义核验）再删，列按存在性逐个删 | 同 47A-38 文件 |
| 异常纪律 | 无 `except Exception: pass`；不吞非预期数据库异常 | 源码复核 |
| 数据风险 | 两迁移 downgrade 均删除列，**列内数据永久丢失**；docstring 显式声明，仅隔离库/schema 验证，禁止对真实业务库降级 | 见各文件 docstring |
| SQLite 验收 | **8/8 PASS**：重复 upgrade×3、缺约束补建、约束列不匹配失败、约束缺失降级、重复 downgrade、往返、部分状态、数据不被改写 | `D:/tmp_r47a3839_sqlite_results.json` |
| PG16 验收 | **UNVERIFIED**（同上） | — |
| 四维状态 | 代码已实现 ✅ / 本地 SQLite 已验证 ✅ / 隔离环境（PG）未验证 ⚠️ / 生产未部署 ✅ | — |
| 引擎 | `REPAIR-47A-39` = **VERIFYING**（2026-12-13 09:30） | `engine.py mark` |

## 联合回归（2026-12-13）

| 项 | 结果 |
|---|---|
| 文件 | `test_alembic_migration.py`(22) + `test_repair47a35_checkpoint_persistence.py`(31) + `test_repair24a_case_link.py`(7) + `test_repair28_ai_job_project.py`(6) + `test_test_isolation.py`(9) |
| JUnit | **75 tests / 0 failures / 0 errors / 0 skipped / 572.018 s / exit 0** |
| 参数 | CI 同款：`-W error` + 三条精确 ignore（starlette / anyio 文案 / unraisable） |
| 说明 | 首次直接 `-W error` 时两处第三方弃用告警被升级为收集错误（`httpx2` 缺失、`anyio.abc.BlockingPortal`），与本次改动无关；按 CI 既有过滤参数复跑后全绿 |
| `git diff --check` | 干净（仅 CRLF 属性提示，无空白错误） |

## RELEASE_READINESS 发布基线准备（2026-12-13 · 只读盘点）**PARTIAL**

> 授权范围：只读盘点，**未构建镜像、未切换生产、未 commit/push**。
> 详细清单见 `RELEASE_ENVIRONMENT_STATUS.md` §9 / §10。

| 子项 | 状态 | 证据 |
|---|---|---|
| 8.1 工作树治理（366 项分类 + 纳入/排除清单） | **DONE** | 9 类区域统计；排除项含 44 个 `dist.bak*`（37 MB）、5 个 `backend/.tmp_*`、`.tmp/`、`test-results/`、`rc-head.tar`、根目录 20+ 一次性脚本 |
| 8.2 发布架构核查（版本/镜像/迁移/Git 来源） | **PARTIAL** | 取得 4 个一致性缺陷 C1–C4；镜像与已部署 DB 版本**未采集**（Docker 不可用） |
| 8.3 模块交付差距（复核 12-04 矩阵缺口） | **DONE** | 3 项缺口过期已修正（ResultsCenter / BidAICenter / SelectionCenter）；零取数页面 6→0、mock 页面 5→0；`BROWSER_VERIFIED` 仍 `NOT_RUN` |
| 8.4 下一项任务登记 | **DONE** | `REL-01`（干净发布候选构建）、`REL-02`（完整回归）、`REL-03`（Docker 隔离验收，dep REL-01）、`REL-04`（浏览器闭环，dep REL-03）、`REL-05`（144027 down_revision 调整，**NEEDS_APPROVAL**） |
| REL-02 执行结果 | **PARTIAL / NOT PASS** | 永远例 4773；全量推进至 76% 后终止（2 h 16 m，41F+1E，无汇总）；定向取证 32 例真实失败全属他会话 WIP（`apply_01a/01b/01c` 的 `mark_for_review(content_json=…)` 签名不匹配）；`test_alembic_migration.py` 22/22 PASS（C 盘 basetemp） |

**发布架构 4 个缺陷（未修复，仅记录）**

| # | 缺陷 | 证据 | 级别 |
|---|---|---|---|
| C1 | 版本号三处不一致 | `VERSION`=1.4.0 / HEAD overlay=1.6.3 / 工作树=1.6.3-tenantfix | 阻塞候选定版 |
| C2 | 镜像标签两套 | `bid-platform:local-prod`（PC） vs `bid-platform:rel-tenantfix`（NAS） | 阻塞镜像对齐 |
| C3 | 制品 409 修复未提交 → **2026-12-21 已解决（修复已提交 `528c5ec`～`1c702b8`，部署侧已在隔离候选容器验证真实 200，见文末「C3-ARTIFACT-ROOT-01 后续交付」与「部署侧验证」；发布判定不变）** | HEAD `BID_ARTIFACT_ROOT="/data"`，`artifact_store._path()` 拼 `tenant-N/`，修复仅在工作树 | **阻塞级**（按 HEAD 构建即全 409） |
| C4 | 排除 144026 闸门仅隐式生效 | HEAD 无两变量，但 `docker-compose.yml:26` `APP_ENV: prod` 已使 `schema_create_all_enabled`=False；`quality_remediation_enabled` 默认关闭 | **非阻塞**（初判阻塞级→经代码核验推翻，详见 RELEASE 文档 §9.2 自我更正） |

**结论**：HEAD `f41e77c` **不是可发布状态**；候选 =「HEAD + deploy 修复 + 显式迁移集」，
**迁移授权归属已全部取证（2026-12-13 09:58 更正）**：`144027`/`144028` 属 ADR-005 发布链目标（`144025 → 144027 → 144028`）；`144032` = REPAIR-47A-08（docstring 自证）；`144033` = REPAIR-47A-11。**但** ADR-005 明记 `144027.down_revision` 仍为 `144026`（待正式调整）→ 排除 144026 需先改该指针，本轮未做（修改迁移历史需单独授权）。另发现台账冲突：`TASK-REPAIR-34B`（NEEDS_APPROVAL）注明「不得建 144032 迁移」，而 144032 已归 47A-08 → 34B 若实施须另择号段。

**未完成项（阻塞）**：PG16 联合验收（47A-38/39）、`local-prod` 只读核查、已部署镜像/DB 版本采集 —— 全部等待 Docker Desktop 启动。

## RELEASE-READINESS-02 发布准入矩阵（2026-12-13）**FAIL / 候选不可发布**

矩阵本体与逐项证据见 `docs/RELEASE_ENVIRONMENT_STATUS.md` §13，下一轮目标见 §14。此处只记台账口径。

**12 项判定**：PASS 2（前端构建、安全）/ FAIL 6（审计、制品、人工审批、API、浏览器、回归）/
BLOCKED 2（镜像、数据库）/ UNVERIFIED 2（迁移、AI）/ NOT_APPLICABLE 0。

**本轮新增实测**：迁移门禁 22/22；审计家族 217 passed + 1 failed；安全家族 134/134；
人工审批契约 + 制品下载 56/56；前端 vite build EXIT=0（19.00s，js 887.11 kB）；
运行时 OpenAPI 485 paths / 559 operations / 重复方法 0。

**新增归属事实（影响三项判定）**：工作树 `routers/ai.py` 被他会话删除
`POST /reviews/{execution_id}/apply`（`git diff HEAD`：+6/−64）。该 WIP 同时导致
① 审计覆盖矩阵 `[ai.py]` 失败、② OpenAPI 缺 apply 端点、③ APPLY 链路 32 例签名不匹配。
以 `git archive HEAD` 导出快照验证同一文件 **56/56 PASS**，确认非 HEAD 缺陷。
→ 三项 FAIL **同一根因**，汇总按一处计，归 `WIP-APPLY-01`。

**未升级项**：`REPAIR-47A-38/39` 保持 VERIFYING（PG16 缺证）；迁移记 UNVERIFIED（SQLite 不证明 PG）；
AI 记 UNVERIFIED（未发起真实 provider 调用）；镜像/数据库 BLOCKED（Docker）。

## C3-ARTIFACT-ROOT-01 制品存储根修复（2026-12-13）**VERIFYING（离线 PASS / 部署待验）**

**授权**：用户指令 `C3-ARTIFACT-ROOT-01`（此前 `NEEDS_APPROVAL`）。

**实施**：部署 overlay 双根（`/data/bid-artifacts` + `/data`）；`config.Settings` 新增
`bid_data_root` 与 `_validate_storage_roots` 不变量；`template_library._root()` /
`import_intel_service.artifact_root()` 统一走 `get_settings()`；新增
`backend/tests/test_artifact_root_resolution.py`（24 例）。

**证据**：新增 24/24 PASS；历史制品 32/32 只读回读成功（1,177,578 B，零迁移）；
负向控制（HEAD 的 `/data`）`ValidationError` 失败关闭、错根读不到历史文件；正向控制通过；
制品/模板/导入 149 passed、安全+租户 157 passed、审计 217 passed（唯一失败属 `WIP-APPLY-01`）、
配置 104 passed（唯一失败为 D 盘 `/data` 盘符环境依赖，HEAD 快照同样复现）。

**边界**：未 stage/commit/push；未启动 Docker/WSL；未触碰 local-prod；未改迁移与 APPLY WIP。
制品维度在发布矩阵中 **FAIL → UNVERIFIED**（容器内真实 200 未验）。

**运维注意**：新不变量会让「`BID_ARTIFACT_ROOT=/data` 且未设 `BID_DATA_ROOT`」的旧环境启动失败，
部署前必须同步 env（这是预期的 fail closed）。

---

## C3-ARTIFACT-ROOT-01 后续交付（2026-12-21）**VERIFYING（离线 34/34 PASS · 已提交 · 部署待验）**

> 承接上节（2026-12-13）。`C3-ARTIFACT-ROOT-05-DIFF-REVIEW-02` 独立复审 `PASS` 后经用户授权提交，本次按 P0-a（O1）/ P0-b（R1）/ P0-c（文档同步）顺序完成。

**提交链（`f41e77c` → `1c702b8`，`master`）**：

| 提交 | 内容 |
|---|---|
| `528c5ec` | `fix(storage): separate artifact root from business data root (C3)`（6 文件 +503/−4，测试 26 例） |
| `b973e1a` | `LocalArtifactStore` 构造零副作用（O2），测试 31 例 |
| `b4844b3` | docstring / 测试注释同步 `BID_DATA_ROOT`（O3） |
| `a5e6294` | `/api/platform/info` 根目录改走 `get_settings()`（O1，P0-a），测试 32 例 |
| `1c702b8` | R1（P0-b）：只读旧布局核对脚本 `scripts/ops/check_c3_business_data_layout.py` + runbook `docs/C3_BUSINESS_DATA_COMPAT_RUNBOOK.md` + 2 例，测试 34 例 |

**证据**：`test_artifact_root_resolution.py` **34 passed**（worktree / `G:/` cwd / `git archive HEAD` 快照一致，G 盘未落 `G:\data`）；核心 9 文件 **155 passed**；配置 48 passed。证据目录 `C:/Users/louka/c3_review_02/`（复审）与 `C:/Users/louka/c3_follow06/`（后续）。

**边界**：本会话未 push、未构建镜像、未启动 Docker/WSL、未触碰 local-prod / 迁移 / NAS；其余会话 WIP 未提交。

**状态口径**：制品维度仍 **`UNVERIFIED`**（容器内真实 200 未验，U1）；发布矩阵计数不变。部署前必须按 runbook 用只读脚本核对旧卷布局（R1），且不得在未同步 `BID_DATA_ROOT` 的旧环境直接升级。

**遗留**：`WIP-APPLY-01` 由他会话处理；Docker 处置 / PG16 14 项 / 版本镜像口径 / 浏览器 E2E / CI 真实 runner 需单独授权。

> 注：本节所写 `HEAD`=`1c702b8` 均指 C3 代码提交链顶端；同步本节的文档提交位于其之上（仅改 `docs/`，不改代码树）。

---

## C3-ARTIFACT-ROOT-01 部署侧验证（2026-12-21 · P0-d）**制品维度 PASS（隔离候选容器限定）**

> 承接上节「状态口径：制品维度仍 `UNVERIFIED`（容器内真实 200 未验）」。经用户授权先对运行中 `local-prod` 验证，
> 再构建候选镜像在隔离栈重跑；仓库代码树未改动。

**两步结果**：

1. **运行中 `local-prod`（镜像 2026-12-02，早于 C3）**：4/4 历史制品 HTTP 200、sha 与 DB 一致、日志无 ERROR/WARNING、
   卷与 DB 只读核对未变；但镜像早于 C3 提交链（无 `_validate_storage_roots`、`_root()` 仍读 env），
   只证明环境/卷布局不再 409，**不代表 HEAD**。
2. **隔离候选容器（`bid-platform:c3-candidate-1c702b8` = `sha256:3df2cf2b…`，`FROM bid-platform:local-prod` + `COPY backend/ /app/`，
   后端来自 `git archive HEAD 53960df`）**：tenant 3 的 3/3 制品（id=2/3/4）真实 **200**，字节数 / sha256 / `X-Artifact-SHA256`
   与 DB 三向一致；`/api/platform/info`（`X-Tenant-ID: 3`）200 回显 `artifact_root=/data/bid-artifacts`、`data_root=/data`；
   双根相等反例 `ValidationError` fail closed（exit 1）；隔离容器日志 37 请求 / 0 ERROR/WARNING；`local-prod` 容器、卷、DB 零改动。
   容器内 5 个关键文件与 HEAD 逐字节一致。

**已知限制与两条非 C3 事实**：

- 全量 `docker build` 两次因 `deb.debian.org` **502 Bad Gateway** 失败（`apt-get install postgresql-client-16` 退出 100）；
  候选为**覆盖式构建**，前端 dist 与 pip 依赖继承 2026-12-02 基线镜像 → 干净重建与版本/digest 口径归「镜像」维度（仍 `BLOCKED`，`NEXT-05`）。
- HEAD 下载端点要求多租户用户显式 `tenant_id`（不带 → 403 属契约）；资源锚定回退 `TENANT_ARTIFACT_ACCESS_FIX_01` 是他会话未提交 WIP。
- local-prod DB 中 admin 对 tenant 1、2 的 `legacy_user_memberships.tenant_user_id IS NULL` → 这两租户制品在 HEAD 下 403
  （id=1 即此例，属数据绑定问题；`read_verified` 直读 36770 B 一致）。

**状态口径**：制品维度 `UNVERIFIED` → **`PASS`**（限定：隔离派生候选容器 + HEAD 后端覆盖）；矩阵计数
PASS 3 / FAIL 5 / BLOCKED 2 / UNVERIFIED 2。`local-prod` 运行镜像仍为 2026-12-02 旧镜像，C3 尚未进入任何运行容器；
发布判定仍「不满足准入」（其余 5 FAIL / 2 BLOCKED 未解）。

**证据**：`C:/Users/louka/c3_follow07/`（`P0D_STEP1_REPORT.md`、`P0D_STEP2_REPORT.md`、`p0d_result.json`、`p0d_iso_result.json`、
`iso/api_logs_full.txt`、`iso/code_equivalence.txt`、`iso/failclosed_check.txt`、`iso/final_state_check.txt`、`SHA256SUMS` 23/23 OK）。
验证后隔离容器/网络/卷与生产数据临时副本已清理，候选镜像保留。

**遗留**：干净全量镜像重建 + 版本/digest 口径；tenant 1/2 身份绑定或 `TENANT_ARTIFACT_ACCESS_FIX_01`；R1 运维核对；
PG16 14 项；浏览器 E2E；CI 真实 runner；`WIP-APPLY-01`。

> 注：本节所写 `HEAD`=`53960df` / `1c702b8`：C3 代码链顶端为 `1c702b8`，`53960df` 为其上仅改 `docs/` 的文档提交，后端代码树与 `1c702b8` 相同。

---

## 矩阵维度重判（2026-12-22）**镜像 FAIL · 数据库 PASS（只读快照）**

> 用户指令（2026-12-22）：「D 和 D 的决策你按最稳妥的来，先定」。

- 「镜像」`BLOCKED` → **`FAIL`**：Docker 阻塞解除、可从 HEAD 干净构建（`bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f…`），
  但 C1（`VERSION`=1.4.0 vs overlay `BID_BUILD_VERSION=1.6.3-tenantfix`）与 C2（`bid-platform:local-prod` vs NAS `BID_IMAGE`）未统一，
  运行镜像仍为 2026-12-02 旧镜像（`90a23129ce51…`），镜像未 push 无 registry digest → 实测缺陷，不判 PASS。
- 「数据库」`BLOCKED` → **`PASS`（限定：只读部署快照）**：`alembic_version=144025`、`public` 表 159、
  `bid_artifacts=4` / `users=4` / `session_tokens=0` / `governance_events=171`（只读查询，未写入），满足原解除条件；
  不含 PG16 迁移幂等（迁移维度仍 `UNVERIFIED`）。
- 矩阵计数：PASS 4（前端、安全、制品、数据库）/ FAIL 6（审计、人工审批、API、镜像、浏览器、回归）/ BLOCKED 0 / UNVERIFIED 2（迁移、AI）。
  发布判定仍「不满足准入」；`WIP-APPLY-01`、`NEXT-04`～`NEXT-07` 待授权项不变。

---

## C3-ARTIFACT-ROOT-01 干净全量镜像复验（2026-12-21 · P0-e）**制品 PASS 依据升级为干净镜像**

- 上节候选镜像为覆盖式（`FROM bid-platform:local-prod` + `COPY backend/ /app/`）。本轮重试全量 `Dockerfile` 构建：
  官方 `deb.debian.org` 在构建网络两次失败（连接失败 / 404）；仅将 apt 源临时替换为镜像站后**全量构建成功**（`BUILD_EXIT=0`，20m21s），
  仓库 `Dockerfile` 未改。镜像 `bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f…`（`git archive HEAD 5d6c787`，548 MB）。
- 镜像内容：5 个关键后端文件与 HEAD 逐字节一致；校验器存在、构造器零副作用、前端 `dist` 与后端依赖由该次构建产出。
- 第二套隔离栈（`127.0.0.1:18083`）：tenant 3 3/3 制品 200 + digest 一致；`platform_info` 200 双根；fail closed exit 1；
  日志 12 请求 / 0 ERROR/WARNING；`local-prod` 零改动（容器、DB 171、卷 sha 未变）。
- 口径：制品 `PASS` 依据升级为干净全量镜像；矩阵计数不变（PASS 3 / FAIL 5 / BLOCKED 2 / UNVERIFIED 2）。
  供决策：「Docker 不可用」阻塞已解除（已采集 `alembic_version=144025`、已隔离构建取 image ID），但 C1/C2 版本 / tag 未统一；
  是否改判镜像 / 数据库维度待用户确认。
- 证据：`C:/Users/louka/c3_follow08/`（`P0E_CLEAN_BUILD_REPORT.md`、`p0d_clean_result.json`、`iso/*`、`SHA256SUMS` 21/21 OK）；
  隔离资源与临时敏感文件已清理，两张镜像保留。

---

## NEXT-05 版本 / 镜像口径统一（2026-12-23）**构建侧落地 · 镜像仍 FAIL**

- **决定（单一来源分层）**：`VERSION`=1.4.0 为已封印产品基线（不得判定部署版本）；
  部署候选版本唯一来源 `BID_BUILD_VERSION`（`1.6.3-tenantfix`）；镜像身份由 OCI labels
  `version` / `revision`（实际构建源 commit 全 40 位）/ `created` 承载；实例以 env 为准
  （镜像内无 `/app/VERSION`，`platform_info` 回落 env）；DB 版本取 `alembic_version=144025`。
  canonical tag `bid-platform:rel-<BID_BUILD_VERSION>-<short7>`；环境别名（`local-prod` / NAS `BID_IMAGE`）仅为指针，
  部署时必须指向同一 image ID。
- **提交 `1a33621`**：`Dockerfile` 增加 3 个 `ARG` + 4 条 OCI `LABEL`；`docker-build.yml` 注入 build-args；
  新增 `backend/tests/test_image_provenance_contract.py`（4 例）。
- **验证**：定向测试 14 passed（退出码 0）；`git archive 1a33621` 干净构建
  `bid-platform:rel-1.6.3-tenantfix-1a33621` = `sha256:23d9976bea32…`（标签与 build-args 一致，7/7 关键文件逐字节一致）；
  带 env 探测 `1.6.3-tenantfix` / `1a33621a3481`，无 env 报 `unknown`；`local-prod` 只读核对未变（image `90a23129…`、DB `144025`）。
- **矩阵**：计数不变 PASS 4 / FAIL 6 / BLOCKED 0 / UNVERIFIED 2；镜像仍 `FAIL`（运行镜像旧、未 push 无 digest、
  overlay 仍写基线 commit `6cd2756`）。C1/C2 规则与构建侧已落地，转 PASS 需授权 push + 部署替换 + digest 证据。
- **未做**：未 push / 未部署 / 未重启 / 未改 `deploy/` 他会话 WIP / 未触碰业务库与卷。
- **证据**：`C:/Users/louka/c3_follow09/next05/`（`NEXT05_PROVENANCE_REPORT.md`、`iso/*`、`SHA256SUMS`）。

---

## NEXT-04 PG16 14 项验收（2026-12-23）**14/14 PASS · 迁移维度 PASS**

- 环境：隔离 `postgres:16` 容器 `r47a3839-pg`（PostgreSQL 16.15，`127.0.0.1:55447`），新建库 `bid_r47test`；
  `public` = `local-prod` 只读 `pg_dump` 恢复副本（159 表 / `alembic=144025`）；独立 schema `r47a3839_pg`
  用 `alembic upgrade 144029`（`search_path` 隔离，156.3s，162 表）准备基线。
- 结果：**14/14 PASS**（`PG14_EXIT=0`）——144030/144031 首次/重复 upgrade、缺约束/缺索引补齐、
  索引列不匹配/唯一索引不匹配/约束列不匹配失败关闭（且不误删列）、回填语义（不猜归属、不覆盖已有值）、
  144030/144031 重复 downgrade 与部分状态降级、downgrade 结构不匹配失败关闭。
- `public` 零污染：表 159→159、表名→OID 一致、revision 144025→144025、关键计数一致。
- `local-prod` 只读未变（image `90a23129ce51…`、restarts=0、DB 计数同前）；已删除隔离容器与转储，无残留。
- 矩阵：迁移 `UNVERIFIED`→**`PASS`**；计数 **PASS 5 / FAIL 6 / BLOCKED 0 / UNVERIFIED 1（AI）**；
  发布判定仍「不满足准入」。`REPAIR-47A-38/39` → **`COMPLETED`**。
- 限定：被测为工作树候选迁移集（`144027`～`144034` 仍未跟踪未提交）；非 local-prod 真实迁移；不含 144032～144034 PG16 专项。
- 证据：`C:/Users/louka/c3_follow10/next04/`（`NEXT04_PG16_ACCEPTANCE_REPORT.md`、`pg_acceptance_14.py`、
  `iso/pg14_results.json`、`iso/pg14_run.log`、`iso/stack_identity.txt`、`iso/cleanup.txt`、`SHA256SUMS`）。

---

## NEXT-06 关键路径浏览器 E2E（2026-12-23）**40/40 PASS · 浏览器维度 PASS（限定）**

- 环境：干净 HEAD 导出 `83e7e66`（不含工作树 WIP）；导出目录内 `npm run build`（EXIT=0，2.24s）；
  Node v22.23.4 + Playwright 1.63.0 + Chromium；每 spec 独立 uvicorn + 独立临时 SQLite + 真实 Alembic（并发 4）；
  `E2E_WORKERS=1 E2E_TRACE=on E2E_VIDEO=on E2E_RETRIES=0`，不注入真实 AI 密钥。
- 结果：12 个关键路径 spec（auth/rbac/projects/tenders/closedloop/results-closed-loop/retrospective/
  delivery-package/phase36-bid-assembly/clarification-letter/governance/phase35-selection）共 **40 用例 40 passed**
  （4.3m，`E2E_KEY_RC=0`，0 failed / 0 skipped / 0 flaky）；预跑 auth+projects 8 passed（1.2m）。
- 证据：40 webm + 40 png + 80 trace（4968 文件 / 196 MB）保留在 `C:/Users/louka/c3_follow11/e2e/head/artifacts/test-results-key/`；
  `artifacts_manifest.tsv`、`head/key_e2e.log`、`NEXT06_BROWSER_E2E_REPORT.md`、`SHA256SUMS`。
- 矩阵：浏览器 `FAIL`→**`PASS`（关键路径限定）**；计数 **PASS 6 / FAIL 5 / BLOCKED 0 / UNVERIFIED 1（AI）**；
  发布判定仍「不满足准入」。全量 38 spec 以 CI browser-e2e 为最终门禁（NEXT-07）。
- 未修改仓库文件（staged=0、porcelain=364）；未触碰 local-prod；未 push。

---

## 真实 CI 首跑 + biddoc 示例解析修复（2026-12-23）**FULL CI 6/6 全绿 · 矩阵 PASS 10 / FAIL 1 / UNVERIFIED 1**

- 授权：用户「先 push 到 origin/master，触发真实 CI」；已 push `dada661..0ef6d8c` 与修复提交 `a0a0d8f`，remote master = `a0a0d8f`。
  （git 网络：仓库配置 `http.proxy=127.0.0.1:7892` 无监听，命令级改用本机 `127.0.0.1:7897`。）
- 首轮 CI（run `51260581237`，`0ef6d8c`）：`browser-e2e` 失败 1 例 —— `biddoc-score-closed-loop.spec.ts` 步骤 1，
  根因 `42e3d31` 使示例请求（仅 filename）落入 `_unparsed_analysis`；本地干净 HEAD 确定性复现。
- 修复 `a0a0d8f`：`backend/routers/biddoc.py` 增加 `is_sample_request`（仅无 file/text 的示例请求装载 `SAMPLE_DOC` 并跳过 LLM）；
  新增 `backend/tests/test_biddoc_example_parse.py`（3 例）。本地定向 pytest 12 passed（`-W error`）；biddoc E2E 4/4 passed。
- FULL gate run `51265745033`（`a0a0d8f`）**success**：`test` Full 4071 passed/1 skipped（799.51s）、Strict 4071 passed/1 skipped（789.50s）、
  `browser-e2e` **103 passed（2.9m）**、`frontend-test` tsc+vitest **39 files/455 passed**+build 372ms、
  `test-postgres` PG-SMOKE ALL PASSED（159 表零漂移）、`docs-gate` success；
  `docker-build`（`51264011102`）与 `security-scan`（`51264010902`）success。push run `51264010959` 分类 FAST 被 FULL dispatch 按并发策略取代。
- 矩阵重判（冻结候选 `a0a0d8f`）：审计、人工审批、API、回归 → PASS；浏览器 → PASS（全量 CI）；镜像仍 FAIL；AI 仍 UNVERIFIED。
  计数 **PASS 10 / FAIL 1 / BLOCKED 0 / UNVERIFIED 1**；发布判定仍「不满足准入」。
- 证据：`C:/Users/louka/c3_follow12/ci/`（`PUSH_CI_REPORT.md`、`full_ci_run.log`、`run_51265745033.json`、
  `run_51260581237.json`、`browser_e2e_job_raw.log`、`SHA256SUMS`）；未改 local-prod/业务库；工作树 WIP 未提交。
- 发布链接：
  - FULL CI: https://github.com/allenspatrickjjj-svg/bid-platform/actions/runs/51265745033
  - 首轮 CI: https://github.com/allenspatrickjjj-svg/bid-platform/actions/runs/51260581237
- 远端同步：记录本文档的 docs-only 提交 `ec266ac` 已 push（代码树同 `a0a0d8f`）；其 CI `51270980223` docs-gate success
  （测试类按分类 skipped），`docker-build` `51270980273` success；最终 remote master = `ec266ac`。

---

## 镜像候选构建与 registry 推送阻塞（2026-12-23）**候选镜像已重建 · GHCR 权限不足**

- 从 HEAD `fb3e8fb` 重建带 OCI 标签候选镜像 `bid-platform:rel-1.6.3-tenantfix-fb3e8fb` =
  `sha256:2284fcff055188e245dee077415bb4ea98faae712d368c1cde311a0e656fabec`
  （labels version=1.6.3-tenantfix / revision=fb3e8fb…；biddoc/测试/存储/平台信息关键文件与 HEAD 一致；探测 version/commit 正确）。
- GHCR push：`docker login ghcr.io` 成功，但 push 返回 `permission_denied`（gh token 无 `write:packages`）；
  未取得 registry digest；已 logout 清理凭据。解除需提供带 `write:packages` 的 PAT 或授权 CI 发布 workflow。
- `local-prod` 仍 running/healthy、旧镜像 `90a23129…`、restarts=0；未触碰、未部署、未改 `deploy/` 他会话 WIP。
- 矩阵不变：PASS 10 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 1（AI）。证据：`C:/Users/louka/c3_follow13/next07/`。

---

## CI 发布镜像 workflow + GHCR digest（2026-12-23）**digest 已取得 · 镜像仍待部署**

- 新增 `.github/workflows/publish-image.yml`（手动 dispatch；`GITHUB_TOKEN`；job 级 `packages: write`，顶层 `contents: read`；tag `rel-<version>-<short7>`；输出 digest）。
- 首跑 `62b6e5d` 成功（`sha256:06ff7574…`），但同提交 `ci-security.test.js` 守卫禁止非 release 写权限 → 修复 `be16224`：
  workflow 权限下移到 job 级；守卫测试为手动发布 workflow 增加受约束例外（仅 workflow_dispatch、唯一写权限 packages: write）；本地 vitest **6 passed**。
- 最终发布：`ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-be16224` = **`sha256:6121de85d25d2506b62bf6df4cb2234ddf5e56810bacc93a2e6abc769c1b7c9d`**
  （publish run `51290666607`；imagetools 实查 digest + labels version/revision=be16224/created=2026-12-23T08:49:45Z）。
- 最终 commit CI run `51290633226` success：test 4071 passed/1 skipped（Full+Strict）、frontend 39 files/456 passed、browser-e2e 103 passed（3.8m）、
  test-postgres PG-SMOKE ALL PASSED、docs-gate；docker-build `51290633098`/security-scan `51290633186` success。
- 镜像维度仍 FAIL：只剩部署替换（运行 `local-prod` 旧镜像 `90a23129…`、overlay 未更新）未授权/未做；矩阵不变 PASS 10 / FAIL 1 / BLOCKED 0 / UNVERIFIED 1。
- 证据：`C:/Users/louka/c3_follow14/publish/`（`PUBLISH_REPORT.md`、`publish_*.log`、`imagetools_final.json`、`final_ci_run.log`、`SHA256SUMS`）。

---

## AI 维度复验（2026-12-23）**真实 provider 调用成功 · 审计落库通过 · AI → PASS**

- 用户指令「部署替换那步先跳过，AI 维度再验证一次」；隔离临时 SQLite + 干净 HEAD 后端，经真实 HTTP 端点 `POST /api/ai/rewrite`
  发起 1 次真实 provider 调用：`starsea/deepseek-v4.1-flash` 上游 200（16.07s）→ 业务 200、`engine=llm`、`review_state=WAITING_HUMAN`
  （`execution_id=req_089453c207ce4316b6763c5aa8ea8528`）。
- 审计落库核对：`ai_executions` 1（WAITING_HUMAN）、`ai_execution_events` 2（EXECUTION_CREATED + HUMAN_REVIEW_REQUIRED，含 integrity_hash）、
  `ai_execution_reviews` 1（pending/未应用）、`/api/ai/audit/{id}` 200 total=2、`/api/ai/reviews/{id}` 200；无 API Key 泄露（结果与 DB 均 False）。
- 环境注：本机代理 53763 对 httpx 502（AI_TRANSPORT_ERROR），切 7897 后成功；首次失败亦验证失败审计落库。
- 观察：`ai_executions.provider_id/model_id` 记为 legacy 默认 `deepseek/deepseek-chat`（与平台实际路由 starsea 不一致），
  token/duration 在 WAITING_HUMAN 阶段为 0；记录备查，未改代码。
- 矩阵：AI `UNVERIFIED`→**PASS**（隔离临时库限定）；计数 **PASS 11 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 0**；
  发布判定仍「不满足准入」（镜像部署替换按用户指示跳过）。
- 未触碰 local-prod/业务库/工作树 WIP；证据：`C:/Users/louka/c3_follow15/ai_verify/`（`AI_VERIFY_REPORT.md`、`ai_live_result.json`、`run.log`、`SHA256SUMS`）。

---

## 发布镜像 digest 实拉与隔离运行验收（2026-12-23）

- 按 digest 实拉 GHCR：`ghcr.io/allenspatrickjjj-svg/bid-platform@sha256:6121de85d25d2506b62bf6df4cb2234ddf5e56810bacc93a2e6abc769c1b7c9d` 成功（`PULL_RC=0`，1m1s）。
- 拉取后 labels 实查 version=1.6.3-tenantfix / revision=be16224…；隔离容器 `c3-final-smoke`（临时 SQLite，`127.0.0.1:18085`）healthy、
  `/api/ready` 200、`_version()=1.6.3-tenantfix` / `_commit()=be162246a3ae`；启动迁移执行至 `144026`；已清理容器并 logout ghcr。
- `local-prod` 未触碰（healthy、旧镜像 90a23129…、restarts=0）；未部署。
- 镜像维度仍 FAIL（唯一缺口=部署替换跳过）；矩阵 PASS 11 / FAIL 1 / BLOCKED 0 / UNVERIFIED 0。
- 证据：`C:/Users/louka/c3_follow16/final_image/`（`FINAL_IMAGE_SMOKE_REPORT.md`、`pull.log`、`container.log`、`iso_state.txt`、`SHA256SUMS`）。

---

## 部署替换尝试与回滚（2026-12-23）**验收失败已回滚 · 镜像仍 FAIL**

- 尝试 `local-prod` 切 GHCR 候选镜像 `sha256:6121de85…`（be16224）：启动 healthy/ready 200/版本探测一致，
  但 DB `public_tables` 159→160，新增 0 行 **`remediation_tasks`**（排除 144026 红线被触发）。
- 根因：`BID_RELEASE_MODE`/`BID_FEATURE_QUALITY_REMEDIATION` 守护仅在未提交工作树 WIP（config/database/main/models），
  候选镜像 HEAD `init_db` 在 `BID_AUTO_MIGRATE=0` 时无条件 `create_all` 建出 `remediation_tasks`。
- 回滚：`local-prod` 回旧镜像 `90a23129…` healthy；删除空表 → 159 表 / alembic 144025 / artifacts=4 users=4 sessions=0 governance=171、
  序列 156 一致、appdata 23 文件 sha 不变；overlay 还原（6cd2756）；临时 tag 与备份 dump 已清理；旧 API 日志 0 ERROR/Traceback。
- 仓库未提交；镜像维度 FAIL 阻塞更新为「release guard WIP 未提交 / 需重建候选镜像后再部署」；矩阵 PASS 11 / FAIL 1 / UNVERIFIED 0。
- 证据：`C:/Users/louka/c3_follow17/deploy/`（`DEPLOY_ROLLBACK_REPORT.md`、`compose_up.log`、`rollback_up.log`、`drop_remediation.log`、`final_state.txt`、`SHA256SUMS`）。

---

## release-mode 防护逻辑提交（2026-12-23）**9a3d35a · FULL CI 6/6 success**

- 按用户指令精确暂存提交 5 文件（+305/−6）：`config` 发布模式设置/属性；`database.init_db` 发布模式禁止 `create_all`；
  `quality_governance_api` 功能闸门 503 + 存储错误 503 脱敏；`test_m1c_release_guard.py`（9 例）；`compose.release.yml`
  发布开关（`BID_RELEASE_MODE=1` / `BID_FEATURE_QUALITY_REMEDIATION=0` / `1.6.3-tenantfix`）。
  未夹带同文件其它 WIP（连接池参数、REPAIR-47A-17 其它改动及未跟踪 router_errors）。
- 暂存索引干净导出测试：test_m1c_release_guard + quality_governance_01 + quality_analysis_01 **33 passed**（`-W error`，35.94s）。
- 真实 CI run `51333272461`：attempt1 的 `test` 因慢 runner 在 Strict 61% 撞 30min 超时取消；rerun **success 6/6**：
  Full **4080 passed/1 skipped（814.38s）**、Strict **4080 passed/1 skipped（801.89s）**、browser-e2e 103 passed、
  frontend 456 passed、PG-SMOKE ALL PASSED、docs-gate；docker-build `51333272204` / security-scan `51333272257` success。
- 镜像维度仍 FAIL：候选镜像 `be16224` 不含此防护 → 需重建并发布 `9a3d35a` 镜像、隔离验证 159 表保持后再部署；
  local-prod 仍旧镜像 `90a23129…` healthy、DB 159/144025。
- 证据：`C:/Users/louka/c3_follow18/release_guard/`（`clean_extract_pytest.log`、`test_job.log`、`ci_attempt2_run.log`、`SHA256SUMS`）。

---

## 防护镜像发布 + local-prod 部署成功（2026-12-24）**镜像 PASS · 矩阵 12/12 PASS**

- 发布 `d6fad86` 镜像：`ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-d6fad86` = `sha256:57cae7ed…`
  （publish run `51361995035` success）；镜像内 guard 代码已核（config_release=2 / database_guard=1 / router_gate=2）。
- 隔离库副本验证（PG16 clone + overlay 等价 env）：healthy、`/api/ready` 200、DB 159 表 / 144025 / `remediation_tasks` 不建。
- 部署 `local-prod`：overlay `BID_BUILD_COMMIT=d6fad86`；API healthy（`23:35:59Z`）、探测 `1.6.3-tenantfix / d6fad86`、`/api/ready` 与 `/` 200；
  DB 159/144025/remediation=false/计数不变；appdata 23 文件 sha 不变；日志 0 ERROR；临时回滚 tag/备份 dump 已清理。
- 矩阵：**PASS 12 / FAIL 0 / BLOCKED 0 / UNVERIFIED 0**；发布判定更新为「满足发布候选准入（local-prod 18080 已部署候选镜像）」（限定见 §31.3）。
- 证据：`C:/Users/louka/c3_follow19/deploy2/`（`publish_run.log`、`imagetools_inspect.json`、`pull.log`、`iso_validation.txt`、`postdeploy2.txt`、`final_state.txt`、`SHA256SUMS`）。

---

## REPAIR-47A-33 审计事务原子化（2026-12-24）**COMPLETED（C 类 10 处）**

- 提交 `dfef48a`（3 files +388/−40）+ 测试隔离变量修复 `ad13a90`：
  - `routers/crud.py`：`_audit_write(commit=...)`；create/update/delete/upsert_cost/upsert_result/import_products/
    apply_analysis/batch_add_tasks 改 `flush → audit(commit=False) → 单次 commit`；`import_products`/`batch_add_tasks`
    补齐 `session_tenant` 依赖与项目租户过滤（原审计行引用未定义变量）；
  - `routers/proposal_generation.py`：`_audit_route(commit=...)`；generate_outlines/save_outline 审计与业务同事务提交
    （仅 3 hunk 入提交，同文件他会话 REPAIR-47A-13/17 WIP 保留工作树）；
  - 新增 `backend/tests/test_repair47a33_audit_atomicity.py`（9 例成功提交 + 审计注入失败回滚）。
- 验证：新测试 9 passed；test_phase32_canonical + test_phase33_cutover + test_phase40_governance +
  test_proposal_generation_api + test_outline_llm_regression 共 72 passed（`-W error`）。
- 真实 CI（`ad13a90`，FAST gate run `51486554261`）：**success** —— Full `4089 passed / 1 skipped`（778.86s），
  Strict `-W error` `4089 passed / 1 skipped`（798.07s），docs-gate success。
  前置提交 `dfef48a` 的 CI 失败 1 例（`test_test_isolation` 静态守卫：新测试局部引擎变量名须 `tmp_engine`）→ 已在 `ad13a90` 修复。
- 边界：`apply_analysis` canonical 分支内部服务仍各自 commit（服务层改造另议）；未另测 PG 并发/行锁。
- 文档：`docs/API_BATCH7_REPAIR47A33.md`；引擎 `REPAIR-47A-33` → COMPLETED。
- 证据：`C:/Users/louka/c3_follow20/repair47a33/`（`REPAIR47A33_REPORT.md`、`new_test2.log`、`affected_tests.log`、`ci2_run.log`、`SHA256SUMS`）。

---

## REPAIR-47A-34 路由审计助手与嵌套提交架构审计（2026-12-24）**AUDIT DONE + F-5 修复**

- 只读 AST 全量审计（41 路由文件 / 32 审计助手 / 197 调用点）：post-commit 30 处（与 47A-23 台账一致）、
  audit-before-commit 28 处、无本地 commit 118 处；29/32 助手未转发 `commit`（默认自提交），`import_intel`/`scoring_workbench`
  两助手保留 except 但记 ERROR 日志。
- **F-5 修复**：`ExternalAgentGateway.import_result_as_draft(..., commit: bool = True)` 增加可选 commit；
  `proposal_generation_orchestrator.advance_section_external` 传 `commit=False`，由编排器在 `st` 状态推进 + `_write_audit`
  后单次 `db.commit()`（消除网关内部 commit 将事务切两段）；Gate B 失效复位 commit（随后 409）保留。
  新增 `test_repair47a34_nested_commit_guard.py`（2 例）；proposal/gateway 相关测试 56 passed。
- 分类结论（ADR 口径）：canonical/pricing/selection（服务层 commit）→ 47A-24/26 NEEDS_APPROVAL；
  v11 → 47A-26；biddoc/agent_confirmation/external_dispatch → 47A-25（outbox/补偿）；commercial/sourcing（A 可纯位移）与
  auth 4 处 post-commit（路由直写）待 D3/安全评审；无业务服务 commit 的路由为单事务隐式提交（建议后续统一 commit=False）。
- 文档：`docs/API_BATCH7_REPAIR47A34.md`（逐路由 41 行审计表 + 分类）；台账：30 处 post-commit = `ALLOWED_POST_COMMIT_AUDIT`。
- 边界：工作树 `audit_guard.py` / `test_repair47a31_...` / `test_repair47a23_...` 为前序会话未跟踪文件，R6 台账未同步 47A-33 修复，未纳入本次提交。
- 真实 CI（`148ce00`，FULL gate run `51553551228`）：attempt1/2 的 `test` 撞 30min job 超时（慢 runner，非用例失败），
  attempt3 **success 6/6**：Full 4091 passed/1 skipped（811.35s）、Strict 4091 passed/1 skipped（800.86s）、
  browser-e2e 103 passed、frontend 456 passed、PG-SMOKE ALL PASSED、docs-gate。
- 证据：`C:/Users/louka/c3_follow21/repair47a34/`（`route_audit_inventory.json`、`table.md`、`audit_routes.py`、
  `tests_orch.log`、`tests_boundary.log`、`ci_run.log`、`SHA256SUMS`）。

---

## REPAIR-47A-36 Agent 治理生产路径审计写入点（2026-12-24）**COMPLETED**

- `agent_governance/agent_governance.py`：`_log_state_transition` / `_log_policy_change` 由 `pass` 改为
  `AgentAuditCenter.record_event` 落库（`AGENT_STATE_CHANGE` / `POLICY_UPDATED`）；`update_policy` 改为改写前快照
  previous（原代码传的是改写后对象）；details 仅 JSON-safe 值。
- `agent_governance/policy_engine.py`：`log_validation_result` 由 `pass` 改为落库
  `POLICY_VALIDATION_PASSED`/`FAILED`；`validate_pre_execution` 成功与失败（`PolicyViolation`/`PermissionError`）均记审计，失败不吞。
- 新增 `backend/tests/test_repair47a36_agent_audit_writes.py`（4 例：状态/policy/validation 事件落库、previous 快照、存储失败不吞且无残留）；
  `agent_governance/__tests__` 36 passed + 新测试 4 passed（`-W error`）。
- 边界：manager 写方法当前无生产路由调用方；task 级生命周期仍由执行域审计表负责；get_policy 仍为模拟默认策略；
  未新建表/迁移；未在 PG 另测。
- 文档：`docs/API_BATCH7_REPAIR47A36.md`；引擎 `REPAIR-47A-36` → COMPLETED。
- 前置依赖：`audit_center.py` 持久化（47A-32 WIP）单独提交 `b300035`；CI `51573111925`（`b300035`）success，
  Full / Strict 均 **4095 passed, 1 skipped**（FAST 分类，browser-e2e/test-postgres/frontend-test skipped）。

---

## REPAIR-47A-23..30 历史产物入库（2026-12-24）

- 背景：队列 `REPAIR-47A-24`～`30` 中 24/25/26 = `NEEDS_APPROVAL`、27 = `COMPLETED` 均无仓库产物；
  28/29/30 的源码/测试/文档此前只存在于共享工作树（未跟踪/未提交），本轮按任务拆分单独提交。
- 提交（master）：
  - `7142431` 47A-28：`backend/tests/audit_guard.py`、`tests/test_repair47a28_audit_guard_scope.py`、`docs/API_BATCH7_REPAIR47A28.md`
  - `7cc8024` 47A-29：`backend/knowledge_traceability.py`（5 处 `flush()` → `record_audit(..., commit=False)` → 单次 `db.commit()`）、测试、文档
  - `5ed49d8` 47A-30：`backend/routers/projects.py` 仅 47A-30B 的 4 个 hunk（部分暂存，排除同文件 `project_dashboard` V2/REPAIR-25 他会话 WIP）+ 测试 + 文档
  - 前置依赖 `2f0b5f5` + `d473a2f`：47A-23 测试与 `routers/inquiries.py` / `logistics.py` / `milestones.py` 仅 47A-23 hunk
    （排除 `BP-SEC-POLICY-12` hunk）——47A-28 测试交叉引用 47A-23 扫描器，否则干净树失败。
- 干净 HEAD 导出树验证：47A-23/28/29/30 + `test_test_isolation` **106 passed**（`-W error` + CI 三忽略）。
- 真实 CI run `51579916409`（`d473a2f`，FAST 分类，browser-e2e/test-postgres/frontend-test skipped）：
  - `docs-gate` success；
  - attempt1 `test` 的 Strict 撞 30 分钟 job 超时被 cancel（Full 4192 passed / 1 skipped，1132.36s，慢 runner）；
  - attempt2（`gh run rerun --failed`）**success**：Full **4192 passed / 1 skipped（712.41s）**、
    Strict `-W error` **4192 passed / 1 skipped（753.57s）**、Compile 通过。
- 未纳入：工作树中 47A-31/32/35 相关测试与 `execution_runtime/checkpoint.py`、`models.py`（`ExecutionCheckpointRow`）、
  迁移 `144027`～`144034` 仍为未提交 WIP（相互依赖链未拆），47A-21/22 测试亦依赖未提交源码 WIP。

---

## REPAIR-47A-31/32/35 依赖链拆分入库（2026-12-24）

- 提交 `1f85b8c`（11 files，+2811/−109）：从共享工作树拆出 47A-31/32/35 最小闭环依赖链，精确暂存（blob 级），
  不夹带他会话 WIP：
  - `backend/models.py`：仅追加 `ExecutionCheckpointRow` 块；
  - `backend/execution_runtime/checkpoint.py`：47A-32 `CHECKPOINT_SAVED` 审计落 `ai_execution_events` +
    47A-35 save/load/list/delete 真实 DB 持久化（同事务）；
  - `backend/alembic/versions/144034_execution_checkpoints.py`：**入库时临时 re-parent 到已跟踪 head `144026`**
    （`down_revision='144026'`，docstring `Revises: 144026`）——`144027`~`144033` 仍未提交 WIP，指向 `144033`
    会让干净树 `alembic upgrade head` 报 `Can't locate revision identified by '144033'`（已复现）；
  - 测试：`test_repair47a31_audit_coverage_matrix.py`（同步 47A-33 已修站点：删 R6_LEDGER 10 条 C 类、
    `test_crud_and_proposal_are_marked_c` → `test_no_unfixed_c_entries_remain`）、
    `test_repair47a32_audit_persistence.py`、`test_repair47a35_checkpoint_persistence.py`（基准 144033→144026）、
    `test_execution_runtime.py`（真实 SQLite 夹具）、`test_alembic_migration.py`（`EXPECTED_HEAD_TABLES` 159→160）；
  - 文档：`docs/API_BATCH7_REPAIR47A31/32/35.md` 各附「入库说明」。
- 干净 HEAD 导出树 `clean7`：上述 5 套 + `test_test_isolation` **134 passed，rc=0**（`-W error` + CI 三忽略）。
- 真实 CI run `51598915852`（`1f85b8c`，FULL gate）：
  - `classify` / `docs-gate` / `test-postgres`（PG-SMOKE）/ `frontend-test`（456 passed）/ `browser-e2e`（103 passed）均 success；
  - `test` job attempt1/2/3 均在 **Strict 阶段撞 30 分钟 job 超时被 cancel**（非用例失败；三次 Full 分别
    4278 passed/1 skipped，983.89s / 919.33s / 1144.18s）；
  - attempt4（`gh run rerun --failed`）**success**：Full **4278 passed / 1 skipped（773.28s）**、
    Strict `-W error` **4278 passed / 1 skipped（762.49s）**、Compile 通过。
- 后续待办：`144027`~`144033` 入库后，把 `144034.down_revision` 改回 `144033`、`test_repair47a35` 基准改回
  `144033`、`test_alembic_migration.py::EXPECTED_HEAD_TABLES` 同步为 162。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean7_tests.log`、`ci_1f85b8c_attempt1..4.log`、
  `chain_1f85b8c/`、`state_1f85b8c.txt`、`SHA256SUMS_chain`）。

---

## 144027 唯一索引配套修复：空白项目编号规范化（2026-12-25，commit 3f9ec2c）

- 背景：`578d7ed` 入库 144027~144034 后 CI `51697100231` 的 `browser-e2e` 连续两次 102 passed / 1 failed
  （`clarification-letter.spec.ts:117`「无 agent.review」用例：页面项目下拉找不到新建项目）。
  根因（干净树复现）：144027 新增 `uq_biz_projects_tenant_code (tenant_id, code)`，而
  `enterprise.create_biz_project` 把未填编号存为空串 `""`，同租户第二个未编号项目触发
  `IntegrityError`（HEAD 未捕获 → 500），项目未建成。违背迁移契约「空白编号必须规范化成 NULL」。
- 修复 `3f9ec2c`（3 files）：
  - `backend/enterprise.py`：`create_biz_project` 归一化 `code = (code or "").strip() or None`，并补
    `IntegrityError → DuplicateProjectCode`（来自共享 WIP）；
  - `backend/routers/bidops.py`：`_err` 将 `DuplicateProjectCode` 映射 **409 + `X-Error-Code: DUPLICATE_PROJECT_CODE`**
    （仅取该 hunk，不含同文件 `safe_errors/internal_error` 他会话 WIP）；
  - 新增 `backend/tests/test_repair32_project_concurrency.py`（并发/跨租户/空白规范化回归，含
    `test_blank_code_normalized_to_null`）。
- 干净树 clean10 验证：repair32 + test_bidops + test_enterprise + test_alembic_migration + 47A-35 +
  test_test_isolation **rc=0（101 passed）**。
- 真实 CI：
  - push run `51705767564`（FAST）：Full **4282 passed/1 skipped（930.27s）**，Strict 撞 30min job 超时 cancelled
    （非用例失败；FAST 不跑 browser-e2e）；
  - FULL gate run `51709828412`（`3f9ec2c`，`gh workflow run ci.yml -f gate=FULL`）**success 6/6**：
    `test` Full **4282 passed/1 skipped（656.33s）** + Strict `-W error` **4282 passed/1 skipped（642.98s）** + Compile；
    `browser-e2e` **103 passed（4.3m）**（修复生效）；`frontend-test` 39 files/456 passed；
    `test-postgres` PG-SMOKE ALL PASSED（**162 表**，PG 与 ORM metadata 零漂移 + downgrade/re-upgrade）；
    `docs-gate` success。
- 待授权建议：`test` job `timeout-minutes` 30 在 4282 例 + 慢 runner 下已多次于 Strict 阶段被砍
  （Full 14~19min + Strict 13~14min）；建议 30→45，未改 `ci.yml`。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean10_tests.log`、`ci_full_3f9ec2c.log`、
  `ci_watch_full_3f9ec2c.log`、`fix_blank_code/`）。

---

## 复盘/飞轮模块依赖链入库（2026-12-25，commit cdd21a2）

- 提交 `cdd21a2`（12 files +1816/−2）：`backend/retrospective_service.py`（状态机 + 知识回流幂等）、
  `backend/routers/retrospective.py`（11 端点）、`main.py`（仅挂载 retrospective 路由的 hunk）、
  `flywheel.py`（回流幂等键）、`routers/flywheel.py`（`_member_tenant` fail-closed + `DuplicateKnowledgeBaseError→409`；
  同文件另含 47A-12 RBAC 403 映射）、`rag.py`（知识库编码唯一性收敛租户内）、
  `bid_knowledge_service.py`（仅 FailureCase `project_name` 1 hunk）；新增测试
  `test_repair24_retrospective.py` / `test_repair24a_case_link.py` / `test_repair47a08_flywheel_tenant.py` /
  `test_repair21_flywheel_deposit.py`；`docs/API_BATCH7_REPAIR47A08.md` 附入库说明。
- 干净树 clean12 验证：4 套新测试 rc=0（32 passed）；关联既有套件（flywheel / phase28 / w2 knowledge 7 文件 +
  test_test_isolation）rc=0（53 passed）。
- 真实 CI run `51720404478`（`cdd21a2`，FAST）：**success**；Full **4305 passed / 1 skipped（811.46s）**、
  Strict `-W error` **4305 passed / 1 skipped（808.06s）**、Compile 通过；docs-gate success；
  frontend-test / test-postgres / browser-e2e 因 FAST skipped（前端未改）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean12_tests*.log`、`ci_cdd21a2.log`、`ci_watch_cdd21a2.log`）。

---

## 2026-12-25 收口：统一项目上下文 / CI 超时上调 / C-5.15 预算策略 / REL-02 关闭

- **统一项目上下文（`8807993`）**：新增 `backend/routers/project_context.py`（`GET /api/projects/{id}/context`）+
  `tests/test_project_context_01.py`；`main.py` 仅登记 import 与 PROTECTED（blob 精确暂存）。本地 clean13 **22 passed**。
  （push CI `51734199342` 两次因 30min job 超时取消，见下。）
- **CI `test` job 超时 30→45（`5665adb`）**：用户授权后上调（`.github/workflows/ci.yml`，注释附实测：4318 例慢 runner
  Full 930~1185s + Strict 13~14m ≈34m；run 51697100231 / 51705767564 / 51734199342 均 Full 全绿后在 Strict 被 cancel）。
  FULL gate `51784718254`（`5665adb`）：**test / browser-e2e / test-postgres / docs-gate success**；frontend-test 1 例失败
  —— `frontend/tests/ci-security.test.js` 旧断言 `timeout-minutes ≤ 30`。
  → 修复 `810002e`：守卫按 job 解析超时，仅允许登记的逐 job 例外 `ci.yml:test -> 45`，其余仍 ≤30；本地 vitest 6 passed。
- **C-5.15 本地请求预算策略（`b6e5ce6`）**：新增 `backend/ai/budget_policy.py` + `tests/test_ai_output_budget_policy.py`
  （干净树 clean14 含 `test_test_isolation` **20 passed**）；`ai/service.py`、`llm.py` 接线归后续 C-5.17 provider 链。
- **真实 CI（run `51791506987`，`b6e5ce6`，FAST）**：**success** —— Full **4329 passed / 1 skipped（1200.59s）**、
  Strict `-W error` **4329 passed / 1 skipped（1194.82s）**、Compile 通过、docs-gate success；job 总耗时 41.6m，
  旧 30m 上限下必然被取消，45m 上调验证有效。
- **队列收口**：`engine.py mark REL-02 COMPLETED`（依据 FULL gate run `51709828412` 6/6 全绿：Full/Strict 4282、
  browser-e2e 103、frontend 456、PG-SMOKE 162 表零漂移）；state.json = **73 COMPLETED / 7 NEEDS_APPROVAL / 3 BLOCKED**。
- 剩余未入库最大链：错误信封（`safe_errors.py` / `api_errors.py` / `router_errors.py` + `main.py` handlers +
  约 29 路由改写 + 47A-13/16/17/18 / REPAIR-42 测试）；已实测仅提交 3 个库模块时上述测试大量失败，须整链拆。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`ci_b6e5ce6.log`、`ci_watch_b6e5ce6.log`、`clean13_tests.log`、
  `clean14` 运行记录、`state_8807993.txt` 等）。

---

## 统一错误信封链入库（2026-12-26，commit 9a24045）

- 提交 `9a24045`（36 files +2191/−108）：新增 `backend/safe_errors.py`（内部异常脱敏 500）、
  `backend/api_errors.py`（统一错误信封 `error_body` + install）、`backend/router_errors.py`
  （域异常→HTTP 统一映射：权限类→403、`PermissionError` 不落 500 兜底、500 不回显原文）。
  - `main.py`：安装 `api_errors`；连接池超时→503 + Retry-After、`LegacyTenantDenied`→404、
    legacy write/canonical→409 均改用 `error_body` 生成信封并保留业务字段。
  - 24 个路由/助手文件（`agent_optimization/api.py`、`context_intelligence/api.py` + routers 下 22 个）
    改 `domain_error` / `internal_error`，消除 `HTTPException(500, str(exc))` 回显。
  - 拆分口径：混合文件仅取错误相关 hunk —— `import_intel` 1/3、`template_library_api` 1/2、
    `v11` 1/8（排除 BP-SEC）、`bidops` 2/3（排除 import 格式化）、`jobs.py` 手写 HEAD+`_err` 两行
    （排除 REPAIR-40 chain/分页）；`bid_knowledge_service.py` 属 47A-15 未纳入。
  - 新增测试：`test_repair47a13_error_mapping_census.py`、`47a16_retryable_classification`、
    `47a17_error_mapping_sweep`、`47a18_fallback_4xx`、`test_repair42_error_contract.py`。
- 干净树 clean17：上述 5 套 + `test_test_isolation` **rc=0（214 passed）**。
- 真实 CI run `51906031331`（`9a24045`，FAST）：**success** —— Full **4534 passed / 1 skipped（859.21s）**、
  Strict `-W error` **4534 passed / 1 skipped（833.79s）**、Compile 通过、docs-gate success；
  frontend-test / test-postgres / browser-e2e 因 FAST skipped。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean17_tests.log`、`ci_9a24045.log`、`ci_watch_9a24045.log`）。

---

## C-5.17 AI Provider 预算与失败阶段接线入库（2026-12-26，commit 2644c87）

- 提交 `2644c87`（5 files +731/−62）：
  - `backend/ai/service.py`：`generate()` 在 Gateway/Secret/Transport 之前做本地预算校验
    （`resolve_request_budget`，超限抛 `AIServiceError` 不发起 Provider 请求）；`content_filter` →
    `PROVIDER_REFUSAL`、`length` → `RESPONSE_TRUNCATED`、JSON 解析失败 → `RESPONSE_JSON_PARSE`；
    响应元数据（provider/model/finish_reason/token usage）写入调用方 `execution_metadata`；
    `generate_with_fallback` 仅在**平台实际执行前不可用**才走 legacy，平台已尝试后失败不再回退/不发第二次请求，
    并透传 `execution_metadata`。
  - `backend/llm.py`：`chat_json` 以 `legacy-unknown` 模型经 `resolve_request_budget` 裁剪 `max_tokens`，
    refusal/length 失败带 `failure_stage`，成功时写 execution_metadata。
  - 测试：`test_ai_service.py` 更新至新契约（含 refusal/截断/预算拒止/旧回退路径）；新增
    `test_c517_provider_budget_retry_guard.py`；`test_04c_service_execution_metadata.py` 的
    `test_platform_result_metadata_used` 适配新契约（元数据由 `generate` 写入，不从业务 JSON 猜）。
- 未纳入（共享工作树中他会话 WIP，含疑似回退 APPLY-01B/01C 的删除）：`routers/ai.py`、`ai/audit_service.py`、
  `ai/human_gate.py`、`ai/execution_persistence.py`、`business_ai_launcher.py`、`ai_authoring.py`。
- 干净树 clean18 验证：c517 + budget + ai_service + isolation **98 passed**；补 04c + llm（排除本地环境基线
  即失败的 `test_loopback_hint_only_when_containerized`）**103 passed**，rc=0。
- 真实 CI run `51935235182`（`2644c87`，FAST）：**success** —— Full **4570 passed / 1 skipped（1236.50s）**、
  Strict `-W error` **4570 passed / 1 skipped（1254.86s）**、Compile 通过、docs-gate success（总耗时 43m，
  45m 超时上限生效）；frontend-test / test-postgres / browser-e2e 因 FAST skipped。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean18_tests*.log`、`ci_2644c87.log`、`ci_watch_2644c87.log`）。

---

## 2026-12-26 夜间批次：统一工作台 + A/B E2E + M1B/M1C 导入链 + 47A-10/09/28/40/11/12/15/22

### 1. 统一项目工作台前端 + 浏览器 A/B 19 项 E2E
- `5d66a29`：`ProjectWorkspace.tsx`（14 分区）、`ProjectContextBar.jsx`、`projectStore.ts`、`useProjectScope.ts`(+test)、
  `ProjectBusinessSelector.tsx`(+test)、`App.jsx` 最小接入、`api.js` 仅 hunk0–5（错误信封 + 项目级 API）、`styles.css` pctx。
- `964dff8`：`frontend/tests-e2e/project-workspace-ab.spec.ts`（移植 `.tmp/m1b-browser/ab.js` 19 项：真实治理序列 +
  真实 API 造 A/B 项目/招标/3 评分卡/分析条目/方案 → 19 条 rec + SUMMARY total=19）；本地隔离跑 19/19 PASS。
- 集成修正：`7d0399d`（api.d.ts 9 个方法，tsc 0 错误）；`483f99a`（9 个既有 spec 的通用 select 避开 `.pctx-select`、
  opportunity 改 cell 定位）；`fd6186b`（E2E 隔离守则禁字面 `fetch(` → page.request.get；phase64 页表登记
  ProjectWorkspace 9 页）。
- FULL gate `51949460216`（`fd6186b`）**success 6/6**：Full/Strict **4579 passed / 1 skipped**（1244.59s / 1231.03s）、
  browser-e2e **104 passed（4.4m，A/B 19/19）**、frontend 466、PG-SMOKE、docs-gate。

### 2. M1B / M1C 导入链（`f624abd` + 修复 `4b4b954`）
- `f624abd`（9 files +1518/−136）：`import_intel_service.py`（空白编号→NULL、`DuplicateProjectCode` 预查 + flush 唯一索引兜底、
  MODULE_01A/01C 出处/章节抽取）、`docparse.py`（docx/xlsx/pdf blocks）、`routers/import_intel.py`（`/sessions` 列表 + 409 结构化）、
  `ImportWorkspace.tsx`（409 冲突面板/错误重试/七段核验）、`test_m1b_project_code_guard`/`test_m1b_api_409_contract`/
  `test_m1c_onboarding`、docs/tasks TASK-M1B/M1C 入库说明。
- `4b4b954`：`test_m1b_api_409_contract` fixture 用 monkeypatch 将 `seed.SessionLocal` 绑定到夹具 engine（消除
  c58b 泄漏导致 TestClient lifespan `no such table: tenants`）；`requirements.txt` 增 `reportlab==5.1.2`（PDF 夹具）。
- FULL gate `51956814952`（`4b4b954`）：attempt1 Full **4682 passed / 1 skipped** 与 Strict 4682/1 全绿后撞 45min job 超时被
  cancel（Compile skipped）；attempt2 **success 6/6**：Full 4682/1（1026.36s）、Strict 4682/1（1036.46s）、
  browser-e2e 104、frontend 466、PG-SMOKE、docs-gate。

### 3. 47A 收尾链（`8e4b96e` / `7d1b489` / `ac581df` / `10da870` / `5133c9e`）
- `8e4b96e` + `7d1b489`：47A-15 `bid_knowledge_service.py`（资产类型校验先于存在性、`approved_at` 写真实列、未知类型
  ValueError 一致）+ 47A-11/12 负路径/零覆盖测试；本地 62 passed。
- `ac581df`：47A-22 `_DOCUMENTED_TRANSITIONS`（补 `CONFIRMED→SUPERSEDED`/`LOCKED→SUPERSEDED`）+ `analysis_service`
  `REJECTED` 枚举 + 47A-09 `quote_service.submit_for_review` 算价门禁（persist=False）+ 两套测试。
- `10da870`（47A-10 + 05 列表）：`quality_analysis.py` 评分项项目归属、`solution.py` `_assert_section_in_solution`
  （写正文/列版本/映射跨方案 404）、`template_library.py`+router `template_id` 定位、`routers/selection.py` `_req_int`
  400 + `GET /api/selections` 列表 + 租户解析、`selection_service.py` enforcement 允许值列举；5 套 47A-10 + 选型列表测试。
- `5133c9e`（47A-09/28/40）：`business_ai_launcher._job_attribution`、`job.py` 归属参数/过滤分页、`routers/jobs.py`
  服务端 project 过滤 + `GET /api/jobs/{id}/chain`、`result_pipeline._job_solution_id` 回落 `business_refs`、
  `tender_ops` 降级 `degraded/degraded_reason`；测试 47A-09 attribution(13)/repair28/repair40。
- 真实 CI run `51966560841`（`5133c9e`，FAST）：**success** —— Full **4728 passed / 1 skipped（777.88s）**、
  Strict `-W error` **4728 / 1（784.59s）**、Compile 通过、docs-gate success；frontend/PG/browser 因 FAST skipped
  （前端与 4b4b954 相同已由 FULL 验证）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean20_*`、`clean21_tests.log`、`ci_*`、`SHA256SUMS*`）。

---

## 2026-12-27 批次：REPAIR-43 运行期复检 + 7 套历史测试 / project-cleaner 自包含化

### 1. REPAIR-43 运行期复检 + 7 套历史测试入库（`0690356`）
- `backend/ai_authoring.py`（7 行）：`run_request` 在真正发送前复核 `provider.enabled`（停用抛 `ValueError`
  「该 Provider 已停用，无法发送请求」）与 `validate_base_url(provider.base_url)`（未通过抛
  「Provider 地址未通过安全校验：…」），兜住停用/地址变更后的运行期路径。
- 入库 7 套此前未跟踪的历史测试：`test_repair14_cross_module_chain.py`、`test_repair16_analysis_review.py`、
  `test_repair17_quote_bind_analysis.py`、`test_repair33a_pool_timeout.py`、`test_repair39_safe_fields.py`、
  `test_repair43_provider_chain.py`、`test_repair45_permission_matrix.py`（均在本机与干净树通过）。
- 未纳入：`test_ai_review_production_persistence.py`（5 例失败，依赖 `ai/audit_service.py`/`human_gate.py`/
  `execution_persistence.py` 共享 WIP）、`test_artifact_download_tenant_access.py`（6 例失败，需制品下载租户解析 WIP）、
  `test_provider_recovery_acceptance_runner.py`（缺 `scripts/verify/provider_recovery_acceptance.py`）。

### 2. project-cleaner 脚本与两套测试入库（`38ee267`）
- `backend/tests/test_project_cleaner.py`、`test_project_cleaner_02.py` 之前因 `scripts/project-cleaner/` 未跟踪而
  收集错误（`No module named 'classifier'/'audit'`）；本次一并入库 `scripts/project-cleaner/` 全部脚本
  （`scanner.py`/`classifier.py`/`audit.py`/`clean.py`/`report.py`/`preflight.py`/`protected_rules.py`/`README.md`/
  `compact-docker-vhdx.ps1`，纯标准库、只扫描只报告，不自动清理）。
- `test_progress_records_survive_baseline_write` 原依赖本机 44MB `reports/project-cleaner/03/deleted_progress.jsonl`
  （不入库），改为 `tmp_path` 内自建 52 条记录夹具后断言 `ensure_baseline` 前后字节不变，测试自包含可移植。
- 干净树 clean24 验证：cleaner 两套 + `test_test_isolation.py` = **58 passed**。
- 真实 CI run `52037547455`（`38ee267`，FAST）：**success** —— Full **4812 passed / 1 skipped（1244.79s）**、
  Strict `-W error` **4812 / 1（1238.11s）**、Compile 通过、docs-gate success；test job 实际耗时约 43.5 分钟
  （45 分钟上限内）；frontend-test / browser-e2e / test-postgres 因 FAST skipped。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean24_triage.log`、`ci_*.log`、`SHA256SUMS*`）。

### 3. Provider recovery 验收脚本与离线契约测试入库（`8df365e`）
- 新入库 `backend/tests/test_provider_recovery_acceptance_runner.py`（12 个测试 / 15 例，离线契约：跨进程授权只能消费一次、
  离线失败路径不产生 Review、真实模式缺授权在 Provider 准备前失败）+ 配对脚本
  `scripts/verify/provider_recovery_acceptance.py`（764 行，仅标准库 + SQLAlchemy；真实执行须显式
  `--execute-real-provider --expected-provider --expected-model --authorization-reference` 且本地 ledger 原子消费单次授权）。
- clean25 干净树（`fdd03b8` + 仅此两文件）验证 **15 项全过，rc=0**。
- CI run `52046008475`（`8df365e`）：attempt1 撞 45 分钟 job 超时被 cancel（Full 4827/1 已通过 1352.34s）；
  attempt2 Full **4827/1 通过（902.70s）**，Strict **1 failed / 4826 passed / 1 skipped**。

### 4. 冻结包重复导出字节稳定性修复（`7423411`）
- 失败用例：`test_repair14_cross_module_chain.py::test_delivery_export_after_freeze_is_stable`。
- 根因：`4221518` 只固定了内层 docx zip 时间戳，外层 `export_zip` 仍以 `_now()` 写 manifest `exported_at`
  并 `zf.writestr(name, data)`（zip 条目时间戳 = 当前时间，DOS 时间戳 2 秒粒度），两次导出跨秒即字节不同
  （CI 日志 index 10 `\x07` vs `\x08`）。
- 修复：`routers/delivery.py` 已导出冻结包复用 `row.exported_at`，外层 zip 条目使用
  `ZipInfo(date_time=(1980,1,1,0,0,0))`；测试在两次导出间 `sleep(2.2)` 使回归确定性可检出。
- 验证：clean25 HEAD 版跨秒导出新增强化用例 **rc=1**，修复版 **rc=0**；clean25
  `test_repair14_cross_module_chain.py + test_delivery_01.py`（`-W error`）**27 passed，rc=0**。
- 真实 CI run `52054785231`（`7423411`，FAST，attempt1）：**success** —— Full **4827 passed / 1 skipped（1101.48s）**、
  Strict `-W error` **4827 / 1（1070.62s）**、Compile 通过、docs-gate success；test job 总耗时约 38.5 分钟。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean25_provider_recovery.log`、`clean25_export_repro_*.log`、
  `clean25_delivery_fix.log`、`clean25_strengthened_*.log`、`ci_7423411.log`、`state_7423411.txt`、`SHA256SUMS*`）。

### 5. 制品下载租户解析与授权锚定（TENANT_ARTIFACT_ACCESS_FIX_01，`088b8d3`）
- `backend/routers/bid_assembly.py`（+53/−4）+ 新测试 `backend/tests/test_artifact_download_tenant_access.py`（217 行，7 例）。
- 问题：`GET /api/bid-artifacts/{id}/download` 在无显式租户时允许任意 `tenant_id` 回退到调用者首个租户，
  未按制品自身归属租户锚定；且权限只查 legacy 角色。
- 修复：
  - `_download_tenant_id`：显式请求租户 → `resolve_tenant_for_user`（会话成员校验）；未指定 → 取制品自身
    `tenant_id`，与 `tenant_ids_for_user` 求交，不存在/跨租户同形 404（不泄漏存在性）。
  - `_authorize_download`：先 `resolve_principal`，绑定 TenantUser 时严格 RBAC `bid_assembly.read`；
    未绑定才回退 legacy `admin`/`manager`；其余 403（权限先于存在性查询）。
  - 同文件 `get` 端点首行补 `tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)`（BP-SEC-POLICY-12 收尾）。
- clean25 验证：`test_artifact_download_tenant_access.py + test_phase36_bid_assembly.py` **14 passed，rc=0**；
  `test_policy_12_read_idor.py` **43 passed，rc=0**（注：本机 pytest `--basetemp` 放 D 盘建符号链接会挂起，
  改用 C 盘预建父目录后正常）。

### 6. 首页 / 驾驶舱指标统一（REPAIR-25 / 25A，`cf3cd7a`）
- `backend/routers/projects.py`、`backend/routers/home.py`（+389/−17）+ 新测试 `backend/tests/test_repair25_dashboard_metrics.py`（5 例）。
- 驾驶舱 `GET /api/projects/{id}/dashboard`：
  - 评分项优先 V2（`Tender.biz_project_id == p.id` → `ScoreCard` → `BizScoreItem`，适配旧响应形状，新增
    `weight/score_card_id/score_card_name/tender_id`，标 `scores_source="score_cards_v2"`）；V2 为空才回落 legacy
    `ScoreItem` 桥接（`scores_source="score_items_legacy"`），空态 `"empty"`。
  - 新增 `metrics`：`completion`（已完成/总工作台任务，无任务 `value=null` + 原因）、`expected_score`（目标分合计，
    空态 null + 原因）、`risk_level`（`value=null`，原因「等级阈值未定义（见 ADR-G）」）、`time_window="all_time"`。
  - 新增 9 项 `risk_signals`（事实值非等级）：`deadline_coverage`、`pending_analysis_items`、`score_target_missing`、
    `score_below_target`、`open_tasks`、`historical_failures`、`retro_risk_findings`、`document_completeness`（null+原因）、
    `quote_anomaly`（null+原因）。
- 首页 `GET /api/home/dashboard`：`tasks_open` 改为统计 active 项目下 `wb_tasks(status != 'done')`（按 `session_tenant`）；
  新增 `metrics_meta` 标注各 KPI 来源/范围（`month_bids` 注明「总数而非本月新增」）。
- clean25 验证：新测试 5 例 + 既有 dashboard / home 4 套共 29 例 = **34 passed，rc=0**（`-W error`）。
- 真实 CI run `52086722931`（`cf3cd7a`，FAST，attempt1）：**success** —— Full **4839 passed / 1 skipped（984.72s）**、
  Strict `-W error` **4839 / 1（961.21s）**、Compile 通过、docs-gate success；test job 09:16:24→09:50:47（约 34.4 分钟）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean25_artifact_access4.log`、`clean25_policy12.log`、
  `clean25_repair25_existing.log`、`clean25_repair25_tests.log`、`ci_cf3cd7a.log`、`state_cf3cd7a.txt`、`SHA256SUMS*`）。

### 7. 项目驾驶舱展示统一指标与风险信号（前端，`7379395`）
- `frontend/src/pages/ProjectDashboard.tsx`（+52/−1）+ `frontend/src/styles.css`（+13）+ 新测试
  `frontend/tests/repair25-dashboard-ui.test.tsx`（4 例）。
- canonical 项目视图新增「完成度 / 预计得分 / 风险等级」三项指标（服务端 `metrics`，null 显示 `—`），
  展示 `risk_signals` 事实值（非等级，空值 `—`、空列表「暂无信号」），口径说明展示服务端 `null_reason`、
  `time_window`、`scores_source`；移除「未建模」静态文案（风险等级取服务端值）；样式全部走 `pd-risk-*` /
  `pd-metrics-note` 语义类，不新增内联块（设计系统守卫 ≤ 3）。
- `useProjectScope` 接入 `/project/:id`（URL id 写回 store）。
- clean26 验证：新测试 + design-system + opening-analysis + static-pages **112 passed**；全量前端
  **42 files / 470 passed（rc=0）**；`tsc --noEmit` rc=0。
  （注：clean26 由 `git archive` 解包时 `core.autocrlf=true` 把 `.github/workflows/ci.yml` 转成 CRLF，
  `e2e-isolation.test.js` 的 `\n  browser-e2e:/n` 正则不匹配造成 1 例误报；换回 LF 版后 470 全过。）
- 真实 CI run `52091510470`（`7379395`，push 分类仅前端）：**success** —— frontend-test **42 files / 470 passed**，
  docs-gate success；test / browser-e2e / test-postgres 按分层门禁 skipped。已另 dispatch FULL gate run
  `52091651916`（同 SHA）补浏览器层验证。

### 8. 投标驾驶舱真实接口 / 残余读端点租户加固 / 指挥台上下文 / 评分闭环 E2E 适配（`fabaedb`–`930cf42`）
- `fabaedb`（`frontend/src/pages/BidDashboard.jsx` + 新 `frontend/tests/repair41-biddashboard-honest.test.tsx` 5 例）：
  移除全部 mock 项目/假指标，改为 `api.getProjects()` + `api.listCanonicalTenders()`；错误态 `bd-error`、空态 `bd-empty`；
  中标项目/中标率无数据显示 `—`（不再伪造 0%），预算缺失 `—`（不再 `¥0万`）；风险等级未知显示 `—` 中性样式
  （修复此前把缺失数据渲染成「低风险」的伪结论）。
- `2c60745`（BP-SEC 残余）：`routers/commercial.py`、`inquiries.py`、`logistics.py`、`milestones.py`、`v11.py`
  在端点入口按 `resolve_tenant_for_user` / `session_tenant` 显式锚定租户（共 +32 行）。
  clean26 验证 `test_policy_12_read_idor + phase37/38/39 + phase40 + phase54 + phase57` **242 passed（rc=0）**。
- `744f1f7`：`CommanderWorkspace.tsx` 路由 `projectId` 经 `useProjectScope` 同步进全局 scope；
  clean26 Commander 两套 + nav-convergence **32 passed（rc=0）**。
- `c7efb34`：`frontend/tests-e2e/biddoc-score-closed-loop.spec.ts` 步骤3 适配 REPAIR-25（看板评分优先 V2
  `score_cards_v2`）：步骤2 自动填充已落库 9 项 / 100 分评分卡，断言改为 `预计总分 0.0 / 100`、9 行真实回显
  （技术方案 / 投标报价各 1 行）、空态提示不出现；clean26 本地跑该 spec **4 passed（41.7s，rc=0）**。
- `c043137`：`frontend/src/api.js` + `api.d.ts` 增量补客户端方法（`jobChain`、`listJobs` 的 `projectId`、
  retrospectives 全套、cases、`listSelections`）；clean26 全量前端 **43 files / 475 passed**，`tsc --noEmit` rc=0。
- `930cf42`：CI `test` job `timeout-minutes` **45 → 60**（用户 2026-12-27 批准），同步 `frontend/tests/ci-security.test.js`
  的 `jobTimeoutOverrides` 例外上限（60）；clean26 `ci-security + e2e-isolation` **17 passed（rc=0）**。
- CI 轨迹（真实结果）：
  - `52091510470`（`7379395`，FAST push）：success，frontend-test 42 files / 470 passed。
  - `52091651916`（`7379395`，FULL dispatch）：**failure** —— test 4839/1 通过、postgres/frontend/docs-gate success，
    仅 `browser-e2e` 1 failed（`biddoc-score-closed-loop.spec.ts:156` 期望 `/ 0` 实得 `/ 100`，为 REPAIR-25 V2 适配器
    带来的预期行为变化）；102 passed / 1 did not run。修复见 `c7efb34`。
  - `52095511351`（`c7efb34`，含后端 2c60745）：attempt1 **cancelled** —— Full **4839/1 通过（1310.07s）**、
    Strict **4839/1 通过（1304.91s）** 后才在 Compile 被 45m job 超时取消；attempt2 **cancelled** ——
    Full **4839/1 通过（1373.52s）**，Strict 21:16 未收尾被取消（非用例失败）。同 run 的 browser-e2e **104 passed**、
    frontend-test 43/475、test-postgres、docs-gate success。→ 超时结构性不足，经用户批准 45→60。
  - `52527773072`（`930cf42`，attempt1）：**success** —— test Full **4839 passed / 1 skipped（939.90s）**、
    Strict **4839/1（936.81s）**、Compile 通过；frontend-test **43 files / 475 passed**；browser-e2e **104 passed（3.0m，
    A/B 19/19）**、test-postgres **PG-SMOKE ALL PASSED**、docs-gate success；test job 13:11:15→约 13:45（约 34 分钟）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean26_*`、`ci_930cf42_*.log`、`ci_52091651916_browser.log`、
  `ci_c7efb34_*`、`state_930cf42.txt`、`SHA256SUMS_20261227.txt`）。

### 9. 结构化复盘面板 + 案例中心读取面接入（`e9de1d7`）
- `frontend/src/pages/RetrospectiveCenter.tsx`（+298 行）：在飞轮复盘页挂载 `RetroPanel`（REPAIR-24）
  与 `CaseCenterPanel`（REPAIR-47A-08），后端路由此前已入库（`test_repair24_retrospective.py` /
  `test_repair24a_case_link.py`），本提交补齐界面入口，使「复盘 → 案例」可在 UI 上被验证。
  - 结构化复盘：`listRetrospectives ?limit=50` / `getRetrospective` / `createRetrospective`
    （`{tender_id, outcome:'unknown'}`）/ `patchRetrospective` / `addRetroFinding` / `submitRetrospective` /
    `confirmRetrospective` / `rejectRetrospective(id, reason)`（`window.prompt('驳回原因（必填）')`）/
    `depositRetrospective`；`editable` 仅 `DRAFT|REJECTED`（此时才显示结果选择、条目添加、提交审核）；
    人工确认/驳回仅 `PENDING_REVIEW`；沉淀仅 `CONFIRMED && knowledge_status !== 'DEPOSITED'`；
    沉淀返回 `case_kind/case_id` 才回写「成功案例#/失败案例#」标签；源码不直接写 `CONFIRMED`。
  - 案例中心：只读 `GET /api/cases`（`?limit=50&kind=`）+ `GET /api/cases/{kind}/{id}`，不含任何写接口；
    全部/成功/失败筛选；空态显式说明「已确认复盘沉淀后，中标生成成功案例、未中标/废标/弃标生成失败案例；
    结果未确定的复盘不生成案例」。
  - 展示口径：结果/条目类型走 `OUTCOME_LABEL`/`KIND_LABEL`，缺失显示 `—`（如知识状态未沉淀 `—`），不伪造。
- `frontend/src/styles.css`（+6）：新增 `.rc-mt8`、`.rc-finding`、`.rc-err`、`.rc-tools-tight`、
  `.rc-input`、`.rc-tools-top`；同时把 WIP 中 10 处内联 `style={{...}}` 全部改为 `rc-*` 语义类，
  内联计数 0（满足 `design-system.test.js` 中 `RetrospectiveCenter.tsx` `prefix:'rc-'`、`allowInline=0`）。
- 新 `frontend/tests/repair24-retrospective-center-ui.test.tsx`（7 例）：挂载与真实接口、状态机门控、
  沉淀回写标签、案例中心只读 + 空态文案、标签完整性/缺失 `—`、`rc-*` 语义类且内联为 0、SSR 渲染占位。
- clean26 验证（`git archive c8a635b` + 本提交 3 文件）：
  - 新测试 + `design-system.test.js` **101 passed**（7 + 94）；
  - 全量前端 **44 files / 482 passed（rc=0）**；`tsc --noEmit` rc=0；`vite build` rc=0（dist 产出正常）；
  - 受影响 E2E 3 spec（`retrospective` / `knowledge-reuse-closed-loop` / `results-closed-loop`）
    **12 passed（55.0s，rc=0）**，新面板未破坏既有断言（`.rc-card` 计数、`tr hasText` 行选择等）。
- 真实 CI run `52673926720`（`e9de1d7`，push 仅前端 → FAST）：**success** ——
  frontend-test `tsc` 通过、vitest **44 files / 482 passed**、production build 通过、docs-gate success；
  test / browser-e2e / test-postgres 按分层门禁 skipped。
- FULL gate run `52674374485`（`b5f1c46`，workflow_dispatch）：**success** —— test
  Full **4839 passed / 1 skipped（1389.58s）**、Strict **4839 passed / 1 skipped（1385.57s）**、Compile 通过；
  browser-e2e **104 passed（4.4m）**、frontend-test **44 files / 482 passed**、test-postgres success、
  docs-gate success；test job 03:52:33→04:40:54Z（48m21s，60m 上限内，慢 runner 最坏约 48m）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean26_tsc_retro2.log`、`clean26_retro_test.log`、
  `clean26_all_frontend_retro.log`、`clean26_build_retro.log`、`clean26_e2e_retro3.log`、
  `ci_e9de1d7_frontend.log`、`ci_e9de1d7_watch.log`、`ci_b5f1c46_test.log`、`ci_b5f1c46_browser.log`、
  `state_e9de1d7.txt`）。

### 10. 共享工作树剩余前端页面收尾 + 回退式后端处置（`cacfe2a`、`f29009e`、`56df2c9`）
- `cacfe2a`（34 files，+964/−1020）：共享工作树 WIP 前端 22 个修改文件 + 2 个新 `.tsx` + 2 个旧 `.jsx` 删除。
  - 9 个中心页（Documents/Selection/Sourcing/AITask/Strategy/Cost/Scheme/Inquiry/Score）统一项目上下文：
    `useCurrentProject` 未选项目时渲染「请选择项目」空态，不再用 `projects[0]` 兜底；
    `AITaskCenter` 移除页面局部项目下拉（避免破坏 `select:not(.pctx-select)` 索引），只走顶栏
    `ProjectContextBar` 的 `select.pctx-select`；业务链路改真数据（`api.listJobs` + `projectId`）。
  - `BidAICenter`/`PricingCenter` 由 `.jsx` 迁移为 `.tsx`（真数据：`/api/bid-knowledge/cases|failures`、
    `api.listCanonicalTenders()` 按 `biz_project_id` 过滤）；`App.jsx` 路由 `/templates` → `/templates/builtin`；
    `vite.config.js` dev 代理支持 `VITE_API_TARGET`。
  - 内联样式收敛：9 页 `style={{...}}` 清零（`ScoreCenter` 保留 1 处动态色）；
    `styles.css` 追加 `.dc/sel/so/sg/co/sch/iq/sc-need-project(-hint)`、`.sel-ml8`、`.sel-mt8`、`.ait-ml8`、
    `.ait-chain-line`（满足 `design-system.test.js` CONVERGED 守卫）。
  - `SelectionCenter` 新增真实选型工作区列表（分页）；`DeliveryCenter` 新增手工条目（非 FROZEN）；
    `AnalysisCenter` 逐条评审；`QualityAlerts` 新增 loading/ready/empty/unavailable/error 相位。
  - 测试/E2E 适配：`phase64-canonical-tender-list-parse` 入册 `PricingCenter.tsx`（9→10 页）；
    `static-pages` 空态断言；`helpers.ts` 新增 `selectCurrentProject`（顶栏 `select.pctx-select` 精确选项目）；
    6 个 spec（biddoc-score/scheme/sourcing 闭环、pricing、delivery-package、sourcing-selection）改走顶栏选项目。
  - clean27 验证（`git archive a124f94` + WIP 22+2 文件，EOL 归一化 1169 文件）：
    `tsc --noEmit` rc=0；全量前端 **44 files / 482 passed（rc=0）**；`vite build` rc=0；
    受影响 16 个 E2E spec 首跑 16 passed/8 failed（局部下拉被移除/未选项目），适配后 **31 passed（1.7m，rc=0）**。
  - 真实 CI run `52693053566`（`cacfe2a`，push 仅前端 → FAST）：**success** —— frontend-test
    `tsc` 通过、vitest **44 files / 482 passed**、production build 通过；docs-gate success；
    test / browser-e2e / test-postgres 按分层门禁 skipped。
- `f29009e`（6 files，+130/−106）：REPAIR-33A + 备份/审批契约测试加固。
  - `backend/database.py`：`BID_DB_POOL_SIZE` / `BID_DB_MAX_OVERFLOW` / `BID_DB_POOL_TIMEOUT`
    显式配置连接池（默认 5/10/30，与 SQLAlchemy QueuePool 一致）。
  - `test_ops.py` / `test_production.py`：备份用例自建真实 SQLite 源库（`backup_marker` 表），
    校验快照文件可打开且数据一致；`test_approval_audit_atomicity_contract.py` /
    `test_human_gate_batch_contract.py`：审批人统一真实 DB 用户，新增
    `test_caller_cannot_replace_mandatory_audit`（`audit=` 关键字入参 → `TypeError` 且状态不变）；
    `test_alembic_migration.py` 仅修正注释（`EXPECTED_HEAD_TABLES = 162` 不变）。
  - clean28（`git archive cacfe2a`）：`test_repair33a_pool_timeout + test_ops + test_production` **26 passed**；
    `approval_audit_atomicity + human_gate_batch + alembic_migration` **71 passed**。
- `56df2c9`（2 files，+1069/−141）：`ai/audit_service.py` 清理 + 新持久化契约测试。
  - 删除 `ExecutionAuditService` 类尾重复定义的内存态 `log_event/get_execution_audit/get_events_by_type/
    verify_event_integrity/get_security_audit`（它们覆盖同名读库方法且依赖未初始化的 `_execution_events`，
    调用即 `AttributeError`）；`get_execution_audit` 委托 `get_execution_events`；
    `verify_execution_integrity` 改用 `_event_hash(event_data) == integrity_hash`。
  - 新增 `backend/tests/test_ai_review_production_persistence.py`（29 例）：预算失败审计阶段、重试清理、
    跨实例恢复、决策审计回滚、重写/策略持久化、批量部分成功、请求关联与完整性、会话释放等；
    按 HEAD 的 04C（token 三列 NOT NULL，缺失/重试为 0）与 APPLY-01C（`_persist_generated_review(..., target=)`）
    契约适配 5 处断言/签名（原始 WIP 版本为回退期写法）。
  - clean28：新测试 **29 passed**；`apply 01a/01b/01c + 04C + ai_infra_human_gate_security` **62 passed**。
- 回退式后端处置（**拒绝入库**）：共享工作树中 `ai/execution_persistence.py`、`ai/human_gate.py`、
  `routers/ai.py`、`enterprise.py`、`routers/bidops.py` 的 WIP 为陈旧回退（删 `HUMAN_APPLIED` 枚举、
  删 `content_json` 信封与 `/reviews/{execution_id}/apply`、撤销 04C NOT NULL token 保护、撤销空白项目编号
  →NULL 规范化）。在 clean28 用回退版本跑 HEAD 的 apply 三件套 **32 failed**（`TypeError: mark_for_review()
  got an unexpected keyword argument 'content_json'` 等），证明与 HEAD 已入库能力冲突；已将上述 5 文件恢复为
  HEAD，原补丁备份于 `backend_wip_rollback_cacfe2a.patch`。
- 真实 CI run `52694393481`（`56df2c9`，push 含后端 → FAST backend）：**success** —— test
  Full **4870 passed / 1 skipped（1379.81s）**、Strict **4870 passed / 1 skipped（1375.04s）**、Compile 通过；
  test job 06:25:02→07:12:50Z（47m48s，60m 上限内）；docs-gate success；
  frontend-test / browser-e2e / test-postgres 按门禁 skipped。
- 仍未处置（保持原样，待单独确认）：`deploy/local-prod/*`、`deploy/nas/*` 5 文件改动（NAS v2 编排与
  local-prod 健康检查）、`WORK_HANDOFF.md`（+1071）、198 个未跟踪项（`docs/tasks` 37、`NAS_*.md`、
  根目录临时脚本/输出、`backend/.tmp_*`、`backend/_route_probe_plugin.py` 等）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`clean27_*`、`clean28_*`、
  `backend_wip_rollback_cacfe2a.patch`、`test_ai_review_production_persistence_cacfe2a.py`、
  `ci_cacfe2a_frontend.log`、`ci_56df2c9_test.log`、`state_56df2c9.txt`）。
- FULL gate run `52701312322`（`12e461c`，workflow_dispatch `gate=FULL`）：**success** —— 全 6 个 job
  通过：test Full **4870 passed / 1 skipped（1045.33s）**、Strict **4870 passed / 1 skipped（1041.02s）**、
  Compile 通过（test job 07:15:16→07:52:11Z，36m55s）；browser-e2e **104 passed（2.9m）**；
  frontend-test **44 files / 482 passed**；test-postgres **PG-SMOKE ALL PASSED**（162 表，迁移/降级/重建/种子）；
  docs-gate success。

### 11. 统一部署架构 v2 + 交接与 71 份文档入库（`0b4e417`、`b638b34`、`bd7503b`）
- `0b4e417`（12 files，+1007/−30）：deploy v2。
  - `deploy/local-prod/docker-compose.yml` healthcheck `start_period` 20s → 90s；
    `deploy/local-prod/upgrade.sh` 轮询等待容器 health / HTTP 200（`tries = HEALTH_TIMEOUT / 3`，3s 间隔）。
  - `deploy/nas/docker-compose.yml`：v2 单应用容器 `app`（保留 `NAS_APP_BIND:-192.168.50.59`:
    `NAS_APP_PORT:-14003` → 8000，不引入 nginx），逐目录 bind（generated/templates/imports/uploads/files/
    logs/backups/config），`BID_AUTO_MIGRATE: "0"`、`BID_ARTIFACT_ROOT`/`BID_DATA_ROOT`/`LLM_CONFIG_PATH`，
    healthcheck 用 `urllib.request.urlopen('http://127.0.0.1:8000/api/ready')`，`deploy.resources.limits`
    cpus 0.75 / memory 1536m，json-file logging。
  - `deploy/nas/.env.example` v2 模板（`/vol2/bid-platform-nas-lab` 路径约定、`BID_IMAGE/BID_BUILD_COMMIT/
    BID_BUILD_VERSION`、`NAS_*_DIR`、`NAS_BACKUP_DIR=/vol1/bidplab-backups`）；compose 引用的 28 个 env
    变量在 `.env.example` 全部有定义。
  - 新增 `deploy/common/env-contract.md`(117)、`env.common.example`(44)、`deploy/scripts/promote.sh`(174)、
    `rehearse_migration.sh`(208)、`rollback.sh`(74)、`deploy/nas/collect_env.sh`(208，含 `redact()` 脱敏)、
    `deploy/nas/legacy/docker-compose.template-v1.yml`(46)、`env.example-v1`(13)。
  - 验证：5 个脚本 `bash -n` 通过；3 个 YAML `safe_load` 通过；敏感扫描仅占位符/`<redacted>`；
    clean29（`git archive a6f346d` + 本轮 deploy 变更）：`test_artifact_root_resolution.py` **34 passed**（11.49s）。
- `b638b34`（`WORK_HANDOFF.md`，+1071）：纯追加 C-5.74…C-5.19 历史交接（2026-11 各轮状态、v1.4.0 BLOCKED、
  G12 GH_TOKEN 缺失等），无删除；`git diff --check` 通过。
- `bd7503b`（71 files，+8697）：补入共享工作树中的未跟踪文档 —— `docs/tasks/` 37 份（TASK-REPAIR-02…45、
  M1C-COMPAT-02/03、PLATFORM-INTEGRATION-*）、`docs/*.md` 30 份（API_BATCH/API_DISPOSITION/ARCHITECTURE_DECISION_LOG/
  AUTONOMOUS_*/CONTROL_DISPOSITION/CROSS_MODULE_DEPENDENCY_MAP/METRIC_DICTIONARY/PERMISSION_MATRIX/PLATFORM_*/
  PRODUCT_BLUEPRINT/PROJECT_LINKAGE_AUDIT/PROJECT_MASTER_CONTEXT/RATE_LIMIT_DESIGN/REPAIR48_DATA_QUALITY/
  RISK_SIGNALS/SECURITY_AUDIT/SESSION_HANDOFF）、`docs/adr-phase-47a-*.md` 4 份。
  - 提交前 `git diff --cached --check` 拦下 `docs/SESSION_HANDOFF.md:1038: new blank line at EOF` →
    删除文件尾多余空行（1038→1037 行，保持 CRLF）后重检 rc=0；敏感扫描无命中。
- 真实 CI run `52715038870`（`bd7503b`，push 含 `deploy/**` → HIGH_RISK → 自动 FULL gate）：**success** ——
  classify success；test job Full **4870 passed / 1 skipped（1392.79s）**、Strict **4870 passed / 1 skipped
  （1403.17s）**、Compile 通过（08:48:55Z→09:37:24Z，48m29s，60m 上限内）；test-postgres **PG-SMOKE ALL PASSED**
  （162 表，迁移/幂等/零漂移/降级重建/种子）；frontend-test **44 files / 482 passed**；browser-e2e **104 passed
  （3.8m）**；docs-gate success。同提交 `docker-build`（`52715038851`）、`security-scan`（`52715038976`）均 success。
- 仍未处置（保持原样）：约 123 个未跟踪项（`NAS_*.md/json`、`NAS_UPGRADE_PREPARATION_02/`、`NAS_PRODUCTION_UPGRADE_01/`、
  根目录 scratch 脚本/报告、`backend/.tmp_*`、`backend/_route_probe_plugin.py`、`frontend/dist.bak*` 旧 dist 备份、
  `.github/workflows/{.wtest,wf-copy.yml}` 等）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`ci_bd7503b_full.log`、`clean29_deploy_test.log`、`state_bd7503b.txt`）。

### 12. REPAIR-47A-24（D3）审计事务：服务层只 flush、端点单次提交（`1fff403`）
- 背景：47A-23 审计事务 ADR 把 B 类「业务先 commit、再写审计」按 D1–D5 分组；D3 覆盖 selection /
  pricing / canonical 三域（commercial、sourcing 两处此前「留到 D3 一并裁决」的站点也纳入同一批），
  改法是服务层只 `flush`，由路由端点把业务写入与审计放进同一次 `commit`。
- 服务层 17 处 `db.commit()`（含 `refresh`）→ `db.flush()`：
  - `selection_service.py` 4（`submit_for_review` / `create_revision` / `confirm_version` /
    `link_quote_item_snapshot`）；
  - `quote_service.py` 10（`create_draft_version` / `edit_item` / `delete_item` / `calculate` /
    `bind_analysis` / `submit_for_review` / `review` / `lock_version` / `create_revision` / `create_snapshot`）；
  - `canonical_bridge.py` 2（`create_link` / `void_link`）、`canonical_cutover.py` 1（`set_enabled`）。
  - 复核：`grep "\.commit()"` 四个服务文件无残留；非路由生产调用方（`match_service` 仅读、`e2e_seed`
    直插模型）不依赖提交语义；`routers/project_mapping.py` 本就在服务调用后自行 `db.commit()`，自洽。
- 路由层 35 个端点改为「服务调用 → `_audit(...)` → 唯一 `db.commit()`」并整体置于 `try` 内：
  - `routers/selection.py` 11（8 个 allowlist 端点 + `submit`/`confirm`/`create_revision`）；
  - `routers/pricing.py` 13（3 个 allowlist 端点 + 10 个服务提交端点，`review` 保留
    `"review_approve" if approve else "review_reject"`，`create_snapshot` 保留 `entity_type="quote_snapshot"`）；
  - `routers/canonical.py` 7（4 个 allowlist 端点 + `create_link`/`void_link`/`set_cutover`）；
  - `routers/commercial.py` 3（`upsert_term`/`submit_term`/`approve_term`，文件为纯 CRLF）；
  - `routers/sourcing.py` 1（`add_to_selection`；同时删除幂等早退分支里无业务写入的 `db.commit()`——
    该分支的提交会被 AST 守卫按函数粒度计入「审计前已有提交」，注释说明 canonical 必为既有行）。
  - 失败语义：`_audit` 抛错 → 业务 `flush` 随 Session 关闭回滚 → 接口 500，客户端重试安全；
    不再出现「业务已落库但审计失败」的假失败与重试重复写入。
- 守卫与台账：`ALLOWED_POST_COMMIT_AUDIT` 25 → 6（仅剩 D4 `biddoc.py::analyze` 与 D5
  `v11.py::{create_artifact,decide,submit,result,create_quote_snapshot}`）；新增参数化守卫
  `test_d3_routers_are_fixed`（selection/pricing/canonical/commercial/sourcing 五文件零违规）。
  ADR `docs/adr-phase-47a-23-audit-transaction.md` 增补 §12（D3 落地记录）、§13（三条经验），
  状态改为 `ACCEPTED（D1 / D3 已落地；D4 / D5 仍 PENDING APPROVAL）`。
- 测试（均真实运行）：
  - 新文件 `backend/tests/test_repair47a24_audit_transaction_d3.py` **18 passed（22.88s）**：5 个端点 ×
    （成功单次提交 / 审计失败回滚业务且审计 0 条 / 重试后恰 1 行）+ 3 个服务端点（selection submit
    审计失败保持 `DRAFT` 恢复后 `REVIEWING`、pricing create_version 失败 0 行、sourcing 桥接失败同时回滚
    `SelectionCandidate` 与新造 `CanonicalProduct`）；沿用每请求独立 Session 的 `get_db` 覆盖与
    `TestClient(raise_server_exceptions=False)`，只回设被注入的 `record_audit`。
  - 静态守卫首批（47a23 `TestNoNewPostCommitAudit` + 47a28 + 47a31 + phase42）**13 passed, 128 deselected（13.62s）**；
    受影响 20 测试文件回归 **315 passed（268.17s）**；审计守卫 6 文件
    （47a23 全量 / 47a28 / 47a29 / 47a31 / 47a32 / phase42）**194 passed（93.27s）**。
  - clean30（`git archive 1fff403`，D3 + 47a23 `-k "not TestMilestoneAuditTransaction and not TestWriteEndpointAuditTransaction"`）：
    **31 passed, 11 deselected（31.82s，rc=0）**。
- 真实 CI run `52882588075`（`1fff403`，push 含 backend+docs → FAST backend）：**success** ——
  classify（8s）、docs-gate（6s）、test **33m2s**（Full **4893 passed / 1 skipped（939.92s）**、
  Strict `-W error` **4893 passed / 1 skipped（929.66s）**、Compile 通过）；frontend-test / test-postgres /
  browser-e2e 按分层门禁 skipped。同提交 `docker-build`（`52882588070`）、`security-scan`（`52882588166`）
  均 success。
- 残余（均仍 NEEDS_APPROVAL，未触碰）：D4 = `REPAIR-47A-25`（`biddoc.py::analyze` 外部副作用）、
  D5 = `REPAIR-47A-26`（`v11.py` 兼容层 5 端点）。
- 证据：`C:/Users/louka/c3_follow23/repair47a2430/`（`ci_1fff403_full.log`、`clean30_d3_guard.log`、
  `state_1fff403.txt`、`SHA256SUMS_20261227.txt`）。

### 13. REPAIR-47A-25（D4-biddoc）审计事务：analyze 业务与审计单次提交（`af74471`）
- 背景：ADR §6 把 `biddoc.py::analyze` 列为 D4（外部副作用）站点——`extract_text` / RAG 检索 /
  LLM 调用不在数据库事务内。用户 2026-12-31 指示「继续 D4，先做 biddoc 1 处」：本轮只做 biddoc，
  `agent_confirmation` / `platform_executor` / `external_dispatch` 不动（仍 NEEDS_APPROVAL）。
- 改动（`backend/routers/biddoc.py`）：
  - `_audit` 助手新增 `commit: bool = True` 并转发 `audit_write(..., commit=commit)`
    （原先固定走默认 `commit=True`，仅前移调用位置无法真正延迟提交）；
  - `analyze`：原 `db.add(doc); db.commit();` 后再 `_audit(...)`（两次提交）改为
    `db.add(doc); db.flush();` → `_audit(..., entity_id=doc.id, commit=False)` → 末尾唯一
    `db.commit()`；缺失 `legacy_tenant_id` 分支语义不变（告警、不伪造租户、业务仍提交）。
  - **为什么 biddoc 不需要 outbox**：`AuditLog` 与业务表同库同 Session，outbox 的「本地表 + 同事务」
    在这里就是 `flush + commit=False + 单次提交`，无第二审计库/异步投影。
  - **残余（未消除，如实登记）**：外部调用不可回滚；审计失败时 500 且业务回滚为 0 行，
    客户端重试会再次调用模型（一次请求只调用一次模型，无服务端自动重试）。
- 守卫与台账：`ALLOWED_POST_COMMIT_AUDIT` 6 → 5（移除 `biddoc.py::analyze`，仅余 v11 5 个函数）；
  新增 `test_biddoc_is_fixed`（`biddoc.py::` 必须 0 命中）。
- 测试：新文件 `backend/tests/test_repair47a25_audit_transaction_d4.py` **4 例**：
  成功（1 条 BidDocument + 1 条 AuditLog，`entity_id == doc.id`、`tenant_id`/`user_id` 对齐）；
  审计失败（500、业务 0 行、审计 0 行，恢复后重试 1 行 1 审计）；LLM 路径残余（失败时 fake
  调用 1 次且 0 行，重试累计 2 次且 1 行 1 审计）；缺失租户上下文直调（落库 1 行、审计 0 条）。
  本地真实运行：D4 新测 + 47A-23 同跑 **29 passed（35.10s）**；biddoc + 守卫 9 文件
  **204 passed（103.64s）**；守卫家族 6 文件 **195 passed（105.22s）**；CI Strict 同参
  （`-W error` + starlette/anyio/pytest 三条 ignore）跑 D4 新测 **4 passed（11.50s）**；
  `test_phase56_abolitions + test_repair47a33_audit_atomicity` **20 passed（43.20s）**。
- ADR `docs/adr-phase-47a-23-audit-transaction.md` 增补 §14（落地记录）、§15（三条经验），
  状态改为 `ACCEPTED（D1 / D3 已落地；D4 部分落地（biddoc）；D4 其余站点 / D5 仍 PENDING APPROVAL）`。
- 真实 CI run `52943479856`（`af74471`，push backend+docs → FAST backend）：**success** ——
  classify、docs-gate success；test **32m28s**：Full **4898 passed / 1 skipped（903.44s）**、
  Strict `-W error` **4898 passed / 1 skipped（912.24s）**、Compile 通过；test-postgres /
  frontend-test / browser-e2e 按门禁 skipped。同提交 `docker-build`（`52943480018`）、
  `security-scan`（`52943479929`）均 success。
- 残余（仍 NEEDS_APPROVAL）：`agent_confirmation` 4 站点 / `platform_executor` 3 站点 /
  `external_dispatch::submit` 1 站点（需 outbox / 派发前占位+补偿）；D5 = `REPAIR-47A-26`
  （`v11.py` 5 个函数）。
- 证据：`C:/Users/louka/c3_follow25/`（`d4_guard_1.log`、`d4_guard_2.log`、`d4_guard_family.log`、
  `d4_werror2.log`、`d4_extra.log`、`ci_af74471_full.log`、`state_af74471.txt`、
  `SHA256SUMS_20261231.txt`）。

### 14. REPAIR-47A-26（D5）审计事务：v11 五端点业务与审计单次提交（`909028e`）
- 背景：用户 2026-12-31 指示「继续 D5，先做 biddoc 1 处」。经核查 `biddoc.py::analyze`
  已在 D4（`af74471`）落地、全仓无 biddoc 审计违规站点；`ALLOWED_POST_COMMIT_AUDIT` 仅剩
  D5 的 5 个 `v11.py` 函数。本轮按 roadmap 执行 D5 = `v11.py` 5 个 allowlist 站点的根治。
- 改动（`backend/routers/v11.py`）：
  - `_audit` 助手新增 `commit: bool = True` 并转发 `record_audit(..., commit=commit)`
    （原固定走默认 `commit=True`）；
  - `create_artifact` / `submit` / `result` / `create_quote_snapshot`：原
    `db.add(x); db.commit(); db.refresh(x); _audit(...)`（两次提交）改为
    `db.add(x); db.flush();` → `_audit(..., commit=False)` → 唯一 `db.commit(); db.refresh(x)`；
  - `decide`：`load_suggestion` 校验前移到写入前（非法 `ai_suggestion_id` → 404 且
    `BidDecision` 0 行，修复前会先提交再 404 留脏决策）；`flush` 后
    `_audit(veto_ai_suggestion, commit=False)`（条件）+ `_audit(decide, commit=False)`
    → 单次提交；
  - 未改：`decision_suggestion` / `doc_autofill` 的 `_audit(...)`（默认 `commit=True`，原语义）。
- 守卫与台账：`ALLOWED_POST_COMMIT_AUDIT` 5 → **0**（`v11.py` 5 个函数全部移除，R1 余量归零）；
  新增 `test_v11_is_fixed`（`v11.py::` 必须 0 命中；`_scan_sites()` 全量读数 `{}`）。
- 测试：新文件 `backend/tests/test_repair47a26_audit_transaction_d5.py` **10 例**：
  create_artifact（成功 1 行 1 审计 / 审计失败 500 且 0 行 0 审计 / 重试 1 行 1 审计）；
  decide（成功 / 失败回滚重试）；decide+否决建议（两条审计 `veto_ai_suggestion`+`decide`
  同一次提交，veto 审计失败则决策与审计全回滚，重试 1 行 2 审计）；decide 非法
  `ai_suggestion_id=999999` → 404 且 0 行 0 审计；submit / result / quote-snapshot 参数化
  （成功、失败回滚、重试恰 1 行 1 审计）。
  本地真实运行（CI Strict 同参）：D5 新测 **10 passed（35.92s）**；47A-23 **26 passed（28.61s）**；
  守卫家族 6 文件 **137 passed（50.41s）**；v11 相关回归 6 文件 **115 passed（85.92s）**；
  其余审计/相关回归 10 文件 **171 passed（202.79s）**。
- ADR `docs/adr-phase-47a-23-audit-transaction.md` 增补 §16（落地记录）、§17（三条经验），
  状态改为 `ACCEPTED（D1 / D3 / D5 已落地；D4 部分落地（biddoc）；D4 其余站点仍 PENDING APPROVAL）`。
- 真实 CI run `52951076344`（`909028e`，push backend+docs → FAST backend）：**success** ——
  classify、docs-gate success；test **51m58s**（本 runner 明显更慢，Full 25m vs 15m，结束时
  51m58s 仍在 60m job 超时内）：Full **4909 passed / 1 skipped（1513.97s）**、
  Strict `-W error` **4909 passed / 1 skipped（1480.30s）**、Compile 通过；test-postgres /
  frontend-test / browser-e2e 按门禁 skipped。同提交 `docker-build`（`52951076341`）、
  `security-scan`（`52951076447`，4 job）均 success。
- 残余（仍 NEEDS_APPROVAL，未触碰）：D4 余下 3 组（`agent_confirmation` 4 / `platform_executor` 3 /
  `external_dispatch::submit` 1，需 outbox / 派发前占位+补偿）。
- 证据：`C:/Users/louka/c3_follow26/`（`d5_new.log`、`d5_23.log`、`d5_guard.log`、`d5_v11.log`、
  `d5_rest.log`、`ci_909028e_full.log`、`watch_909028e.log`、`state_909028e.txt`、
  `SHA256SUMS_20261231.txt`）。
