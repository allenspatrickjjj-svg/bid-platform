# BID-PLATFORM WORK HANDOFF

## V1.2.1 发布闭环 — 已完成（2026-10-23 深夜，当前权威现场）

Current authoritative handoff; older sections below remain historical.

- **用户裁决（三项，全部落地）**：D1 发布策略 = **方案 A 升 1.2.1 重发**；D2③ bidops 存量端点缺租户成员校验（安全面）= **发布前补齐**；D2①② 孤儿死代码簇 7 文件 + `api_bid_workflow.py` import 断裂模块 = **一并清理**。
- **四提交（remote master = `a10f337c0197981124be6745de8beeb9d3ec4347`；每次 push 前 `git ls-remote` 核对远程==本地父提交，非 force）**：
  - `5c4fdca` 删除孤儿死代码簇（前端 7 文件：AIReviewCenter/AIAuditTimeline 两页 + 5 组件，无路由/无引用/import 未安装的 @arco-design/web-react/不在构建图）与 `routers/api_bid_workflow.py`（`from auth import require_permission` import 期即崩且未挂载；其依赖 `bid_workflow_orchestrator.py` 被测试引用保留）。删后取证与基线一致：tsc 0 / vitest 282 / pytest 2544 exit 0。
  - `2b09fb1` bidops 19 端点全补租户成员校验（D2③）：请求中 tenant_id 仅作选择项，成员关系只信 `resolve_tenant_for_user(db, user.id, tenant_id)`（非成员 404 不泄露存在性）；14 个选择项端点 try 外校验 + 3 个详情端点资源优先；`_err` 放行 HTTPException 穿透。回归 **2550 passed / 0 failed / 0 error**（基线 2544 + 6 新例）。
  - `94ac6b2` 版本四元组升 1.2.1（VERSION / frontend/package.json / package-lock.json 两处 / backend/main.py）+ CHANGELOG `[1.2.1]` 段（覆盖 v1.2.0..2b09fb1 全部提交，五节）；`test_release_contract.py` 断言随 canonical 值冻结。`verify_release.py` plain + `--tag v1.2.1` 双通过。
  - `a10f337` **发布链缺陷修复**（见下条根因）。
- **release.yml 存量缺陷首曝与修复（`a10f337`）**：release job 的 `permissions` 只授 `contents:write`+`checks:read`，而 FULL-Gate proof 步骤的 `gh api` 读 Actions runs/jobs 需要 `actions:read`——未列出的 scope 被置空 → API 恒返 404/403（"Resource not accessible by integration"）。该 workflow 自 Phase 17.1 起**首次被真实标签触发**即暴露：首轮 run **39930572179**（tag 原指 94ac6b2）step 1-5 全 success、step 6 失败、Release 未创建（fail-closed 行为正确，无虚假发布）。
  - **次级缺陷（同 step，bash/gh 语义坑，已本地桩模拟实证）**：① gh 失败时退出码非 0 但错误 JSON 体落 **stdout**（`--jq` 对错误体求值失败后回退原始输出）；② 函数经 `$()` 调用时 **`set -e` 不中止内部失败**（顶层直接赋值会中止，函数内不会——bash 语义，cygwin 与 ubuntu runner 一致），错误文本被词分裂成假 run id，产出 `unsupported protocol scheme` 级联 + JSONDecodeError 而非诚实失败。
  - **修复**：permissions 增 `actions:read`；`collect_runs` 四个命令替换点（ids/run_meta/jobs_json/runs_json）全部 `if !` 判失败 + `return 1`，run id 数字校验，**函数内诊断写 stderr**（stdout 会被 `$()` 吞掉，`::error::` 工作流命令由顶层调用点发出才形成 GitHub 注解——第一版修复曾把注解写在函数内被吞，模拟抓出后改正）；`test_ci_workflow_structure.py` 增 2 项静态回归（权限断言 + fail-fast 结构断言含 stderr/顶层分工）。
- **exact-SHA FULL 门禁证据（a10f337，本地 `release_full_gate_verify.py` 复现 exit 0 = ALLOW）**：ci run **39933073216**（event=workflow_dispatch，六 job 全 success：classify/test-postgres/frontend-test/docs-gate/test/browser-e2e）+ docker-build run **39933076218**（event=workflow_dispatch，classify+docker-build success）。
- **标签与 Release**：`v1.2.1` 首打于 94ac6b2（ annotated 8131d82），因上述缺陷重指——**先删远程/本地旧标签再于 `a10f337` 重建 annotated 推送**（旧标签未产生任何 Release/无消费者，重指安全）；release run **39934556075**（event=push，tag=当前 master HEAD）六步全 success：版本校验 / master HEAD 校验 / exact-SHA FULL proof / `gh release create --verify-tag`。**GitHub Release id=421677159**，"Bid Platform v1.2.1"，https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.2.1（github-actions[bot]，2026-10-23T09:48:48Z published）。
- **94ac6b2 手动 FULL 首轮抖动记录（基础设施，非代码）**：ci 手动 run 39925631904 browser-e2e 因 Playwright chromium-headless-shell 下载 12m38s（114.3 MiB，缓存未命中）击穿 `timeout-minutes: 15` 被 cancelled；同 SHA push run 39924512974 同一步仅 ~75s 且 E2E 90 passed。重 dispatch 后 39928362450 六 job 全 success。本轮 a10f337 手动 FULL **未再抖动**（一次通过）。
- **收尾文档**：本段 + `V1.2.0-RELEASE-READINESS-INVENTORY.md`（带 §0 闭环注记，作为发布决策链证据工件提交）。PROJECT_CONTEXT / PROJECT_STATUS / roadmap 中的 1.2.0 记载为历史治理记录段，按惯例不回头改。
- **当前状态**：V1.2.1 发布闭环，三项 USER ACTION REQUIRED 全部清偿；无挂起裁决项。`.agent/ACTIVE_WRITER` 锁未持有（本轮无并发写者冲突；如后续开工按惯例先上锁）。

## TD-13 路由页内联样式收敛 — 闭环（2026-10-23 晚，历史权威段 — 已被上方 V1.2.1 发布闭环段取代）

Current authoritative handoff; older sections below remain historical.

- **范围裁决**：全量盘点 pages/ 目录后确认 TD-13 真实剩余 = 3 个**路由页**（App.jsx 实挂）：CommanderWorkspace(cw-)、CommercialCenter(cc-)、BidAssemblyWorkspace(baw-)。另 2 个带内联的 .jsx（AIReviewCenter 13、AIAuditTimeline 10）经 grep 全仓证实为**孤儿死代码**（无路由/无 import/不在构建图，且 import 未安装的 `@arco-design/web-react`）——收敛死代码无意义、删除属产品决策，已挂 USER ACTION REQUIRED（见下）。
- **两提交（remote master = 20fa5ea；每次 push 前 `git ls-remote` 核对远程==本地父提交，非 force）**：
  - `b3dc29a` CommanderWorkspace.tsx：69 处内联清零（原最大页）。`components.jsx`/`components.d.ts` Panel 增加可选 `className`（附加性、零行为变化）；styles.css 新增 cw-* 块（44 类）；动态块等价承接——提交按钮 opacity 由既有 `.btn:disabled`（值本就一致）承接、li 首项 borderTop 改 `.cw-plain-list > li + li`、视图切换三值改 cw-view-btn/cw-view-btn-on 条件类；删 ANALYSIS 内 Panel `marginTop:0` 空操作。
  - `20fa5ea` CommercialCenter.tsx + BidAssemblyWorkspace.tsx：CommercialCenter 12 处 `style={{}}` + 6 个模块级样式常量（`style={const}` 形态，**全仓最后一处**）全部收敛为 cc-* 类并删常量，色值逐值保留（#b42318/#667085/#d0d7de/#fff/#2563eb/#d97706/#16a34a）保证零视觉变化；BidAssemblyWorkspace 3 处收敛为 baw-* 类。styles.css 新增 cc-*（14 类）/ baw-*（3 类）。
- **门禁（本地全真实运行）**：tsc exit 0；vitest **282 passed (21 files)**（较基线 276 +6 条新守卫断言：3 页 × 「内联清零」+「前缀类均有定义」）；vite build exit 0；`git diff --cached --check` exit 0；`git ls-files --eol` 全部 i/lf w/lf。
- **CI 核验（真实 runner，逐 job 直读 + classify 日志实证）**：b3dc29a → run 39906389668（CI）+ 39906389701（docker-build）均 success；20fa5ea → run 39907807696（CI）+ 39907807740（docker-build）均 success。两轮 classify 日志均实证 `gate=FAST (FRONTEND)`、`high_risk=false`、`run_fast_frontend=true`、`run_full_gate=false`——frontend 域变更按 CI-OPT-001 分层门禁只跑 frontend-test（tsc+vitest 逐步 success）+ docs-gate；test/test-postgres/browser-e2e skipped 属**设计行为非门禁降级**（e2e 规格未触及，其最近全门禁绿态仍为 run 39901059624 的 90 passed）。
- **坑（行尾）**：Edit 工具写 components.d.ts 时把全文件 LF→CRLF（HEAD 为 LF）→ `git diff --check` 每行报 trailing whitespace；Python replace CRLF→LF 转回后恢复 1 行净差异。**今后 Edit .d.ts/.ts 后必查 `git ls-files --eol` + `git diff --cached --check`**。
- **仍待用户裁决（未授权未动，USER ACTION REQUIRED）**：① 孤儿死代码簇（AIReviewCenter.jsx / AIAuditTimeline.jsx 2 页 + AIReviewCard/AIOutputViewer/ApprovalDialog/RejectDialog/AuditTimeline 5 组件，共 7 文件）：未接路由、未安装 @arco-design/web-react、不在构建图——建议删除或接线，需产品裁决；② `routers/api_bid_workflow.py` 孤儿模块 import 断裂；③ bidops 既有端点缺成员校验的存量跨租户缺口。
- **TD-13 状态**：路由页收敛**已完成**；pages/ 残留内联仅剩 CONVERGED 清单内 5 页的合法动态块（ProjectDashboard 3 / WorkflowDesigner 2 / Home 2 / ScoreCenter 1 / InquiryCenter 1，均 allowInline 记账）。技术债（路由页口径）清零。

## V1.0-42 browser-e2e 33 项存量失败清算 — 闭环（2026-10-23 下午，历史权威段）

Current authoritative handoff; older sections below remain historical.

- **授权依据**：用户对余 7 项深层失败的裁决 = **「选项 A 产品侧完整收敛（推荐）」**（原三选项见下方历史段）。
- **三提交（remote master = 8e5e751，push 前 `git ls-remote` 核对远程 58a0377==本地父提交，非 force）**：
  - `7a488b2` backend：`canonical_cutover.py` 对 `PARENT_KEY={score/product/task/inquiry/scheme}` 的 create/update 开 409 闸（靶为 canonical BizProject 且 legacy projects 不存在 → `LEGACY_PROJECT_CANONICAL` + `canonical_write_endpoint`）；新端点补成员校验；4 个收敛回归测试契约对齐（安全断言全保留，38+12+8 聚焦复跑全绿）。
  - `e4ae47d` frontend：`api.js request()` 非 2xx 挂 `status/errorCode`；新 `writeErrors.ts` 生成「…请改用「作战项目」页…」指引；BidDocAnalysis legacy 一键写入停用（收敛至评分拆解中心）。
  - `8e5e751` e2e：CI 基线 6 失败 spec（biddoc-score/pricing/results/risk/scheme/sourcing）按 canonical 交付契约重写（空态+409 指引，不伪造 legacy 数据）；harness `backend-registry.ts` 默认剥离 14 个 AI 提供方密钥 env。
- **harness 密钥剥离的实证根因**（非产品回归）：本机 shell `STARSEA_API_KEY` 经 `...process.env` 泄漏进 per-spec backend + `providers.example.json` starsea enabled=true → 飞轮编排「策略/方案」两步发真实外部 HTTP（provider 超时 60s/步）；31 backend 并发负载下超默认 10s expect 超时假失败（隔离单跑 4/4、CI 无密钥走 simulated 该 spec 通过）。E2E 职责是 UI/编排/门禁红线，不断言 AI 内容（真实 AI 集成由 backend 单测 + business-ai-launch 离线 echo 覆盖）；spec 级显式注入 `BID_AI_E2E_ECHO` 不受影响。
- **验证（全部真实运行）**：tsc exit 0；vitest 276 passed (21 files)；后端全量 pytest 2544 exit 0；`git diff --check` exit 0；**全量 E2E 90 passed exit=0（5.1m）**；CI run **39901059624** completed/**success**——classify/test/test-postgres/frontend-test/**browser-e2e**/docs-gate 六 job 全 success，logs zip 实证 browser-e2e **90 passed (5.6m)** 零 failed/flaky。判据达成：基线 6 failed → 0，74 passed 无回归。
- **汇报口径备忘**：「6 项全绿」= legacy 集合内容断言按交付契约对齐（canonical 项目下空态 + 写路径 409/停用指引），**非** legacy 数据恢复。
- **仍待用户裁决（未授权未动，USER ACTION REQUIRED）**：① `routers/api_bid_workflow.py` 孤儿模块 import 断裂（V1.0-41 待裁决项②）；② bidops 既有端点缺成员校验的存量跨租户缺口（本轮仅新端点补齐）。
- **下一项（自主推进，无需授权）**：TD-13 路由页收敛已完成（CommanderWorkspace/CommercialCenter/BidAssemblyWorkspace，见顶部权威段）；余下内联仅 CONVERGED 清单内 5 页合法动态块。候选下一步：后端 pytest 全量回归巡检 / V1.2.0 发布准备项清点（均无需授权）；三项 USER ACTION REQUIRED 挂起等待裁决（孤儿死代码簇 / api_bid_workflow.py 断裂 / bidops 成员校验缺口）。

## V1.0-42 browser-e2e 33 项存量失败清算（2026-10-22 深夜，历史 — 已被上方闭环段取代）

Current authoritative handoff; older sections below remain historical.

- **授权依据**：用户对 V1.0-41 收尾汇报的待裁决项①回复「① browser-e2e 33 项存量失败清理，收到指令即按既定闭环（定位根因 → 修复 → 双门禁 → CI 逐 job 核验）推进」。
- **`.agent/ACTIVE_WRITER` 锁**：executor=workbuddy / phase=V1.0-42（head 随提交推进）。
- **根因定位（GitHub API 取证 + 本地复现 + 源码 triad，四簇 + 一个二次暴露层）**：
  1. **RC1 交付租户 3 缺失（24 项，共同上游）**：f168d9f（10-20）前端默认租户收敛到交付租户 3（tenantStore.DEFAULT_TENANT_ID=3，对齐 deploy/local-prod 的 BID_LOCAL_PROVISION_BIZ_ADMIN_TENANT=3）且 api.js request() 全局注入 X-Tenant-ID；E2E 隔离 backend 种子只建默认租户 1 → 隔离库租户 3 不存在 → 全部租户作用域请求 404。实证：/assistant 页面显「请求失败: 404 — 租户或资源不存在」；assistant-smoke 的 403 fail-closed 变 404。
  2. **RC2 导航收敛 spec 过期（4 项）**：e42daa4（10-20）legacy 入口对**一切角色**默认隐藏（管理员经侧边栏底部 `.legacy-nav-toggle` / localStorage `bid.legacyNav` 开启诊断视图），E2E spec 仍点侧边栏 legacy 入口（点击 15s 超时）并断言「管理员双显」。
  3. **RC3 i18n spec 过期（2 项）**：commander 面板标题去开发态英文后缀（作战态势（SITUATION）→ 作战态势），诚实披露文案重写（不建第二 AI 权威/不伪造成 ready/不伪造 AI 进度 → 不虚构 AI 进度/不会伪装成可用/不虚构评分或资料就绪状态）。
  4. **RC4 租户口径 spec 过期（1 项）**：governance 隔离提示硬编码「租户 1」→ 页面 currentTenantId 现为 3。
  5. **二次暴露层（首轮本地全量跑修复后显形）**：① identity-bindings POST 缺 X-Tenant-ID → admin 双租户成员关系时 403「缺少唯一有效的租户成员关系」（require_legacy_tenant fail-closed 设计正确，是 helpers + 7 个 spec 直连调用漏传头）；② ProjectCenter 新建项目 500（bid_ceiling 新列无默认值，FormModal 提交空串 → Float 列 StatementError）；③ api.js analyzeDoc 裸 fetch 不注入 X-Tenant-ID → 招标解析 403。
- **修复（三个提交）**：
  - `e870dac` backend：e2e_seed.ensure_e2e_delivery_tenant（幂等种入租户 3 + 三种子用户成员 + manager 治理主体；已存在整体跳过）+ test_e2e_seed.py 5 例。
  - `014f21f` frontend 产品修复：api.js 16 处 body tenant_id:1 → defaultTenant()（f168d9f 漏网）；analyzeDoc 补 X-Tenant-ID；ProjectCenter budget/bid_ceiling '' → null coercing（TenderCenter 同款范式，修复「不填拦标价即无法建项目」真实缺陷）。
  - `86148ea` E2E：helpers.ts DELIVERY_TENANT_ID（import 产品单一真相 src/store/tenantStore）+ assertDeliveryTenantReady；establishAuthorizedMember 固定交付租户 + bind 带头；15 个 spec 对齐（租户单一真相/mock 通配/legacy 深链/nav 契约按 e42daa4 重写/i18n 标题/治理提示插值）；global-setup.ts E2E_BACKEND_START_CONCURRENCY 信号量并发上限（默认不限=CI 不变）。
- **验证（全部真实运行）**：后端全量回归 **2526 passed / 0 failed**（2521 存量 + 5 新增；收尾阶段沙箱拦截 pytest 临时目录清理致汇总行未打出，以进度点精确计数核验）；tsc --noEmit 0 错误；vitest **253/253**（含 E2E 结构守卫 11/11）；vite build 成功；**本地全量 E2E：72 passed / 7 failed / 15 did not run**（serial 跳过）；git diff --check 干净。
- **本地 E2E 结果判据说明**：Windows  worker 收尾问题（PWTEST_CHILD_PROCESS_TIMEOUT）可能令 exit≠0，**以测试结果计数为准**；本地全量跑需 E2E_BACKEND_START_CONCURRENCY=4（8+ 并行会挂死单个 backend，未改代码的首轮跑即复现——本机环境既有问题，CI/Linux 不受影响）。
- **门禁现状勘误（纠正 memory 与 V1.0-41 交接中的过时记录）**：当前 `.github/workflows/ci.yml` **已无任何 continue-on-error**——browser-e2e 是**阻塞 job**（Phase 16 移除 continue-on-error 并加 Vitest 结构守卫），其 failure 直接令 run conclusion=failure。33 项清理因此优先级高于原记录。

### ⚠️ ARCHITECTURE DECISION REQUIRED — 余 7 项失败（已 STOP，待用户/Architecture Controller 裁决）

33 项原始失败点的首条断言**全部修复通过**；修复后暴露 7 项更深层失败，全部同根：**legacy 项目实体在交付态已死，canonical BizProject 是唯一项目权威**。

- **证据链**：b67ba68（10-20）GET /api/projects/{id}/dashboard 收敛 canonical BizProject（legacy 项目 404）；0f932e5 /api/home 收敛 canonical；987283b canonical 项目权威收敛。而 GET /api/projects（列表）仍读 legacy Project 表；ProjectCenter（legacy /projects 页）写 legacy crud。→ **legacy 页创建的 legacy 项目对 dashboard/成本/方案/寻源/风险雷达全部不可见**（/cost、/schemes、/sourcing 无合法项目时永久 LoadingBlock；/project/{id} 404；首页雷达不列）。该断裂在交付库同样存在（legacy 页面对交付租户近乎不可用），非 E2E 环境问题。
- **7 项**：biddoc-score 步骤2（解析结果建项目→跳作战台 .p-title）、pricing 步骤2（/cost 渲染）、results 步骤2（作战台开标结果）、retrospective 步骤3（飞轮编排 toast）、risk 步骤3（风险雷达回显）、scheme 步骤1（/schemes 项目下拉）、sourcing 步骤1（/cost 项目下拉）。
- **选项 A（产品侧完整收敛，推荐）**：GET /api/projects 列表收敛 canonical BizProject 投影 + ProjectCenter 的 create/update/delete 切 canonical 写（或对 biz_project 域开启 409 闸并在 UI 引导至 canonical「作战项目」页）。收益：legacy 页成为 canonical 只读薄壳、7 项全绿、修复交付库中 legacy 页不可用的产品缺陷；工作量中大（后端投影 + 前端写路径 + 回归）。
- **选项 B（测试资产侧收敛）**：有 canonical 对应面且覆盖等价业务能力的 spec（pricing→phase34 报价闭环、scheme→solution/phase35）收缩为 legacy 页交付契约断言（深链可达/加载态，参照 nav-convergence 先例）；results/risk/biddoc-score 重基到 canonical 项目创建（作战项目页）。收益：不动产品；代价：部分 legacy 业务流覆盖收缩。
- **选项 C（挂起）**：维持现状，7 项记为已知技术债务，CI browser-e2e 维持 7 failed（run conclusion failure）。
- **本轮未动**：`routers/api_bid_workflow.py` 孤儿模块 import 断裂（V1.0-41 记录的待裁决项②，仍待授权）。

---

## V1.0-41 债务3清偿：全仓 utcnow 弃用警告修复（2026-10-22 晚，历史）

Historical — superseded by V1.0-42 above.

- **授权依据**：用户对 V1.0-40 收尾汇报的决策点回复「同意」= 授权债务 3（Strict test `-W error` 暴露的全仓 `datetime.utcnow()` DeprecationWarning，204 failed / 8 errors）。
- **`.agent/ACTIVE_WRITER` 锁已刷新**：executor=workbuddy / head=c4d9783 / phase=V1.0-41。
- **核心设计决策（语义保持型修复，非时区现代化）**：新增 `backend/time_utils.py`，`utcnow()` 返回 **naive UTC**（`datetime.now(timezone.utc).replace(tzinfo=None)`）。全仓既有语义即 naive UTC（SQLite/PG `DateTime` 列存 naive、API isoformat 无 `+00:00`、时间戳减法/比较依赖 naive），aware 化是独立重构（需 schema 变更 + 存量数据迁移 + naive/aware 混比 TypeError 风险），**明确不做**。本 TASK 只还「弃用告警」债：零 schema 变更、零数据迁移、零序列化变化。
- **规模**：36 文件 101 处。脚本化替换 `datetime.utcnow` / `datetime.datetime.utcnow` → `utcnow`（含 `default=` / `onupdate=` / `default_factory=` 可调用引用）；`from datetime import datetime` 在不再引用时移除（`timedelta` 等同文件其他名字保留）。
- **修复后 Strict 204 → 10；剩余 10 项为下一层存量（均非 utcnow，全部修复）**：
  1. **`Query.get()` LegacyAPIWarning**（8 处：生产代码 `external_agent_gateway.py:380` + 7 处测试）→ 改 `db.get(Model, id)`（`Session.get()`，SQLAlchemy 2.0 现代形式，语义等价）；
  2. **`test_gateway_simple.py::test_imports` PytestReturnNotNoneWarning**（测试函数 return 列表）→ 重写为 `_collect_gateway_checks()` + 断言化 pytest 入口。顺带修了一个真问题：原 `os.path.join("backend", path)` 相对路径在 pytest（cwd=backend）下**恒不存在**，文件/安全检查从未真正生效；改为 `__file__` 推导 `BACKEND_DIR`，cwd 无关。试算 15/15 全过后才断言化，未引入新失败；
  3. **2 个备份测试（test_ops / test_production）首轮 AssertionError → 级联污染定性**：二者孤立/双文件跑均过；首轮全量 strict 中失败系上游 10 个失败测试的全局状态级联（失败测试的告警栈处理亦使首轮耗时 24m vs 复跑 11m37s）。上游全修后全量复跑即过，非独立缺陷。
- **验证（全部真实运行）**：
  - 36 个改动模块逐个 import：**35/36 通过**；唯一失败 `routers.api_bid_workflow`（`ImportError: cannot import name 'require_permission' from 'auth'`）——**存量孤儿模块**（HEAD 同样失败、全仓无任何引用、`auth.py` 只有 `require_role`），越权不修，已记录待裁决；
  - `compileall` 全仓 exit 0；`git diff --check` 干净；40 文件纯 LF；
  - focused strict（原 10 个失败文件）：45/45；
  - **全量 Strict test：2521 passed / 0 failed / EXIT=0**（复跑 11m37s，`--tb=line` 留证 `strict_rerun_v141.log`）；
  - **全量 Full regression（CI 原命令 `-p no:warnings`）：2521 passed / 0 failed / EXIT=0**（`full_regression_v141.log`）。
- **存量证据（债务 3 非本 TASK 引入，与 V1.0-40 记录互证）**：131ef7b9 与 b608e45 的 test job 均因 Full regression 失败使 Strict test 被跳过从未运行；V1.0-40 修复后首次执行即暴露 204 失败。
- **本轮 Git 与 CI 终态（2026-10-22 19:4x 实测）**：
  - **Git**：两个提交——`86a307d`（代码修复，41 文件：40 改 + 新增 `backend/time_utils.py`，+220/-147）与 `f830f9d`（本交接文档）。remote master == local HEAD == `f830f9d`（`git ls-remote` 核验），FF 推送一次成功；工作树干净（仅历史遗留 untracked，非本轮产生）。
  - **CI（run 39770346409，SHA f830f9d）逐 job 终态**：`classify` success、`docs-gate` success、`frontend-test` success、**`test-postgres` success**、**`test` success**；`browser-e2e` failure（run conclusion=failure 即因此 job）。
  - **`test` job 七个实质 step 全 success**：Full regression **success**、**Strict test success**（历史首次真正执行即绿——V1.0-38/40 该 step 均被跳过或失败）、Compile success。
  - `browser-e2e`：step 9 Run browser E2E failure，**失败产物恰 33 个且 spec 名与 V1.0-38/V1.0-40 存量记录完全一致**（ai-task-assessment / assistant×2 / biddoc-score / business-ai×2 / closedloop / commander×2 / governance / knowledge-reuse / nav-convergence×3 / opportunity / phase33~36 / pricing / projects×3 / results / retrospective / risk / scheme / scoring / solution / sourcing / strategy / tenders / users-identity），**零新增**；该 job `continue-on-error: true` 非阻塞，33 项存量清理仍未授权未动。
  - 结论：**本轮授权的债务 3 全额清偿并在真实 CI runner 实证**；blocking 门禁面（test / test-postgres / frontend-test / docs-gate / classify）全绿。
- **交付物**：新增 `backend/time_utils.py`（1 文件）+ 修改 40 文件；无 schema/迁移/前端变更。临时门禁脚本与日志（`run_gates_v141.py`、`strict_rerun_v141.log`、`full_regression_v141.log`）位于仓库外（`D:/bid-platform/`），提交前清理。
- **新发现存量缺陷（未授权，未动）**：`routers/api_bid_workflow.py` 孤儿模块 import 断裂（`require_permission` 不存在于 `auth.py`）。

---

## V1.0-40 Phase 40 存量 CI 债务清偿（2026-10-22 17:2x，历史）

Historical — superseded by V1.0-41 above.

- **授权依据**：用户对 V1.0-38 收尾汇报中「前两项都是小改动，你点头我就动」回复「可以」= 授权修复 pg_smoke 与 ai_infra 两项存量 CI 债务（browser-e2e 33 项未授权，不动）。
- **`.agent/ACTIVE_WRITER` 锁已刷新**：原锁停留 2026-09-28 doubao/RC-prep（head=85d42d4，「NO push」），与 10-06 后用户持续授权交付（V1.0-31~38）事实脱节；本回合按真实 Git 状态更新为 executor=workbuddy / head=b608e45→6146958 / phase=V1.0-40，note 记录 user-authorized unfreeze 依据。（007/006 历史区块中「未改锁」备注为其时点事实，此处为校准动作。）
- **债务 1：`backend/pg_smoke.py`（test-postgres job 存量红）双根因**：
  1. **假漂移掩盖真问题**：第 3 步只 `import models` 单文件，漏 6 个模型模块（`models_bid_knowledge` / `models_agent_collaboration` / `models_proposal_generation` + `agent_runtime.models` / `mcp_runtime.models` / `context_intelligence.models`）→ metadata 119 vs 库 125，漂移断言恒红。已补齐全部 7 个模型模块注册。
  2. **brittle 绝对表数**：`!= 101` 每加表即红（Phase 36 已 91→101 手工同步一次）。改为结构/相对断言：下限 `>= 101`（V1.0-31 基线，容忍演进、防链路损坏）+ 第 4 步「回滚前后表集合一致」（比裸数字更强，防 downgrade/upgrade 不对称）。
- **债务 2：`backend/tests/ai_infra/test_ai_infra_api.py`（test job 存量红）**：`main.py:313` 按 `frontend/dist` 存在性条件注册 SPA catch-all；CI `test` job 不构建前端 → POST 不存在路径得 404 而非 405。断言改双形态 `in (404, 405)`（dist 在→405；不在→404），核心语义不变：均非 200 业务执行；GET 404 两环境均成立。
- **验证（本地，均为真实运行非推断）**：
  - pg_smoke：Docker PG16 容器（宿主 5433）实测五步全过——`1. created：125 表`、`2. upgraded 幂等`、`3. 零漂移（125==125）`、`4. 回滚后集合与 created 一致`、`5. seed+飞轮 demo 幂等（projects=6）`，EXIT=0。
  - ai_infra：dist 在 5/5、dist 不在（移走复现 CI 环境）5/5；全目录 81/81。
  - 行尾/空白：两文件纯 LF、`git diff --cached --check` 干净、diff 52 增 20 删。
- **Git**：HEAD=**6146958**（master），remote master 已核验同为 6146958，FF 推送一次成功；工作树干净。
- **CI（run 39757162606）逐 job 终态（2026-10-22 18:0x 实测）**：`classify` success、`docs-gate` success、`frontend-test` success、**`test-postgres` success（债务 1 修复实证生效，存量红转绿）**；`test` **failure——但失败点为新解锁的存量债务 3，非本提交引入**（证据见下）；`browser-e2e` failure（33 项存量红未授权未动，`continue-on-error: true` 非阻塞）。
  - `test` job 内部：**step 5 Full regression = success，2521 passed 全绿**（V1.0-38 时为 1 failed/2520 passed——ai_infra 断言修复实证生效）；**step 6 Strict test = failure：204 failed / 2309 passed / 8 errors**。
  - Strict test 命令：`python -m pytest tests -W error -W "ignore::starlette..." -W "ignore:The anyio..." -W "ignore::pytest.PytestUnraisableExceptionWarning"`。失败全部为 **Python 3.13 `datetime.datetime.utcnow()` DeprecationWarning 被 `-W error` 升级为异常**（ORM Column default 触发 SQLAlchemy `schema.py:4296`；业务逻辑 utcnow 调用同样触发）。
  - **存量证据链（非本提交 regression）**：131ef7b9（run 39735590664）与 b608e45（run 39746775682）的 test job 均为 Full regression failure → **Strict test 被 `-e` 跳过、从未真正运行**；本提交修复债务 2 后 Full regression 首次全绿，Strict test 才第一次执行并暴露下一层债务。
- **债务 3（新暴露，未授权，待裁决）**：`datetime.utcnow()` 全仓弃用警告。规模：**34 个文件 / 100+ 处调用**（模型 Column default 21 处：agent_runtime 4 + mcp_runtime 4 + context_intelligence 2 + models_proposal_generation 8 + models_agent_collaboration 4；其余为业务逻辑调用）。修复路径 = 全面改 `datetime.utcnow()` → `datetime.now(timezone.utc)`，属**横切行为语义变更**（naive→aware 时间戳，涉及存量数据读取、naive/aware 混合比较 TypeError 风险、序列化），**显著超出本轮授权（「前两项小改动」），未代改**。备选：在 Strict test 的 `-W` 增 ignore 过滤器——**否决**（违反「不用 wrapper/filter 掩盖门禁」红线）。建议：单独 TASK 授权后执行（改完全量回归 + Strict test 双绿）。→ **已于 V1.0-41 清偿（用户授权「同意」）**：实际采用语义保持型修复（naive UTC 助手 `time_utils.utcnow()`），未走 aware 化路径；连带清偿下一层 `Query.get()` / PytestReturnNotNone 存量，Full regression + Strict test 双绿（2521/2521）。
- **交付物**：仅 2 文件（`backend/pg_smoke.py`、`backend/tests/ai_infra/test_ai_infra_api.py`），无新增测试文件（修复的是既有断言语义）；临时验证容器与脚本已清理。

---

## V1.0-38 AI 引擎调通 + 竞争单位分析（2026-10-22，历史）

Historical — superseded by V1.0-40 above.

- 用户两项待办均已完成并部署验证：① AI 引擎设置调通；② 竞争单位分析。
- **AI 引擎「调不通」根因（两个叠加）**：
  1. **配置落盘位置错误**：容器内 `/app` 不在持久卷，重建即丢 → 用户每次重填，表现为「加不上/连不上」。已改为三级优先级 `env LLM_CONFIG_PATH > /data/llm_config.json（容器持久卷）> backend 目录`；`/data` 存在且可写才走卷分支（`resolve_config_path()` + `is_containerized()`）。
  2. **回环地址在容器内指向自身**：用户填 `127.0.0.1:7864`（WorkBuddyManager 本地 API）时，容器内该地址是容器自己 → 连接必然失败。`public_config()` 现暴露 `containerized` + `local_address_hint`；前端 AI 设置弹窗在检测到回环地址时给出可操作提示（改用 `http://host.docker.internal:<端口>`），`chat_json` 连接失败消息同样附带。
  3. 附带修 `_read_config_file` 合并顺序 bug：先 legacy 后解析路径，避免容器内两份配置并存时旧值反向生效。
- **竞争单位分析（跨项目，租户隔离）**：`GET /api/projects/opening-records/analysis`。我方参战/中标/名次分布/报价区间 + 对手画像（同场次数、与我方同场、报价区间、平均报价、中标次数、最好名次、平均名次、最近出现）。**红线保持**：只统计人工登记的真实开标结果，未登记一律留空（None / `未登记报价` / `—`），绝不产出占位或推测数字。路由安全：静态路径注册在 `/{project_id}/opening-records` 之前，且 int 转换器正则 `[0-9]+` 本身不匹配 `opening-records`（双向防互吞）。前端 ProjectDashboard 新增「竞争单位分析（跨项目）」面板（`pd-analysis-*`，加载失败不阻断看板）。
- **门禁**：后端全量 **2521 passed / 0 failed / 0 error**；前端 vitest 253/253、`tsc --noEmit`、`vite build` 均通过。新增测试 24 例（llm 配置路径 9 + 开标分析 7 + 前端面板 8）。
- **Git**：HEAD=**e93db83**（master），remote master 已核验同为 e93db83，FF 推送成功。本轮精确提交 11 文件（8 M + 3 A）；`M WORK_HANDOFF.md` 属 2026-10-16 TASK-AI-BID-007 现场，未纳入本轮提交。
- **CI（run 39746775682）逐 job 实况 —— 不得宣称整仓全绿**：
  - `frontend-test` **success**、`docs-gate` **success**、`classify` success。
  - `test`：**1 failed / 2520 passed**。失败项 `tests/ai_infra/test_ai_infra_api.py::test_infra_endpoints_do_not_expose_business_ai`（`assert 404 == 405`）——**存量环境依赖缺陷，与本提交无关**：`main.py:313` 仅在 `frontend/dist` 存在时注册 SPA catch-all，CI `test` job 不构建前端 → dist 不存在 → catch-all 未注册 → 404。本地复现证实（移走 dist 即现同一失败）。先前提交 131ef7b9 同为该失败（1 failed / 2497 passed），本提交净增 23 个通过。
  - `test-postgres`：**failure**。`pg_smoke.py` 硬编码「101 张业务表」而 schema 已 125 张（多出 agent_*/mcp_* 等，为此前工作流所建）。该脚本 docstring 自述为「Phase 40 债务」，理想形态是改结构/相对断言。**存量失败**：2026-10-21 以来每次真实运行均红。
  - `browser-e2e`：**33 failed / 16 passed**，与先前提交 131ef7b9 / d114565b **完全一致**（该 job `continue-on-error: true` 非阻塞）。
  - 结论：**本提交零新增失败**；上述三项红均为存量债务，修复需改他人工作流测试资产，属架构决策项，未代改。
- **部署验证（本地 local-prod，端口 18080）**：镜像 `bid-platform:local-prod` 已用 e93db83 重建，api 容器已重启，`/api/ready` = `status ok / database ok / env prod`。生产实测三组全过：
  1. 端点面 `prod_smoke` **14/14**：`/api/ai/config` 返回 `containerized=true`；分析端点形状/空态无占位数字；伪造 `X-Tenant-ID:9102` → 404；多成员关系不选租户 → 403（fail closed）；未登录 → 401。
  2. AI 引擎端到端 `ai_engine_e2e` **11/11**：PUT 回环地址 → `local_address_hint` 含 `host.docker.internal`；**`/data/llm_config.json` 确实落持久卷**、`/app` 无写入；原 base_url 已还原。
  3. 聚合数据驱动 `analysis_data_e2e` **17/17**：播种 2 项目 + 7 条开标记录，逐字段核对跨项目聚合（华信科技 participations=2 / co_bid=2 / 报价 520~590 / 中标 1 / 最好 1 / 平均 1.5 / last_seen=2026-10-12），无数据对手全 None；租户 2 看不到租户 1 数据；**清理后库表计数与 max id 精确还原**（projects 0→0、records 0→0）。
- **环境备注**：`admin` 在生产库有 3 个已激活租户成员关系（tenant 1/2/3），故不带 `X-Tenant-ID` 调租户 scoped 端点会 403——设计内 fail-closed，非缺陷。租户 1 无 legacy `projects` 行（`list_projects` 查 legacy 表；canonical 权威已迁 `biz_projects`），故看板「竞争单位分析」面板在生产默认显空态引导文案，属既有 canonical 迁移现状。
- **下一步建议（需架构裁决）**：① ~~`pg_smoke.py` 101→125 或改结构断言~~ **已于 V1.0-40 清偿（用户授权「可以」）**；② ~~`test_ai_infra_api` 405/404 断言改容错或让 CI `test` job 构建前端~~ **已于 V1.0-40 清偿（同授权）**；③ browser-e2e 33 项存量失败清理（**仍未授权，未动**）。

---

## TASK-AI-BID-007 项目整合与发布就绪（2026-10-16，历史）

Current authoritative handoff; older sections below remain historical.

- 任务书：TASK-AI-BID-007-PROJECT-INTEGRATION-AND-RELEASE-READINESS（8 阶段，不新增业务功能，禁 commit/push/tag/deploy/reset/clean/删用户数据/伪造成功；完成后停在人工提交审查门禁）。
- 阶段交付：P1 工作区与所有权治理（OWNERSHIP-MAP）→ P2 测试资产治理（收集错误 6→0）→ P3 前端静态检查 → P4 测试确定性与网络隔离（conftest 出口阻断 fixture）→ P5 运行时数据清理与审计（E2E-DATA-INVENTORY）→ P6 Provider 依赖隔离（PROVIDER-DEPENDENCY-ISOLATION）→ P7 文档统一 → P8 最终门禁。
- **测试计数口径统一（取代下方 006 口径）**：后端 pytest `--collect-only` 收集错误 **6→0**、可收集 2202→**2246**（+44 恰为 6 修复文件恢复用例数）；完整运行（根 cwd `backend` scope）= **2231 passed / 15 failed / 0 error**，15 失败全部 **OWNER_BLOCKED**（TASK-003/W2-C02 陈旧 fixture + W2-A05/A01 陈旧断言 + agent_optimization cwd 依赖），本任务不代改他人现场。**不得将本状态描述为「整仓全绿」**；006 报告的「2202/2202 FAILED=0」为排除 6 文件口径，非整仓。
- 前端：vitest 244/244 ✅、design-system 84/84 ✅、vite build exit=0 ✅；tsc 9 错全部 OWNER_BLOCKED（2 截断死文件 page.tsx/ProductCenter.jsx）；lint 无配置（如实记录）。
- Alembic：14/14 ✅，single-head **139007**；122 业务表零漂移（Phase 5 实测 123 含 alembic_version）。
- 安全回归：TASK-005 135/135 ✅、TASK-006 proposal 43/43 ✅、Phase5 12/12 ✅、Alembic 14/14 ✅。
- Phase 4 网络隔离：conftest autouse 出口阻断 fixture（13 Provider 密钥 + 4 代理变量 monkeypatch 清除）；v2 抓到 3 次真实违规、v3 复跑 0 违规；conftest CRLF→LF 已由本任务修复（本任务自身引入）。
- Provider：旗标 `EXTERNAL_PROVIDER_VALIDATION_PENDING=YES`；凭据核验 host VOLCARK=ABSENT、api 容器 STARSEA=SET 但端点 503/VOLCARK/DEEPSEEK 未透传；fail-closed 四要件链核验成立；外部验收留凭据后恢复点（注入 VOLCARK_API_KEY 重跑 e2e_18080_part2.py）。
- Phase 5 删除记录：2 条 membership 残留（user3/4 的 tenant1 membership，原 id 6/8）人工 SQL 精准删除（`tenant_user_id IS NULL` 条件）已完整记录（精确目标/原因/前后/仅本轮/审计/防歧义）+ 序列取证互证（seq last_value=9 / 现存 7 行）。
- **最终旗标**：CODE_AND_TEST_GOVERNANCE_COMPLETE=YES、FULL_REPOSITORY_TEST_COLLECTION_COMPLETE=YES、EXTERNAL_PROVIDER_VALIDATION_PENDING=YES、RELEASE_READY_FOR_HUMAN_COMMIT_REVIEW=YES。
- **停止点：人工提交审查门禁**（未自动 commit/push）。待处置清单见 `TASK-AI-BID-007-RELEASE-READINESS-REPORT.md` §六（App.jsx 重复路由 / provider_integration.py CRLF / 陈旧测试语义修复 / agent_optimization cwd 依赖 / 2 截断死文件 / 锁账实 / nul 文件）。
- 交付物：WORKTREE-OWNERSHIP-MAP（P1）、E2E-DATA-INVENTORY（P5）、PROVIDER-DEPENDENCY-ISOLATION（P6）、RELEASE-READINESS-REPORT（P7/8）。
- Git：HEAD=35a4880（领先 remote d869b00 共 24 提交，FF 可推未推）；本轮全部产物未 commit/push/tag/deploy；工作树 dirty（含他人现场，禁 reset/clean）。
- 治理账实备注（未自行处置）：`.agent/ACTIVE_WRITER` 停留 2026-09-28 doubao/RC-prep（head=85d42d4），与实际执行不符，留待 Architecture Controller 校准；本回合未改锁。

---

## TASK-AI-BID-006 完成 + TASK-E/TASK-006 18080 真实环境联调（2026-10-15，历史）

Historical — superseded by the 2026-10-16 TASK-AI-BID-007 entry above; numbers below use the 006-era collection scope (6 w2 files excluded). Older sections below remain historical.

- 授权链：用户决策菜单选项 2 = 重建 18080 Docker 镜像 + 跑通 TASK-E 与 TASK-AI-BID-006 真实环境端到端联调（闭环两个 COMPLETE 旗标）。TASK-AI-BID-006 第五/六阶段（#452/#453）先期完成：API 测试 14→16，实施报告 + tracker + 恢复点齐备。
- 18080 重建与联调（用户授权 rebuild，属联调必需，非绕过禁令）：
  - 镜像 `bid-platform:local-prod` 重建（compose 项目 bid-platform-local-prod：nginx 18080 + api + PG16，卷 bid-platform-local-prod-pgdata 保留）；compose 唯一 diff = `STARSEA_API_KEY: ${STARSEA_API_KEY:-}` 透传（空值 fail-closed，不伪造生成）。
  - 迁移 upgraded → head 139007；PG 122 业务表零漂移；13 新权限点幂等注册（不授权）。
  - Part1 17/17：治理授权 13 权限点（口令二次确认）；三身份建号 + 强制改密全链；身份桥显式绑定 user3→TU3 / user4→TU4（provision 不建桥，桥必须显式绑）。
  - Part2 21/21：TASK-006 建计划→8 章节→内部执行诚实失败 502（本地无可用 AI Provider：starsea 503 / 方舟 401 / deepseek 空）→FAILED 不可审核 409→retry 恢复→组装零写入不写 final→Quality Gate auto_approved=False→失效检测→跨租户 404；TASK-005 Context Package→Gate A 自审批 403 红线→第三方 approve→dispatch→import-draft 400 诚实错误。
  - PG 终态零伪造：ai_draft 零新增（3 行均 10-07 历史）、final=0、审计链完整（14+4 行）。
- 联调实证的真实缺陷修复：`proposal_generation_orchestrator` 调 `launch_business_ai` 缺 db/tenant_id/principal_id 三个 positional → 502 TypeError；API 测试宽断言 `in (500,502)` 曾掩盖 → 收紧为诚实失败关键词；9 处测试 stub 签名统一 `(*args, **kw)`。
- 门禁终态（修复后回归）：proposal 43/43；全量后端 2202/2202 FAILED=0（排除 6 个 HEAD 既有 w2 收集错误文件 = 治理债务，不得宣称整仓全绿）；前端 vitest 244/244；design-system 84/84；Alembic head=139007 + 122 表零漂移；E2E 17/17 + 21/21。
- Git：remote master=d869b00（10-06 v1.2.0 local release seal docs），本地 HEAD=35a4880 严格领先 24 个提交未推（Louka，10-07~10-15：Wave-1 canonical project/iam/biz_admin/commercial → WAVE2 A01/A02/B01/B02-R3/B03/A06+A07/migrations/C01/C02 → TASK-AI-BID-005 Phase3）；FF 可推，push 属本轮禁令未执行。本轮全部产物未 commit/push/tag/deploy；工作树 dirty（含他人 003 现场未跟踪文件，禁 reset/clean）。全仓 git diff --check 不干净仅 2 文件且均非本任务范围：backend/agent_governance/provider_integration.py（i/lf w/crlf，365 行）与 frontend/src/pages/PricingCenter.jsx（1 行尾空格），他人现场未代改，提交前必须处置。
- Tracker：TASK_AI_BID_005_IMPLEMENTATION_COMPLETE=YES；TASK-AI-BID-006 CODE_IMPLEMENTATION_COMPLETE=YES。剩余 EXTERNAL_DEPENDENCY：① 有效 AI Provider 密钥（VOLCARK_API_KEY）→ 重跑 Part2 验真实生成→接受→组装；② 在线外部 Agent → Gate B→import-draft 真实闭环。精确恢复点见 tracker 与 TASK-E-006-18080-E2E-REPORT.md。
- 交付物：TASK-AI-BID-006-IMPLEMENT-REPORT.md（八/九/十节）、TASK-E-006-18080-E2E-REPORT.md、e2e_18080_part1.py、e2e_18080_part2.py（可重跑资产）。
- **停止点：PRODUCT DECISION REQUIRED**。仓库无 TASK-AI-BID-007 正式定义（全仓 md 零命中、无 roadmap 指针，与 006 启动前同态）→ 按 37.2.2 铁律 STOP；决策菜单已交用户（定义 007 / 承接剩余 EXTERNAL_DEPENDENCY / 治理债务 / 其他），不替用户或 Architecture Controller 决策。
- 治理账实备注（未自行处置）：`.agent/ACTIVE_WRITER` 停留 2026-09-28 doubao/RC-prep（head=85d42d4），与 10-06 后实际执行（Louka 会话 24 提交）不符，留待 Architecture Controller 校准；本回合未改锁。
- 环境备注：仓库根 0 字节未跟踪文件 `nul`（Windows 保留名，本日重定向误建）在本沙箱删不掉（rm/os.remove 走 trash 对设备名失败；DeleteFileW 被过滤器 ACCESS_DENIED）；仅影响无 glob 的全仓 rg 扫描（传 glob 如 `*.md` 规避）。宿主侧删除：`cmd /c del \\?\D:\bid-platform\bid-platform\nul`。

---

## V1.2.0 RC SEALED — LOCAL RELEASE GATE GREEN (2026-10-06)

Historical — superseded by the 2026-10-15 entry above; older sections below remain historical.

- Technical baseline `34a1acaf1fc94a595e48906d1d2cb94464014814`; previous governance baseline `4912bf7cb8b285fa96febf2a8dad9515fad495a4`.
- Correction baseline is E2E/test-only; production/backend/backend-test/migration/dependency/lockfile/tracked-Docker-config changes: `0`.
- Backend `1608/1608` (exact equivalence), frontend `243/243`, typecheck/build, PostgreSQL `16.15`, migration graph/apply/schema at `138001_business_ai_idempotency`, backup/restore, MCP dynamic `88/88`, architecture `210/210`, and security: PASS.
- Browser initial `93 collected / 50 passed / 15 failed / 28 not run / exit 1`. Root causes were E2E identity/RBAC fixtures, two missing `tender.write` grants, stale expectations, ambiguous locators, and a load race—not production regressions. All 15 resolved; affected specs `53/53`; final browser `93/93`, 0 failed/skipped, exit 0.
- Fresh isolated Docker project `bid-platform-rc-correction-001` at port 18081: PASS. Original volume `bid-platform-local-prod-pgdata` remains preserved with `STALE LOCAL PERSISTENT POSTGRES CREDENTIAL STATE`; original port 18080 was not repaired or used as evidence.
- Security C1 commits: `f17cdfbbf2dc19c457b57124cbb48be74e6dde35`, `0da831b27537c49299df44387bddf139a10e12b2`, `4912bf7cb8b285fa96febf2a8dad9515fad495a4`; isolation `9/9`, tenant authorization `27/27`, focused `51/51`: PASS.
- Commander remains non-authoritative; MCP authority chain is preserved; no duplicate authorities.
- RC governance baseline `1c8080606bc43f842379f84061cb53938942bea6`.
- V1.2.0 release commit `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- Version `1.2.0`; `v1.1.0` unchanged/immutable.
- Local tag `v1.2.0` targets exactly the release commit `d65836f34d05201777af6fa9b1bc2e0b1b2fbc41`.
- **V1.2.0 RC = SEALED / LOCAL RELEASE GATE GREEN; blockers = NONE.**
- **V1.2.0 RELEASE = RELEASE SEALED — LOCAL; release blockers = NONE.**
- Push and remote sync deferred; GitHub Release not published; production/cloud not deployed and not authorized.

---

## PHASE 32 SPEC READY (2026-09-23, commit `d52b432`)

- **Phase 32 前两个动作完成并入 Git**：
  - `docs/phase-32-entity-mapping-matrix.md`：11 个 legacy 实体 READ-ONLY 盘点（含 file:line 证据）。
    仅 User/Membership 身份桥已解决（身份非业务）；其余 10 个业务实体映射键 UNRESOLVED，
    但全部为 SPEC 可定义桥接策略，**无架构阻塞冲突 → 不触发 ARCHITECTURE DECISION REQUIRED**。
  - `docs/phase-32-canonical-domain-convergence-spec.md`：完整 SPEC——canonical ownership、
    `canonical_entity_links` 桥表（禁 'guessed' 来源）、读兼容投影、按域写切换（legacy 410 Gone）、
    导航双组保留、回滚、迁移策略（仅建桥表骨架，零行迁移零批量改写）、租户边界、
    RBAC 新权限点（bridge.manage/product.write/task.write/inquiry.write）、审计、测试+E2E、
    Slice 32.1–32.5、3 个冻结确认点。
- **停止点已达：PHASE 32 SPEC READY。等待用户 FREEZE 后才可实施 migration（Slice 32.2 起）。**
- 验证：commit `d52b432`（parent `723a7e3`），push 后 remote==local 核对一致；
  CI 5/5 success（test/test-postgres/frontend-test/browser-e2e/docker-build）。
- v1.1.0 未触碰（tag `v1.1.0`→`be6b6b7` 不变）。

---

## PHASE 31 FROZEN → PHASE 32 STARTED (2026-09-23)

- **Phase 31 (V1.2 Product Planning & Gap Discovery, READ-ONLY) FROZEN**：gap discovery 完成，
  决策 A1–A4 / P1–P4 已批准。报告 `docs/phase-31-v1.2-product-gap-discovery.md`（含决策记录 §11）入 Git。
  基线：HEAD=REMOTE master=`7b2bdcc`，tag `v1.1.0`→`be6b6b7`（INTEGRITY PASS）。**v1.1.0 不修改。**
- **Git 状态核对**：报告文件此前为 untracked（未入 Git）；「worktree clean」指无已跟踪改动，
  「未 commit」指报告未入 Git——两者经 `git status`/`git ls-files` 真实核对一致，非聊天推断。
- **Phase 32 (Canonical Business Domain Convergence) 启动**：
  - 架构冻结：Legacy = read compatibility；Canonical = single future write authority；
    NO dual-write / NO guessed mapping / NO ID-equality inference / NO third Project·Tender aggregate。
  - 第一动作 = READ-ONLY inventory + Entity Mapping Matrix。
  - Mapping Matrix 完成前：NO migration / NO table deletion / NO legacy write removal /
    NO navigation deletion / NO bulk data rewrite。
  - SPEC 冻结前不实施 migration；UNRESOLVED 实体不猜测不自动迁移。
  - 停止点：PHASE 32 SPEC READY（或 ARCHITECTURE DECISION REQUIRED）。
- 治理文档已同步：roadmap / PROJECT_STATUS / WORK_HANDOFF / CHANGELOG [Unreleased]。

---

## V1.1.0 FORMAL RELEASE SEALED (2026-09-23, release commit `be6b6b7`)

- **授权范围（用户显式）**：版本升级 1.1.0 + release commit + annotated tag `v1.1.0` + push tag + GitHub Release。
  **未授权/未执行**：生产部署、生产数据库迁移、生产镜像发布、生产 secrets/DNS、任何云端变更。
- **执行链**：
  1. 版本升级 6 文件一致 → `VERSION`/`frontend/package.json`(+lock)/`backend/main.py` 全 1.1.0；
     `CHANGELOG.md` `[Unreleased]—V1.1` 转正为 `## [1.1.0] - 2026-09-23` + 底部 `[1.1.0]` 链接；
     `test_release_contract.py` 断言 tag 改 `v1.1.0`。
  2. 契约绿：`scripts/verify_release.py --tag v1.1.0` PASS；契约测试 10/10；
     backend 全量 1221 passed/0 failed/0 error；frontend tsc=0 + vitest 164/164。
  3. release commit `be6b6b7` → push master → 5 blocking checks（test/test-postgres/frontend-test/browser-e2e/docker-build）**全 success**（逐 job 实读）。
  4. annotated tag `v1.1.0`（`-F .git/tag_msg.txt`）指向 `be6b6b7`（`git rev-list -n1 v1.1.0` 已核）→ push tag（远程 annotated SHA `d7cafe7`）。
  5. tag push 触发 release workflow → **success** → GitHub Release 已建：
     `Bid Platform v1.1.0`（非 draft）`https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.1.0`。
- **Release workflow 自带三重闸**：tag 必须==VERSION、tag 必须指向当前 master HEAD、5 blocking checks 必须绿——全部满足。
- **坑（复用）**：后台跑 pytest 全量时若管道接 `grep RESULT`，grep 会吞 pytest 输出且传递非零退出码致任务「failed」假象；
  且后台进程偶发被清理导致结果文件未写。**改前台跑 + 结果写文件**（给足 timeout）最稳。
- 下一步：仅当用户授权生产部署时，才推进生产镜像/迁移/secrets/DNS/云端。V1.1.0 代码发布线已封存。

---

## V1.1 RC Closure SEALED (2026-09-23, HEAD `726c4d4`)

- Phase 29 RC Closure 两项全部落地并封闭：
  - **A. External Dispatch 身份边界**（`ecccad7`）：控制面=人类会话→Identity Bridge→Tenant RBAC（create/list）；
    执行器数据面=WorkBuddy→MCP authenticated executor→tenant/task scope（claim/heartbeat/submit/process/retry）。
    `get_optional_current_user` + `_is_http_human(isinstance User)` 区分两界；人类会话调执行器端点一律 403；
    无 Bearer 401。15 条安全测试全过，Phase 28 MCP 内部直调契约（位置参数 `db` 在前）保持兼容。
  - **B. 伪造评分清除**（`ecccad7`）：SelectionCenter 删 `75+compared_count*4`/WEIGHTS 权重面板/写死理由；
    ProjectDashboard 删两张写死 AI 建议卡；统一「待评估」占位 + 数据源未接入（V1.2 候选）显式标注。
    守卫测试 `frontend/tests/no-hardcoded-score.test.tsx`（5 条）。
  - **C. 两个 PARTIAL** 记为 ACCEPTED V1.1 LIMITATION（CHANGELOG/roadmap/PROJECT_STATUS），V1.2 产品深度候选。
  - **D. 版本**：全仓保持 1.0.0；**无 v1.1.0 tag / GitHub Release / 生产部署**——待显式发布授权。
- CI 双红修复（`726c4d4`）：① frontend-test tsc——守卫测试改用 `import.meta.glob(..., {as:'raw',eager:true})`
  + `/// <reference types="vite/client" />`（frontend 无 @types/node，.tsx 测试禁用 node:fs/node:path/__dirname）；
  ② browser-e2e——sourcing 步骤5 断言对齐「待评估」契约（`row.locator('.tag').first()` 解 strict 双 Tag 违规）。
- **CI 726c4d4 全绿**：test / test-postgres / frontend-test / browser-e2e / docker-build 全 success（逐 job 实读）。
- **Canonical :18080 = 726c4d4**：重建 `bid-platform:local-prod` 镜像 + recreate api/web；
  live/ready/index=200；serve bundle 含「待评估」×2、伪造评分 0；PG head=132001；version=1.0.0。
- **V1.1 RC STATUS = READY**。下一步唯一动作 = 用户显式发布授权（tag v1.1.0 + Release + 部署）。
- 坑（复用价值）：compose project 名漂移会产生 `bid-platform-local-prod-*` 旧孤儿容器占 18080，
  需 stop/rm 旧孤儿再 `up`；web 报 `host not found in upstream "api"` 时 `docker restart web` 即可。

---

## Ownership

Previous Writer: Codex

Current Writer: WorkBuddy

Handoff Status: SYSTEM BOOTSTRAP MECHANISM READY / ORPHAN TENANT GOVERNANCE READY / TENANT MEMBERSHIP MGMT READY / TENANT RBAC UI READY — USER ACTION REQUIRED: AUTHORIZE FIRST SYSTEM PLATFORM ADMIN

## Governance V1.0 Handoff (2026-09-22)

- Commits `30d438b`（机制+UI+测试）+ `06cf6a0`（CI 修复）已 push 到 master；
  阻塞 CI 真实核验全绿：CI run（test / test-postgres / frontend-test / browser-e2e 全 success）、docker-build success。
- 一次性系统引导：`POST /api/governance/system/bootstrap` + 部署层凭据 `BID_SYSTEM_BOOTSTRAP_TOKEN`（prod 强制 ≥32 位）；
  仅当系统治理主体数=0 时开放，重复引导 DENIED，凭据绝不入库/日志/审计。**本回合未执行真实引导，无任何 platform_admin 主体。**
- 孤儿租户治理：platform_admin 可指派孤儿租户首位治理主体，不自动加入租户业务成员，全程 GovernanceEvent 审计。
- 系统/租户严格隔离：`is_platform_admin` 读 SystemRoleAssignment（server-owned），platform_admin 不蕴含 review.accept、无跨租户业务访问。
- 租户治理闭环：成员 → 加入现有用户 → TenantUser → 身份绑定 → 租户角色 → 有效权限；review.accept 经租户 RBAC 获得。
- UI：独立治理中心页 `/governance`（系统治理仅 bootstrap_available 可见 + 租户治理）；系统引导按钮绝不在普通用户管理页。
- 测试：test_governance_security 18 例 + E2E governance.spec 3 例；后端回归 1170 全绿。
- 数据冻结：dispatch_id=1/attempt_id=1 未变，Phase 28 Human Accept 未执行，Final 未建，Knowledge Deposit 未做。
- E2E 测试治理主体：`e2e_seed.py`（BID_E2E_SEED_GOVERNOR=1 且非 prod 时种 manager 为默认租户治理主体，生产绝不注入）。
- NEXT STOP = USER ACTION REQUIRED — AUTHORIZE FIRST SYSTEM PLATFORM ADMIN（真实用户经部署层凭据执行一次性引导）。

## Phase 22–24 Handoff

Handoff Status (superseded above): V1.1 EXTERNAL EXECUTION CONTRACT READY / REAL WORKBUDDY INTEGRATION AUTHORIZATION REQUIRED

Reason: V1.0.0 remains immutable and released; Phases 22–24 establish the internal bid execution, decision, evidence and immutable snapshot foundation without cloud or external AI changes.

## Phase 22–24 Handoff

- CI for `b851e12` is green: test, test-postgres, frontend-test, browser-e2e and docker-build. Phases 22–24 are ACCEPTED / SEALED.

- `128001` creates `bid_document_artifacts`, `bid_decisions`, `submission_snapshots`, `submission_evidence` and `product_quote_snapshots`.
- `/api/v11/projects/{project_id}` exposes material registration, Bid/No-Bid history, quote snapshots, submission snapshots and result evidence.
- DocumentsCenter is API-backed and references existing Solution IDs; it does not create a competing solution editor.
- Submission payloads contain copied artifact and product/quote facts plus a SHA-256 digest, so later catalog changes cannot rewrite history.
- No production, cloud migration, external AI dispatch, or `v1.0.0` tag changes were made.

## Phase 25 Handoff

- Commit `85ad66c` adds `external_dispatches` and `external_execution_attempts` with READY/DISPATCHED/CLAIMED/RUNNING/SUBMITTED and failure/retry states, lease claim, retry lineage and idempotent result digest checks.
- Real WorkBuddy/external executor integration has not been connected; this contract is tested/simulated only.
- Fix baseline `a542133` passed all five blocking gates; Phase 25 is ACCEPTED / SEALED.

## Phase 26–27 Handoff

- External submission now writes only a Recommendation to the authoritative package-bound AIJob and invokes existing Review/Simulation.
- Existing Human Accept remains the sole Final producer. Knowledge deposit requires that accepted ResultReview and final_version, then records external attempt provenance and digest.
- Contract tests cover submission idempotency/conflict, review/simulation, Human Accept/Final and idempotent deposit. Browser E2E covers the authenticated management surface.
- Real WorkBuddy/external executor tested: NO. Phase 28 remains unauthorized.
- Commit `2ecda47` passed test, test-postgres, frontend-test, browser-e2e and docker-build. Phases 26–27 are ACCEPTED / SEALED.

## Phase 21 Handoff (2026-09-20)

- Phase 0–20 and `v1.0.0` remain sealed; Cloud Migration remains deferred.
- Read-only capability audit is recorded in `docs/phase-21-v1.1-product-gap-discovery.md`.
- Key finding: the core internal scoring/strategy/solution/review/simulation and
  MCP security boundaries exist, but DocumentsCenter is static and the repeatable
  external AI loop lacks platform-triggered dispatch and callback ingestion.
- V1.1 hard pointers are ordered by dependency: document execution workspace →
  bid/no-bid and result evidence → product/indicator/quote snapshots → external
  dispatch contract → callback-to-review/simulation/human accept → knowledge
  deposit → real external integration operations.
- Stop condition: `V1.1 ROADMAP READY / PRODUCT REVIEW REQUIRED`; no V1.1 business
  implementation was included.

## Phase 20 Handoff (2026-09-20)

- Local Production-like stack is implemented in `deploy/local-prod/` with an isolated
  Compose project, network, named volumes, nginx reverse proxy (`127.0.0.1:18080`),
  API and PostgreSQL 16. It does not touch the development stack or AI-Platform.
- Real migration reached `127001`; live/readiness probes and injected admin login
  passed through the proxy. API, web and PostgreSQL restart recovery passed.
- Backup `D:\bid-platform-backup\bid-platform-local-prod\latest.sql` was hashed and
  restored into a disposable PostgreSQL container; restored migration head was
  `127001`.
- A production migration bug was fixed: Alembic now receives
  `URL.render_as_string(hide_password=False)` instead of the redacted `str(URL)`.
  The password is runtime-only and never logged.
- Result: `LOCAL DEPLOYMENT READY / CLOUD MIGRATION DEFERRED`. Cloud provider,
  region, external backup, credentials, DNS, production deployment and customer
  data remain outside scope.

**更新（2026-09-19，WorkBuddy）**：按 Master Directive 自主推进。已交付——
- `5217ccf`：Phase 16.1 Read-Only Discovery（`docs/v1-release-readiness.md`，无架构 blocker）+ Phase 16.2 收口项 1/2/3（部署 RUNBOOK + 根 README + PostgreSQL 真实备份 pg_dump/psql + 迁移文档一致性 52→58）。
- `3d801f5`：Phase 16.2 收口项 4（登录端点独立防爆破限流，`backend/login_rate_limit.py` 进程内存滑动窗口，窗口内失败超 LOGIN_FAIL_MAX → 429 + Retry-After，成功清零；7 项新测试；全量回归 1134 passed）。
- `9d89842`：Phase 16.2 收口项 5（唯一剩余可选项）——商机/风险/能力匹配浏览器 E2E 扩展（测试资产）。新增 `opportunity-closed-loop.spec.ts`（4 例：企业→作战项目→跨页回流）+ `risk-closed-loop.spec.ts`（3 例：高风险项目→首页风险雷达回流）+ `strategy.spec.ts` 能力匹配用例（1 例）；商务（pricing.spec）与投标（商机 spec 覆盖作战项目 CRUD）已覆盖不重复。E2E 用例 63→71。
- 三提交均已推送（远端==9d89842）并经真实 CI 五道门禁逐 job 验证全绿（test/test-postgres/frontend-test/browser-e2e/docker-build 均 success）。
- **Phase 16.2 全部五项收口完成（1/2/3=5217ccf、4=3d801f5、5=9d89842），Phase 16（V1.0 Release Readiness & Final Acceptance）目标达成**。roadmap 无 Phase 16 之后的已定义强制任务指针。

## Repository

- Repository: `D:\bid-platform\bid-platform`
- Branch: `master`
- HEAD: `de0b073`（Phase 18.5 性能/容量基线，CI 五道门禁全绿；远端同步）
- Working tree: clean（已推送并由真实 CI 五道门禁验证）

## Current Work（最新，2026-09-19）

- Task: **V1.0.0 Formal Release —— COMPLETED / RELEASE VERIFIED**
  - Annotated tag `v1.0.0` 解引用后精确指向 `5203cc97c54e65db02feeb5322b31e1417394e88`。
  - Release workflow `35475070160` 成功；GitHub Release 已创建。
  - 五道 blocking checks 均通过；未执行生产部署、生产数据库迁移或镜像发布。

- Task: **Phase 18.1 / Production Readiness Discovery —— COMPLETED**
  - Discovery matrix: `docs/phase-18.1-production-readiness-discovery.md`.
  - Hard pointers established: 18.2 backup/restore drill, 18.3 observability operations, 18.4 supply-chain/image hardening, 18.5 performance/capacity baseline, 18.6 rollback/DR/RPO-RTO.
  - No production systems or customer data accessed.

- Task: **Phase 18.2 / Backup Operations & Restore Drill —— IMPLEMENTED / LOCAL GREEN**
  - Added an isolated synthetic SQLite drill that exercises application backup and restore, simulates loss, and verifies integrity, marker data, and SHA-256 equality.
  - Added an operations policy/checklist; production scheduling, off-host storage, credentials, and production restore remain external authorization boundaries.
  - Focused: 8 passed. Full/strict: 1145 passed each. Compile: PASS. Real drill: PASS.
  - Next: commit/push/CI acceptance, then Phase 18.3 Observability Operations.

- Task: **Phase 18.3 / Observability Operations —— IMPLEMENTED / LOCAL GREEN**
  - Added `/api/live` without dependency access and `/api/ready` with database-aware HTTP 503 semantics.
  - Dockerfile, Compose and docker-build smoke now use `/api/ready`; legacy `/api/health` remains compatible.
  - Added external sink/probe contract without binding cloud credentials or bypassing tenant/RBAC boundaries.
  - Focused: 58 backend + 5 CI security tests. Full/strict: 1148 passed each. Compile: PASS.
  - Phase 18.2 CI `35480539184` and docker-build `35480539187`: success.
  - Release job 新增 `checks: read`，仅在当前 master SHA 的 `test`、`test-postgres`、`frontend-test`、`browser-e2e`、`docker-build` 五道检查均 completed/success 时允许进入发布步骤。
  - 真实 CI run `35448253505`、docker-build run `35448253611` 全绿。
  - 未创建 tag、GitHub Release、生产部署或镜像发布。
  - 严格 SemVer 版本源：`VERSION`，并校验 frontend package、FastAPI 与 CHANGELOG 一致。
  - tag-only GitHub Release workflow；tag 必须与版本匹配且指向当前远端 `master` HEAD。
  - 只有 release job 拥有 `contents: write`；其他 workflow 仍是顶层 `contents: read`，checkout 不持久凭据。
  - 新增 CHANGELOG 与 Release Runbook；不创建 tag/Release，不涉及部署、镜像发布或业务逻辑。
  - 本地：发布契约 10/10；后端 full/strict **1144 passed**；compile 通过；
    前端 Vitest **155 passed**，typecheck/build 通过。
  - 真实 runner：CI run `35447362786` 四 job 全绿（Browser E2E 71 项）；
    docker-build run `35447362835` 成功。release workflow 已被 GitHub 识别为 active，
    branch push 未触发发布。

- Task: **Phase 18.4 / Supply-Chain & Image Hardening —— COMPLETED（真实 CI 五道门禁全绿）**
  - 受控升级前端构建/开发工具链主版本，清除 Phase 18.1 审计发现的 1 critical / 1 high / 5 moderate：react-router-dom ^6.28.0→^7.18.4、@vitejs/plugin-react ^4.3.4→^6.1.1、vite ^5.4.11→^8.3.0、vitest ^2.1.9→^5.0.1。
  - `npm audit` 由 1c/1h/5m → **0 漏洞**（info/low/moderate/high/critical 全 0）；锁文件 81 条 resolved 均来自 registry.npmjs.org，无异常源。
  - 受控验证（四道前端门禁全绿，非仅写风险接受说明）：tsc --noEmit exit 0；vitest run **155 passed**（9 文件，含 e2e-isolation 隔离守卫 10 项）；vite build exit 0（67 modules）；浏览器 E2E **75 passed**（2.3m，真实写闭环覆盖 react-router v7 路由与 vite8 产物）。
  - 仅改 `frontend/package.json` + `package-lock.json`，零业务源码改动；node_modules 随 npm install 同步至新版本。
  - 提交 614eefa；真实 CI run 35490586760（test/frontend-test/test-postgres/browser-e2e 全 success）+ docker-build 35490586750（success）全绿。

- Task: **Phase 18.5 / Performance & Capacity Baseline —— COMPLETED（真实 CI 五道门禁全绿）**
  - 新增自包含、可复现的 per-endpoint 延迟基线度量层（隔离内存 SQLite + TestClient，零真实库接触）：
    `scripts/ops/perf_baseline.py` 测量核心 HTTP 面（live/health/ready/login/ops.status/ops.metrics）的 P50/P95/P99 + 吞吐，输出 JSON 证据；
    `backend/tests/test_perf_baseline.py` 以 subprocess 驱动脚本并按 JSON 证据断言（镜像 Phase 18.2 备份恢复演练审计契约）。
  - 6 端点全部 200；本地 30 迭代抽样基线：login 最重（p95≈110-165ms，单连接吞吐≈8-9 rps 写会话），ready p95≈6-17ms，ops.metrics p95≈13-28ms，静态探针 <10ms（160-200 rps）。
  - 仅新增测试资产，零业务/运行时改动；不引入性能 SLO 门禁，留待 18.6 以本基线为锚收紧 RPO/RTO/容量阈值。
  - 提交 de0b073；真实 CI 五道门禁（push 后逐 job 核验）全绿。

- Task: **Phase 18.6 / Rollback, DR, RPO-RTO —— COMPLETED / AUTHORIZATION BOUNDARY**
  - Repository evidence and safe procedure recorded in `docs/phase-18.6-rollback-dr-rpo-rto.md`.
  - Approved RPO/RTO, DR topology, off-host encrypted storage, incident ownership and production drills require external authorization.
  - Phase 18 stops at **READY FOR PRODUCTION AUTHORIZATION**; no production system or customer data was accessed.

- Task: **Phase 19.1–19.2 / Production Governance Planning —— COMPLETED / DECISION REQUIRED**
  - Governance options and minimum decision questions: `docs/phase-19.1-production-governance.md`.
  - Proposed topology, environment separation and secret manifest: `docs/phase-19.2-production-topology.md`.
  - Deployment/rollback/go-live runbook: `docs/PHASE-19-RUNBOOK.md`.
  - Non-production artifact dry-run: `scripts/ops/go_live_dry_run.py` → PASS; production_contacted=false.
  - Stop condition: **PRODUCTION GOVERNANCE DECISION REQUIRED**; no production resources or credentials were used.

- Task: **Phase 19.3–19.4 / Backup Contract, Staging/DR Dry-Run & Go-Live —— COMPLETED / DECISION REQUIRED**
  - Added provisional RPO ≤24h, RTO ≤8h, single-region and restore-based DR contracts.
  - Added production configuration schema, incident/escalation template, staging/DR dry-run and go-live checklist.
  - `scripts/ops/production_governance_check.py` PASS; production_contacted=false.
  - Remaining decisions: cloud/provider/region, external storage, real resource sizing, credentials, named on-call contacts and production authorization.
  - Stop condition: **READY FOR PRODUCTION INFRASTRUCTURE DECISION**.

- Task: **Users 页身份桥绑定管理面板（Next ①）—— 已实现，本地全绿，待推送/CI**
  - 收口「/assistant 启用闭环」最后一块：此前 HTTP 面(`518b480`)与 E2E 解锁(`772f7ab`)已证可解锁，但管理入口仅裸 API。
  - 后端新增（最小、复用既有服务层，不新增授权规则）：
    - `tenant.py` `list_tenant_users(db, tid)` + `GET /tenants/{tid}/users`（绑定下拉的 TenantUser 数据源）；
    - `routers/identity_binding.py` `GET /tenants/{tid}/identity-bindings`（每成员关系当前绑定状态，只读）；补 `LegacyUserMembership/TenantUser/User` 导入。
  - 前端：`api.js`/`api.d.ts` 增 5 方法；`Users.tsx` 新增「身份桥绑定管理」面板（状态徽标 + 绑定/解绑/审计弹窗，口令重认证、禁自我签发红线）；`styles.css` 补 `us-binding-hint`/`us-audit-*` 语义类（TD-13 收敛）。
  - 新增 `frontend/tests-e2e/users-identity-binding.spec.ts`（1 用例）：真实浏览器+真实 HTTP——管理员为 member 建 TenantUser → 面板签发绑定 → 状态翻转「未绑定→已绑定 TU#」→ 审计见 bind 事件。不 mock、不构造最终态。
  - 本地验证：后端全量 **1120 passed**（含 3 新增）；`tsc --noEmit` 0；vitest 154/154（含 e2e-isolation 守卫）；E2E assistant-smoke(2)+forward(1)+users-binding(1)=**4/4**；构建 `dist` 后 E2E 绿。
  - `vite build` 后在 `frontend/dist` 跑 E2E（纪律：E2E 跑构建产物）。

- Task: **推送核验 + /assistant 正向解锁闭环 E2E —— CI 五道门禁全绿（真实 runner）**
  - `518b480` + `aa5c535` 已推送（远端复核 == `aa5c535`），CI 全绿：
    test / test-postgres / frontend-test / browser-e2e / docker-build 均 success
    （GitHub API `head_sha` 需完整 40 位 SHA；后台任务中 `git credential fill` 间歇挂起，
    改前台提取令牌写 D 盘文件、后台 Python 读文件规避）。
  - 新增 `frontend/tests-e2e/assistant-forward.spec.ts`（1 用例）：完整正向解锁链路——
    建组织 → 建 TenantUser → 建角色 → 授 `project.read` → 建成员关系（Membership.user_id=TenantUser id）
    → 管理员签发身份桥绑定（member id=3 非自我签发 + 口令重认证）→ member 登录
    → `/assistant` 从「暂不可用 403」变为工具目录可见（`.as-tool-name`）+ 空态任务范围 option。
    前端 token 在 localStorage，`page.request` 需手动附 `Authorization: Bearer`。
  - 本地验证：assistant-smoke(2) + assistant-forward(1) = 3/3 passed、`tsc --noEmit` 0、vitest 154/154。

- Task: **/assistant E2E 补完 + 身份桥暴露面审计 —— E2E 2/2 本地绿（待推送/CI）**
  - WorkBuddy 自 Codex 接棒（HEAD `e68528f`），用户裁定方向：`/assistant` 对话页补完。
  - 审计结论：页面与后端早已 feature-complete（V1.0-83~86），唯一缺口是真实浏览器 E2E。
  - **重大架构发现（确证）**：身份桥唯一写通道 `identity_binding.py`
    （`bind_principal`/`revoke_binding`/`binding_events`，V1.0-51/52）**零生产调用方**——
    无 router/HTTP 端点、Users 页无绑定 UI，唯一引用者 `tests/test_identity_binding.py`。
    真实部署中 `tenant_user_id` 恒 NULL → `resolve_principal` 恒 None →
    `/api/agents/*` 恒 403（fail closed）；**Agent 对话/确认/工作流工具链在生产不可启用**。
    后端 pytest 全绿仅因测试直接向 DB 造桥行。
  - 新增 `frontend/tests-e2e/assistant-smoke.spec.ts`（2 用例，真实浏览器+真实 HTTP+独立临时 SQLite）：
    ① 页面渲染 + 「AI Recommendation ≠ Final」红线横幅 + 无客户端身份/确认字段；
    ② 未绑定主体 fail-closed：403 文案可见 + **零能力泄露**（工具目录/对话区/确认面板全不渲染）。
    正向路径（工具目录/任务范围/确认）如实记 REAL INTEGRATION BLOCKED：需真实桥绑定（无 HTTP 面）、
    task_id 仅由 Workflow 产生、chat 需真实 LLM——不 mock、不绕过。
  - 本地验证：E2E 2/2 passed、`tsc --noEmit` exit 0、vitest 154/154（含 e2e-isolation 守卫）。
  - 提交 `1d909ad`（父 `e68528f`，文件级 staging，`git diff --cached --check` 干净）。
- Task: **身份桥绑定 HTTP 面（收口 V1.0-51/52）—— 已提交 518b480，本地全绿，push 待网络**
  - 新增 `backend/routers/identity_binding.py`：`POST /tenants/{tid}/identity-bindings`（签发）、
    `POST /tenants/{tid}/identity-bindings/revoke`（撤销）、`GET /tenants/{tid}/identity-bindings/events`（审计）。
    **复用既有服务层，不新增任何授权规则**：管理员+目标租户成员+口令重新认证+禁自我签发+冲突检测+append-only 审计；
    操作者身份只取会话（忽略请求体 actor 字段），路径租户与会话租户比对 → 跨租户 404（fail closed）。
  - `main.py`：import + 加入 PROTECTED（全局 `require_password_current`）。
  - 新增 `backend/tests/test_identity_binding_http.py` **10/10**：401 / 非管理员 403 / 口令错 403 /
    自我签发 403 / 非对象体 400 / 跨租户 404 / **签发后 resolve_principal 可解析且
    `/api/agents/{id}/tools` 由 403 变 200**（正向路径解锁）/ 重复签发 409 /
    撤销后立即 fail closed 且审计保留 bind+revoke / events 跨租户 404。
  - 后端全量回归 **1117 passed / 0 failed**。
  - 提交 `518b480`（父 `e6696cb`），文件级 staging。**push 因网络间歇阻断未成功**（已多轮重试）。
  - 待办（下一批）：`/assistant` 正向路径 E2E——经真实端点链建 TenantUser → 建角色 → 授 `project.read`
    → 建成员关系（`Membership.role_code`）→ 签发绑定 → member 登录 `/assistant` 见工具目录；
    可选：Users 页加管理员「身份桥绑定」面板（当前仅 HTTP 可操作）。
  - 上一棒（本批）（/assistant E2E，供追溯）：
  - **REAL INTEGRATION BLOCKED（仅阻塞 push/CI）**：本会话无代理 env、直连 github:443 被墙、
    本机全部代理候选端口拒绝 CONNECT github 域 → 无法 ls-remote/push。待网络恢复后推送
    `git push origin HEAD:refs/heads/master`（非 force，先 ls-remote 核远程==e68528f）并核 CI 五道门禁。
  - 上一棒 Codex 完成（Phase 15 全部，供追溯）：
- Task: **Phase 15.4 / 容器非 root 运行 —— COMPLETED / CI VERIFIED**
  - 新增 `frontend/tests-e2e/scheme-closed-loop.spec.ts`：真实 UI + HTTP 覆盖建项目、建方案模块、
    套用模板重写、人工标记完成、进度与平均进度重算；不直接构造最终态。
  - 上一执行器已完成专项 E2E **5/5** 与 TypeScript 编译；接棒后不重复，补跑 Vitest 全量
    **149/149**。
  - P2-B 候选复核：B6 商务→文件编制当前为静态页，无真实写闭环；B8 AI 评审→评分仿真→人工复核
    必须等待外部 AI 任务回传 `awaiting_review`，本地空库不可真实触发。禁止构造最终态冒充闭环。
  - P2-B9 已提交并推送 `9be3250`。
  - blocking gate 前置审计通过：per-spec 隔离、CI `forbidOnly`、retries 默认 0、失败证据保留；
    移除 browser-e2e job 的 `continue-on-error`，新增 Vitest 结构守卫防止回退。
  - blocking gate 提交 `b9150e8` 已推送；CI run `35296746599` 的 test / test-postgres /
    frontend-test / browser-e2e 四 job 全 success，docker-build run `35296746558` success。
  - Phase 15 候选缺口扫描后选择无架构争议的 15.1：工作流显式只读权限，checkout 不保留凭据，
    增加 Vitest 结构守卫；不改业务、数据库、Tenant/RBAC、AI/MCP 边界或发布行为。
  - 15.1 提交 `4ff3088` 已推送；CI run `35299896757` 四 job 与 docker-build run
    `35299896731` 全 success。
  - 15.2 将六种第三方 Action 固定到官方 tag 当前 commit SHA，并扩展安全结构守卫。
  - 15.2 提交 `209d28c` 已推送；CI run `35303609460` 四 job 与 docker-build run
    `35303609549` 全 success。
  - 15.3 依据最近真实 job 耗时（24 秒~3 分 11 秒），为五个 job 设置 10~15 分钟超时，
    并扩展 CI 安全结构守卫；不改步骤、权限、业务或部署行为。
  - 15.3 提交 `9de1d2d` 已推送；CI run `35322177487` 四 job 与 docker-build run
    `35322177488` 全 success。
  - 15.4 不直接使用 Dockerfile `USER`（会破坏既有 root-owned appdata 卷）；兼容入口仅迁移固定
    `/data` 权属，随后清空附加组并永久降权到 UID/GID 10001，CI 验证真实 PID 1 与 DB 文件归属。
  - 首轮 docker-build 暴露真实失败：裸 `docker run` 未注入 DATABASE_URL，回退到 root-owned
    `/app/bid_platform.db`；修复为镜像默认 `sqlite:////data/bid_platform.db`，与 compose 保持一致，
    不放宽 `/app` 权限、不恢复 root 运行。
  - 修复提交 `5eb5d22` 已推送。docker-build run `35348637739` 全绿，真实容器启动、
    `/api/health`、PID 1 UID 与 SQLite 文件 UID 均通过。
  - CI run `35348637706` 全绿：full regression / strict / compile、PostgreSQL smoke、
    frontend typecheck + Vitest、Browser E2E **63 passed**。

## Next Exact Step

- Phase 17.1 已完成。未经用户明确发布授权，不创建/推送 `v1.0.0` tag，不触发 GitHub Release。

- **当前权威恢复点**：Phase 18 进行中（HEAD `de0b073`，工作树 clean，远端同步）。Phase 18.1 审计✅ / 18.2 备份恢复演练✅ / 18.3 就绪探针与可观测运维契约✅ / 18.4 供应链加固✅（受控主版本升级清零 npm audit 漏洞，真实 CI 五道门禁全绿）/ **18.5 性能/容量基线✅（隔离 per-endpoint P50/P95/P99+吞吐基准，零真实库接触）**；18.6 回滚/DR/RPO-RTO 待推进。
- 16.1 Read-Only Discovery ✅（无架构 blocker）；16.2 Final Acceptance 全部五项收口完成：1/2/3（`5217ccf`）、4 登录防爆破限流（`3d801f5`）、5 商机/风险/能力匹配浏览器 E2E（`9d89842`）。各项均经真实 CI 验证。
- **Phase 16（V1.0 Release Readiness & Final Acceptance）目标达成**：平台可构建、可启动、经 `/api/health` 健康检查；容器非 root；密钥零硬编码；认证/RBAC/身份桥 fail-closed；生产无弱口令演示账号；登录端点防爆破限流；迁移状态机健全且 PG 链路 CI 验证；五道 CI 门禁全绿且 browser-e2e 已 blocking（71 用例）；部署/运维/迁移文档齐备；业务全链路 17 模块均有真实浏览器 E2E 守护。
- **下一 hard pointer（Phase 18 已定义）**：18.6 回滚/DR/RPO-RTO。按 Master Directive §4 自主优先级，Phase 18.5 验收后进入 **18.6 回滚/DR/RPO-RTO**（先做只读发现：定位回滚/灾难恢复入口、定义 RPO/RTO 阈值，以 18.5 基线为锚）。
- 接棒落锁已完成：`.agent/ACTIVE_WRITER` writer=workbuddy / status=ACTIVE / head=614eefa（2026-09-20 WorkBuddy 自 Codex 接棒：Codex 额度耗尽前已完成 npm install 升级，WorkBuddy 补全四道门禁验证 + 提交 `614eefa` + 真实 CI 验收）。

---

## 历史（Phase 10.4 裁决，供追溯）

- Task: **Phase 10.4 架构阻塞 —— 已裁决解除（ADR ACCEPTED，2026-09-14）**
  - WorkBuddy 自 Codex 接棒，对三项 Required Decisions 逐一对照真实代码独立核验后采纳推荐，
    落档 `docs/adr-phase-10.4-workflow-confirmation.md`；discovery 状态改为 RESOLVED。
  - 三项裁决：①工作流运行从**真实 `AITaskPackage.task_id`** 启动（废弃裸
    `workflow:{workflow_id}`，改用服务端生成的 run 级 scope `workflow:{wf}:{run}`）；
    ②**扩展现有 `AgentConfirmation`**（加 workflow_definition_hash / run_id / node_id
    三个 nullable 列 + 索引，表数 **58 不变**，不新建聚合）；③缺/失效写确认 → 节点 FAILED
    **整跑失败**（沿用现状 fail-closed），**不**引入持久化可恢复 `awaiting_confirmation`。
  - 读工具参数绑定采纳 server-owned 受限 DSL（仅 `input` / `dependencies.<node>.output`
    根路径），additive + schema-free。
  - **本批只裁决落档，不改任何运行时 / schema / 模板 / 确认行为，不跑迁移。**
  - 上一棒（Codex）背景，仅供历史追溯：
- 新表 `tender_strategy_versions`（迁移 `125001`，append-only 快照 + `UNIQUE(strategy_id,
  version_no)` + 两索引）；**业务表数 57 → 58**（pg_smoke + 迁移守卫基线已同步）。
- 服务层状态机：`draft → submitted → approved / rejected`（rejected 可修订重提；
  approved 为终态），非法流转给出允许集合并拒绝。
- **红线：AI Recommendation ≠ Approved Strategy**——`approve` 必须携带人工操作者
  `created_by`，缺失即 400；approved 快照只能由显式人工批准产生。

## Current Work

- Task: **Phase 10.4 架构阻塞 —— 已裁决解除（ADR ACCEPTED，2026-09-14）**
  - WorkBuddy 自 Codex 接棒，对三项 Required Decisions 逐一对照真实代码独立核验后采纳推荐，
    落档 `docs/adr-phase-10.4-workflow-confirmation.md`；discovery 状态改为 RESOLVED。
  - 三项裁决：①工作流运行从**真实 `AITaskPackage.task_id`** 启动（废弃裸
    `workflow:{workflow_id}`，改用服务端生成的 run 级 scope `workflow:{wf}:{run}`）；
    ②**扩展现有 `AgentConfirmation`**（加 workflow_definition_hash / run_id / node_id
    三个 nullable 列 + 索引，表数 **58 不变**，不新建聚合）；③缺/失效写确认 → 节点 FAILED
    **整跑失败**（沿用现状 fail-closed），**不**引入持久化可恢复 `awaiting_confirmation`。
  - 读工具参数绑定采纳 server-owned 受限 DSL（仅 `input` / `dependencies.<node>.output`
    根路径），additive + schema-free。
  - **本批只裁决落档，不改任何运行时 / schema / 模板 / 确认行为，不跑迁移。**
  - 上一棒（Codex）背景，仅供历史追溯：
- 新表 `tender_strategy_versions`（迁移 `125001`，append-only 快照 + `UNIQUE(strategy_id,
  version_no)` + 两索引）；**业务表数 57 → 58**（pg_smoke + 迁移守卫基线已同步）。
- 服务层状态机：`draft → submitted → approved / rejected`（rejected 可修订重提；
  approved 为终态），非法流转给出允许集合并拒绝。
- **红线：AI Recommendation ≠ Approved Strategy**——`approve` 必须携带人工操作者
  `created_by`，缺失即 400；approved 快照只能由显式人工批准产生。
- 版本快照 append-only：提交与批准各落一版（payload = 策略字段 + SWOT 全景）；
  `latest_approved_version` 未批准返回 None（下游 fail closed）。
- REST：`POST submit/approve/reject` + `GET versions` + `GET approved-version`。
- 前端：策略列表加状态列；SWOT 面板加提交/批准/驳回 + 版本时间线（带操作者）。
- 测试 +13（服务层 8 + HTTP 5）。本地：后端全量 **1071 passed**、tsc exit 0、
  vitest 78 passed、vite build 通过、真实 uvicorn 冒烟 SMOKE_OK。
- 上一阶段要点（详见 Completed 段）：
  - **Phase 10 全部完成（V1.0-53 / 54）**：身份解析器注入 Workflow + 节点以 TenantUser 主体调用 Agent 工具（`agent.invoke_tool` + `AgentToolBridge`）。
  - **Phase 11.2 / 11.3 完成（V1.0-55 / 56 / 57）**：AI 指标采集时间序列、告警规则（error_rate / p95 / cost + 小样本抑制）。
  - **Phase 13.3 完成（V1.0-58）**：AI 平台配置台（只读，密钥永不外泄红线）+ App 侧边栏污染 bug 修复。
  - **Phase 10.4-F 前端收口（V1.0-59）**：编排画布节点 `config` 编辑（NodeConfigEditor 可达）。
  - **Phase 13.5 前端单测体系（V1.0-60，已提交 29ab3f4 + 推送，CI 四道门禁全绿）**：引入 vitest@^2.1.9，新增三套测试——
    ① `tests/api.test.js`（11 项：api.js 查询串拼装 / 认证头 / 401 与错误语义）；
    ② `tests/components.test.jsx`（9 项：Tag/Bar/Panel/PageTitle/StatCard 渲染）；
    ③ `tests/security-scan.test.js`（8 项：前端源码静态扫描——明文密钥、硬编码令牌、
       绝对本机地址、api_key/secret 赋值，以及对齐后端的「密钥永不入库」红线）。
    配 `vitest.config.js`（node 环境 + 最小 DOM 桩，不引入 jsdom）、`tests/setup.js`，
    以及 CI 新增第四道门禁 `frontend-test`（ubuntu + Node 22 + `npm ci` + `npm test`）。
  → 本地 `npm test` 全绿：**28 passed（3 文件）**，复跑稳定。
  - **Phase 13.2 状态管理（V1.0-61，已提交 `02fa2e2` + 推送，CI 四道门禁全绿）**：引入 `zustand@^5.0.15`（devDependency，生成/更新 `package-lock.json`），新增三个集中式 store——
    - `store/tenantStore.js`：跨页面**唯一租户来源** `currentTenantId`（默认 1）+ `setTenantId`（非法值回退默认，防拼错导致跨租户越权）；纯模块、可在任意层经 `getState()` 安全读取。
    - `store/authStore.js`：集中 `authState`/`user` 与 `validate`/`logout`/`onPasswordChanged`，取代 `App.jsx` 此前散落的 `useState`/`useCallback`；失败一律 **fail-closed**（未登录 / `me()` 抛错 → `login`，绝不伪造就绪态）。
    - `store/observabilityStore.js`：Trace / 指标 / 告警三面板共享的 `filter`/`windowIdx`/`metric` + setters；窗口预设与指标枚举常量一并上移，避免重复定义。
    - 接线：`api.js` 全部 `tenantId = 1` 默认参数（**31 处**）改为读 `tenantStore`（请求体 `tenant_id: 1` 单租户写默认**不动**）；`App.jsx` 接 `authStore`；`Observability.jsx` 接 `observabilityStore` + `tenantStore`（三面板共享同一过滤器/窗口来源）。
  → 新增 `tests/store.test.js`（**13 项**：tenant / observability 纯模块 + auth 经 mock api 验证 fail-closed 语义）；`npm test` 现 **41 passed（4 文件，复跑稳定）**；`vite build` 通过（76 modules）。
  - **Phase 13.4 组件库与设计系统统一（V1.0-62，已提交 `9cc985e` + 推送，CI 四道门禁全绿）**：先量化重复（`kpi-grid` 17 处/15 文件、内联 `gridTemplateColumns` 18 处、`className="empty"` 55 处、「加载中」28 处、内联 style 396 处），再做统一——
    - 新增 `src/theme.js`**设计令牌单一真相来源**：`KPI_DEFAULT_COLS`(6) / `EMPTY_PADDING`(40) / `EMPTY_PADDING_COMPACT`(12) / `LOADING_TEXT` / `ICON_BG`（语义图标底色）/ `STAT_TONE`。
    - `components.jsx` 新增三统一组件：`StatGrid`（cols 默认读令牌，**透传额外样式**如 marginBottom）、`EmptyBlock`（compact 切换内边距）、`LoadingBlock`（统一加载文案）；`StatCard` 默认底色改用 `ICON_BG.neutral`。
    - **真实采用**：15 个页面的 **17 处** `kpi-grid` 块全量改为 `StatGrid`（等价改造，额外样式属性保留；残留 0）；`Observability` 的空态/加载态全量改用 `EmptyBlock`/`LoadingBlock`，图标底色改用 `ICON_BG` 令牌。
    - **修复真实缺陷**：页面引用了 `var(--ic-purple)` 但 `styles.css` **从未定义**该变量（静默渲染为无效色）→ 补齐 CSS 令牌并纳入 `ICON_BG`。
    - 新增 `tests/design-system.test.js`（**9 项**）守卫「JS 令牌 ⇄ CSS 定义」一致性：KPI 列数/空态 padding 与 CSS 解析值相等、`ICON_BG` 与 CSS 已定义 `--ic-*` 一一对应、**源码引用的每个 `--ic-*` 都有定义**（直接防上述缺陷复发）、页面无散写 `kpi-grid`、新组件均被真实使用（防「加了不用」）。
  → `tests/components.test.jsx` 增 8 项（StatGrid/EmptyBlock/LoadingBlock 渲染契约）；`npm test` 现 **58 passed（5 文件）**；`vite build` 通过（77 modules）。
  - **Phase 13.4 收尾（V1.0-63，已提交 `0e5c104` + 推送，CI 四道门禁全绿）：空态/加载态/表格空态全面收敛**——
    - `theme.js` 增表格空态令牌 `EMPTY_ROW_PADDING`(26) / `EMPTY_ROW_PADDING_COMPACT`(12)。
    - `components.jsx` 新增 `EmptyRow`：统一取代 `<div className="empty-row">` 与手写
      `<tr><td colSpan={n}>` 包裹（传 `cols` 自动渲染 tr/td）。
    - **真实采用**：25 个页面的 **49 处** `className="empty"` → `EmptyBlock`/`LoadingBlock`（残留 0，
      含 `GlobalSearch.jsx` 在 `src/` 根的那处）；8 个页面 **14 处** `className="empty-row"` → `EmptyRow`（残留 0）。
      转换保留 JSX 表达式（如 `⚠️ {error}`）、`<br />` 换行与额外样式（如 `style={{color:'var(--red)'}}`）。
    - 边界处理：`Users.jsx` 的空态内是加载 spinner（非文本）→ 手工改为 `<EmptyBlock><div className="spin dark"/></EmptyBlock>`
      （保留 spinner 视觉，消除裸 class）；`padding: 10` 归一到 `compact`(12)。
    - 守卫升级：`tests/design-system.test.js` 增 3 项（页面无散写 `empty` / `empty-row`、`EMPTY_ROW_PADDING`
      与 CSS 解析值一致）→ 12 项；`tests/components.test.jsx` 增 3 项 `EmptyRow` 契约 → 20 项。
  → `npm test` 现 **64 passed（5 文件）**；`vite build` 通过（77 modules，产物 341.9 KB，较上版更小）。
  - **Phase 13.1 TypeScript 渐进迁移（V1.0-64，已提交 `c9067fe` + 推送，CI 四道门禁全绿）——首批类型化**：
    - 引入 `typescript@^5.9.3`（devDependency）+ `tsconfig.json`：
      **`allowJs: true` + `checkJs: false` + `noEmit`** 的增量策略——只检查 `.ts`，
      既有 `.js/.jsx` 全部不受影响，构建仍走 Vite/esbuild，**零运行时改动**。
      `strict` + `noUnusedLocals/Parameters`、`moduleResolution: Bundler`、`jsx: react-jsx`。
    - 类型化首批 4 个纯逻辑模块（无 JSX，风险最低）：`src/theme.ts`（令牌 `as const` +
      派生 `IconBgName`/`IconBgToken`/`StatTone` 类型）、`src/store/tenantStore.ts`
      （`TenantState`）、`src/store/observabilityStore.ts`（`ObsFilter`/`ObsWindow`/
      `ObservabilityState`）、`src/store/authStore.ts`（`AuthStateName` 联合类型/`AuthUser`/
      `AuthStore`）；原 4 个 `.js` 已删除。
    - 导入路径统一改为**无扩展名**（`'./theme'`/`'../store/authStore'` 等），
      Vite、Vitest、tsc 三方解析一致。
    - 新增 `npm run typecheck`（`tsc --noEmit`），并在 CI `frontend-test` 门禁中
      于单测**之前**执行（类型错误优先于测试失败暴露）。
  → 验证：`npm run typecheck` **exit 0**；`npm test` **65 passed**（较 V1.0-63 的 64 无回归，
    组件/守卫测试全部复用通过）；`vite build` 通过（77 modules）。
- Base HEAD: `acf89f4`（V1.0-59，Phase 10.4-F 前端收口）
- Last Successful Action: V1.0-60 已推送 origin/master（`acf89f4..29ab3f4`）；CI 四道门禁（test / test-postgres / frontend-test / docker-build）全绿——前端 28 passed、后端 968 回归不受影响。

## Next Exact Step

**当前权威恢复点**：V1.0-92（Phase 12.6）已提交并推送 `b0beb7f`。
Phase 12.1~12.6 已全部完成，业务表数仍为 58。

**下一硬性项扫描结果**：Phase 10.4 的 **ARCHITECTURE BLOCKER 已解除**——
三项架构裁决全部采纳推荐并落档
`docs/adr-phase-10.4-workflow-confirmation.md`（ACCEPTED，2026-09-14）；
discovery 已标 RESOLVED。

**✅ Phase 10.4-G 已全部完成（本地，2026-09-14）—— 四小批均已独立测试 + 提交：**

| 批次 | 内容 | commit |
|---|---|---|
| G1 | run 级 scope `workflow:{wf}:{run}` + 真实 `AITaskPackage`（`/run` 创建，agent="" 最小权限） | `4dd0e19` |
| G2 | `AgentConfirmation` 扩展 `workflow_definition_hash/run_id/node_id` 三 nullable 列 + 索引（迁移 `127001`，**表数 58 不变**） | `ff12015` |
| G3 | server-owned 读工具参数绑定 DSL（`$bind`，仅 `input` / `dependencies.<node>.output` 根路径，深度/尺寸上限，失败即节点 FAILED） | `cd8731f` |
| G4 | 写工具两步可信确认：`POST /confirmations/prepare`（服务端解析节点+参数+建 scope+按 `def_hash+run_id+node_id` 签发）→ `POST /confirmations/execute`（只收不透明 `confirmation_id`，重载快照 + 坐标校验 + 单次消费 + verifier 注入执行） | 本批提交 |

**G4 关键实现约束（踩坑实录，后续执行器必读）**：
- `consume_workflow_confirmation` **禁止用 `query.update()` 批量 Core 写**——工作流端点挂
  `require_legacy_tenant`（租户 scoped 会话守卫）会抛 `LegacyTenantDenied` → 全局 handler 吞成
  404「资源不存在或不属于当前租户」，极难定位。必须沿用 `execute_confirmed` 同款
  **行锁 `with_for_update()` + validated ORM 对象赋值**（见 `agent_confirmation.py:242` 注释）。
- prepare/execute 的请求体需在**顶层**带 `node_id`（目标写节点），与 `nodes[].node_id` 区分。
- 写工具执行产物恒 `final=False`（Recommendation ≠ Final，冻结边界）。
- 未引入 `awaiting_confirmation` / durable workflow；缺确认即拒绝且**零写副作用**（已测 Job 计数不变）。

**✅ 推送与 CI 已完成（2026-09-14 晚）**：`be1497f..eba853e` 已推送 origin/master
（远程 SHA 与本地 HEAD 一致，已核 `git ls-remote`；推送遇间歇 502，重试第 3 次成功）。
**CI 四道门禁全绿**——`CI` run `34861226230`：test / test-postgres / frontend-test 均 success；
`docker-build` run `34861226221`：success。
**→ Phase 10.4-G 状态：最终 ACCEPTED**（本地验收 + 真实 CI 双通过）。
临时脚本与含凭据文件已清理，工作树干净。

以下为 G 开工前的原始计划（已全部落地，保留作历史依据）：
严格按 ADR 顺序落地，建议拆为可分别 CI 绿的小批：

1. **决策1 Task Scope**：workflow 执行入口为每次 run 建/复用真实 `AITaskPackage`，
   scope id = `workflow:{workflow_id}:{run_id}`（替换 `routers/workflow.py:232` 的裸
   `workflow:{workflow_id}`）；`allowed_context` 由服务端按 input 最小权限组装。
2. **决策2 凭据扩展**：迁移给 `agent_confirmations` 加
   `workflow_definition_hash / workflow_run_id / workflow_node_id`（nullable）+
   `(tenant_id, workflow_run_id, workflow_node_id)` 索引；**表数 58 不变（仅加列）**，
   同步迁移守卫（列零漂移，不改表计数）；普通确认三列 NULL 不回填。
3. **读工具绑定 DSL**：仅允许 `input` / `dependencies.<node>.output` 根路径，执行前解析 +
   尺寸/深度上限 + JSON Schema 校验；保留确定性 `bid.stage.*`，另设读工具节点。
4. **写确认两步流 + 决策3**：prepare/confirm（服务端解析参数/主体、建 package、绑定
   definition_hash+node_id+参数快照、签发）→ execute（只收不透明 confirmation_id，重载快照、
   重验 RBAC/Task Scope、单次消费、注入 workflow context）；缺/失效确认 → 节点 FAILED
   整跑失败且无任何写副作用；不实现可恢复 awaiting_confirmation。

开工前置（ADR §7）：干净库 upgrade/downgrade、改 DAG/节点/参数/跨主体/跨租户/跨 Agent/
过期/重复消费全拒绝、写节点无确认零副作用，五类用例先成矩阵再落迁移。
在实现前仍不得把静态 `tool_binding` 冒充真实执行，也不得信任客户端 `confirmation_ref`。

V1.0-92 验收：focused 40 passed；后端 full 1082 passed；strict warning run 1082 passed
（仅排除仓库既有第三方 deprecation/resource-warning 类）；
前端 typecheck、78 tests、build 全绿；独立临时库真实 uvicorn HTTP 链路通过；
迁移 126001 upgrade/downgrade/re-upgrade 与 58 表零漂移守卫通过。

内联样式挂账 TD-13（不占主线）。

下方保留 V1.0-80 交接时的侦察记录，仅作历史依据：

**✅ Phase 13.1 前端 TypeScript 渐进迁移 —— 已全部完成（V1.0-74~80 收口）**：
`frontend/src/pages` **31 个页面全部 .tsx，0 个 .jsx**；tsconfig 已收紧（V1.0-80 启用 `noUncheckedIndexedAccess`）。
V1.0-74~80 全部已推送 origin/master，每批 CI 四道门禁全绿。

**下一阶段（roadmap 已校准）：Phase 9.3 — 对话式投标助手（V1.0-81 起步）。**

阻塞已解除（身份桥 V1.0-50~54）。以下为**已侦察确认**的关键事实，下一执行器可直接开工：

- **Agent 框架已备**：`backend/ai/agent/`（`AgentRuntime.execute`/`execute_tool`/`list_tools`、
  `AgentRegistry`、`AgentToolRegistry`、`AgentToolExecutionContext`）；`backend/ai/agent/bid_tools.py`
  提供 `build_bid_agent_runtime(db, confirmation_verifier=...)` + 4 个投标工具
  （`bid.project.lookup` / `bid.product.search` / `bid.cost.calculate` / `bid.task.create`）。
- **身份桥唯一入口**：`backend/identity_bridge.py: resolve_principal(db, user_id, tenant_id) -> TenantUser|None`（全 fail closed）。
  **禁止**按 id/名称猜测或静默建成员关系；`permissions_of_user` 按 **TenantUser 主键**查权限，传 legacy `User.id` 会数字碰撞越权。
- **桥接样板**：`backend/agent_tool_bridge.py`（`AgentToolBridge.invoke` 已示范
  「principal_id → `AgentToolExecutionContext(user_id=principal_id)` → `runtime.execute_tool`」，本模块允许 import 数据层与 agent 实现）。
- **⚠️ AI 层不支持原生工具调用**：`ai/entities.AIRequest` 无 `tools`/`tool_choice`；`routers/ai.py` 现仅
  knowledge-sources / config / test / documents / rewrite / strategy。→ 编排须走**JSON 结构化决策**（沿用
  `chat_json` 口径：让模型输出 `{tool,arguments}` 或 `{reply}`），由服务端执行工具后回灌，有界轮次。

**V1.0-81 建议范围**（先做 A，再做 B）：

- **A（低风险，建议先做）**：**Agent 工具目录 HTTP 面** `GET /api/agents/{agent_id}/tools`（PROTECTED、租户隔离）——
  先 `resolve_principal` 解析主体，**未绑定 → 403（fail closed）**；再返回该 agent 对该 tenant 的可用工具元数据
  （name / description / risk / 入参 schema）。**不调用 LLM**，可纯后端 pytest 覆盖。
- **B（对话闭环）**：`POST /api/agents/{agent_id}/chat` —— system（含工具目录）+ 用户消息 → 模型输出 JSON 决策 →
  服务端经 `AgentRuntime` 以 principal 执行工具（有界轮次）→ 返回 `{reply, tool_calls[]}`；写操作无确认器时 fail closed。
- 前端 `/assistant` 对话页（可选，随后续增量）。

**验证**：新增 pytest（A 面建议 ≥8 项：未登录 401 / 未绑定 403 / 跨租户 / 工具元数据正确 / 有界轮次 / 写操作 fail closed）；
本地跑**新增测试文件**；CI 四道门禁全绿；前端改动须 `tsc --noEmit` exit 0。
**纪律**：沿用反脆弱 Git 流程（写完即 `git add`、`node fs.unlinkSync` 删源文件、`git show :file` 校验 staged blob）；
禁假成功（须真实启动 + 真实请求）；每批 code commit + docs checkpoint。

**前端可选项（非阻塞）**：内联样式收敛（约 380 处）；`src` 根非页面 JS 收口（可选）。
**回归基线**：后端 968 passed；前端 typecheck（含 `noUncheckedIndexedAccess`）exit 0 + vitest 71。
3. **剩余内联样式收敛**：内联 style 约有 380 处，可继续按页抽离。
4. 回归基线：后端 968 passed；前端 typecheck exit 0 + vitest 71（CI frontend-test 复核通过）。

Phase 10.4 遗留（未做，独立小 TASK，不阻塞主线）：
- 投标流程模板（`bid_workflow.py`）挂接工具节点；
- 写操作在编排场景下的可信确认通道（`confirmation_ref` 来源）。

## Completed In Current Task

- **V1.0-86（COMPLETED，commit `2fd40cb`）**：内联样式收敛首批——Assistant 页 31 处 → 0。
  - `styles.css` 新增 `as-*` 语义类 27 个（`as-layout`/`as-bubble*`/`as-card*`/`as-pre`/`as-note` 等）。
  - 顺带修复真实缺陷：`color: var(--cyan)` 引用未定义变量静默失效（同 V1.0-62 `--ic-purple` 类）→ `var(--primary)` 兜底。
  - `tests/design-system.test.js` 新增「内联样式收敛」describe +2 守卫：Assistant 内联清零、
    `as-*` 类与 CSS 定义一一对应（后续每页复制该范式）。
  - 本地：tsc exit 0、vitest **78 passed**、vite build 通过（JS 356.91 KB / CSS 31.36 KB）。
- **V1.0-85（COMPLETED，commit `0f63591` + checkpoint `a5a2b85`，CI 四道门禁全绿）**：
  确认闭环前端接入 `/assistant`——「写工具人工确认」面板（两步签发/执行 UI），
  客户端只回传 `confirmation_id`；api.js/api.d.ts 新增两方法与契约类型；
  守卫测试 +2；**Phase 9（AI Agent）9.1~9.4 全部收官**。
  - `api.js`/`api.d.ts`：新增 `issueAgentConfirmation`/`executeAgentConfirmation` 与
    `AgentConfirmationIssued`/`AgentExecutionResponse` 契约类型。
  - `Assistant.tsx`：右栏新增「写工具人工确认」面板（具名导出 `ConfirmationPanel` 供单测）——
    选写工具（risk ≠ read）+ JSON 参数（≤8000 字符、本地预检对象）→ ① 签发凭据
    （展示工具/过期时间/服务端固化参数快照）→ ② 单次执行（只回传 `confirmation_id`，
    展示执行结果并标注 AI Recommendation 非 Final）；执行失败时凭据已消费，本地状态复位。
  - 守卫测试 +2：空态、两步流程与「无 principal_id/confirmation_ref/tenant_id/user_id
    输入」红线断言；vitest **76 passed**、`tsc --noEmit` exit 0、`vite build` 通过。
- **V1.0-84（COMPLETED，commit `084ca7d` + `081fd8a` + checkpoint `e9efb01`）**：
  Phase 9.4 写工具可信人工确认机制——签发/执行两步确认闭环 + `agent_confirmations`/
  `agent_confirmation_events` 两表（Alembic 94a001）+ 16 项新测试；本地后端全量 1018 passed；
  真实 uvicorn + 临时 SQLite HTTP 冒烟全过；CI 抓出 pg_smoke 硬编码 54 表断言（→56）已修。
- **V1.0-82（COMPLETED，commit `028dba0`）**：新增 `POST /api/agents/{agent_id}/chat`；
  模型决策严格二选一、最多 3 次工具调用，服务端主体与工具安全链不可绕过，客户端身份/确认字段无效，
  返回始终 `final=false`。专项 20、full/strict 1000、compile、前端 71 与真实 HTTP 503 通过；
  本机模型未配置，真实模型调用标记 `REAL INTEGRATION BLOCKED`，未用 fake 冒充。
- **V1.0-81（COMPLETED，commit `036fbe5`）**：新增 `agent_console.list_agent_tools` 与
  `GET /api/agents/{agent_id}/tools`。服务端会话 User + 已授权 tenant 经身份桥解析 TenantUser；
  未绑定 403、跨租户 404、未知 Agent 404；只返回 4 个声明工具的安全元数据，不执行工具、不写库。
  新增 9 项隔离测试；全量/strict 均 989 passed；真实 uvicorn HTTP 健康、登录、目录 200、未登录 401。

- **V1.0-80（Phase 13.1 收尾：启用 noUncheckedIndexedAccess 收紧 TS 配置，已提交 `3665cc3` + 推送，CI 四道门禁全绿）**：
  `pages` 下 31 个 `.tsx` / 0 个 `.jsx`（页面迁移 100% 完成）后，tsconfig 新增 `noUncheckedIndexedAccess: true`。
  实测仅暴露 4 处遗留索引越界，零行为改动修复：`CostCenter`（导入方式单选数组断言 `as [string,string][]`）、
  `Observability`（`WINDOWS[windowIdx]?.window_minutes` / `?.label`）、`WorkflowDesigner`（`nodes[0]?.node_id ?? null`）。
  本地 `tsc --noEmit`（含新开关）exit 0。
- **V1.0-79（Phase 13.1 Batch C 第十二小组：WorkflowDesigner 迁移 TSX —— 最后一页，已提交 `c650977` + 推送，CI 四道门禁全绿）**：
  `WorkflowDesigner.jsx`(534) → `.tsx`，`App.jsx` 一处导入去扩展名；git 识别 1 rename（82%）。视觉/HTTP/认证行为零改动。
  类型化要点：`computeLayers` 用 `new Map<string,WfNode>(... as [string,WfNode])`、`byId.get(id)?.depends_on`；
  新增 `WfNode/WorkflowDef/WorkflowCatalog/ActionInfo/ConditionInfo/TemplateInfo/RunNode/ValidateResult/RunResult/TemplateInstantiateResult` 视图模型；
  `getWorkflowTemplates` 契约声明 `UnknownRecord[]` 但运行时取 `r.templates` → 断言 `{ templates?: TemplateInfo[] }`；
  `NodeConfigEditor` 形参 `action:string/config?:UnknownRecord/onChange`；`payload(): UnknownRecord`；`doRun` 的 `input: unknown`。
  本批 `tsc` **一次通过**。
- **V1.0-78（Phase 13.1 Batch C 第十一小组：PlatformConsole 迁移 TSX，已提交 `0f9ec33` + 推送，CI 四道门禁全绿）**：
  `PlatformConsole.jsx`(408) → `.tsx`；git 识别 1 rename（82%）。为守「单文件小批次」把原计划的
  `PlatformConsole + WorkflowDesigner` 拆为 V1.0-78 / V1.0-79。类型化要点：`aiPlatformConfig/aiPlatformUpdate`
  返回 `AiPlatformConfigResponse`（缺 `summary`/`config`）→ 边界 `as unknown as PlatformConfig`；`GatewayTopology`
  的 `box/arrow` 形参类型化；`providerEdits/modelEdits: Record<string, ProviderEdit/ModelEdit>`；`saveRouting`
  的 `payload: UnknownRecord`；`routing` 读取用 `data.routing?.x || ''`。本批 `tsc` **一次通过**。
- **V1.0-77（Phase 13.1 Batch C 第十小组：ProjectDashboard/Observability 迁移 TSX，已提交 `fdd6ee5` + 推送，CI 四道门禁全绿）**：
  `ProjectDashboard.jsx`(318) → `.tsx`、`Observability.jsx`(355) → `.tsx`，`App.jsx` 两处导入去扩展名；
  git 识别 2 rename（Observability 76% / ProjectDashboard 81%）。视觉/HTTP/认证行为零改动。
  类型化要点：ProjectDashboard——`useDashboard` 返回 `UnknownRecord` → 整页收窄为 `DashboardData`、
  `CATS as const` 使中文键对象 `catCur/catTarget/catMax` 以联合键索引、`ProjectRow/TaskRow/ResultRow extends UnknownRecord`
  （作 `FormModal initial` 需隐式索引签名）、**移除未使用的 `Modal` 导入**、`taskEditing` 联合态 `else if` 收窄；
  Observability——`MetricsChart` 形参类型化（`MetricBucket` 带索引签名以支持 `d[metric]`）、
  局部视图模型 `TraceRow/TraceSummary/AuditRow/AlertsView/MetricsData`（后端 `AiAlerts` 的 `sample` 字段不在契约内，故页面自定义）、
  `WINDOWS[windowIdx]`/`SERIES_METRICS` 复用 store 导出、分桶组映射用联合键数组断言、
  `activeFilter`（`Record<string,string>`）→ `QueryParams`、trace 详情字段数组断言 `[string, unknown][]`。
  本批 `tsc --noEmit` **一次通过**。
- **V1.0-76（Phase 13.1 Batch C 第九小组：SolutionWorkspace/BidDocAnalysis 迁移 TSX，已提交 `6722667` + 推送，CI 四道门禁全绿）**：
  `SolutionWorkspace.jsx`(188) → `.tsx`、`BidDocAnalysis.jsx`(296) → `.tsx`，`App.jsx` 两处导入去扩展名；
  git 识别 2 rename（BidDocAnalysis 85% / SolutionWorkspace 68%）。视觉/HTTP/认证行为零改动。
  类型化要点：SolutionWorkspace——`sol/secForm/writeForm` 多处可空 → 各 handler 前置 null 守卫收窄、
  `SEV_TONE: Record<string,string>`、`runReview/runSim` 返回值就地收窄为 `{ id: number }` 再取详情、
  `risk_items` 统一用 `(x || [])` 以通过 TS 收窄；BidDocAnalysis——新增
  `AnalysisResult/ProjectInfo/ScoreItem/RiskItem/TaskItem/ApplyResult` 视图模型、`CitationText` 用其 `.d.ts`
  （`import CitationText, { type CitationItem }`）、`KnowledgeSourcePicker.jsx` 无 `.d.ts` 经 allowJs 推断、
  `aiCfg: UnknownRecord` 以免 `setAiCfg` 与 `getAIConfig().then/onSaved` 双向赋值冲突、`cited()` 形参收窄为
  `string|null|undefined`、`ScoreItem.category`/`TaskItem.status` 设必填（否则动态索引报错）、
  `e.target.files?.[0]` 处理 `FileList|null`、`fileRef.current?.click()`、只写死状态 `fileName` 用 `const [, setFileName]`、
  `onDrop` 形参用 react 的 `DragEvent<HTMLDivElement>`。本批 `tsc --noEmit` **一次通过**。
- **V1.0-75（Phase 13.1 Batch C 第八小组：StrategyWorkspace/ScoringWorkspace 迁移 TSX，已提交 `8523234` + 推送，CI 四道门禁全绿）**：
  `StrategyWorkspace.jsx`(140) → `.tsx`、`ScoringWorkspace.jsx`(133) → `.tsx`，`App.jsx` 两处导入去扩展名；
  git 识别 2 rename（ScoringWorkspace 77% / StrategyWorkspace 70%）。视觉/HTTP/认证行为零改动。
  类型化要点：StrategyWorkspace——`CS_LABEL: Record<string,string>`、`type SwotKey` 联合类型 +
  `swotKeys: SwotKey[]` + `swotLabel: Record<SwotKey,string>`、SWOT 元组数组显式标注
  `[string, SwotItem[]|undefined, SwotKey, string, string][]`（否则解构出的 `key` 不可作 React key）、
  `SwotData` 四键可选故 `swot[k]` 无需索引签名、`addSwot` 经 `sid` 守卫收窄；
  ScoringWorkspace——`ScoreItemRow.weight/max_score` 设为必填 `number`（否则 `current_score * it.weight` 报可能 undefined）、
  `window.prompt` 默认值改 `String(item.current_score ?? '')`（符合 `string` 形参）、`createItem/setScore` 经 `cardId` 守卫收窄。
  本批 `tsc --noEmit` **一次通过**（无修复）。删除源文件用 `node fs.unlinkSync` + `git add`（未用 `git rm`）；
  `App.jsx` 经 `git show :file` 校验 staged blob。
- **V1.0-74（Phase 13.1 Batch C 第七小组：Users/TenderCenter 迁移 TSX，已提交 `1cb8170` + 推送，CI 四道门禁全绿）**：
  `Users.jsx`(195) → `Users.tsx`(226)、`TenderCenter.jsx`(220) → `TenderCenter.tsx`(281)，
  `App.jsx` 两处导入去扩展名；git 识别 2 rename（Users 82% / TenderCenter 75%）。视觉/HTTP/认证行为零改动。
  类型化要点：Users 页内定义 `UserRow`（含 `created_at`，`AuthUser` 无此字段且**不扩张共享契约**）与 `UserForm`，
  `getUsers()` 返回 `AuthUser[]`，边界 `as unknown as UserRow[]` 收窄（否则渲染 `created_at` 为 `unknown` 报错）；
  TenderCenter 的 `TENDER_FIELDS: FormField[]`、`STATUS_TONE/STATUS_LABEL: Record<string,string>`（支持 `t.status` 动态索引）、
  五个视图模型（TenderRow/Section/Requirement/Document/Detail）、三个 `list*` API 边界收窄、
  `FormModal` 的 `onSubmit(form: UnknownRecord)` 回调形参显式标注（否则 noImplicitAny）、
  `detailId` 经 `if (detailId == null) return` 守卫收窄为 number。**tsc 抓出并修复 1 处**：
  `UserModalProps.user` 必填 → 可选（新建分支 `<UserModal onClose onSaved />` 不传 user）。本地 typecheck exit 0。
  删除源文件用 `node fs.unlinkSync` + `git add` 记录（**未用 `git rm`**）；`App.jsx` 变更经 `git show :file` 校验 staged blob。
- **V1.0-73（Phase 13.1 Batch C 第六小组：三页迁移 TSX + CitationText 契约，本次提交）**：
  `InquiryCenter`(146) / `CostCenter`(180) / `SchemeCenter`(189) 由 `.jsx` 迁移为 `.tsx`，
  `App.jsx` 三处导入去扩展名；沿用 V1.0-70 约定，视觉/HTTP/认证行为零改动。
  类型化要点：`InquiryCenter` 的 `q`/`filtered`/`list` 视图模型（搜索关键字 + 过滤结果 + 列表项）；
  `CostCenter` 的 `EditableCell { v, raw }` + `Summary { base, adj, delta }`（单元格就地编辑 + 汇总）；
  `SchemeCenter` 的 `SchemeModule extends UnknownRecord`（需作 `FormModal initial`）+ `RewriteData`
  （`title`/`content`/`outline`/`key_points`/`materials_needed` 视图模型）+ `RewriteState { module, data }`。
  **新增契约 `CitationText.d.ts`**（与 `components.d.ts` 同模式）：为无类型声明的 `CitationText.jsx`
  补 `CitationItem` / `CitationTextProps`，消除 `SchemeCenter` 中 `citations` 被推断为 `never[] | undefined`
  的问题。  **tsc 抓出 1 处并修复**：`SchemeCenter` `RewriteData.citations?: unknown` 无法赋值给
  `CitationTextProps.citations?: CitationItem[]` → 改为 `CitationItem[]`（同时消除
  `CitationItem` 未使用告警）。本地 typecheck exit 0。
  **⚠️ 提交后 CI `docker-build` 失败复盘（关键）**：首版提交 `722d0d2` 的 `App.jsx`
  仍含 `import SchemeCenter from './pages/SchemeCenter.jsx'` / `CostCenter.jsx`（仅
  `InquiryCenter` 去扩展名生效）——即 3 处去扩展名编辑中 **2 处因 D: 挂载闪断未落盘**，
  但 `SchemeCenter.jsx`/`CostCenter.jsx` 已按 node 删文件法删除入 index →
  vite build 报 `Could not resolve "./pages/SchemeCenter.jsx" from "src/App.jsx"`。
  **修复（同批补交）**：以 node 直写 App.jsx 替换 2 处残留 `.jsx` 导入（`git show :file`
  校验 staged blob 已修正），与已存在的 `InquiryCenter` 一致；另确认其余 `.jsx` 导入均指向
  **尚未迁移**的页（ProjectDashboard / BidDocAnalysis / Users / TenderCenter / 三个 Workspace /
  Observability / PlatformConsole / WorkflowDesigner），无同类隐患。
- **V1.0-72（Phase 13.1 Batch C 第五小组：四页迁移 TSX，本次提交）**：
  `Home`(125) / `ProjectCenter`(135) / `SourcingCenter`(135) / `RetrospectiveCenter`(136) 由 `.jsx`
  迁移为 `.tsx`，`App.jsx` 四处导入去扩展名；沿用既有约定，视觉/HTTP/认证行为零改动。
  类型化要点：`HomeData`（kpis/projects/risks/suggestions/stats/recent 六段视图模型）+ `MiniChart`
  的 `StatPoint[]`；`ProjectCenter` 因 `useProjects` 契约只声明 id/name，本页显式定义 `ProjectRow`
  视图模型并 `as unknown as`（**不扩张共享契约 Project**）；`counts` 标注 `Record<string, number>`
  以支持中文键索引；`SourcingCenter` 的 `Editing { product, spec? }` 表达「新增/编辑指标」；
  `RetrospectiveCenter` 把 `runFlywheel`/`depositKnowledge` 返回就地收窄为 `FlywheelResult`/
  `DepositResult`。**tsc 抓出 1 处并修复**：`Home` 的 `setQ` 从未使用（原 JSX 未接搜索框，
  q 恒空串）→ 只取 `const [q] = useState('')` 并注释说明。本地 typecheck exit 0。
  **流程改进**：本批弃用 `git rm`（几乎必触发 SIGTERM 半套用 + 误删无关文件），
  改用 **node `fs.unlinkSync` 删文件 + `git add <path>` 记录删除**，全程零附带损伤。
- **V1.0-71（Phase 13.1 Batch C 第四小组：四页迁移 TSX，已提交 `83e3c3b` + 推送，CI 四道门禁全绿）**：
  `AITaskCenter`(117) / `ScoreCenter`(122) / `EnterpriseCenter`(120) / `StrategyCenter`(121) 由 `.jsx`
  迁移为 `.tsx`，`App.jsx` 四处导入去扩展名；沿用 V1.0-70 约定，视觉/HTTP/认证行为零改动。
  类型化要点：`Job`/`JobResult`/`Review`（AI 确收，`humanReviewJob` 返回就地收窄为
  `{ final_version?: number | null }`）、`ScoreItem extends UnknownRecord`（需作 `FormModal initial` /
  api payload，接口默认无隐式索引签名，故显式 extends）、`editing: ScoreItem | 'new' | null` 联合态、
  `StrategyState { s, data }` + `saveStrategy` 内 `if (!result) return` 守卫。
  **tsc 抓出 5 处并修复**：`ScoreCenter` 未使用的 `Panel` 导入；`StrategyCenter`
  `data.actions?.length > 0` 无法让 TS 收窄 → 改 `data.actions && data.actions.length > 0`（语义等价）。
  本地 typecheck exit 0。
- **V1.0-70（Phase 13.1 Batch C 第三小组：五页迁移 TSX，已提交 `c608172` + 推送，CI 四道门禁全绿）**：
  `KnowledgeBase`/`SelectionCenter`/`ResultsCenter`/`AnalyticsCenter`/`BidProjectCenter` 五页由 `.jsx`
  迁移为 `.tsx`（沿用 V1.0-67/68 约定：无扩展名导入、`type`/`interface`、`export default function`），
  `App.jsx` 五处导入去 `.jsx` 扩展名，视觉/HTTP/认证行为零改动。类型化要点：
  每页定义视图模型接口（`Product`/`Spec`、`DashboardProduct`、`ResultSummary`/`ResultItem`、
  `StatsResponse`/`TrendPoint`、`BidProject`/`Enterprise`）+ 在 API 边界 `as unknown as` 收窄
  （`api.d.ts` 契约维持 `UnknownRecord` 不动）；`WEIGHTS`/`sourcingTag` 显式类型；
  `FormModal` 表单字段走 `FormField` 契约。**顺带补契约**：`components.d.ts` 的 `FormField` 增
  `full?: boolean`（运行时早已支持、契约漏声明）。迁移中 `tsc --noEmit` 抓出并修复 3 处
  （`full` 缺契约、两处未使用导入）；最终本地 typecheck **exit 0**。
  验证边界：本沙盒 `wsl.exe` 黑名单阻断 `npm ci`，vitest/build 交由 CI frontend-test 验收。
- **V1.0-68（Phase 13.1 Batch C 第二小组：最小页面功能组，已提交 `825de88` + 推送，CI 四道门禁全绿）**：
  将 `TemplatesCenter`(33 行) / `AnalysisCenter`(40) / `DocumentsCenter`(45) 三页迁移为 TSX
  （合计约 118 行，为剩余页面中最小、依赖最少的一组），原 3 个 `.jsx` 删除、`App.jsx` 导入改为
  无扩展名（沿用 V1.0-67 约定）。类型化要点：`TemplateCategory`/`DocStatus` 联合类型 +
  `Record<…, string>` 标签映射（替代此前散写的对象字面量）、`ScoreItem` 结构 +
  `useDashboard` 返回 `UnknownRecord` 处的显式收窄、`AnalysisCenterProps.cat` 限定为
  `'技术' | '商务' | '价格'`。运行时行为零改动（视觉 / HTTP / 认证均不变）。
  新增 `tests/static-pages.test.tsx`（3 项）：模板页渲染全部 8 个条目；另两页在无数据时
  走加载分支（SSR 下 `useEffect` 不执行）；mock `useSearchParams` 以绕过无 Router 上下文。
- **V1.0-69 committed as `e72df71`（Phase 13.3 配置台写入收口）**：
  后端新增 `save_ai_config`（platform_console.py）——merge-by-id 合并写回（保护未展示字段，避免整文件覆盖误删
  metadata/auth/limits）、原子写（临时文件 + os.replace）、落盘前用与运行时一致的 `load_*` 做 Schema + 实体校验、
  密钥红线递归扫描（拒绝任何明文密钥键/值，仅允许 `api_key_ref` 引用）、`apply_to_runtime` 时
  `reset_service()` 热重载注册表。修复 `SENSITIVE_KEY_PATTERN` 误伤 `api_key_ref` 引用（加 `(?!_ref)` 负向预查）。
  `routers/platform.py` 新增 `POST /api/platform/ai-config/{kind}`（admin；未知种类 404 / 明文密钥 400 / 校验失败 422）。
  前端 `PlatformConsole.jsx` 新增 admin 写回 UI（Provider/Model/Routing 编辑 + 保存，密钥引用格式前端预校验）+
  AI 网关分层拓扑 SVG 图；`api.js`/`api.d.ts` 新增 `aiPlatformUpdate`；`styles.css` 新增 `.inp`。
  后端 `test_platform_console` 新增 13 项写回归口（含密钥红线 / 校验 / HTTP 门禁），全量后端 968 passed。
  前端改动因沙盒 `wsl.exe` 黑名单阻断 `npm ci` 未能本地验证，交由 CI frontend-test 验收。
- **V1.0-66 committed as `3866101`（Phase 13.1 public component contracts）**：
  `components.d.ts` 覆盖 24/24 导出，React 18 类型依赖与导出一致性守卫落地；
  typecheck、66 tests、build 和 CI 四道门禁全绿。
- **V1.0-65 committed as `b88b04f`（Phase 13.1 API contract typing）**：
  `api.js` 运行时零改动，`api.d.ts` 覆盖 98/98 方法；`authStore.ts` 消费认证类型；
  安全扫描扩展至 TS/TSX。typecheck、65 tests、build 与 CI 四道门禁全绿。
- V1.0-49 committed as `8966977`（结构化日志 + TraceID，Phase 11.1）。
- Phase 10.4 discovery committed as `84450f7`。
- **V1.0-50 committed as `d3e8ecd`（Phase 10.4-C 身份桥 schema 基础）**：
  `legacy_user_memberships.tenant_user_id`（可空）+ `UNIQUE(tenant_user_id)`
  + 复合外键 `(tenant_user_id, tenant_id) → (tenant_users.id, tenant_users.tenant_id)`；
  `tenant_users` 增 `UNIQUE(id, tenant_id)` 作为引用目标；迁移 `104c001`
  （append-only、inspect 后幂等、`downgrade` 非破坏性）；3 项测试。
- **V1.0-51 committed as `b26f624`（Phase 10.4-D 第一步 服务端解析器）**：
  `backend/identity_bridge.py` 纯只读——`resolve_principal()` /
  `require_principal()` / `principal_id()`，失败语义全量 fail closed；
  18 项测试。**解析 ≠ 授权**：不返回权限集合、不创建任何角色/成员关系。
- **V1.0-52 committed（Phase 10.4-D 收尾：绑定签发 + 生命周期审计）**：
  `backend/identity_binding.py`（写入侧，**唯一**允许写
  `LegacyUserMembership.tenant_user_id` 的通道）：`bind_principal` /
  `revoke_binding` / `binding_events`；授权 = 管理员 + 目标租户成员 + 重新认证口令 +
  **禁自我签发（防提权）**；每次动作向 `identity_binding_events`（append-only，
  `tenant_user_id` 故意不设 FK 以留存历史）追加审计行；撤销只新增 `revoke` 事件，
  不删不覆盖。迁移 `104c002`：`legacy_user_memberships` 补 `bridge_bound_at` /
  `bridge_bound_by`（含到 `users` 的 FK）+ 新审计表；**downgrade 对称**（drop 表 +
  列 + FK），满足"downgrade base 清空全部业务表"不变式。基线表数 53 → 54。
  **866 passed**（839 + 27 身份测试；65 文件；0 失败）。
- **V1.0-53（Phase 10.4-E 地基：resolve_principal 注入 Workflow 身份链路）**：
  - `workflow_runtime.py` 新增 `@runtime_checkable PrincipalResolver` Protocol
    （仅 typing，**装配层仍零数据层 import**）；`build_registry(principal_resolver=None)`
    经**闭包**注入；新增动作 `identity.resolve_principal` →
    `{resolved, principal_id, principal_status}`，fail-closed 返回
    `principal_resolver_not_configured` / `no_bound_tenant_user`（**不抛异常**，与
    `resolve_principal` 返回 None 语义一致）；动作目录新增该项（category「身份」）。
  - `identity_bridge.py` 新增 `DbPrincipalResolver(db)`：包 `resolve_principal`
    → `Optional[{"id", "status"}]`（唯一允许 import 数据层的实现）。
  - `routers/workflow.py`：`workflow_run` 加 `db: Session = Depends(get_db)`，
    把 `DbPrincipalResolver(db)` 注入 `build_registry()`。
  - 新增 `tests/test_workflow_identity.py`（6 项）：workflow_runtime 文件级
    **不 import 数据层**断言；resolver=None / fake 已绑定 / fake 未绑定三态；
    `DbPrincipalResolver` 真实 session 已绑定 + 未绑定；动作目录含新项。
- **V1.0-54（Phase 10.4-F：工作流节点调用 Agent 工具）— Phase 10 收口**：
  - 引擎内核纯增量：`WorkflowNode.config: dict`（缺省 `{}`），校验必须是字符串键
    对象；HTTP 面解析并限额 `MAX_NODE_CONFIG_CHARS=2000`，非法一律 400。
  - `workflow_runtime.py` 新增 `AgentToolInvoker` Protocol（仅 typing）；
    `build_registry(principal_resolver=None, tool_invoker=None)`；
    新动作 `agent.invoke_tool` 读 `node.config`（agent_id/tool_name/arguments）。
  - **失败语义**：config 非法 / 无 resolver / 主体未绑定 / 无 invoker →
    返回 `invoked=False` 且**不调用工具**；工具侧门禁拒绝（权限 / Task Scope /
    写操作未确认 / 入参 Schema）→ **向上抛出**，节点 FAILED、整跑
    `succeeded=False`（杜绝"门禁拒绝却报整跑成功"）。
  - 新增 `backend/agent_tool_bridge.py`（与 identity_bridge 对称）：持有
    `AgentRuntime`，把 **principal_id（TenantUser 主键）** 装配进
    `AgentToolExecutionContext.user_id`，走完整安全门禁；非法 principal 直接
    `ValueError`，**绝不回退为 legacy `User.id`**。
  - 新增 `tests/test_workflow_agent_tools.py`（31 项）+ `docs/V1.0-54-workflow-agent-tools.md`。
- **V1.0-55（Phase 11.2 指标采集）**：
  - 新增 `backend/ai_metrics.py`：`ai_metrics(db, tenant_id, *, window_minutes=1440,
    bucket_minutes=60, project_id/agent/provider/model/execution_mode)` →
    totals（calls/failures/error_rate/tokens/cost/avg·p50·p95·max 延迟）+ `series`
    分桶时间序列（**空桶补齐**）+ by_provider/by_model/by_agent 分解 + `data_quality`。
  - 跨方言：`created_at` 定宽字符串字典序即时间序 → 窗口过滤用字符串比较，
    **不依赖任何 SQLite/PG 日期函数**；分桶在 Python 侧（受 `MAX_SAMPLES`=50000 与
    `MAX_BUCKETS`=720 双重约束）。
  - 诚实边界：超样本置 `truncated=True`；`created_at` 为 NULL 的脏数据不计入但如实
    回报 `excluded_without_timestamp`；参数非法一律 `MetricsValidationError` → HTTP 400。
  - REST：`GET /api/tenants/{tenant_id}/ai/metrics`（挂 `routers/traces.py`，
    observability 面归一；未登录 401、参数非法 400、跨租户空集）。
  - 新增 `tests/test_ai_metrics.py`（22 项）+ `docs/V1.0-55-ai-metrics.md`。
- **V1.0-56（Phase 11.2 前端接入）**：`frontend/src/pages/Observability.jsx` 新增
  「指标时间序列」面板——窗口预设（1h/6h/24h/7d 对应 5/15/60/360 分钟桶）、
  指标切换（调用量/失败数/成本/平均延迟，纯 SVG 柱图、失败桶标红）、窗口 KPI
  （调用量/错误率/P95/成本）、`data_quality` 如实提示；复用既有过滤器作为维度条件。
  `api.js` 增 `aiMetrics()`；`vite build` 通过（69 modules）。
- **V1.0-57（Phase 11.3 告警）**：新增 `backend/alerting.py`——
  `evaluate_alerts(db, tenant_id, *, window_minutes=60, thresholds=None, 维度过滤)`；
  三规则（error_rate 0.05 / p95_latency_ms 3000 / cost 100），超阈值 warning、
  ≥2 倍 critical；**小样本抑制**（< min_calls=5 不告警，置
  `suppressed_small_sample`）；响应含 `health` / `thresholds` / `sample` /
  `critical_count`，critical 优先排序。
  - **诚实边界：规则不落库**（内置默认 + 查询参数覆盖，不引新表与迁移），
    代价是不支持多租户自定义持久化，后续若需要再演进 `alert_rules` 表。
  - REST `GET /api/tenants/{id}/ai/alerts`（401 / 400 / 200；参数非法一律 400）。
  - 前端 `/observability` 新增「告警」面板（健康 Tag + 分级告警列表 + 抑制提示）。
  - 新增 `tests/test_alerting.py`（24 项）+ `docs/V1.0-57-ai-alerts.md`。
- **V1.0-58（Phase 13.3 AI 平台配置台，只读）**：
  - 新增 `backend/platform_console.py`：`ai_platform_snapshot()` 汇总
    Provider / Model / Routing / Adapter 装配现状 + 生效配置目录与文件名。
  - **安全红线**：只回报 `api_key_ref` 与环境变量**是否存在**，绝不返回值
    （测试用真实注入值断言不出现在响应任何位置）；非 env 后端
    （vault/file）如实置 `secret_configured=None` 而非猜测；
    `_sanitize()` 递归脱敏 `api_key|secret|token|password|credential|authorization`
    键（含 routing 嵌套）；只读、不写配置、不发外部请求。
  - `ai/config_loader` 新增公开 `effective_config_dir()`（与 `load_all` 取值一致，
    原逻辑私有）。
  - REST `GET /api/platform/ai-config`（新 `routers/platform.py`，挂 PROTECTED）：
    未登录 401 / member 403 / admin 200；配置缺失 → **503 如实上报**。
  - 前端新增 `/platform` 页（「平台管理」组，admin 可见）：KPI、密钥未就绪告警条、
    生效配置、Provider 表、Model 表、Routing 能力映射面板。
  - **顺带修复**：`App.jsx` 侧边栏原 `push` 到浅拷贝的嵌套数组 → 污染模块常量，
    admin 每次重渲染重复插入「用户管理」；改为 `MODULES.filter(!adminOnly || isAdmin)`。
  - 新增 `tests/test_platform_console.py`（19 项）+ `docs/V1.0-58-ai-platform-console.md`。
- **V1.0-59（Phase 10.4-F 前端收口：编排画布节点参数）**：
  `frontend/src/pages/WorkflowDesigner.jsx` 全链路带上节点 `config`
  （payload / 导入 / 模板实例化 / 新增 / 导出）+ 新增 `NodeConfigEditor`：
  `agent.invoke_tool` 走结构化表单（Agent ID / 工具名 / 入参 JSON），
  其余动作走通用 config JSON 文本域；**非法 JSON 不落库**并即时提示；
  画布卡片有参数时显示 `⚙参数`。至此 V1.0-54 的工具调用能力在 UI 上可达。
- **V1.0-60（Phase 13.5 前端单测体系，已提交 29ab3f4 + 推送，CI 四道门禁全绿）**：
  - 引入 `vitest@^2.1.9`（devDependency，`package.json` 增 `test: vitest run`；
    `npm install` 经直连 registry 安装 30 包，生成 `package-lock.json` 供 CI `npm ci`）。
  - 新增三套测试（共 28 项，本地 `npm test` 全绿、复跑稳定）：
    - `tests/api.test.js`（11 项）：`api.js` 查询串拼装 / 认证头 / 401 清 token 回登录 /
      非 2xx 抛出状态码与 detail 语义。
    - `tests/components.test.jsx`（9 项）：`Tag`/`Bar`/`Panel`/`PageTitle`/`StatCard`
      经 `react-dom/server` 渲染的真实输出契约（无 jsdom 依赖）。
    - `tests/security-scan.test.js`（8 项）：前端 `src` 递归静态扫描——明文 OpenAI 风格
      密钥、硬编码 Bearer、绝对本机地址（`localhost`/`127.0.0.1`）、`api_key`/`secret`
      明文赋值；并断言 `api.js` 的 `BASE=''` 与「不直连绝对主机」，对齐后端「密钥永不入库」红线。
  - `frontend/vitest.config.js`：`node` 环境 + `tests/setup.js` 最小 DOM 桩
    （localStorage/sessionStorage/window 桩，无需 jsdom）；`tests/**/*.test.{js,jsx}`。
  - CI `.github/workflows/ci.yml` 新增第四道门禁 `frontend-test`
    （ubuntu-latest + Node 22 + `npm ci` + `npm test`）。
  - 改动面：仅前端测试与 CI；**不触碰后端代码**，后端回归基线 968 passed 不受影响。

## Validation

- **本地全门禁（V1.0-90，commit `b8e77fa`）**：后端全量 **1071 passed**
  （1058→1071：版本化/批准 +13）；迁移守卫（**58 表**零漂移 + 新表升降级真实跑通）；
  `tsc --noEmit` exit 0；vitest **78 passed**；`vite build` 通过（JS 361.94 KB）；
  **真实 uvicorn 冒烟 SMOKE_OK**（提交 v1 → 未批准 null → 缺操作者 400 → 批准 v2 →
  终态拒绝 → draft 直达批准 400 → 跨租户 404）。CI 监控中。
- **本地全门禁（V1.0-89，commit `01e85d6`）**：后端全量 **1058 passed**
  （1042→1058：能力域 +16）；迁移守卫（**57 表**零漂移 + 新表升降级真实跑通）；
  `tsc --noEmit` exit 0；vitest **78 passed**；`vite build` 通过（JS 359.76 KB）；
  **真实 uvicorn 冒烟 SMOKE_OK**（事实能力生成 1 / 推断跳过 1 / 缺核实人 400 /
  重放 0 / 跨租户 404）。CI 监控中。
- **本地全门禁（V1.0-88，commit `6a75b57`）**：后端全量 **1042 passed**
  （1032→1042：评分驱动 +10）；`tsc --noEmit` exit 0；vitest **78 passed**；
  `vite build` 通过（JS 359.02 KB）；**真实 uvicorn 冒烟 SMOKE_OK**（临时 SQLite：
  生成 3 条 → SWOT 全带 score_item_id → 重放 0 条 → 跨租户 404）。CI 监控中。
- **本地全门禁（V1.0-87，commit `257dbe2`）**：后端全量 **1032 passed**
  （1018→1032：provenance +14）；迁移守卫（56 表零漂移、迁移升降级真实跑通）；
  `tsc --noEmit` exit 0；vitest **78 passed**；`vite build` 通过（JS 357.64 KB）。
  CI 监控中（提交后轮询）。
- **CI 四道门禁全绿（V1.0-86，commit `2fd40cb`）**：`test`/`test-postgres`/`frontend-test`
  + `docker-build` 均 success（run `34754156768` + `34754156760`）。
- **CI 四道门禁全绿（V1.0-85，commit `0f63591`）**：`test`/`test-postgres`/`frontend-test`
  均 success（run `34753376564`）；`docker-build` success（run `34753376470`）。
  本地：`tsc --noEmit` exit 0；vitest **76 passed（7 文件）**（74→76）；`vite build` 通过。
- **本地全门禁（V1.0-83，commit `7e15aa1`）**：后端专项（agent_console）exit 0；后端全量
  **1002 passed**（`--basetemp` 隔离取真实汇总，0 failed）；前端 `tsc --noEmit` exit 0；
  vitest **74 passed**（71→74：api 契约守卫 2 项 + Assistant SSR 守卫 1 项，含 security-scan 8 项）；
  `compileall` OK。CI run `34750675991` + docker-build `34750676124` 监控中。
- **CI 四道门禁全绿（V1.0-82，commit `028dba0`，以 checkpoint `c40362b` 的 run 验证全树）**：
  `test`/`test-postgres`/`frontend-test` + `docker-build` 均 success（run `34749211103` + `34749211097`）；
  V1.0-81 代码经同树间接验证。`fd51565` 上的 CI `startup_failure`（0 jobs）为远程 runner 启动问题，
  被后续成功 run 覆盖，非测试失败。
- **CI 四道门禁全绿（V1.0-80，commit `3665cc3`，推送 `c650977..3665cc3`）**：
  启用 `noUncheckedIndexedAccess`（tsconfig）+ 4 处索引越界修复；`test`/`test-postgres`/`frontend-test` 均 success
  （run `34738259219`）；`docker-build` success（run `34738259233`）。本地 `tsc --noEmit` exit 0。
- **CI 四道门禁全绿（V1.0-79，commit `c650977`，推送 `0f9ec33..c650977`）**：
  `WorkflowDesigner` 迁移 TSX（最后一页）；run `34738132682` 三 job + docker-build `34738132651` 均 success。
- **CI 四道门禁全绿（V1.0-78，commit `0f9ec33`，推送 `6a2116a..0f9ec33`）**：
  `PlatformConsole` 迁移 TSX；run `34737946144` 三 job + docker-build `34737946140` 均 success。
- **CI 四道门禁全绿（V1.0-77，commit `fdd6ee5`，推送 `e06de3d..fdd6ee5`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34737661435`）；
  `docker-build` success（run `34737661479`）。本地 `tsc --noEmit` exit 0（本批一次通过）。
- **CI 四道门禁全绿（V1.0-76，commit `6722667`，推送 `c1fba01..6722667`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34736939781`）；
  `docker-build` success（run `34736939804`）。本地 `tsc --noEmit` exit 0（本批一次通过）。
- **CI 四道门禁全绿（V1.0-75，commit `8523234`，推送 `95aa992..8523234`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34736677034`）；
  `docker-build` success（run `34736677025`）。本地 `tsc --noEmit` exit 0（本批一次通过）。
- **CI 四道门禁全绿（V1.0-74，commit `1cb8170`，推送 `632e4d3..1cb8170`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34736375962`）；
  `docker-build` success（run `34736375961`）。本地 `tsc --noEmit` exit 0（抓出并修复 1 处：
  `UserModal` 的 `user` 由必填 → 可选，兼容新建分支不传 user）。
- **CI 四道门禁全绿（V1.0-73，commit `32a0b3a`，推送 `722d0d2..32a0b3a`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34725503300`）；
  `docker-build` success（run `34725503320`）。本地 `tsc --noEmit` exit 0（抓出并修复 1 处）。
- **CI 四道门禁全绿（V1.0-72，commit `c4a0e9c`，推送 `c243f92..c4a0e9c`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34704469614`）；
  `docker-build` success（run `34704469744`）。本地 `tsc --noEmit` exit 0（抓出并修复 1 处）。
- **CI 四道门禁全绿（V1.0-71，commit `83e3c3b`，推送 `8b069d1..83e3c3b`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34703544031`）；
  `docker-build` success（run `34703544022`）。本地 `tsc --noEmit` exit 0（迁移中抓出 5 处并修复）。
- **CI 四道门禁全绿（V1.0-70，commit `c608172`，推送 `e72df71..c608172`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + vitest 71）均 success（run `34701720361`）；
  `docker-build` success（run `34701720363`）。本地 `tsc --noEmit` exit 0（迁移中抓出 3 处并修复）。
- **CI 四道门禁全绿（V1.0-69，commit `e72df71`，run `34699324449`）**：test / test-postgres /
  frontend-test / docker-build 均 success；后端全量 968 passed（写回 13 项新增测试全绿）。
- **CI 四道门禁全绿（V1.0-63，commit `0e5c104`，推送 `eddd2d1..0e5c104`）**：
  - `test` = success（后端 968 回归路径）
  - `test-postgres` = success
  - `frontend-test` = success（Node 22 + `npm ci` + `npm test`，64 passed）
  - `docker-build` = success（独立 workflow）
  - run `34692840082`（CI，三 job）/ `34692840014`（docker-build）
- **CI 四道门禁全绿（V1.0-62，commit `9cc985e`，推送 `ef35da1..9cc985e`）**：
  - `test` = success（后端 968 回归路径）
  - `test-postgres` = success
  - `frontend-test` = success（Node 22 + `npm ci` + `npm test`，58 passed 含新增 design-system 守卫）
  - `docker-build` = success（独立 workflow）
  - run `34690118677`（CI，三 job）/ `34690118750`（docker-build）
- **CI 四道门禁全绿（V1.0-61，commit `02fa2e2`，推送 `c1fb3ad..02fa2e2`）**：
  - `test` = success（后端 968 回归路径，本轮不改动后端）
  - `test-postgres` = success
  - `frontend-test` = success（Node 22 + `npm ci` + `npm test`，含新增 store 测试）
  - `docker-build` = success（独立 workflow）
  - run `34685466403`（CI，三 job）/ `34685466410`（docker-build）
- **CI 四道门禁全绿（V1.0-60，commit `29ab3f4`，推送 origin/master）**：
  - `test` = success（后端 968 回归路径）；`test-postgres` = success；
  - `frontend-test` = success（V1.0-60 新增，Node 22 + `npm ci` + `npm test`，28 passed）；
  - `docker-build` = success（独立 workflow）。
  - run `34675268010`（CI，2m20s）/ `34675268011`（docker-build，45s）。
- **CI 四道门禁全绿（V1.0-68，commit `825de88`，推送 `ca09cb1..825de88`）**：
  `test` / `test-postgres` / `frontend-test`（typecheck + 71 tests）/ `docker-build` 均 success；
  run `34697400432`（CI 三 job）/ `34697400382`（docker-build）。
- **CI 四道门禁全绿（V1.0-67，Codex，commit `ca09cb1`）**：run `34696491837` 三 job + `34696491852`。
- **前端单测（V1.0-68）**：**71 passed（7 文件）**（68 → 71，新增 `static-pages.test.tsx` 3 项）。
- **类型检查（V1.0-68）**：`npm run typecheck` **exit 0**。
- **前端构建（V1.0-68）**：`vite build` 通过（77 modules，dist 341.87 KB，与迁移前基本一致 → 运行时零改动）。
- **类型检查（V1.0-64，Phase 13.1）**：`npm run typecheck`（`tsc --noEmit`）**exit 0**；
  已加入 CI `frontend-test` 门禁，在 `npm test` **之前**执行。
- **前端单测（V1.0-64）**：**65 passed（5 文件）**，与 V1.0-63 持平（本批为类型化改造，行为不变）。
- **前端构建（V1.0-64）**：`vite build` 通过（77 modules，dist 341.8 KB）。
- 前端单测（Phase 13.4 收尾，V1.0-63）：**64 passed（5 文件，复跑稳定）**
  - `tests/components.test.jsx` 20 项（+3）：新增 `EmptyRow`（裸块 / `cols` 自动渲染 tr+td+colSpan / compact 内边距）
  - `tests/design-system.test.js` 12 项（+3）：页面无散写 `empty`、无散写 `empty-row`、`EMPTY_ROW_PADDING` 与 CSS 解析值一致
  - `tests/api.test.js` 11 项、`tests/store.test.js` 13 项、`tests/security-scan.test.js` 8 项（未改动）
  - 运行：`cd frontend && npm test`（依赖 `npm ci` 已生成 `package-lock.json`）
- 前端构建（V1.0-63）：`npm run build` 通过（**77 modules**，dist 341.9 KB / gzip 103 KB；较 V1.0-62 的 343.8 KB 更小，去重生效）。
- 前端构建（V1.0-61）：`npm run build` 通过（**76 modules transformed**，dist 344 KB / gzip 103 KB），无类型/打包错误。
  - `tests/api.test.js` 11 项（查询串拼装 / 认证头 / 401 与错误语义）
  - `tests/components.test.jsx` 9 项（Tag/Bar/Panel/PageTitle/StatCard 渲染契约）
  - `tests/security-scan.test.js` 8 项（明文密钥 / 硬编码令牌 / 绝对本机地址 / api_key·secret 赋值；对齐后端「密钥永不入库」红线）
  - 运行：`cd frontend && npm test`（依赖 `npm ci` 已生成 `package-lock.json`）
- 后端全量回归（截至 V1.0-58）：**968 passed**（0 失败）；本次 V1.0-60 不改动后端代码。
  注：V1.0-52 段落后述的 866 为上一基线，当前基线为 872。
- Strict（`-W error` + 3 例外）：exit 0。
- `configure_mappers()` 无歧义；关系 JOIN 走复合外键两列。
- `compileall` exit 0；`git diff --cached --check` exit 0；敏感扫描无匹配。
- **CI 三道门禁全绿（V1.0-53，commit `9a78f44`）**：
  - `test` = success（SQLite 872 passed）
  - `test-postgres` = success
  - `docker-build` = success
  - run `34662964313`（CI：test + test-postgres）/ `34662964307`（docker-build）。
- **CI 三道门禁全绿（V1.0-52 + fix）**：
  - `test` = success（SQLite 866 passed）
  - `test-postgres` = success（PG 全新库 migration + schema/ORM 零漂移 + downgrade 重建 + 种子幂等）
  - `docker-build` = success
  - run `34659001714`（CI）/ `34659001721`（docker-build）。test-postgres 通过即证明
    复合外键与 104c002 schema 在 PostgreSQL 上同样成立。
- 真实开发库：54 表不变，`alembic_version=104c002`，存量 `tenant_user_id` **均为 NULL**
  （无自动绑定/授权）。

## Exact Resume Point

**Phase 10.4-F — 把已解析的 principal 交给 Agent 工具执行（独立 TASK，未开始）**：

1. 在 `workflow_runtime.py` 新增动作（建议名 `agent.invoke`）：从上游节点结果取
   `principal_id`，构造 `AgentToolExecutionContext`（auth / authz / scope）并调用
   `AgentToolRegistry`；**仍不得** import 数据层——registry 与执行上下文同样以
   注入/闭包方式传入。
2. principal 未解析（`resolved=False`）**必须** fail closed，不得回退为 legacy
   `User.id` 冒充 TenantUser（主键数字碰撞 → 越权，见 Frozen Boundaries）。
3. **不得**把 TenantUser 语义塞进 `WorkflowExecutionContext.user_id`。
4. 绑定签发入口**必须**走 `identity_binding.py`；**不得复用** `routers/tenant.py`
   与 `routers/rbac.py` 的现有入口——二者在 `PROTECTED` 但不在 `LEGACY_ROUTERS`，
   只挂 `require_password_current`，任何已登录 legacy 用户即可建 TenantUser /
   建角色 / 绑权限（既有越权面）。

## Blockers

NONE。身份桥裁决已批准，10.4-C / 10.4-D 第一步已落地。

## Frozen Boundaries

- AI chain, Provider != Model, SecretResolver contracts。
- Tenant isolation, RBAC, platform_admin system scope。
- MCP Authentication → Authorization → Task Scope → Business Service boundary。
- Recommendation != Final; only Human Accept produces Final。
- Knowledge Gate and server-verified RAG citation rules。
- Single ACTIVE WRITER; no destructive Git operations or unknown-change overwrite。
- 10.4-C / 10.4-D 第一步范围内：不改任何既有外键指向，不接运行时，
  不自动建 Organization / Membership / 角色 / TenantUser。

## Handoff Timestamp

2026-09-19 +08:00 — **Phase 16.2 项5 完成 + Phase 16 全收官（商机/风险/能力匹配浏览器 E2E，`9d89842`）**。
新增 `opportunity-closed-loop.spec.ts`（商机：投标企业中心建企业[含必填企业编码]→作战项目页建作战项目
[归属企业下拉关联]→跨页回流：企业行作战项目计数 0→1 + 子面板列出项目，4 例）；
`risk-closed-loop.spec.ts`（风险：项目中心建项目设风险等级=高→列表风险列回显→首页总指挥台「投标风险
雷达」真实回显，3 例）；`strategy.spec.ts` +1 能力匹配用例（SWOT 面板「企业能力：事实 X/AI 推断 Y」
计数行真实 HTTP 加载[空库边界 0/0]+「从企业能力生成优势」入口可见，不构造能力数据）。
商务（pricing.spec）与投标（商机 spec 覆盖作战项目 CRUD）已覆盖不重复。
**E2E 用例 63→71**；本地 13/13 通过；`tsc --noEmit` 0；vitest 154/154（e2e-isolation 守卫含新 spec 无回归）；
`vite build` 后跑 dist 产物。已推送（远端==9d89842），**CI 五道门禁全绿**（run 35431287843：test/
test-postgres/frontend-test/browser-e2e + run 35431287856：docker-build，逐 job success）。
**Phase 16.2 全部五项收口完成，Phase 16（V1.0 Release Readiness & Final Acceptance）目标达成**。
roadmap 无下一阶段强制任务指针。写入锁：workbuddy / ACTIVE。

2026-09-19 +08:00 — **Phase 16.2 收口项4 完成（登录端点独立防爆破限流，`3d801f5`）**。
新增 `backend/login_rate_limit.py`（进程内存滑动窗口，按 (IP+用户名) 计连续失败，窗口内超
LOGIN_FAIL_MAX(默认5)/LOGIN_WINDOW_SECONDS(默认300) → 429 + Retry-After；成功清零；线程安全 +
惰性清理；无迁移/Redis，与 AI 网关进程内存限流一致）。`routers/auth.py` /login 接入（check-time 语义，
HTTPException(headers=) 透 Retry-After）。config 增两字段；`.env.example` 与 DEPLOYMENT-RUNBOOK 补
多进程局限与安全自检。`tests/test_login_rate_limit.py` 7 项（单元 + HTTP 真实路由）。
**全量回归 1134 passed / 0 failed（1127 基线 + 7）**。已推送（远端==3d801f5），
**CI 五道门禁全绿**（run 35430059576：test/test-postgres/frontend-test/browser-e2e + run 35430059574：docker-build，
逐 job success）。同步刷新 HANDOFF 与 ACTIVE_WRITER 与真实 Git 对齐。
剩余：16.2 项5（商机/风险/商务/投标/能力匹配可选浏览器 E2E）。写入锁：workbuddy / ACTIVE。

2026-09-15 +08:00 — **TD-13 内联样式收敛第四批 + 第五批**。
第四批 `d3f36a3`（5 页 70 处：Users/SourcingCenter/AITaskCenter/StrategyCenter/CostCenter，
us-/so-/ait-/sg-/co- 69 条）+ HANDOFF 批 `a83ec93`，CI run `34939828962`+`34939828984` 四道门禁全绿。
第五批 `5644666`（3 页 64 处：SchemeCenter/SolutionWorkspace/PlatformConsole，sch-/sl-/pc- 54 条），
CI run `34941503472`+`34941503461` 四道门禁全绿。CONVERGED 清单增至 24 页。
**本地三门禁全绿**：tsc --noEmit、vitest 118→124 passed、vite build（本批起 frontend-test 本地真跑）。
**关键修复**：批量脚本把语义类错放到 `Panel`/`EmptyBlock`（第四批）与 `Bar`（第五批）组件上，
这些组件 props 只有 `style` 不接受 `className` → tsc TS2322；统一改**包原生 div** 承载。
进度：累计 24 页收敛；剩余 11 页 / 243 处（静态 234、动态 9）按同范式推进。
写入锁：workbuddy / ACTIVE。

2026-09-14 +08:00 — **Phase 10.4-G 四小批全部完成（本地，G1 `4dd0e19` / G2 `ff12015` /
G3 `cd8731f` / G4 本批提交）**。按 ADR 顺序落地：①run 级 scope `workflow:{wf}:{run}` + 真实
`AITaskPackage`；②`AgentConfirmation` 三 nullable workflow 列 + 索引（迁移 `127001`，表数 58 不变）；
③server-owned `$bind` 读工具绑定 DSL（仅 `input` / `dependencies.<node>.output`，失败即节点 FAILED）；
④写工具两步可信确认 `POST /confirmations/prepare` → `/confirmations/execute`（只收不透明
`confirmation_id`，坐标/DAG/节点篡改全拒绝，缺确认零写副作用，未引入 `awaiting_confirmation`）。
测试：G1 +5、G2 +1（迁移守卫）、G3 +6、G4 +10（合计 +22）；
**后端全量实测 1104 passed / 0 failed**（基线 1082 + 22，pytest API 钩子精确统计，非估算）。
**G4 关键约束**：租户 scoped 会话下禁止 `query.update()` Core 写（会静默变成 404
`LegacyTenantDenied`），已改为行锁 + ORM 赋值。
**GitHub 仍为 REAL INTEGRATION BLOCKED**（仅阻塞 push/CI），本地提交待网络恢复后补推，
最终 ACCEPTED 以 CI 四道门禁为准。写入锁：workbuddy / ACTIVE。

2026-09-14 +08:00 — **Phase 10.4 架构阻塞解除（ADR ACCEPTED，仅文档裁决，零运行时改动）**。
WorkBuddy 自 Codex 接棒（HEAD `f988293`，工作树干净，本地领先 origin 1 个文档提交因连接中断待推）。
对三项 Required Decisions 逐一对照真实代码独立核验后全部采纳推荐：
①工作流运行从真实 `AITaskPackage.task_id` 启动（run 级 scope `workflow:{wf}:{run}`，废弃裸
`workflow:{wf}`，依据：`agent_confirmation.py:157/261` 强制 `get_scoped_task_package`）；
②扩展现有 `AgentConfirmation`（加 workflow_definition_hash/run_id/node_id 三 nullable 列 + 索引，
表数 58 不变，依据：`models.py:107` 状态机已完备、仅缺 workflow 三元组）；
③缺/失效写确认即节点 FAILED 整跑失败、不做持久化可恢复 awaiting_confirmation（依据：
`ai/agent/tools.py:219-221` 现状已 fail-closed，可恢复态需先持久化 run）。
新增 `docs/adr-phase-10.4-workflow-confirmation.md`（含实现契约/冻结边界/回滚演练矩阵），
discovery 标 RESOLVED。下一 TASK = Phase 10.4-G 实现（范围见 Next Exact Step，需用户确认后开工）。
写入锁：workbuddy / ACTIVE。

2026-09-14 +08:00 — **V1.0-91 Phase 12.5b Strategy→Solution/Agent 消费 完成（`12f356a`，已提交本地）**。
`task_package.build_allowed_context(strategy_id)` 收紧为「仅已批准策略」（无批准版抛 `TaskPackageError`，
有则注入 `approved_version_no`/`competitive_strategy`/`swot_summary`）；`score_items` 上下文补 `target_score`；
`list_strategies` + 路由支持 `?status=approved`；前端 `SolutionWorkspace` 新建方案可关联策略（下拉只列已批准）；
确认 MCP `get_strategy` 只读边界（不暴露写方法）。测试 +6（1071→1077）；tsc exit 0；表数基线 58 不变
（无迁移/新表）。**推送因内部代理 14902 离线受阻**，待恢复后推送并验证 CI 四道门禁。下一 TASK = Phase 12.6
（Review / Score Simulation 策略维度，范围已写入 Next Exact Step）。写入锁：workbuddy / ACTIVE。

2026-09-14 +08:00 — **V1.0-90 Phase 12.5a Strategy Versioning / Human Approval 完成（`b8e77fa`）**。
新表 `tender_strategy_versions`（57→58，pg_smoke 已同步）+ 状态机（draft→submitted→
approved/rejected）+ 批准必须带人工操作者（AI 推荐 ≠ 已批准策略）+ 版本快照 append-only；
后端 1071 passed、真实 uvicorn 冒烟 SMOKE_OK。下一 TASK = Phase 12.5b（Strategy→Solution/
Agent 消费，范围已写入 Next Exact Step）。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **V1.0-89 Phase 12.4 Capability Matching 完成（`01e85d6`）**。新表
`enterprise_capabilities`（56→57，pg_smoke 已同步）+ 能力服务/路由 + 事实能力/AI 推断硬分界；
后端 1058 passed、真实 uvicorn 冒烟 SMOKE_OK。下一 TASK = Phase 12.5（建议拆
12.5a Versioning/Approval 与 12.5b Strategy→Solution/Agent 两批）。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **V1.0-88 Phase 12.3 Score-driven Strategy 完成（`6a75b57`）**。评分驱动
SWOT 生成（确定性规则 + provenance 自动标注 + 幂等）+ 前端评分项关联与一键生成；
后端 1042 passed、真实 uvicorn 冒烟 SMOKE_OK。下一 TASK = Phase 12.4 Capability Matching
（含「是否新增能力表」决策点，范围已写入 Next Exact Step）。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **V1.0-87 Phase 12.2 Strategy Provenance 完成（`257dbe2`）**。五表
provenance 三列（迁移 122001，零漂移）+ 服务层枚举校验 + REST 透传 + 前端来源选择；
后端 1032 passed。下一 TASK = Phase 12.3 Score-driven Strategy（范围已写入 Next Exact Step）。
写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **Phase 12.1 Strategy Discovery 完成（`0418cef`，CI 全绿）**。14 项能力
矩阵 + 数据流 REAL/PARTIAL/MISSING + 12.2~12.6 拆分定稿（见 docs/phase-12-strategy-discovery.md）。
Architecture Blocker = NO。
内联样式挂账 TD-13 独立技术债。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **V1.0-86 完成（内联样式收敛首批：Assistant 31 处 → 0）**。确立
「页面语义类前缀 + design-system 守卫两件套」范式；顺带修复 `var(--cyan)` 未定义缺陷。
下一项按 Next Exact Step 队列：V1.0-87 Observability（42 处）。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **V1.0-85 完成，Phase 9（AI Agent）全部收官**。`/assistant` 接入
写工具人工确认面板（两步签发/执行 UI），客户端只回传 `confirmation_id`；roadmap 已校准
（Phase 9 → ✅，下一阶段指针更新）。下一项按 Next Exact Step 候选清单推进（首选内联样式收敛）。
写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **Phase 13.1 收官后校准权威指针 + 交接 Phase 9.3**。校准 `docs/roadmap.md`
（Phase 13 全完成、Phase 11 全完成、下一项 Phase 9.3 阻塞已解除）与 `PROJECT_CONTEXT.md`
（版本日志补 V1.0-80、修正「前端为 JavaScript」的过时描述）。**下一 TASK = Phase 9.3 对话式投标助手
（V1.0-81 起步）**，已把已侦察事实（Agent 框架位置 / 身份桥唯一入口 / AI 层不支持原生工具调用 → 走 JSON
结构化决策）与建议范围（A：工具目录 HTTP 面 fail-closed；B：对话闭环）写入上方 Next Exact Step。
**本会话主动交棒**：上下文预算已高度消耗，为避免交付未验证的半成品（违反「禁假成功」纪律），
Phase 9.3 交由下一执行器以全新上下文执行。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — **Phase 13.1 前端 TypeScript 渐进迁移全部完成**。V1.0-78（PlatformConsole `0f9ec33`）、
V1.0-79（WorkflowDesigner `c650977`，最后一页）、V1.0-80（tsconfig 收紧 `3665cc3`）均已推送且 CI 四道门禁全绿。
`frontend/src/pages` **31 个页面全部 .tsx / 0 个 .jsx**；tsconfig 新增 `noUncheckedIndexedAccess`（实测仅暴露 4 处索引越界，
零行为改动修复）。V1.0-74~80 全程沿用反脆弱流程（单文件小批次 / 写完即 git add / `node fs.unlinkSync` 删源文件 /
`git show :file` 校验 staged blob / 本地 `node node_modules/typescript/bin/tsc --noEmit`）。**下一阶段按 roadmap 决定
（内联样式收敛 or 非页面 JS 收口），CI 全绿后自动推进，不等待人工确认**。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — V1.0-77（Phase 13.1 Batch C 第十小组：ProjectDashboard.jsx(318)/Observability.jsx(355) 迁移 TSX）已推送 `e06de3d..fdd6ee5`，**CI 四道门禁全绿**（CI run `34737661435` 三 job + docker-build run `34737661479`）。本地 `tsc --noEmit` exit 0（本批一次通过）。至此已迁移 **29 页**，剩余 **2 页**（PlatformConsole/WorkflowDesigner，为最大两页）；**CI 全绿后自动进入 V1.0-78，不等待人工确认**。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — V1.0-76（Phase 13.1 Batch C 第九小组：SolutionWorkspace.jsx(188)/BidDocAnalysis.jsx(296) 迁移 TSX）已推送 `c1fba01..6722667`，**CI 四道门禁全绿**（CI run `34736939781` 三 job + docker-build run `34736939804`）。本地 `tsc --noEmit` exit 0（本批一次通过）。至此已迁移 **27 页**，剩余 **4 页**（ProjectDashboard/Observability/PlatformConsole/WorkflowDesigner）；**CI 全绿后自动进入 V1.0-77，不等待人工确认**。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — V1.0-75（Phase 13.1 Batch C 第八小组：StrategyWorkspace.jsx(140)/ScoringWorkspace.jsx(133) 迁移 TSX）已推送 `95aa992..8523234`，**CI 四道门禁全绿**（CI run `34736677034` 三 job + docker-build run `34736677025`）。本地 `tsc --noEmit` exit 0（本批一次通过）。至此已迁移 **25 页**，剩余 **6 页**（SolutionWorkspace/BidDocAnalysis/ProjectDashboard/Observability/PlatformConsole/WorkflowDesigner）；**CI 全绿后自动进入 V1.0-76，不等待人工确认**。写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — V1.0-74（Phase 13.1 Batch C 第七小组：Users.jsx(195)/TenderCenter.jsx(220) 迁移 TSX）已推送 `632e4d3..1cb8170`，**CI 四道门禁全绿**（CI run `34736375962` 三 job + docker-build run `34736375961`）。本地 `tsc --noEmit` exit 0（抓出并修复 1 处：`UserModal.user` 必填 → 可选）。至此已迁移 **23 页**，剩余 **8 页**（StrategyWorkspace/ScoringWorkspace/SolutionWorkspace/BidDocAnalysis/ProjectDashboard/Observability/PlatformConsole/WorkflowDesigner）；**CI 全绿后自动进入 V1.0-75，不等待人工确认**。写入锁：workbuddy / ACTIVE。

2026-09-12 +08:00 — V1.0-73（Phase 13.1 Batch C 第六小组：InquiryCenter/CostCenter/SchemeCenter 三页迁移 TSX + CitationText.d.ts 契约）已推送 `722d0d2..32a0b3a`，**CI 四道门禁全绿**（CI run `34725503300` 三 job + docker-build run `34725503320`）。首提交 `722d0d2` 因 D: 挂载闪断致 App.jsx 残留 SchemeCenter/CostCenter `.jsx` 导入、docker-build 失败，已以 node 直写 + `git show :file` 校验 staged blob 修复（commit `32a0b3a`）。至此已迁移 **21 页**，剩余 **10 页**（Users/TenderCenter + 8 复杂页）；写入锁：workbuddy / ACTIVE。

2026-09-13 +08:00 — V1.0-72（Phase 13.1 Batch C 第五小组：四页迁移 TSX）已推送 `c243f92..c4a0e9c`，
**CI 四道门禁全绿**（CI run `34704469614` 三 job + docker-build run `34704469744`）。
`Home`/`ProjectCenter`/`SourcingCenter`/`RetrospectiveCenter` 迁移 TSX + `App.jsx` 导入收口；
本地 `tsc --noEmit` exit 0（抓出并修复 1 处：`Home` 未使用的 `setQ`）。
**流程改进（重要，已验证）**：本批弃用 `git rm`（在本沙盒几乎必触发 SIGTERM 半套用并误删无关文件），
改为 **node `fs.unlinkSync` 删源文件 + `git add <路径>` 记录删除** —— 本批 4 个文件零附带损伤，
且无需再清 `index.lock`（与 V1.0-70/71 每批都要救火形成对比）。配合「新文件写完立即 `git add`」，
本批是本轮迁移中唯一**全程无需恢复**的一批。
至此已迁移 17 页（V1.0-67/68/70/71/72），剩余 13 页。
下一步：V1.0-73 继续中等页（InquiryCenter/CostCenter/SchemeCenter/Users/TenderCenter）
→ 复杂页单独成批。写入锁：workbuddy / ACTIVE。
`AITaskCenter`/`ScoreCenter`/`EnterpriseCenter`/`StrategyCenter` 迁移 TSX + `App.jsx` 导入收口；
本地 `tsc --noEmit` exit 0（抓出并修复 5 处：未使用 `Panel` 导入、`?.length > 0` 无法收窄 ×4）。
本批再次遭遇沙盒 D: 盘闪断 + SIGTERM 半套用（误删 `Users.jsx`/`WorkflowDesigner.jsx` 各 2 次），
沿用 V1.0-70 确立的「写后立即 git add + node 清 index.lock + git checkout -- frontend/src 幂等恢复」
三板斧收敛，最终 index 仅含 4 个 rename，无附带损伤（CI 全绿佐证）。
下一步：V1.0-72 中等页迁移（Home/ProjectCenter/SourcingCenter/RetrospectiveCenter/InquiryCenter 等）
→ 复杂页单独成批。写入锁：workbuddy / ACTIVE。
`KnowledgeBase`/`SelectionCenter`/`ResultsCenter`/`AnalyticsCenter`/`BidProjectCenter` 迁移 TSX +
`App.jsx` 导入收口 + `components.d.ts` 补 `full?: boolean`；本地 `tsc --noEmit` exit 0。
环境备注：本会话沙盒出现 **D: 盘挂载间歇性闪断 + SIGTERM 半套用 git 操作 + 陈旧 index.lock**，
曾致工作树大面积幻影删除与未跟踪文件真丢失；已通过「写后立即 git add 入 index 保护 + git checkout 恢复 +
node unlink 清锁」收敛，最终 index 状态经逐项核实（git 识别 5 个 rename）。误删的
`TenderCenter.jsx`/`Users.jsx`/`WorkflowDesigner.jsx`（非本批范围）已恢复原状且 CI 全绿佐证无残留损伤。
下一步：V1.0-71 中等页迁移（SourcingCenter/CostCenter/InquiryCenter 等）→ 复杂页单独成批。
写入锁：workbuddy / ACTIVE。

2026-09-14 +08:00 — **TD-13 第六批内联收敛完成（本地）**。StrategyWorkspace(swk-) 27 处 /
BidDocAnalysis(bda-) 30 处 / Observability(obv-) 42 处，三页共 99 处内联全部清零（全静态）。
styles.css +74 语义类（按前缀隔离去重，无跨页共享）；design-system.test.js CONVERGED 加 3 页（累计 27 页）。
验证：tsc --noEmit 0 错、vitest 130 passed（design-system 68）、vite build 成功 0 CSS 警告、git diff --cached --check exit 0。
**关键踩坑**：① 批量脚本对「模板字面量 className」合并分支有结构性 bug（产出坏 JSX）→ 改为「先删 style 再在干净 tag 上重新定位 className 合并」；
② tagend 用 find('>') 会把 onClick 箭头函数 => 的 > 误当标签结束（仅 1 处，手动修）；
③ norm_body 按逗号 split 会把 repeat(3,1fr) / var(--warn,#d97706) 等含逗号值切坏 → 改为括号深度 0 才 split（split_top）；
④ 去重作用域改按前缀隔离，避免跨页类名破坏「页面语义类前缀」纯净性。
进度：累计 27 页收敛；剩余 5 页 / 80 处（Home/InquiryCenter/ProjectDashboard/ScoreCenter/WorkflowDesigner，含约 20 处动态块，动态值须保留、只提取静态部分）按同范式推进。
写入锁：workbuddy / ACTIVE。


2026-09-14 +08:00 — **TD-13 第七批/收尾批完成（本地）——31 页全部收敛完毕**。Home(hm-)12 /
InquiryCenter(inq-)13 / ProjectDashboard(pd-)28 / ScoreCenter(sc-)12 / WorkflowDesigner(wfd-)7 = 71 处
纯静态内联转语义类；9 处含运行时计算值的动态块（宽度百分比 ${p.completion}% / 三元背景 / canvasW / p.x 等）
整块保留。styles.css +62 语义类；design-system 守卫升级 CONVERGED 支持 allowInline 计数（含动态页断言内联数 <= 保留块数）。
验证：tsc --noEmit 0 错、vitest 140 passed（design-system 78）、vite build 0 CSS 警告、git diff --cached --check exit 0。
**关键踩坑**：多行组件开标签（Panel 编排画布 title 在第一行、style 在第一行末、extra 在第二行）find_tag_end 找到 extra 里 span 的 >，
导致 flex/minWidth 语义类错放到 extra span 而非包 div → 手动修为 div.wfd-mnw4 包 Panel。批量脚本对「组件开标签跨多行」仍需人工 diff 复核。
进度：TD-13 全部 31 页收敛完毕，技术债清零。

2026-09-19 +08:00 — **Phase 28 Real WorkBuddy Integration Operations — engineering complete (local)**。Phase 0–27 维持 SEALED（基线 `d6d77a4`）。已完成 28.1 真实集成侦察 + 28.2–28.5 全部可自主工程：
- `backend/routers/external_dispatch.py`：生命周期新增 `DISPATCHED` 起始态 + lease 过期恢复（`claim`/`heartbeat`）；
- `backend/mcp_tools.py`：新增 10 个 WorkBuddy-facing MCP 工具，**复用** Phase 25–27 已封存 router 函数（不复制领域模型），强制 Auth/Authz/Tenant/Task-Scope；审计写入 `AuditLog(executor="WorkBuddy", simulated=false)`；
- `backend/mcp_transport.py`：注册 10 个新工具 schema（`launcher` 认证通道，stdio 进程边界即信任边界）；
- `frontend`：新增 `ExternalDispatchCenter.tsx` 状态页 + `api.js`/`api.d.ts`/`App.jsx`/`styles.css`/`design-system.test.js` 收敛。
验证：后端全量 strict（`-W error`）**1159 passed**；前端 `tsc --noEmit` 0 错、`vitest` **157 passed**、`vite build` 成功（68 模块）；封存 external-dispatch 测试仍通过。已提交 `0507eea`（11 文件 / +723），远程 master 已核对一致；docker-build CI ✅，主 CI（test/test-postgres/frontend-test/browser-e2e）运行中。
**下一步（阻塞于用户）**：真实 Happy Path（WorkBuddy Desktop 实际 claim→context→submit→process→Human Accept→Final→Knowledge Deposit）必须由用户在其 WorkBuddy Desktop 完成 launcher-mode MCP 连接器接入与操作，禁止伪造/绕过；用户完成后从同一 attempt 继续，达标后 Phase 28 才 ACCEPTED/SEALED。写入锁：workbuddy / ACTIVE。

2026-09-22 +08:00 — **Phase 28 Human Accept 安全门禁修复完成 + 验证（阻塞于用户建立主体）**。Phase 28 真实 Happy Path 已于前序会话完成（WorkBuddy Desktop 作为真实 External Executor claim→heartbeat→context→真实生成→submit，Attempt #1 保持 SUBMITTED 历史完好；AI Review/Score Simulation 真实记录已存在）。本次续作：
- 修复 Human Accept 安全边界：`reviewed_by` 不再是客户端可信任身份来源；服务端从 authenticated principal（User.id）→ Identity Bridge → TenantUser → RBAC(review.accept) 推导 reviewer，fail closed。新增 `test_human_accept_gate.py`（10 例：unauth/unbound/insufficient/cross-tenant/forged/allow/duplicate/executor-cannot-accept）。
- 本地回归 **1170 passed, 0 failures**；Commit `091fc9c5df1557f4a1d1fa4a591ca09e3e74ef94`（parent 492c714）已 push 到 master。
- 阻塞 CI 真实核验全绿：CI run 35668854701（test/test-postgres/frontend-test/browser-e2e 均 success）、docker-build run 35668854710（success）。历史 CI 重核：35610437994（4 jobs success）、35610437940（docker-build success）。
- 真实 dev DB 核验：`tenant_users=0`、绑定=0、`memberships=0` → 无真实 Human Principal；合法 provisioning 路径已存在（`POST /api/tenants/{tenant_id}/identity-bindings` → `bind_principal`，admin 门禁 + 重认证 + 禁自我签发）。
**停止点：USER ACTION REQUIRED — ESTABLISH HUMAN PRINCIPAL**。未执行 Human Accept / Final / Knowledge Deposit（不得因用户曾声明 ACCEPT 而绕过身份认证，亦不得伪造主体）。
**下一步（待用户本人执行，经认证会话）**：① admin 登录；② 在目标租户（mcp-demo id=1）建 TenantUser；③ `POST /api/tenants/1/identity-bindings`（user_id=1, tenant_user_id=<新建>, actor_password=<admin口令>）绑定；④ RBAC 授予 `review.accept`；⑤ 调用 `POST /api/jobs/{job_id}/review`（decision=accept）由真实 principal 触发 Human Accept → Final → Knowledge Deposit → Phase 28 封存（V1.1 RC）。写入锁：workbuddy / ACTIVE。
写入锁：workbuddy / ACTIVE。

2026-09-23 +08:00 — **PHASE 28 FINAL CLOSURE — Knowledge Deposit 执行 + 全量只读验收 → Phase 28 SEALED（V1.1 RC）**。本回合由用户显式授权（PHASE 28 FINAL CLOSURE AUTHORIZED）执行，不得重做 Human Accept / 不得改动 Attempt #1 / External Result / Review #14 / Simulation #14 / ResultReview #5。

前置事实（前序条目已记录 + 本次只读核验确认）：Human Accept 已由真实 tenant1-user2（User 2，经认证会话）于 2026-09-23 09:27 执行（ResultReview id=5，decision=accept，final_version=1，reviewed_by=tenant1-user2）；Job #23=completed、Final=SolutionContent #11（content_type=final、source=human、version_no=1）、Review #14（source_job_id=23，source_result_digest=cc783f5a…）、Simulation #14（review_id=14）、Attempt #1（SUBMITTED，submission_digest=cc783f5a…）均完好。

本回合工程改动（治理缺口修复，对应授权第 8 条）：
- `backend/rbac.py`：新增权限点 `knowledge.deposit`（已确认终稿沉淀，须经人工 Accept）；`ensure_system_rbac` 自动建权限行并绑定 platform_admin。
- `backend/alembic/versions/132001_knowledge_deposit_provenance.py`：KnowledgeDocument 增加溯源字段（solution_id / final_version / originating_job_id / accepted_by / provenance / source_digest）+ 唯一约束 `uq_kb_accepted_final(tenant_id, solution_id, final_version)`（去重/幂等硬保证）；跨方言：SQLite 走 batch_alter_table，PostgreSQL 直写 DDL。
- `backend/models.py`：KnowledgeDocument 模型同步新增字段与唯一约束。
- `backend/flywheel.py`：`deposit_accepted_final`（模块函数 + 类方法）—【Knowledge Gate fail closed】严格校验完整人工确认链（final/human + accept ResultReview + completed Job + 权威 digest），任何缺失均拒绝；沉淀携带完整 provenance；同一 (tenant, solution, accepted final version) 首存 CREATED、重放返回既有（idempotent）、同键 digest 冲突 DENY；`_ensure_knowledge_base` 提升为模块级。
- `backend/routers/flywheel.py`：新增 `POST /api/tenants/{tenant_id}/solutions/{solution_id}/final/deposit-knowledge`（身份/租户来自服务端会话 + 须持 `knowledge.deposit`，AI/MCP/WorkBuddy 执行体不可绕过）。
- `backend/tests/human_principal.py`：新增 `grant_knowledge_deposit_permission`。
- `backend/tests/test_phase28_knowledge_deposit.py`（10 例）：5 条 DENY 路径（未确认 External Result / Review only / Simulation only / reject / 跨租户 404）+ confirmed Human Final PASS + 溯源完整性 + 去重/幂等（首存/重放/idempotent/冲突 DENY）。

实际沉淀（dev SQLite = system-of-record，授权第 2 条）：以 reviewer（User 2 / tenant1-user2，已授予 knowledge.deposit）为 principal 调用 `deposit_accepted_final(db, 1, 5, 1, principal_user_id=2)` → KnowledgeDocument id=19（source=accepted-final、tenant_id=1、solution_id=5、final_version=1、originating_job_id=23、accepted_by=tenant1-user2、source_digest=cc783f5a…、provenance 含完整链路、10 个 RAG chunk）。重放返回既有（idempotent）。

只读验收（授权第 7 条，dev DB 指纹核验，0 写）：
- Job #23=completed；Attempt #1=SUBMITTED/preserved；Human Accept count=1（accepted_by=tenant1-user2）；Final=exactly 1 authoritative accepted version（content_type=final、source=human）；
- Knowledge Deposit=exactly 1（source=accepted Final、tenant_id=1、accepted_by=tenant1-user2）；
- provenance chain COMPLETE：External Result digest == Attempt#1 submission_digest == Review#14 source_result_digest == Deposited doc source_digest == cc783f5a…；Final content == External Result content；Deposited content_hash == sha256(Final content)；
- duplicate accept=DENIED（Human Accept 终态幂等，ResultReview accept 仅 1 份）；duplicate knowledge deposit=DENIED/idempotent（重放返回既有，仅 1 份）；cross-tenant access=DENIED/404（代码 + 测试证明）。

Local Runtime / System-of-Record（授权第 6 条，重要环境差异）：
- Phase 28 权威数据位于 **backend/bid_platform.db（host dev SQLite）**；
- **local-prod PostgreSQL 不含 Phase 28 数据集**（已证明无 Job #23）；
- `:8000` host runtime = HEAD 代码 + dev SQLite；`:18080` local-prod = stale / 独立数据集；
- 本回合**未**为 closure 把 dev SQLite 复制到 PostgreSQL；数据迁移/环境统一为后续独立工程任务。

回归门禁（授权第 8 条）：后端全量回归 + strict（-W error）0 失败；前端 tsc --noEmit 0 错、vitest 159 passed；`python -m compileall` 通过；pg_smoke（PostgreSQL 迁移 + 运行时 + 种子）交由 CI test-postgres；browser-e2e / docker-build 交由 CI。Commit 见下；阻塞 CI 待真实核验。

PHASE 28 = SEALED / V1.1 RC。NEXT AUTONOMOUS TASK = 无（闭环已完成）；环境统一（dev SQLite ↔ PostgreSQL）作为后续独立工程任务，不在本 closure 范围。写入锁：workbuddy / ACTIVE。

================================================================
LOCAL RUNTIME & DATA CONVERGENCE — EXECUTED (2026-09-23)
================================================================
授权：PHASE 28 SEALED 后的下一自主阶段（10 节授权指令）。禁止重开/重写 Phase 28 历史。全程本地（无云/生产）。

目标达成：唯一正式本地 Production-like runtime = Windows → Docker Compose → nginx :18080 → API → PostgreSQL 16。
- SQLite（backend/bid_platform.db）= 已归档的历史迁移源/恢复证据，不再服务；`:8000` host dev runtime 当前未运行（已停止/自然退出），非必需。
- PostgreSQL = 唯一正式本地运行时 DB；`:18080` = 唯一正式本地应用入口；`:8000` dev runtime = 已退役。

关键产物：
- `backend/scripts/migrate_sqlite_to_pg.py`：可审计/可重复 fail-closed 迁移工具（schema-head 对齐门禁、Core bulk insert 抑制 ORM 引导副作用、FK 拓扑序、序列修复、逐表+Phase 28 证据+摘要链校验）。
- `docs/sqlite-to-pg-migration-manifest.md`：迁移清单（schema delta 127001→132001、Phase 28 权威证据表、硬规则、回滚、验收门禁）。
- `backups/bid_platform.authoritative.132001.db`：权威 SQLite 逐字节副本，sha256=02c8d52a…（== 源 dev SQLite 当时指纹）。
- `backups/postgres-bid.pre-cutover-*.sql`：cutover 前 live `bid` pg_dump（恢复副本）。

源保留（②）：权威 SQLite 已备份+sha256；live `bid` 在 cutover 前 pg_dump；Phase 28 证据按原样保留（Job#23 / Attempt#1 / SC#11 / RR#5 / KB#19 / Review#14），未重新生成。

SCHEMA FIRST（③）：PostgreSQL 仅经 Alembic 抵达 head 132001（非 SQLite schema dump）。

SHADOW MIGRATION FIRST（⑤）：隔离库 `bid_shadow`（同 postgres 实例）先行迁移；逐表行数 sqlite=pg 全 OK；Phase 28 证据齐全；摘要链 = OK（attempt=review=kb=cc783f5a43b4…d79）。
- 修正：初始 verify 把 "Human Accept=1 / Final=1" 误判为全表计数（源含 5 accept / 5 final-human，仅 Phase 28 特定记录 RR#5/SC#11 为权威）；改为校验特定权威行存在（RR#5 decision=accept / SC#11 final+human / KB#19 accepted-final+sol5+v1）。
- 真因发现：运行中的 local-prod 镜像**过期**（容器 /app/models.py 缺 provenance 列，但镜像本身正确）→ 重建+重新创建 api 容器（镜像正确）→ 迁移工具经正确 ORM 元数据携带 provenance 列。
- app 启动校验：临时 api 指向 bid_shadow，`/api/live` `/api/ready`=200；admin/manager/member 用户可读；auth 路径正常（用 local-prod ADMIN_PASSWORD 登录 401=预期，因迁移用户保留 dev 密码哈希，非缺陷）。

CUTOVER（⑥，本地-only）：cutover 前备份 live `bid`；`bid` → `bid_preconv`（恢复副本），`bid_shadow` → `bid`（正式）。重建 api 容器（BID_AUTO_MIGRATE=1）自动把 `bid` 升到 132001（幂等）。
- 配套修复：`deploy/local-prod/docker-compose.yml` 显式声明 `BID_SYSTEM_BOOTSTRAP_TOKEN`（APP_ENV=prod 启动必需），并在 `deploy/local-prod/.env`（gitignored，本地密钥）提供 POSTGRES_PASSWORD/SECRET_KEY/ADMIN_PASSWORD/BID_SYSTEM_BOOTSTRAP_TOKEN。

POST-CUTOVER ACCEPTANCE（⑦，只读）：canonical `bid` head=132001；ai_jobs=24 / knowledge_documents=19 / review_results=14 / solution_contents=11 / tenants=3 / users=3（旧 stale `bid` 为 0 → 证明 api 读的是迁移数据）；Phase 28 证据齐全；摘要链完整。**未再次 Accept / 未再次 Deposit**。
- 注意：cutover 后 canonical 登录用**迁移后的 dev 密码**（非 local-prod ADMIN_PASSWORD）；RBAC/租户边界随数据迁移保留。

REGRESSION（⑨）：后端全量 491 → exit 0（全 PASS）；前端 tsc --noEmit 0 错、vite build 成功；pg_smoke 由 CI test-postgres 覆盖；Docker 镜像重建（正确 ORM 模型）；迁移校验（实跑 PG head 132001）；browser-e2e / docker-build 由 CI。
- commit e24f368（parent e460e2f）；push e460e2f..e24f368 → origin master；remote SHA=e24f368。
- 阻塞 CI（真实 runner 逐 job 核验）：CI 运行 35822511621 四个 job（test-postgres / browser-e2e / test / frontend-test = success）；docker-build 35822511640 = success。GREEN。

STOP REPORT 见对话最终交付（§10 模板逐项）。NEXT AUTONOMOUS TASK = 无（收敛闭环完成）；如继续则由其自主启动下一阶段。写入锁：workbuddy / ACTIVE。

---

## Phase 29 — V1.1 Release Candidate Readiness（2026-09-23，进行中→收尾）

冻结基线：HEAD=309d363 / canonical=:18080 / DB=PostgreSQL / head=132001；Phase 28 + Convergence 均 SEALED，未重开。

范围：V1.1 RC 盘点 + 产品验收审计 + 架构回归 + DB/迁移审计 + UI 验收 + Release gates + 版本审计 + RC Gate Report。**不**创建 tag/Release/生产部署（属 Explicit Release Authorization）。

审计发现并处置：
1. **/api/v11 租户守卫缺口（已修复，安全加固）**：9 端点原 `tenant_id = payload.get(...,1)` / `Query=1` 信客户端，无身份校验 → 已注入 `require_password_current` + `resolve_tenant_for_user` 服务端推导租户（fail-closed，客户端 tenant_id 仅为选择项）；actor 字段保留操作者备注（与会话身份解耦，不动 UI/测试）。backend 1566 passed，无回归。
2. **external_dispatch 身份注入（DEFERRED → Architecture Decision）**：WorkBuddy 经 MCP 以 executor 名义 claim/submit，executor 是会话外的外部执行器，其身份模型改造涉架构决策，不在「普通工程缺口」范围，保留待授权。
3. **版本一致性（保持 1.0.0）**：VERSION/package.json/main.py/CHANGELOG 一致且 release contract 绿；提升 1.1.0 = 宣称已发布，与「不 tag/不 Release」冲突 → 仅补 CHANGELOG `[Unreleased]` V1.1 段，版本号提升留待 Release Authorization。
4. **UI 验收**：16 页 READY 13 / PARTIAL 3（AnalysisCenter 只读、SelectionCenter 评分写死、价格分析同 AnalysisCenter）/ PLACEHOLDER 0 / BROKEN 0。PARTIAL 为产品深度问题，非阻断 RC 的工程缺陷。

Gates：backend 1566 passed(exit 0) / 前端 tsc=0 / vitest 159 / build exit 0 / PG migration smoke ALL PASSED(零漂移+回滚+seed幂等，临时空库，跑完即删) / canonical :18080 live·ready·index=200 / docker-build·browser-e2e·security 由 CI。

commit d30345b（parent 309d363）→ push 309d363..d30345b。blocking CI 待逐 job 核验（见对话最终 RC Gate Report）。

---

## Phase 29 RC Closure（2026-09-23 收尾，两项 closure）

冻结基线：HEAD=16bb483；canonical=:18080/PostgreSQL/head=132001；未重开 Phase 22–28；未再次 WorkBuddy/Human Accept/Final/Deposit。

A. **External Dispatch 身份边界（已闭合）**：架构定为 CONTROL PLANE（authenticated human → Identity Bridge → TenantUser → Tenant RBAC，操作=create/list）与 EXECUTOR DATA PLANE（WorkBuddy → MCP authenticated executor → tenant scope → task scope → attempt lease → business service，操作=claim/heartbeat/context/submit_result/process/deposit/retry）。
- 实现：`auth.get_optional_current_user`（无 token→None，有 token→校验）；router 各端点注入 `user`（关键字参数，MCP 以纯函数内部复用省略时拿到 Depends 标记，`_is_http_human` 以 `isinstance(user, User)` 区分）；执行器端点对 HTTP 人类一律 403；control-plane `create`/`list` 经 `resolve_tenant_for_user` 服务端推导租户。
- 执行器身份：恒由 mcp_tools 固定 `WORKBUDDY_EXECUTOR` + `MCPAuthContext.tenant_id`，**不**来自请求字段/自报姓名/任意 session/客户端 tenant_id。保持现有已验证 MCP 契约，未新增第二套 executor 认证。
- 安全测试 `backend/tests/test_external_dispatch_identity_boundary.py`（15 passed）：human→claim/heartbeat/submit/process/retry=403、forged executor name=403、unauthenticated=401、wrong tenant=403/404、human control-plane list/create=PASS、MCP executor claim→heartbeat→submit=PASS、executor 身份恒定、wrong-tenant MCP scope=DENY、duplicate submit 幂等契约保持。

B. **SelectionCenter / ProjectDashboard 伪造评分清除（已闭合）**：`SelectionCenter` 删 `75+compared_count*4` 评分、写死选型理由、写死权重面板；`ProjectDashboard` 删两张写死 AI 建议卡（30%/20.5 分/22 分/15.8%）。无正式数据源 → 一律「待评估」，不用固定数字替代。守卫测试 `frontend/tests/no-hardcoded-score.test.tsx`（5 passed，源码级扫描伪造评分模式 + 断言「待评估」占位）。

C. **两个 PARTIAL = ACCEPTED V1.1 LIMITATION**（不扩展产品范围，无伪造数据/无 dead button/无 broken route）：`AnalysisCenter` read-only、Price Analysis 复用共享分析实现 → 已记录到 CHANGELOG `[Unreleased]` / roadmap / PROJECT_STATUS / 本文件，作为 V1.2 product-depth candidates。另：Selection/AI-advice 正式评分数据源接入同列 V1.2。

D. **版本保持**：VERSION=1.0.0 / package=1.0.0 / tag=v1.0.0；CHANGELOG=`[Unreleased]` V1.1。本轮**禁止** v1.1.0 tag / GitHub Release / 生产部署（留 Explicit Release Authorization）。

Gates 见最终 RC 报告。写入锁：workbuddy / ACTIVE。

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
- 006A-R = SEALED（不修改 docs/architecture/TASK-AI-CORE-006A-R-SPEC.md）
- 006B-R1 = AUDIT COMPLETE / PROPOSED NEW REGISTRY NOT FROZEN
- 006B-R1C = EXACT CONTRACT RESTORATION（Controller 受控重建采用并冻结精确 13 命令 ID，非 bid-platform 先前 Git 历史，非 006B-R1 候选 ID）
- 契约文件：docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md
- 精确命令：CMD-01..CMD-13（commander.situation.inspect / attention.list / next-actions.plan / advisory.reanalyze / advisory.human-review.request / inquiry.candidate.materialize.request / automated-bid.observe / automated-bid.retry.request / workflow.observe / reminder.create.request / external-execution.prepare / proposal.external-result-apply.request / commercial.external-result-apply.request）
- AVAILABLE=YES(9): 01,02,03,04,05,09,11,12,13；PARTIAL(1): 06（Inquiry 权威存在但 candidate-materialize 缺失 → AVAILABLE=FALSE）；UNAVAILABLE(3): 07,08,10（automated-bid 无运行时 / reminder 无权威）
- PERMISSION CATALOG VERIFIED=YES；PERMISSION GAPS=NONE（project.read/tender.read/analysis.read/selection.read/quote.read/quote.write/bid_assembly.read/bid_assembly.review 均存在于 backend/rbac.py SYSTEM_PERMISSIONS）
- WEAK ROUTER SECURITY DEBT = RECORDED（projects.py / scorestrategy.py 弱授权面，PRE-EXISTING，V1.2.0 RC 前发布阻塞；本任务不修复）
- solution.generate_section = 不在注册表（COMMAND COUNT=13）
- 006C-R = 3 API（GET situation / GET actions / POST advisory-runs；无第 4 端点，无通用 /commands/{id}/execute）
- NEW TABLES=0 / MIGRATIONS=0 / NEW AI AUTHORITY=0 / DEP-001=CANCELLED
- HARD STOP：提交契约后不实现 006B-R2 / 不创建 006C API / 不修弱路由 / 不启动前端或 RC
- next = 006B-R2 IMPLEMENTATION（仅 Architecture Controller 接受 006B-R1C 之后）
- V1.2.0 RC = FROZEN-BLOCKED（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）

---

## TASK-AI-CORE-006B-R1C-GOV — 治理封印纠正（2026-09-29）

- 006B-R1C candidate = 7370e144186335ddb18e0e01554ef41cb76a1ff7
- 006B-R1C candidate parent = ca076317f5cc9f2e2d633fb494ad540c97289401
- 006B-R1C technical contract = ACCEPTED CANDIDATE（精确 13 命令契约技术验收通过：恰好 13 ID / 无重命名 / 无重复 / 无额外命令 / Deadline+Milestone 显式为 Situation 维度 / solution.generate_section 不在注册表 / 3 个 006C API / 零新表零迁移零新权威 / 权限目录校验 PERMISSION GAPS=NONE / 弱路由安全债务 RECORDED）
- 候选提交范围校验 = 5 tracked 文件（contract + WORK_HANDOFF + PROJECT_CONTEXT + roadmap + PROJECT_STATUS）；受保护 untracked（docs/V1.2.0-RC-REPORT.md / rc-head.tar）未入提交
- **Governance deviation** = 执行者在 006B-R1C 执行中写入外部 WorkBuddy 日记忆 **2026-09-29.md**（非修改受保护的 2026-09-28.md；006B-R1C 字面禁令仅针对 2026-09-28.md，Controller 将此类外部记忆写入视为偏离「无记忆写入」精神）
  - 证据：2026-09-28.md 经 grep 无 006B-R1C / 7370e144 / 13-command / contract restoration 任何引用 → 该受保护文件未被修改；2026-09-29.md 含 006B-R1C 小节
- Impact = 无 canonical 源码或契约污染（Git 校验确认精确候选范围）
- External WorkBuddy memory = **NON-AUTHORITATIVE**（非权威工程真相）
- Correction = 偏差已记录；未来任务除非显式授权，不得修改外部记忆
- 006B-R2 = NOT YET AUTHORIZED（pending Architecture Controller 最终封印）
- RC = FROZEN（VERSION=1.1.0，不 tag / 不 push / 不 CI / 不 Release）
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
  - WEAK ROUTER SECURITY DEBT = FIXED（projects.py /api/projects 路由已修复 tenant 隔离与认证；scorestrategy.py 已安全，无需修复）
- 006D-R = IMPLEMENTED CANDIDATE — CORRECTED

- 006D-R = SEALED / ACCEPTED — LOCAL GATE（经 006D-R-C1 纠正，canonical 路由 = /projects/{projectId}/commander）

## TASK-AI-CORE-006E-R — Project Commander HOME / INTAKE / ANALYSIS（2026-09-30）

- 006E-R = SEALED / ACCEPTED — LOCAL GATE CANDIDATE（AUTHORIZED；implementation commit = 0df77d2）
 - implementation commit = 0df77d297b25a30ca9375cb87acb17e6eb51f5da（feat(commander): restore project home intake analysis）
- 006E 在 sealed canonical 路由 /projects/:projectId/commander 内新增三种前端体验模式：HOME（默认）/ INTAKE（资料入口）/ ANALYSIS（分析中心）；均为前端编排/导航视图，不新增全局 Commander 路由。
- 006E modes = HOME / INTAKE / ANALYSIS；Home scope = project-scoped（动态 projectId）
- Commander canonical route = /projects/{projectId}/commander（不变）
- Intake authority = 既有 Tender/Documents/BidDoc 权威（TenderCenter / DocumentsCenter / BidDocAnalysis），仅 SUMMARY+STATUS+NAVIGATION，不判定资料完整度、不建第二资料权威
- Analysis authority = 既有 Tender Analysis 权威（AnalysisCenter 商务/技术/价格），Commander 不持有分析确认/评分/版本权威；draft≠confirmed，AI 建议≠正式分析
- Advisory 仍仅经 advisory-runs（advisory.reanalyze.v1 → analysis.suggest），禁上送 task_type 等 9 个服务端权威键；ANALYSIS 仅「呈现」该能力
- Commander APIs = 3（不变）；new backend APIs = 0；backend source changes = 0；new tables = 0；migrations = 0；new AI authority = 0
 - targeted tests = 5 files / 56 passed（EXIT=0）；006D regression = PASS；frontend full = 243 passed（EXIT=0，net +18）
- typecheck = tsc --noEmit EXIT=0；production build = vite build EXIT=0（仅非阻塞 chunk-size 提示）
- BROWSER E2E = NOT EXECUTED（Windows Playwright 同前 blocker；spec 已更新覆盖 HOME→INTAKE→ANALYSIS，供 Linux CI）
- static architecture gate（§38）= PASS：无全局/legacy Commander 路由、无硬编码 /project/1、API 数=3、无通用命令执行、无前端 provider/WorkBuddy 直连、无客户端 tenant/task/actor、无浏览器分析/项目权威、无伪造进度/在线/成本/评分
- weak legacy router security debt = OPEN / RELEASE-BLOCKING（/api/projects/{project_id} 路由无 tenant 隔离）
- V1.2.0 RC = FROZEN-BLOCKED
 - next = ARCHITECTURE CONTROLLER：若 security blocker 存在 → dedicated security correction；若无 → V1.2.0 RC resume decision

HARD STOP：006E-R 实现提交后不修弱路由 / 不恢复 RC / 不 push。等待 Architecture Controller 最终裁决（006E-R 验收 + V1.2.0 RC baseline 决策）。
# 手动更新治理记录：
