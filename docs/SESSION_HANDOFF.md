# SESSION_HANDOFF

> 新会话入口。**第一步按顺序读**：本文件 → `PROJECT_MASTER_CONTEXT.md` → 按需读 `ARCHITECTURE_DECISION_LOG.md` / `RELEASE_ENVIRONMENT_STATUS.md` / 具体任务报告。
> 最后更新：2026-12-13 09:50 GMT+8 · HEAD `f41e77c` · 更新人：WorkBuddy（REPAIR-47A-38/39 实施 + 发布基线盘点 8.1–8.4）

---

## 1. 三十秒现状

- 平台处于 **M1C 功能完成、生产未发布** 状态：开发/隔离库 `144028`，生产仍 `144025`。
- M1B、M1C、COMPAT-03 已 COMPLETE；COMPAT-02 因当轮发现的缺口被 COMPAT-03 修复，整体可视为已收口。
- 本轮完成平台级审计：18 模块矩阵、404 控件、51 个未使用 API、5 个 Mock 页面已落档。
- **最大问题不是缺功能，而是"看起来有、实际没接"**：Mock 页面与 60 个死按钮。

## 2. 开工前必做（不得跳过）

1. `git rev-parse HEAD`、`git status --porcelain | wc -l` —— 与 §3 基线对比，若不一致先查是否其他会话改动。
2. `docker ps` 确认生产三容器 healthy；`docker inspect` 看启动时间是否被意外重启。
3. 只读查生产库：`alembic_version` 应为 `144025`（**不要执行任何写操作**）。
4. 若涉及迁移/发布，先读 `RELEASE_ENVIRONMENT_STATUS.md` 与 `tasks/TASK-M1C-COMPAT-03.md`。

## 3. 基线（本会话结束时）

| 项 | 值 |
|---|---|
| HEAD | `f41e77cb2856d503e32ea0f320970187e8433b72` |
| 分支 | `master`（跟踪 `origin/master`） |
| 工作树 | 202 项（54 M / 148 ?? / 0 staged），**未提交** |
| 生产 API 镜像 | `90a23129ce51` |
| 生产 DB | `144025` · 159 表 |
| 开发 DB | `144028` · 160 表 |

> 工作树中大量未跟踪文件属**其他会话 WIP**，禁止 clean/reset/checkout 覆盖。

## 4. 本会话产出的文件

```
docs/PROJECT_MASTER_CONTEXT.md        全局主上下文（权威）
docs/PRODUCT_BLUEPRINT.md             产品总纲（原始文件缺失，已标注）
docs/PLATFORM_CAPABILITY_MATRIX.md    18 模块能力矩阵
docs/PLATFORM_INTEGRATION_AUDIT.md    交互/API 审计明细
docs/ARCHITECTURE_DECISION_LOG.md     9 条架构决策 + 4 项待决
docs/RELEASE_ENVIRONMENT_STATUS.md    环境事实
docs/SESSION_HANDOFF.md               本文件
docs/tasks/*.md                       5 份任务档案
.tmp/platform-audit/                  审计原始数据与脚本
```

## 3.16 本轮（2026-12-05 13:06–14:05）REPAIR-21 飞轮

| 项 | 结果 |
|---|---|
| 飞轮链路 | 真实：run → ai_jobs；deposit 门禁 confirmed=false→400，true→知识文档 |
| **修复** | 重复回流产生重复知识文档 → 加 `(tenant,flywheel-retrospective,tender)` 幂等 + 补 source 键 |
| 测试 | pytest 4 passed；Chromium 5/5；DB 二次回流同 doc id |
| 状态 | **PARTIAL**：无结构化复盘表（成功/失败原因）、`bid_results` 未参与、步骤引擎为 simulated |

**REPAIR-22（后已解除阻塞并完成）**：调查发现 legacy `score_items` **无任何写入点且 0 行**，
V2 才是唯一活体系 → 按 ADR-B 直接在服务端做读时适配（不双写、不迁移），
`/api/projects/12/dashboard` 的 `scores` 从 0 → **18 条**，并新增 `scores_source` 标注来源。

## 3.27 本轮（2026-12-06 00:20–00:45）REPAIR-41 入口一致性

| 项 | 结果 |
|---|---|
| 方法 | OpenAPI 485 路径 + Chromium 抓 20 模块真实 API 请求 |
| 结果 | 20/20 页面发起真实请求，0 JS 异常，0 非 2xx |
| 分类 | A 18 / B 1（已修）/ C 0 / D 0 / E 3（ADR）/ F 3（规划中） |
| 本轮修复 | 驾驶舱新增「风险信号（事实值）」区块（后端已有 risk_signals，UI 未展示） |
| 证据 | `.tmp/repair41/net.js` 输出 + Chromium 风险信号 PASS + 17 pytest |
| 未验证 | 全部写按钮逐一执行 PARTIAL；OpenAPI 反向映射 NOT_RUN |

## 3.26 上一轮（2026-12-05 23:32–00:05）REPAIR-40 任务链路

| 项 | 结果 |
|---|---|
| 关联盘点 | ai_jobs(biz_project_id/tender_id)、analysis(2跳FK)、solutions(tender)、quotes(quote→tender + source_analysis_version_id)、delivery(biz_project)、retro(双列) |
| 服务端 | 新增 `GET /api/jobs/{id}/chain?tenant_id=`，只按真实 FK JOIN，跨租户 404 |
| 前端 | AITaskCenter 详情新增「业务链路」面板（无 mock） |
| 验收 | 真实 job10 → project21/tender14，5 类关联各 1；3 pytest；83 回归；Chromium PASS |

## 3.25 上一轮（2026-12-05 23:10–23:45）REPAIR-39 安全核验

| 项 | 结果 |
|---|---|
| SAFE_EXTRA_FIELDS | 14 字段白名单，未知 extra 不序列化；Bearer/sk-/password 脱敏 |
| 发现并修复 | 6 个路由 `_err` 用 `detail=str(e)` 回显内部异常 → 新增 `safe_errors.internal_error()` 统一脱敏 500 |
| 负向验证 | 注入 DSN/SQL 的 RuntimeError：修复前有敏感词，修复后 0 命中 |
| 隔离 | 跨租户 404、同租户项目过滤 PASS |
| 验收 | 7 pytest（39 专项）+ 39 回归 + 真实 API 5 端点 + Chromium 可观测性页 PASS |

**新增文档**：`docs/SECURITY_AUDIT.md`、`docs/tasks/TASK-REPAIR-39-SAFE-FIELDS.md`。

## 3.24 上一轮（2026-12-05 22:23–23:10）REPAIR-33A + 38

| 任务 | 结果 |
|---|---|
| REPAIR-33A 池耗尽 | **DONE + 修复**：36 并发原 `34×500+2×200` → 改为全局映射 `sqlalchemy.exc.TimeoutError → 503 + Retry-After` 后 `35×503+1×200`；无敏感信息泄露；连接数回落 1、数据无损 |
| 全平台缺口复核 | 20/20 路由渲染 PASS（非业务闭环）；发现"后端有 project_id 过滤但 UI 无入口" |
| REPAIR-38 | **DONE**：AI 任务页项目筛选接通，Chromium all=11 / p20=2 / p12=5 |
| 跨模块闭环重跑 | 31 断言 30 PASS + 1 项"重复冻结返回 200"复核为幂等设计 |

**回归**：40 passed（8 文件）+ 10 passed（池/引擎）；tsc 0、build 成功。
**隔离**：`bid_pool_test` 已 DROP；生产零变更。
**下一项**：待领取（34B/35/36/37 实施仍 NEEDS_APPROVAL）。

## 3.23 上一轮（2026-12-05 21:34–22:50）REPAIR-34A/35/36/37 设计

| 任务 | 结果 |
|---|---|
| REPAIR-34A 流程持久化设计 | **DESIGN COMPLETE**：4 实体（definitions/versions/runs/run_nodes）+ 状态机 + 11 个 API 契约 + 144032 迁移方案 + PG 必测矩阵；**ADR-A=PROPOSED** |
| REPAIR-35/36/37 | 均为 DESIGN_ONLY，实施未授权；对应 ADR 补 PROPOSED 边界 |
| 顺带真实修复 | `bid_knowledge_service._serialize_asset` 未识别 `FailureCase.project_name`，案例中心显示 `FailureCase-1`；已修复，7 passed |

**实施门禁**：`REPAIR-34B = NEEDS_APPROVAL`；35/36/37 实施同等门禁。
**未做**：迁移、`models.py`、建表、Phase 10.4、Git 提交。

## 3.22 上一轮（2026-12-05 21:01–22:25）REPAIR-32 并发 + 33 断连

| 任务 | 结果 |
|---|---|
| REPAIR-32 并发建项 | **DONE + 修复 P1**：同编号 8 并发原为 `1×200 + 7×500`；改为捕获 IntegrityError → **`1×200 + 7×409`**；12/12 断言；59 回归 |
| REPAIR-33 断连恢复 | **DONE**：`pg_terminate_backend` 终止 5 条连接后，10 并发全 200，`biz_projects` 36 行不变 |

**隔离**：独立库 `bid_conc_test`（Alembic 144031），验证后 DROP；未重启 PG、未动开发库。
**代码变更**：`enterprise.py`（DuplicateProjectCode + IntegrityError 捕获）、`routers/bidops.py`（409 映射）。
**下一项**：REPAIR-34 流程编排持久化（ADR-A 审批门）。

## 3.21 上一轮（2026-12-05 20:31–21:45）REPAIR-30 全平台总验收

| 项 | 结果 |
|---|---|
| 业务链路 | 新建项目 21/招标 14，19 步真实 HTTP：导入建项→分析评审确认→评分卡→报价绑定→方案→AI 任务→交付冻结导出→结果→复盘确认→沉淀案例→案例检索，**31 项断言 29 通过 + 2 项复核改判** |
| 模块 | 18 模块接口全部 200；Chromium 18 路由全 PASS |
| 隔离 | 项目 B 看不到 A 案例；跨租户 403/404；不存在项目 404 |
| 稳定性 | 重启后数据全在；错误无 SQL/栈泄露；重复冻结幂等（digest 不变） |
| 回归 | **54 passed**（10 文件，exit=0） |
| 构建 | tsc 0 错误；vite build 37.4s |
| 未完成 | 并发建项、数据库断连恢复 = **NOT_RUN**（需压测工具/独立窗口） |

**新 ADR**：ADR-H canonical/legacy 渐进收敛（S1–S5，只增不改、读时适配、逐表退役）。
**遗留 P2**：AI 任务列表无分页（10 条 58KB）。
**REPAIR-31（本轮追加）**：jobs 列表分页（limit/offset，默认全量兼容），6 pytest，页面仍正常。
**下一项**：REPAIR-32 并发与断连压测（需先准备压测工具）。

## 3.20 上一轮（2026-12-05 19:44–21:15）REPAIR-28 + 25A

| 任务 | 结果 |
|---|---|
| REPAIR-28 项目关联统一 | **DONE**：18 模块审计（`docs/PROJECT_LINKAGE_AUDIT.md`）；迁移 **144031** 给 `ai_jobs` 加 `biz_project_id/tender_id/source/created_by` 并回填 3–9；5 pytest；`?project_id=20→2 / 12→5` |
| REPAIR-25A 风险模型 | **DONE（信号）/ 阈值 BLOCKED**：`risk_signals` 9 项，3 项 null+原因；ADR-G 待产品定义等级与阈值 |

**结构性问题**：canonical(`biz_projects`) 与 legacy(`projects`) 双平面并存，跨平面必须经
`canonical_entity_links`，不得按 ID 猜。
**迁移状态**：开发库 **144031**，`bid_mig_test` 验过 up/down/up。
**下一项**：REPAIR-30 全平台端到端验收（未开始，检查点已存）。

## 3.19 上一轮（2026-12-05 18:53–20:10）REPAIR-24A + 25

| 任务 | 结果 |
|---|---|
| REPAIR-24A 复盘→案例 | **DONE**：迁移 **144030**（bid_cases/failure_cases 加 source_retrospective_id + biz_project_id + tender_id + 唯一约束）；CONFIRMED+deposit 时投影，won→成功/失败→failure；6 pytest；Chromium 4/4 |
| REPAIR-25 指标统一 | **DONE**：`/api/projects/{id}/dashboard` 新增 `metrics`（完成度=wb_tasks 完成率、预计得分=sum(target_score)，风险/时间窗 null+原因）；首页 `metrics_meta`；`docs/METRIC_DICTIONARY.md` |

**关键修复**：UI 此前无法设置中标/未中标（默认 unknown），导致永不生成案例 → 新增「投标结果」选择器。
**迁移状态**：开发库 **144030**，`bid_mig_test` 验过 up/down/up。

## 3.18 上一轮（2026-12-05 15:06–17:00）REPAIR-24 + 25

| 任务 | 结果 |
|---|---|
| REPAIR-24 复盘模型 | **DONE**：新增 `retrospectives`/`retrospective_findings`（迁移 **144029**，up/down/up 验证）；6 pytest；Chromium 9/9；CONFIRMED 后沉淀知识 doc，重复沉淀幂等 |
| REPAIR-25 指标统一 | **PARTIAL**：`tasks_open` 由硬编码 0 改读 `wb_tasks`（实测 0→1），新增 `metrics_meta` 口径说明；其余指标缺产品定义 |

**迁移状态**：开发库 144028 → **144029**；独立库 `bid_mig_test` 验证回滚。
**下一项**：REPAIR-26 流程编排持久化（BLOCKED，等 ADR-A 审批）。

## 3.17 上一轮（2026-12-05 14:52–15:35）REPAIR-23 + 22A

| 任务 | 结果 |
|---|---|
| REPAIR-23 工作台 NotWired | **DONE**：模板分区接 `/api/templates`(+kinds)，AI 分区接 `/api/ai-providers` 并说明授权闸门；删除死组件；Chromium 6/6 |
| REPAIR-22A 评分契约 | **DONE**：实测 legacy 无写入点、0 行 → V2 权威；契约 + 迁移方案入档 |
| REPAIR-22（连带） | **DONE**：dashboard 改读 V2，项目 12 `scores` 0→18；`scores_source` 标注 |
| ADR | A 流程持久化（提议）、B 评分 V2 权威（已实施）、C 治理初始化命令（提议）已写入 ARCHITECTURE_DECISION_LOG |

**下一项**：REPAIR-24 飞轮复盘数据模型（需建模，属架构决策，ADR 待补）。
**待裁决**：REPAIR-19（workflow 表）、REPAIR-21 结构化复盘表、REPAIR-15 治理员引导。

## 3.15 上一轮（2026-12-05 12:50–13:50）REPAIR-19 + REPAIR-20

| 任务 | 结果 |
|---|---|
| REPAIR-19 流程编排 | **BLOCKED**：校验/试运行真实（6/6），但设计为纯内存不落库；无 workflow 表，持久化需新迁移 + 破 Phase10.4 gate → 需你决策 |
| REPAIR-20 AI 任务确收 | **DONE**：列表/审核材料/接受产 Final 全真实；Chromium 5/5；DB `ai_jobs(1)=completed` |

**发现**：`ai_jobs` 无 project_id → 无法按项目统计（记 D2）。
**测试陷阱**：接受/拒绝有 `window.confirm`，Playwright 必须 `dialog.accept()`，否则点击无请求。

**下一项**：REPAIR-21 飞轮复盘回流。
**待裁决**：REPAIR-19 是否建 workflow 表；REPAIR-15 治理员引导。

## 3.14 上一轮（2026-12-05 10:35–11:45）REPAIR-17 + REPAIR-18

| 任务 | 结果 |
|---|---|
| REPAIR-17 报价绑定分析 | **DONE**：前端绑定入口（仅 CONFIRMED 可选）+ 后端约束复用；4 pytest、Chromium 5/5；DB `quote_versions(3).source_analysis_version_id=8` |
| REPAIR-18 AI Provider | **DONE**：CRUD + 连通测试 + 掩码全真实；Chromium 6/6；删除 200 列表清空 |

**下一项**：REPAIR-19 流程编排工作台闭环（WorkflowDesigner 目前只验过渲染）。
**待裁决**：REPAIR-15 治理员引导（首个 grant 来源）。

## 3.13 上一轮（2026-12-05 09:50–11:10）执行引擎 + REPAIR-16

| 项 | 结果 |
|---|---|
| 执行引擎 | `tools/autonomous/engine.py` 落地，**8 passed**；三次演练（自动推进/阻塞跳过/预算让出+恢复去重）全通过 |
| 平台限制 | **无常驻 Agent**；会话内连续执行已实现，跨会话靠 `automation` 唤起（未创建，待授权） |
| REPAIR-16 | **DONE**：分析条目「通过/驳回」入口，Chromium 4/4，pytest 2 passed，confirm 由 409→200 |

**下一项**：REPAIR-17 报价绑定分析版本（`bind-analysis` 未调用）。
队列已进引擎：`python tools/autonomous/engine.py status`。

## 3.12 上一轮（2026-12-05 08:39–09:35）REPAIR-14

- **链路打通**：导入建项 → project 20 / tender 10 → 分析 v8（2 条）→ 报价 v3（含算价）
  → 交付包 3（FROZEN，ZIP 34,838B）。数据库 4 条链路断言全真、无孤立记录。
- 浏览器 11/11（含切项目不串数据）；集成测试 6 passed；回归 22 passed。
- **修复**：冻结包重复导出字节不一致 → zip 固定时间戳 + manifest 复用导出时刻，现两次导出 sha256 相同。
- 数据：项目 20 `R14-E2E-084139`（租户 1），仅存在于隔离库。

**下一项**：REPAIR-16 分析条目评审入口（版本停在 PENDING_REVIEW，UI 无法逐条评审）。

## 3.11 上一轮（2026-12-05 08:10–08:45）REPAIR-13

| 模块 | 结果 |
|---|---|
| 交付成果包 | **闭环 7/7**：补「成果项」入口（此前无入口→冻结恒 409→导出永远 disabled），实测导出 34.8KB ZIP |
| 可观测性 | **5/5**：12 次真实 API、0 错误；首轮 404 是我脚本设租户太晚，非缺陷 |
| 治理中心 | **PARTIAL**：`/members` 要求 `TenantGovernanceGrant`，系统无首个授权创建入口；种数据后端点正常 |
| 其余 11 模块 | 静态复核：**0 个无事件按钮、0 处 Mock** |

**下一项**：REPAIR-14 跨模块端到端（项目→招标→分析→报价→交付）。
**待你裁决**：REPAIR-15 治理员引导流程（首个 grant 如何产生，涉及安全边界，我不自造）。

## 3.10 上一轮（2026-12-04 23:40–00:00）

| 任务 | 结果 | 证据 |
|---|---|---|
| REPAIR-08 DocumentsCenter | **DONE**（5 按钮为表单提交，实测 5 次写库成功，7/7） | `.tmp/repair8/verify-docs.js` |
| REPAIR-05 选型列表 | **DONE**：新增 `GET /api/selections`（租户+项目+分页），6 pytest + 6 浏览器 | `.tmp/repair8/verify-selection.js` |
| 纠正 | DocumentsCenter 5 按钮从 FALSE_POSITIVE 改为 CONNECTED（已核实调用真实接口） | `CONTROL_DISPOSITION_REPAIR01.md` |

**收尾修复**：导入页挂载 POST 需 `project.write`，已为隔离库测试角色补授 → 14 模块接口错误从 2 降为 **1**
（仅治理中心 `/members` 404，需治理成员数据，属数据引导而非权限）。

**下一项（直接开工）**：REPAIR-13 —— 14 模块深度闭环，逐模块做"写操作 + 刷新恢复 + 隔离"，
不再只验渲染。优先顺序：招标导入（有 403 待解）→ 交付成果包 → 可观测性 → 治理中心。

## 3.9 上一轮（2026-12-04 22:20–23:40）

| 任务 | 结果 | 证据 |
|---|---|---|
| 强制连续执行规则 | 已写入章程附录 B（最高优先级） | `AUTONOMOUS_DEVELOPMENT_CHARTER.md` |
| REPAIR-07 项目上下文统一 | **DONE**，5 页接入，Chromium 8/8 | `.tmp/repair7/verify-scope.js` |
| REPAIR-04 死按钮处置 | **DONE**，BidAgentCenter 23 + ProposalCenter 11 全部 disabled+原因，6/6 | `.tmp/repair7/verify-agent3.js` |
| 回归 | 三页渲染 + 0 JS 异常（3/3） | `.tmp/repair7/verify-clean.js` |

**下一项（直接开工，无需询问）**：REPAIR-08 剩余控件闭环 → 重点是 `DocumentsCenter` 5 个待复核按钮，
随后 REPAIR-05 需先补 `GET /api/selections` 列表接口（后端 + pytest）。

## 4.0 V3.0 全平台（2026-12-04 18:45）

- 章程已合并 V3.0 附录 A（14 模块覆盖、统一状态口径、跨模块闭环、三份新文档、阻塞处理、检查点）
- 新增 `PLATFORM_MODULE_REGISTRY.md` / `CROSS_MODULE_DEPENDENCY_MAP.md` / `PLATFORM_E2E_ACCEPTANCE.md`
- 14 模块运行时核验：**14/14 渲染、0 JS 异常**；2 个环境侧接口错误（导入 POST 403、治理 404）
- **REPAIR-06 BidAICenter 完成**：删 Mock，接 `/api/bid-knowledge/cases|failures`，真实案例行渲染；推荐能力显式未接入；7/7 浏览器通过

## 4.1 自主开发模式早期（REPAIR-02）

- 新增 `docs/AUTONOMOUS_DEVELOPMENT_CHARTER.md` 与 `docs/AUTONOMOUS_DEVELOPMENT_BACKLOG.md`（长期队列）
- **REPAIR-02 PricingCenter 完成**：真实版本/分项/算价/写库，Chromium 11/11，DB 已核实
- 复核修正：ProposalCenter、BidAgentCenter **早已被其它会话接入真实接口**（此前"Mock"判定为关键词误报）
- 当前唯一真 Mock 页 = `BidAICenter`；`SelectionCenter` 为静态页且缺列表接口

## 5. 已知未完成（按优先级）

| 优先级 | 事项 | 证据位置 |
|---|---|---|
| P0 | **BidAICenter 仍是 Mock**（`loadMockData`），需定能力边界后接入 | 源码 + 浏览器实测 |
| P1 | SelectionCenter 需先补列表接口（当前仅按 id 查询） | 同上 |
| P1 | BidAgentCenter 已接真接口但仍有死按钮 | `CONTROL_DISPOSITION_REPAIR01.md` |
| P0 | 60 个无动作控件（集中在上述 4 页） | 同上 §2 |
| ~~P1~~ | ~~`/templates` 重复路由~~ | **已修复**：拆为 `/templates` + `/templates/builtin` |
| ~~P1~~ | ~~`/quality-alerts` 遇 503 永久"加载中"~~ | **已修复**：状态机 + 重试，11/11 浏览器通过 |
| P1 | 51 个 api 方法无 UI 调用（含分析确认/方案版本） | 同上 §4 |
| P1 | 144027→144026 依赖未解，B′ 未落地 | `ARCHITECTURE_DECISION_LOG.md` ADR-005 |
| P2 | 生产 144025 vs 开发 144028 漂移 | `RELEASE_ENVIRONMENT_STATUS.md` |

## 6. 禁止事项（长期有效）

- 生产迁移 / 生产容器重启 / nginx reload / 镜像替换 / RBAC 扩大：**均需单独授权**
- `git clean` / `git reset` / `git checkout --` 覆盖工作树
- 删除其他会话未跟踪文件、删除隔离数据库、`docker prune`
- 用 Mock 数据或"接口存在"声称功能完成

## 7. 下一步建议（需用户授权）

1. **P0 整合**：为 5 个 Mock 页面接通真实接口，或将其入口标为"规划中"并下线假按钮
2. **P1 修复**：`/templates` 路由去重；`/quality-alerts` 处理 503
3. **发布线**：B′ 迁移链落地 + 历史库兼容脚本 + 候选镜像

## 3.28 本轮（2026-12-06 00:36–01:05）REPAIR-42 错误契约

| 项 | 结果 |
|---|---|
| 后端 | 新增 `api_errors.py`：400/401/403/404/409/422/429/500/503 统一 `{detail,message,error_code,field_errors?,retryable?}`；500 固定文案不含异常串 |
| 前端 | `api.js` 30s 超时 + 状态码中文映射 + `status/errorCode/retryable/fieldErrors`；成功结构不变 |
| 实测 | 401/404/422(带 field_errors)/409 真实 API 通过；注入 DSN 的 500 无泄露 |
| 回归 | 7 pytest（42）+ 11 既有；20/20 路由 0 JS 异常、0 非 2xx |
| 反向盘点 | 485 注册路径，20 页面实际用 41；其余未分类，未删任何接口（全量映射 NOT_RUN） |

**修正**：REPAIR-41 的"模块数/问题数/ADR 数"是三个维度，不可混算（已写入审计文档）。
**下一项**：REPAIR-43 AI Provider-AI任务-知识飞轮协同（已领取）。

## 3.27 之前：REPAIR-41 入口一致性

## 3.29 本轮（2026-12-06 01:08–01:30）REPAIR-43 Provider 链路

| 项 | 结果 |
|---|---|
| 修复 | `run_request` 缺 `provider.enabled` 复校验（预览后停用仍可执行的漏洞） |
| 实测 | key 掩码 sk-t…7890 / 原始 0 命中；停用 preview 400；未确认 run 400；端口关闭 run 400 且 request=failed；重复 run 400 |
| 成果边界 | 失败场景未生成 WorkbenchTask；成功仅写 draft + 新版本 |
| 回归 | 5 专项 + 24 总量 passed；Chromium Provider 页 PASS |
| 未验证 | 真实外部 Provider 调用（NOT_RUN，遵守不外发业务资料）；飞轮链路沿用既有证据 |

**下一项**：REPAIR-44 项目上下文与跨模块一致性（已领取）。

## 3.30 本轮（2026-12-06 10:09–10:50）REPAIR-44 项目上下文

| 项 | 结果 |
|---|---|
| 静态审计 | 硬编码 project_id 0 处；页面私有 project state 0 处 |
| 修复 P1 | 顶栏切换事件 `bid:project-changed` 无人监听 + AITaskCenter 用局部 state → 改订阅 store |
| 三项目验收 | A–G 共 7/7 PASS（切换/刷新/直接 URL/交付页取数/无 JS 异常） |
| 单测 | `useProjectScope.test.ts` 5 passed |
| ADR-H | 逐表平面/读写方已列表，未做任何迁移或双写 |

**下一项**：REPAIR-45 全平台权限与租户隔离（待领取）。

## 3.31 本轮（2026-12-06 11:09–11:40）REPAIR-45 权限与隔离

| 项 | 结果 |
|---|---|
| 权限矩阵 | 9/9 PASS：401 / 404 跨租户 / header 伪造无效 / 只读成员写被拒 |
| 跨租户浏览器 | PASS：租户5 用户访问 /project/21 → 404，无数据泄露 |
| 修复 | 无需改代码（现有服务端授权正确） |
| 清理 | 撤销测试用户成员关系与会话；用户行因审计外键保留 |
| 未验证 | 全 20 模块×5 角色矩阵、429（无限流）、ADR-A/ADR-C 门禁 |

**下一项**：REPAIR-46 流程持久化 = NEEDS_APPROVAL（ADR-A 未批）→ 跳至 REPAIR-47。

## 3.32 本轮（2026-12-06 11:40–12:20）REPAIR-47 综合验收

| 项 | 结果 |
|---|---|
| 20 模块 | 20/20 PASS（fresh 抓包），0 JS 异常/0 非 2xx |
| API 清单 | 485 路径 / 559 方法级：A 52、C 50、F 1、U 456（U 明确标未分类） |
| 权限矩阵 | 真实角色 import_admin(8)/quote_operator(21)；20 模块权限码对照；9 用例实测 |
| 429 | NOT_IMPLEMENTED + 三级限流设计（未实施） |
| 文档 | `API_DISPOSITION_REPAIR47.md`、`PERMISSION_MATRIX_REPAIR47.md`、`RATE_LIMIT_DESIGN.md` |

**未完成**：U 类 456 条未逐条判定；legacy 回退未逐点实测；删除类权限未探测。
**下一项**：REPAIR-48（数据完整性）待领取。

## 3.33 REPAIR-47A（2026-12-06 12:18–12:55）

| 项 | 结果 |
|---|---|
| 口径修正 | 485 路径 / 559 方法级；41 路径 ≈ A 类 52 条（粒度不同） |
| 分类 | A=52、C=50、F=1、U=456（与 REPAIR-47 一致，本轮重采） |
| 新增证据列 | 每端点带 模块/权限码/模型/租户/项目/测试引用/风险/分类/置信 |
| 第一批 | 认证·RBAC·租户·治理 81 条，HIGH 61 条；治理类实测 403/404 |
| 429 | NOT_IMPLEMENTED；设计补 并发控制/过期/多实例一致性 |
| 未完成 | U 456 条仍未逐条人工定论；模块归属 17 条未知 |

**下一项**：恢复 REPAIR-48（数据完整性治理）。

## 3.34 REPAIR-47A-02（2026-12-06 12:42–13:20）第一批人工核验

| 项 | 结果 |
|---|---|
| 范围 | auth/rbac/governance/tenant/quality_governance/identity_binding 共 60 条 |
| 分类 | A=22（前端路径字面量）、U=38（无前端/后端调用者，保留）、C=0 |
| **更正** | **登录端点 429 已实现**（`login_rate_limit.py`，实测 429+Retry-After）；REPAIR-42/47 的"429 完全未实现"是错的 |
| 实测 | 3 次失败后第 4 次 429；无效 token 401 |
| 缺陷 | 本轮未发现 P0/P1 代码缺陷 |
| 未完成 | 38 条 U 需外部证据；第 2–6 批未开始 |

**下一项**：REPAIR-48（已恢复领取）。

## 3.35 REPAIR-48（2026-12-06 14:11–14:45）数据完整性

| 项 | 结果 |
|---|---|
| 模式 | 只读，未 UPDATE/DELETE |
| 规模 | 162 表 / FK 355 / 唯一 83 / CHECK 48 / 索引 383 |
| ①② | 悬空外键 **0**（9 条关键边全查） |
| ③④ | 归属缺失 3 条（tender#3 演示、ai_jobs#1/#2 R20 历史），保留不补 |
| 跨租户/跨项目/重复 | 全部 **0** |
| 链路覆盖 | A–J 已量化；3/7 复盘有案例投影（其余未沉淀，非错误） |
| 修复 | **无**（未发现错误数据）；修复方案阶段不适用 |

**下一项**：REPAIR-47A-03 业务写/审批接口批次。

## 3.36 REPAIR-47A-03（2026-12-06 14:30–15:05）写接口审计

| 项 | 结果 |
|---|---|
| 范围 | 14 模块 118 条写接口；A=17 / U=101 |
| 实测 | 项目/方案/交付三类写入落库；重复 409；跨租户 404 且 0 行 |
| 缺陷 | 无 P0/P1 |
| 未完成 | 101 条未证明前端入口；分析/报价/选型/复盘写接口未实测 |

**下一项**：REPAIR-47A-04（项目/招标/分析/报价/方案/选型批次）。

## 3.37 REPAIR-47A-04（2026-12-06 14:37–15:20）写入闭环映射

| 项 | 结果 |
|---|---|
| 三层证据 | api.js 237 方法有端点；194 端点有页面级调用者；A 由 52→57 |
| 真实写入 | 分析版本#15 / 评分卡#22 / 报价版本#6 / 选型#2 / 方案#5 / 项目#27，全为 DRAFT |
| 审批 | job2 accept 200 → result_reviews#2 + audit_logs 2 条；重复 accept 400 |
| 未验证 | 分析条目、评分项、报价分项与计算、选型版本、方案章节等写接口 |

**下一项**：REPAIR-47A-05（AI/Provider/交付/复盘批次）。

## 3.38 REPAIR-47A-05（2026-12-06 14:46–15:25）

| 项 | 结果 |
|---|---|
| 交付包 | 追加项 200 → 冻结 FROZEN+digest → 重复冻结幂等 → 冻结后写入 409 → 两次导出 SHA256 一致 |
| AI 归属 | 确认 `human_review` 不校验项目/招标归属；job#2 保留不回填，列待业务确认 |
| Provider | 沿用 REPAIR-43 证据，本轮未复测（NOT_RUN） |
| 复盘 | 未执行（NOT_RUN） |

**下一项**：REPAIR-47A-06（六领域操作缺口补齐）。

## 3.39 REPAIR-47A-06（2026-12-06 15:08–15:45）

| 项 | 结果 |
|---|---|
| 技术分析 | submit→PENDING_REVIEW→confirm→CONFIRMED；重复确认 409 |
| 报价 | 分项校验 400；bind-analysis→200（v15 CONFIRMED）；跨招标绑定 404；lock 403 |
| 评分 | 加项 200；确认 400 SCORE_TOTAL_MISMATCH |
| 未完成 | 选型版本、方案章节、项目/招标修改；calculate 字段契约待查 |

**下一项**：继续 U 类接口与剩余六域缺口。

## 3.40 REPAIR-47A-08（2026-12-06 15:55–16:55）

| 项 | 结果 |
|---|---|
| 复盘状态机 | DRAFT→PENDING_REVIEW→CONFIRMED 全通；驳回→REJECTED→改稿→重提→确认；CONFIRMED 不可编辑(409) |
| 案例投影 | won→bid_cases#5；lost→failure_cases#3；abandoned→failure_cases#4；**unknown→0 案例**（skipped 明确返回） |
| 知识沉淀 | doc#12 落库；二次沉淀 idempotent=true、文档 id 不变、案例不重复；content_hash 与 chunk 正文 sha256 一致 |
| 追溯 | case.source_retrospective_id ↔ retro.id 双向可读；provenance 含 retrospective_id/tender_id/outcome |
| 审计 | create→finding→submit→reject→update→submit→confirm(self_review=true)→deposit 顺序完整 |
| **缺陷 1（P1）** | 飞轮 run / 沉淀未做成员校验：tenant-1 用户可在 tenant 5 写入 ai_jobs#13 → 已加 resolve_tenant_for_user，复测 404 且零写入 |
| **缺陷 2（P1）** | knowledge_bases.code 全局唯一，第二租户永远 500「编码已存在」→ 收敛为 (tenant_id, code)，迁移 144032 |
| 缺陷 3（既有红） | test_alembic_migration 表数断言 159 未随 REPAIR-24 同步 → 更正 161；144031 处实测已 161 |
| 遗留红 | test_legacy_db_stamped_without_data_loss：144029 对 create_all 已建表不幂等，属他人未提交迁移，未擅改 |
| 前端 | 案例中心原为 U 类（无调用者）→ 新增 listCases/getCase + CaseCenterPanel，Playwright 实测 8/4/4 条与详情 |
| 测试 | 新增 6 例；回归 37 + 150 + 21 通过（1 既有失败） |

**下一项**：Provider/正常归属确收/calculate 契约等遗留待办；其余 U 类接口继续分批。

## 3.41 REPAIR-47A-09（2026-12-06 17:00–18:05）

| 项 | 结果 |
|---|---|
| 报价 calculate 400 | 非契约问题：`quote_items#7` `MANUAL` 且 `unit_bid_price=NULL`；补价后 200 + digest `a445be9b…` |
| **缺陷 1（P1）** | 不可算价版本仍可进 PENDING_REVIEW（永远锁不住）→ `submit_for_review` 前置试算，live 400 且状态不变 |
| **缺陷 2（P1）** | launcher 两处 `create_job` 未传归属列 → 业务 AI 作业 `biz_project_id/tender_id` 恒 NULL → 新增 `_job_attribution`（canonical `Tender.biz_project_id`，跨租户 fail closed） |
| **缺陷 3（P1）** | `_job_solution_id` 不读 `business_refs.solution_id` → 确收成功但从不写 Final → 补只读回落；job#16 `null/null` vs job#17 `6/1` |
| **缺陷 4（P2）** | `tender_ops._ai_executor` 降级静默 → 新增 `degraded/degraded_reason`，live 6 步均带原因 |
| Provider 真实执行 | `solution.generate_section`→`starsea/deepseek-v4.1-flash` 200，内容含真实招标名；`analysis.suggest` 502 因主模型 `deepseek-v4-flash-starsea` 该账号无渠道 |
| 飞轮 run | 9 步：1 步 `engine=ai`、6 步模拟（带原因）、2 步 placeholder；`knowledge_document_ids=[]`（设计如此） |
| 待裁 | 5 个 capability 命名与 routing 不一致；`strategy_suggest` 主模型不可用；`/api/ai/*` 恒只有 mock（`ai_infra` 独立 registry） |
| 测试 | 新增 15 passed；回归 386 passed（报价 134 / AI工作区 119 / 飞轮 27 / 任务方案 106） |

**下一项**：routing/capability 命名与 ai_infra 双轨属配置/架构决策，需授权；其余 U 类接口继续分批。

---

## 3.42 REPAIR-47A-10（2026-12-06 18:05–18:35）父子对象绑定专项

| 项 | 结果 |
|---|---|
| 方法 | 正则枚举 22 条双路径 id 路由，逐条判定"是否校验父子归属"，不靠抽样 |
| **缺陷 1（P1 写 / P2 读）** | `solution_sections` 无 `solution_id`，归属走 `chapter_id→chapters.solution_id`；`write_content`/`list_section_versions`/`map_requirement` 只校验租户 → 同租户内 `POST /solutions/A/sections/{B 的小节}/content` 返回 200：正文落进 B 的小节、`SolutionVersion` 记在 A 名下、`A.current_version` 被递增（live PG 实测 0→2）。新增 `_assert_section_in_solution`，三处接入；修复后同请求 404「小节不存在」、落库零污染 |
| **缺陷 2（P3）** | `decide_continuation` 收下 `template_id` 却完全不用，`doc_template_merges.template_id` 有列无人核对 → 路径模板 2 决策了模板 1 的 merge（200 merged）。补关键字参数并参与 WHERE |
| **缺陷 3（P2）** | `analyze_item` 不校验评分项项目归属，`_proposal_for_item` 却按路径 project 取正文 → `projects/PA/items/{PB 评分项}` 返回伪造覆盖率。新增 `_assert_item_belongs_to_project`：能证明不一致才 404，`Tender.biz_project_id IS NULL` 保持原行为（避免把所有 legacy 评分项打成 404） |
| 选型空版本可提交 | **判定不是缺陷**：`EDITABLE_VERSION_STATUSES=("DRAFT","REVIEWING")`，实测空版本提交 200 → REVIEWING 内补需求/候选/匹配 → confirm 200 CONFIRMED。与报价域"永远锁不住"本质不同，**未加门禁** |
| 已正确、未改动 | `PATCH/DELETE projects`、`POST /jobs/{jid}/process`、开标记录删除、招标要求核对、复盘条目删除、治理四个双 id 端点、project_context 两个端点（均按三元或 JOIN 定位） |
| 非缺陷 | `product.write` 403 = 租户角色未授予（RBAC 最小权限设计） |
| **既有红灯归属** | `test_phase42_audit_coverage[ai.py]`：`apply_review` 在 HEAD 存在、被**其它会话**未提交的 `routers/ai.py` 改动删除；本轮未触及该文件，未修 |
| 测试 | 新增 21 passed（5 文件）；合并回归 42 文件 / 563 例 / 562 passed / 1 既有红（见上）；分批：选型 31、方案工作区 129、项目删改 53、模板 102、质量 48、跨模块 137 |
| dev 库 | 验证创建 solution 7–10，观测污染后按 id 精确清理，`solutions` 回到 6 条；未 touch 生产库 |

**下一项**：双 id 路由已全部定论；下一步转向单 id 写接口的状态机负路径（每域取最高风险 3–5 条），以及 47A-09 遗留的三项配置/架构待裁。

---

## 3.43 REPAIR-47A-11（2026-12-06 18:26–19:55）状态机负路径专项

| 项 | 结果 |
|---|---|
| **P1 缺陷（已修）** | `POST /api/analysis-versions/{id}/reject` 每次必 500：`reject_version()` 写 `REJECTED`，但 `ANALYSIS_VERSION_STATUSES` 与 `ck_analysis_version_status` 都只有 4 态 → `IntegrityError: CHECK constraint failed`。修前 live PG 实测 `HTTP=500 INTERNAL_ERROR`；修后 `200 REJECTED`，二次 409，`confirm` 命中此前不可达的「版本已被拒绝，永不作为权威版本」 |
| 根因 | 枚举/约束/赋值三处不同源；`_ALLOWED_TRANSITIONS` 与 `confirm_version` 的 REJECTED 分支证明业务意图一直在，是 schema 漏配（该分支此前为死代码） |
| 长期隐身原因 | 测试源码 `/reject` **零命中** + 前端无 reject 入口（`api.js` 只封装 confirm/submit/supersede）+ 异常被包成 `retryable:true` 的 500 |
| 修复 | `models.py` / `analysis_service.py` 常量补 REJECTED；新迁移 **144033**（PG DROP/ADD CHECK，SQLite batch 重建，幂等跳过，downgrade 先把 REJECTED 落回 DRAFT）；dev PG 已升级至 144033 |
| 新增测试 | `test_repair47a11_state_machine_negative.py` **13 例**：分析 reject 4 / 分析 confirm 4 / 报价 review 5。只补测试，未改三处（读码确认正确）门禁实现 |
| 覆盖探针 | `_route_probe_plugin.py` 打点 `APIRoute.handle`；全量 4320 例 → 路由 560 / 已分派 401；写端点 291 / 命中 216 / **零命中 75**，动作型 **12**。文本匹配法同批 14 条，多出 2 条假阳性 → 彻底弃用文本法 |
| 零覆盖动作端点 | 12 条（ai-authoring cancel、bid-intel confirm、bid-knowledge review、clarification confirm、external-dispatch deposit-knowledge、inquiry/logistics cancel、section-tasks cancel+submit-external-result、score-cards confirm、templates confirm、solutions final deposit-knowledge）；其中 6 条读码确认实现正确，属**覆盖缺口非缺陷** |
| 非缺陷判定 | 选型空版本可提交维持 47A-10 结论；bid-knowledge 5 态迁移表 + 非 BidCase 拒绝；两个 cancel 仅 planned/DRAFT；组装/交付/复盘已有负路径 |
| 环境副作用 | 未设 `DATABASE_URL` 跑 `alembic upgrade head` → 连带升级了 `backend/bid_platform.db`（dev SQLite），触发隔离守卫红灯；新会话快照已恢复绿。**今后跑迁移必须显式指定 PG URL** |
| 红灯归属 | 全量 4320 例 43 失败 / 4 错误：3 ERROR 为本轮中途改文件的伪影（改完单跑通过）；其余为 apply_01a/01b/01c（`mark_for_review` 缺 `content_json`）、04c token（None vs 0）、隔离静态扫描（`test_repair43/45/33a` 未跟踪文件）、`phase42[ai.py]`、`m1b` 时序污染、alembic legacy stamp（移除 144033 后同样失败） |
| 测试计数 | 新增 13；相关域合并回归 17 文件 / **199 例 0 失败 0 错误 0 skip**（276.8s）；迁移套件 22 例 21 过 1 既有红 |

**下一项**：12 个零覆盖动作端点可按域补 HTTP 用例（不改实现）；`_ALLOWED_TRANSITIONS` 死常量、phase-33 规范 4 态表述、迁移 downgrade 的 PG 实测待裁。

---

## 3.44 REPAIR-47A-12（2026-12-06 20:20–21:10）零覆盖动作端点 HTTP 门禁

| 项 | 结果 |
|---|---|
| **缺陷 A（已修）** | `POST /api/bid-knowledge/review` 对「资产不存在/跨租户」返回 **500 INTERNAL_ERROR retryable:true**。根因：`_get_owned_asset` 抛 `KnowledgeTraceReferenceError`（基类 `Exception`，既非 `ValueError` 也非 `PermissionError`），router 三档 except 全不命中 → 末尾 `except Exception → 500` 并透出内部文本。修复：显式映射 **404** |
| **缺陷 B（已修）** | `POST /api/tenants/{tid}/solutions/{sid}/final/deposit-knowledge` 缺 `knowledge.deposit` 时返回 **500「飞轮操作失败」retryable:true**。根因：`rbac.assert_permission` 抛 `PermissionDeniedError`，`flywheel._err` 分支表无此类型 → 落末尾 500。修复：`PermissionDeniedError`/`IdentityNotBoundError` → **403** |
| 横向佐证 | 同一缺失权限（dev PG tenant 1 admin 同时缺 `knowledge.approve` 与 `knowledge.deposit`，只读核实 29 个权限点）：`/bid-knowledge/review` 给 403、`/final/deposit-knowledge` 给 500 —— 同一前置条件两种答案，是本轮定位 B 的主要线索 |
| 其余 10 条 | 读码 + 实调一致：**实现正确、纯覆盖缺口**，未改实现。含 `score-cards confirm` 三重校验、`clarification confirm` 真幂等（不递增 version）、`ai-authoring cancel` 对 `sent` 不改写、`bid-intel confirm` 分值取自服务端且同名冲突 409、`section-tasks cancel` CANCELLED 真终态、`submit-external-result` 正文只进 PENDING 暂存、`inquiry/logistics cancel` 状态白名单 |
| 执行器数据面 | 两条 `deposit-knowledge` HTTP 面只允许拒绝：匿名 **401**、人工会话 **403**（"数据面…人类会话禁止使用"）。正路径只能经 MCP authenticated executor，故以函数层（`user=None` + `authenticated_principal=TenantUser`）补 409 状态门禁 |
| 新增测试 | `test_repair47a12_zero_coverage_gates.py` **46 例**（11 个类），`tests=46 fail=0 err=0 skip=0` 93s |
| 宽回归 | 20 个相关套件 **276 例 0 失败 0 错误 0 skip**，182s，exit=0（ai_authoring / bid_intel / clarification / external_dispatch×2 / flywheel×3 / phase28×2 / phase39×2 / phase57 / proposal×2 / scorestrategy / score_points / template_library / w2_c01） |
| 真实服务探针 | 18097（**未重启**，无 `--reload`，跑修复前代码）：飞轮沉淀 **500 复现**；执行器数据面 403/401 正确；bid-knowledge 因 dev 库无 `knowledge.approve` 先返 403，500 分支线上不可达 |
| 隔离红线 | 新增文件零命中；`test_test_isolation` 仍 2 红 = `test_repair33a/43/45` 他人未跟踪文件（`??`） |
| PG 核对 | `alembic_version=144033` 未变；本轮**未产生迁移**，两处修复均为纯异常映射（方言无关） |
| 局限 | 缺陷 A 未线上复现（需先授 dev 库权限，未做）；两处修复未在线上生效（不重启）；执行器正路径无 HTTP 凭证链路；`update_asset_status` 的 `last_verified_at` 在 `BidCase` 无对应列、审核时间不落库（**未修，待裁**）；未跑全量 4320 例（改动仅两处异常分支） |
| 工作树 | 未 stage / 未 commit / 未 push；`git diff --cached` = 0；HEAD `f41e77c` |

**下一项**：队列已无 READY（43 COMPLETED / 2 NEEDS_APPROVAL / 1 BLOCKED）。待裁项：`except Exception → 500` 全局兜底策略（是否统一禁止对确定性错误标 `retryable:true`）、`update_asset_status` 的 `last_verified_at` 落库、`bid-knowledge` 应先校验 `asset_type` 再查资产（当前先查后判，类型不支持但 id 不存在时报 404 而非 400）。

---

## 3.45 REPAIR-47A-13（2026-12-06 21:09–21:30）错误码映射普查

| 项 | 结果 |
|---|---|
| 普查方法 | AST 遍历 `routers/*.py` + `*.py`，筛「返回 HTTPException 且含 status_code=500」的函数，提取 `isinstance(x,T)` 类型集合 |
| 普查结果 | 映射函数 **5 个**（3 个真分派 + `api_errors`/`safe_errors` 全局兜底） |
| 正确 | `routers/workspace.py:_err` 已是**参考实现**：PermissionDenied→403、IdentityNotBound→403、NotFound→404、域错→400 |
| 已修（前一轮） | `routers/flywheel.py:_err`（47A-12） |
| **本轮修** | `routers/proposal_generation.py:_map_error` 从编排器导入 `PermissionDeniedError`（`OrchestratorError` 子类），与 `rbac.PermissionDeniedError` **同名不同源、互不继承** → rbac 版会穿过全部分支落 500+retryable，且 `OrchestratorError` 分支会把它降成 400。补防御性映射 `rbac.PermissionDeniedError`/`IdentityNotBoundError → 403`，置于编排器分支之后、`OrchestratorError→400` 之前 |
| 无需改 | `routers/retrospective.py:_err`（不调 assert_permission）；`routers/project_mapping.py`（用 `has_permission` 显式 403） |
| 新增测试 | `test_repair47a13_error_mapping_census.py` **17 例**：3 mapper × 确定性错误矩阵 9 例 + 域错误码 5 例 + 静态守卫 3 例（含 flywheel 回归守卫） |
| 静态守卫 | `test_every_router_using_assert_permission_maps_the_error`：router 里凡调 `rbac.assert_permission()` 必须处理 `PermissionDeniedError` 且映射 403 —— 把「新增 rbac 调用忘补映射」变成红灯 |
| 回归 | 7 套件 **126 例 0 失败 0 错误 0 skip**，198s，exit=0（含 47A-12 的 46 例仍全绿，证明新增分支未改判定顺序） |
| 全局策略 | `api_errors.RETRYABLE={429,500,502,503,504}` **未改**：属对外错误契约 + 前端可能据此自动重试，改动为策略决策。建议（待裁）：在 `unhandled_exception_handler` 显式 `retryable=False` |
| 局限 | proposal_generation 缺口是**潜在**（rbac 异常可达性未构造出来），与 47A-12 两处**已复现**缺陷性质不同，报告中已分开写；普查未覆盖 `ai_infra/`、`agent_optimization/`、`context_intelligence/` 子包 |
| 工作树 | 未 stage / 未 commit / 未 push；HEAD `f41e77c` |

**下一项**：队列无 READY。待裁：①`RETRYABLE` 是否含 500；②普查扩展到子包；③`update_asset_status` 的 `last_verified_at` 在 `BidCase` 无对应列（审核时间不落库）；④`bid-knowledge` 应先校验 `asset_type` 再查资产。

---

## 3.46 REPAIR-47A-14/15/16/17（2026-12-06 21:30–23:40）运行时验收 → 三缺口 → 异常映射收口

四项连续推进，全部**未提交**。HEAD `f41e77c`，`git diff --cached` = 0。

### 47A-14 运行时验收（独立实例 18113，未重启 18097）

| 项 | 结果 |
|---|---|
| 实例 | `127.0.0.1:18113` + 独立 SQLite `D:/tmp_r47a14/verify.db`（`BID_AUTO_MIGRATE=0`）；18097 全程未动（该实例此后已自行退出，非本轮停止） |
| A/B 对照 | 同一前置条件：18097（旧码）`500 INTERNAL_ERROR retryable:true` vs 18113（新码）`403 FORBIDDEN` —— 47A-12 两处修复的**运行时可证**证据 |
| 累计 | 13 项全 PASS（A1–A6 / B1–B2 / C1–C3 / 对照组）；A4 用**全新 case id** 补齐（旧 case 已被前轮改为 WAITING_HUMAN，不可复用） |
| 落库核对 | 每次 200 都查库确认 `lifecycle_status`/`human_approval_state` 已变；非法流转 400 后确认 DB 未被改写 |

### 47A-15 第二阶段三缺口

| 缺口 | 结论 |
|---|---|
| ①`last_verified_at` | **真缺陷**：`update_asset_status` 的 APPROVED 分支写 `asset.last_verified_at`，而 `BidCase` **无此列** → 声明式实例静默接受、flush 丢弃，实测 `approved_at` 恒 NULL。改写到真实存在且语义等价的 `approved_at`（零迁移）。未采用"新增列"：与 `approved_at` 语义重复且全局无读取方 |
| ②`asset_type` 校验顺序 | **契约不确定**：`FailureCase + 不存在 id` 给 404，`FailureCase + 存在 id` 给 400 —— 同一能力问题两种答案。改为**类型能力先于存在性**判定，四组合恒 400 |
| ③`RETRYABLE` 默认值 | 见 47A-16 |
| 新增/改写测试 | `test_repair47a12_zero_coverage_gates.py` 追加 4 例；旧 `test_nonexistent_failure_case_is_404` 按新契约改写（它变红正是修复生效的证据） |
| 回归 | 61 例 0 失败（150s，CI 同级旗标） |

### 47A-16 `RETRYABLE` 分级

- `RETRYABLE` 由 `{429,500,502,503,504}` 收窄为 `{429,502,503,504}`；**5xx/429 恒下发显式布尔 `retryable`**——原因是前端 `api.js:103` 在字段缺失时按 `status>=500` 自判可重试，**省略字段等价于允许重试**，只改集合无效。
- `is_transient_exception()` 白名单：`OperationalError` / `InterfaceError` / SQL 池超时 / 内置 `TimeoutError` / `ConnectionError`。**刻意排除 `DBAPIError` 基类**（`IntegrityError`/`ProgrammingError` 会误入）。
- `main.py` 4 个自定义 handler 全部改走 `error_body()`，统一信封（补 `message`/`retryable`，保留 `domain`/`project_id`/`canonical_write_endpoint` 与 `Retry-After`）。
- 新增 `test_repair47a16_retryable_classification.py` **35 例**，含两条静态守卫（每个 `@app.exception_handler` 必用 `error_body`；模块内禁硬编码 `retryable: True`）。宽回归 62 例全绿。
- **局限**：隔离实例上 7 个端点自然探测**无可达 500**，故"500 显式 `retryable:false`"由单元契约 + ASGI 处理器链证明，无数 TCP 级 500 凭证。

### 47A-17 异常映射收口（第三阶段，本轮主体）

| 用户要求 | 落地 |
|---|---|
| 7 个函数保留名称/签名/调用方式 | 全部保留 `_err(exc) -> HTTPException`，函数体改 `return domain_error(exc)` |
| 委托统一映射、不再复制分类 | 新增 `backend/router_errors.py`：`domain_error()` + `authorization_status()` + 按**模块精确**解析的 `_SPECS` |
| 循环导入 | 7 个模块各自在**全新解释器**导入，`resolved_classes()` 均 5/5 解析；`router_errors` 只依赖 `safe_errors`，域类在函数内惰性导入 |
| `HTTPException` 原样透出 | `if isinstance(exc, HTTPException): return exc`，断言 `got is original`（7×4 业务码） |
| 区分三种"权限拒绝" | 三条**独立**分支：`rbac.PermissionDeniedError` / `identity_bridge.IdentityNotBoundError` / 内置 `PermissionError`（继承 `OSError`，既非 `ValueError` 也非 `LookupError`，此前必落 500） |
| 未知异常脱敏 500 | `internal_error(exc)` 返回固定文案；`api_errors` 保证 5xx 显式 `retryable:false` |
| 保留业务码/文案/审计 | `quality_governance_api` **不整体委托**（必须保留 503 `QUALITY_REMEDIATION_STORAGE_UNAVAILABLE` 与 500 `QUALITY_GOVERNANCE_ERROR`），改为插入 `authorization_status()` 前置分支 |
| 7×契约测试 | `test_repair47a17_error_mapping_sweep.py` **127 例**：7×4 异常矩阵、7×4 passthrough、7×脱敏、7×retryable 信封 + 第 8 处 5 例行为契约 |
| 静态守卫防复制 | 两条 + 三处自检：①500 回显异常串全仓扫描（排除 `safe_errors` 常量）；②三段式无授权分支扫描；③**新增**「手写三段式全集 == 已登记 allowlist」+「allowlist 无僵尸条目」 |
| 500 脱敏收口 | AST 普查 **29 处**回显 → 修后剩 **1 处**（`safe_errors.py` 返回常量，合规）。含 `bid_knowledge_center` 7、`agent_optimization/api.py` 7、`proposal_generation` 2、`external_agent_collaboration` 2、`agent_execution` 1、`platform_info` 1、`price_eval` 1 |

**守卫真实抓红 1 次**（不是装饰性测试）：`test_no_three_part_mapper_without_permission_branch` 抓出第 8 处 `routers/quality_governance_api.py:_err`。该模块因业务码约束不能整体委托，故抽出 `authorization_status()` 复用并补 5 例行为断言。

**HTTP 验收（18113，新码，14/14 PASS）**

```
R1 七个委托 router 资源不存在 → 404 ×7（body 均 clean、无 retryable）
R2 ValueError → 400 ×3（ai_authoring 缺 project_id / template 非法 action / multiformat 需确认风险）
R3 零权限租户 4 → 403 ×4（_authz 的 HTTPException 原样透出，业务文案未被覆盖）
R4 quality_governance 三端点 → 403（未落 500），正常租户语义不变（alerts 200 / compare 200 原样）
R5 4xx 响应一律不带 retryable（14 条逐一校验）
```

**测试汇总**

| 范围 | 结果 |
|---|---|
| 异常映射专项（47A-13/16/17 + 错误契约 + 池超时） | **183 例 0 失败 0 错误 0 skip**（223s） |
| 权限与租户隔离（47A-45 矩阵 + security_tenant×4 + f2_05 + 3 个契约） | **135 例 0 失败 0 错误 0 skip**（455s） |
| 全局相关（40 套件：知识中心/质量/方案/模板/导入/评分/审计覆盖） | **612 例 1 失败 0 错误 0 skip**（416s） |
| 前端 | `tsc --noEmit` exit=0；`vite build` 首次 exit=1，**原因不是代码**：沙箱 safe-delete shim 清理 `frontend/dist` 时 `ETIMEDOUT`；改 `--outDir D:/tmp_r47a14/dist_build` 后 **exit=0**（2018 模块，16.5s） |
| 前端改动归属 | 本轮**零前端改动**（全部为 `backend/*.py`）；工作树 93 项前端 dirty 均为其他会话 WIP，构建通过说明其 WIP 当前可编译 |

**唯一红灯归属（诚实标注，非本轮引入）**

`test_phase42_audit_coverage.py::test_service_layer_audit_chain[ai.py]` —— `backend/routers/ai.py` 的工作树版本被**其他会话**未提交地回退了 APPLY-01C（`-64/+6`，去掉 `target` 盖章与 `content_json`），`apply_review` 路由随之消失。证据：`git show HEAD:backend/routers/ai.py` 含 `def apply_review`（写路由 8 个），工作树版本 7 个；API 断言脚本用同一 `_routes()` 复算得出。本轮未改 `ai.py`，**未修复他人 WIP**。

**局限（显式）**

1. `PermissionError → 403` 分支在 7 个 router 上**无 HTTP 可达路径**（其服务层用 `LookupError`/`ValueError`），仅由单元契约覆盖；跨模块的 `bid_knowledge_service.create_asset` 也无对应路由。
2. `quality_governance_api` 的 `authorization_status` 分支同理无 HTTP 可达路径（探测到的 403 来自 `_authz` 的 `HTTPException` 直通），故补了 5 例行为断言而非只留静态守卫。
3. `proposal_generation._map_error` 的 rbac 分支仍未构造出真实调用路径（47A-13 遗留）。
4. 未跑全量 4320 例（改动面为异常映射，已用 930 例相关域覆盖）；未做 PG16 复验（本轮零迁移、纯映射）。
5. 发现但**未修**（新缺口，另立任务）：`routers/agent_execution.py:787` `except Exception → HTTPException(400, f"Failed to build context: {str(e)}")` —— 未知异常被降级为 400 并回显原文，属信息泄露路径（不是 500，故不在本轮 500 脱敏扫描范围）。

**下一项**：队列已无 READY。待裁：多级审批、Context Ranking、Self-Optimization；`_ALLOWED_TRANSITIONS` 死常量；144033 `downgrade` 的 PG 实测；上述局限 5。

---

## 3.47 REPAIR-47A-18（2026-12-06 23:32–23:55）兜底 4xx 降级与回显收口

| 项 | 结果 |
|---|---|
| **普查方法** | AST：筛「``except Exception`` / 裸 ``except`` 处理器体内抛 4xx 且 detail 回显异常串」。**不筛显式域异常分支**（`except ValueError → 400 str(e)` 是对外业务契约，不得收紧）。命中 **14 处** |
| 缺陷三要素 | ①语义错：未预期缺陷被报成客户端错误；②信息泄露：`str(exc)` 可能带 SQL/DSN/路径，且走 4xx 通道**绕过 47A-17 的 500 扫描**；③吞授权：`price_eval.curve_api` 的 `_authz` 在 try 内，`HTTPException(403)` 被改写为 400 |
| **修前实测（18113 旧码）** | `POST /api/price-eval/curve` 零权限租户 → **`400 BAD_REQUEST`**，body 为 `{"detail":"403: 缺少 project.read 权限"}` —— 授权拒绝被降级，且把 `HTTPException.__str__` 原文回显 |
| **修后实测（18113 新码）** | 同一请求 → **`403 FORBIDDEN`**，detail 为干净的 `缺少 project.read 权限`；区间非法仍 `400 BAD_REQUEST`「报价区间上界必须大于下界」（业务语义未变） |
| 修法 | 已声明的域异常分支**原样保留**（`ValueError→404`、`PriceRuleError→400`、`ResultPipelineError→400`、`MCPError→400`），只把**兜底分支**改为 `internal_error()`（脱敏 500）或 `domain_error()`（业务 400/404/403、未知 500）。新增 `MCPScopeError → 403`（作用域越权同属授权拒绝） |
| 改动文件 | `context_intelligence/api.py`(2)、`routers/agent_execution.py`(1)、`external_dispatch.py`(1)、`mcp.py`(1)、`price_eval.py`(3)、`v11.py`(1)、`knowledge_flywheel.py`(2)、`knowledge_quality.py`(1) |
| **未动** | `routers/ai.py:627/669` —— 该文件被其他会话未提交回改 APPLY-01C，本轮禁止触碰其 WIP，已在守卫 allowlist 登记理由 |
| 新增测试 | `test_repair47a18_fallback_4xx.py` **19 例**：静态守卫 + 3 处自检（违规样例必抓 / 显式分支不误伤 / allowlist 无僵尸条目）+ 真实 HTTP 行为契约（context 500/403/400、curve 500/400/403、xlsx 500、mcp 500/403/400） |
| 回归 | 19 例全绿；相关域 19 套件 **347 例 0 失败 0 错误 0 skip**（411s，CI 同级旗标） |
| **新发现：孤儿模块** | `routers/knowledge_flywheel.py`（`auth` 无 `require_permission`）与 `routers/knowledge_quality.py`（**无 `security` 模块**）**都无法导入**，且 `main.py` 未挂载、全仓无导入方。本轮对其兜底做了同样的脱敏修复，但**只能静态成立、无 HTTP 凭证**；已用断言钉住"未挂载"事实，一旦被挂载立即变红提醒补覆盖 |
| 局限 | `external_dispatch.process` 与 `v11.doc_autofill` 两处仅静态守卫 + 相关域回归覆盖，未构造注入式 HTTP 用例；未知异常路径同样无法在实机上自然触发（与 47A-16 同源局限） |
| 工作树 | 未 stage / 未 commit / 未 push；`git diff --cached` = 0；HEAD `f41e77c` |

**下一项**：待裁 —— 两个孤儿 router 是「接线并补测」还是「删除」；`ai.py` 工作树回退待其会话收尾。

---

## 3.48 REPAIR-47A-19（2026-12-06 23:58–00:05）隔离守卫余红清零

| 项 | 结果 |
|---|---|
| 现象 | `tests/test_test_isolation.py` 长期 2 红：`test_no_test_binds_real_engine` + `test_tests_do_not_import_engine`（47A-11/12 报告里记为「他人未跟踪文件」红灯，无人处理） |
| 根因 1 | `test_repair33a_pool_timeout.py` 在**模块级** `from database import engine`，且附一句恒真断言 `assert engine is not None` —— 收集期即把引擎绑到真实库 |
| 根因 2 | `test_repair43_provider_chain.py` / `test_repair45_permission_matrix.py` 的**内存库局部变量**命名为 `engine`。守卫是**纯文本**匹配（连注释也命中），因此把内存库误判成真实库 —— **不是真的在真实库建表** |
| 修法 | ①33a：删除模块级导入与恒真断言；②43/45：局部变量按项目既有约定改名 `tmp_engine`（该约定的存在意义就是让静态扫描无歧义），行为零变化；注释里也不再出现被扫描的字面量 |
| 结果 | `test_test_isolation.py` + 43 + 45 三套件 **23 例 0 失败 0 错误 0 skip**（此前 2 红） |
| 教训 | 静态守卫的假阳性会**掩盖真问题**：真红灯（33a 的模块级导入）和假阳性（43/45 的局部变量）混在一起，两次修复波都被当作"他人文件，不动"跳过 |
| 工作树 | 三个文件均为 `??`（未跟踪，属既有状态）；未 stage / 未 commit / 未 push；HEAD `f41e77c` |

## 3.49 REPAIR-47A-21（2026-12-07 09:00–09:04）审计写入失败不得静默吞掉

| 项 | 结果 |
|---|---|
| 普查 | 全 backend 可解析失败处理的 `def _audit` 共 31 个：**28 个完全不包 `try`**（审计失败 → 业务 500，fail loud 可见）、**2 个 `except Exception: pass`**、1 个 `raise`（`mcp_tools` 明确不吞） |
| 缺陷点 | `routers/import_intel.py:_audit`、`routers/scoring_workbench.py:_audit` |
| 为什么不是「少一行日志」 | ①`import_intel` 的注释原文承诺「会在结构化日志里留下异常」，实际 `pass`，一行日志都没有——**注释与实现不符**；②`test_phase42_audit_coverage` 全是 AST 静态断言，只能证明审计调用**写在代码里**，证明不了运行时写进去了，静默吞异常恰好让守卫全绿而审计全丢；③调用点之前 service 已 `commit`，`audit_write(commit=True)` 是**第二次** commit，失败时**业务在库、审计行不在、响应仍 200** |
| 修法 | 只加可观测性、不改控制流：保留不抛（改抛会让**已成功**的写返回 5xx，客户端重试产生重复数据，比审计缺失更糟），补 `logger.error(..., extra={"event": "audit.write_failed", "error_code": 类名})`。`event`/`error_code` 均在 `SAFE_EXTRA_FIELDS` 白名单内，**无需放宽日志序列化**；`detail`（含 sha/项目号）与异常原文（含 SQL/DSN/路径）一律不落日志 |
| 测试 | `test_repair47a21_audit_swallow.py` **9 例**全绿：静态守卫（`_audit` 失败分支不得只剩 `pass`）+ 4 自检（违规样例必抓 / 打了日志的分支不误伤 / 非 `_audit` 不误伤 / allowlist 无僵尸）+ 行为契约（不抛 + 必留 ERROR + 日志不含 `deadbeef`/`SELECT 1`/`audit_log`/`db is gone`） |
| 决定性 A/B | 同一守卫跑 HEAD blob → `import_intel:30`、`scoring_workbench:39` **各抓红 1 处**；跑工作树 → 两文件均 **0 命中** |
| 回归 | **80 例 1 失败 0 错误 0 skip**，唯一红仍为 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（他会话未提交回退 APPLY-01C，`git diff --numstat ai.py` 仍 6/64，本轮未改） |
| 局限 | 未改「审计失败是否应阻断业务」这一策略（需先裁 `audit_write` 的 `commit=True` 是否应与业务同一事务）；28 个「无 try」的 `_audit` 未动（风险方向相反）；未在实机构造审计表故障验证「业务确已落库」 |
| 工作树 | `M routers/import_intel.py`、`M routers/scoring_workbench.py`、`?? tests/test_repair47a21_audit_swallow.py`、`?? docs/API_BATCH7_REPAIR47A21.md`；未 stage / 未 commit / 未 push；HEAD `f41e77c` |

## 3.50 REPAIR-47A-22（2026-12-07 09:00–09:12）状态迁移常量从「死策略」改为「受检契约」

| 项 | 结果 |
|---|---|
| 现象 | `analysis_service.py:40` 与 `quote_service.py:40` 各有一个 `_ALLOWED_TRANSITIONS`，全仓**零引用**（AST 无任何 Load），却长得像权威状态机策略 |
| 不止死代码 | 集合**内容与实际行为不一致**：`analysis_service` 漏登 `CONFIRMED → SUPERSEDED`（`confirm_version` 确认事务内原子 supersede 旧 CONFIRMED，源码 `:349`）；`quote_service` 漏登 `LOCKED → SUPERSEDED`（`lock_version` 锁定事务内原子 supersede 既有 LOCKED，源码 `:628`）。两处旧注释都写了「仅在…事务内部原子执行」——**注释里有、集合里没有** |
| 双重误导 | ①往里加一条以为生效 → 静默无效（无代码读它）；②按集合判定 `CONFIRMED→SUPERSEDED` 非法 → 会把正常流程判成缺陷，甚至去「修复」成拒绝该迁移，**直接打断确认/锁定事务** |
| 修法 | 改名 `_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS`（名字即表明文档性，全仓零残留引用）；补全两条缺失迁移；注释显式写明「不参与任何运行时判定」并指明真实校验位置。**运行时行为零变化** |
| 测试 | `test_repair47a22_transition_contract.py` **14 例**全绿：集合必须与逐条登记表**相等**（多一条少一条都红）+ 每条迁移必须在该函数源码找到「目标状态赋值 + 来源状态比较（含 `filter(status == …)`）」取证 + 目标状态必须在版本状态枚举内 + **常量不得在任何函数体内被 Load**（一旦接线即变红，逼其同步更新契约）+ 4 条取证函数自检 |
| 决定性 A/B | 对 HEAD blob 提取旧集合：`analysis` 漏登 `CONFIRMED→SUPERSEDED`、`quote` 漏登 `LOCKED→SUPERSEDED`，**空头承诺 0**（集合里没有谎言，问题全在漏登） |
| 回归 | **74 例 0 失败 0 错误 0 skip**（2m29s，CI 同级旗标）：`phase33_analysis` / `phase34_quote` / `repair16` / `repair17` / `repair47a09` 全绿 → 证明改名与补全集合**未改变运行时行为** |
| 局限 | 未把集合改造成强制策略（集中到服务层统一校验属重构，会动确认/锁定事务路径）；取证依赖「赋值 + 比较」AST 模式，更间接写法（`setattr` / 状态机库）会失效；只覆盖这两个服务 |
| 工作树 | `M analysis_service.py`、`M quote_service.py`、`?? tests/test_repair47a22_transition_contract.py`、`?? docs/API_BATCH7_REPAIR47A22.md`；未 stage / 未 commit / 未 push；HEAD `f41e77c` |

## 3.51 REPAIR-47A-23（2026-12-07 13:40–22:00）审计写入与业务事务一致性

| 项 | 结果 |
|---|---|
| 第一阶段（28 个无 try/except 的 `_audit`） | 27/28 **不转发** `commit`，一律 `commit=True`；`record_audit` = `db.add + db.commit + db.refresh`，提交的是**整个 Session**；审计**无**独立连接；调用点 **172** 个；「业务先 commit 再审计」修复前 **52** 处 |
| 核心判据 | 安全边界不是「有没有 try/except」，而是「审计与业务是否在同一次 commit」。业务只 `flush` → 一次提交（500 是真失败，重试安全）；业务先 commit → 两次提交（500 是**假失败**，重试重复写入） |
| 第二阶段 A–E | A=milestones(9)/logistics(3)/inquiries(7)（服务层 0 处 commit）；B=余项；C=已修的 19 处；D=`biddoc.analyze`/`agent_confirmation`(4)/`platform_executor`(3)；E=`selection`(8,`selection_service` 4 commit)/`pricing`(3,`quote_service` 10 commit)/`canonical`(4)/`v11`(6) |
| 第三阶段修复 | **19 处**，只做位移：`_audit` 移到 `db.commit()` **之前**并留在 `try` 内。**未**加 try/except、**未**吞异常、**未**改 `record_audit` 语义 |
| 修法验证前提（逐模块核实） | `milestone_service` 0 commit/5 flush、`submission_service` 0/3、`inquiry_service` 0/7 且无 smtp/requests/httpx/open → 端点那次 `db.commit()` 确是唯一业务提交 |
| 第四阶段 SQLite | `test_repair47a23_audit_transaction.py` **19 例全绿**：成功/审计失败/提交失败/重试/连续写入 5 类故障注入 + 8 条静态守卫（三模块专项必须 0 命中、余 26 站点 allowlist） |
| 第四阶段 PostgreSQL | **19 例全绿 200.8s**（PG 16.15，隔离库 `r47a23`，每例前 `DROP SCHEMA public CASCADE`）：milestones 5 + inquiries 3 + logistics 3 个 DB 场景 + 8 条静态守卫；另用**独立 psycopg2 连接**直查结束态：`submission_logistics=1`、`audit_logs=1(entity_id=3)` 且集合**相等** |
| 环境插曲 | 首次复跑时 Docker 引擎停止（`/tmp/r47a23_pg4.log` 全部 connection refused）→ 按 USER ACTION REQUIRED 暂停；经授权启动 Docker 后 `docker start m1a2-pg` 重跑通过。`bid-platform-local-prod-*` 启动于 `14:21:04Z`（早于本次操作），**未触碰** |
| 相关回归 | **264 例 / 1 失败 / 0 错误 / 0 skip / 96s**（47A-23 + phase38/39/42/57 + 47A-21/22） |
| 已知红灯 | `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`：工作树 `grep -c "def apply_review"`=0、HEAD=1、`git diff --numstat ai.py`=6/64 → 他会话未提交回退 APPLY-01C，**本轮未触碰 ai.py** |
| ADR | `docs/adr-phase-47a-23-audit-transaction.md`：D1 位移修法（已采纳）、D2 禁止 try/except 掩盖（已采纳）、D3 三域服务层改造（待批）、D4 外部副作用 outbox（待批）、D5 v11 事务边界（待批） |
| 门禁 | `REPAIR-47A-24` D3 / `REPAIR-47A-25` D4 / `REPAIR-47A-26` D5 = **NEEDS_APPROVAL**；`REPAIR-47A-27` PG 复跑 = **COMPLETED**（2026-12-07 22:47） |
| 工作树 | `M milestones.py`(46/21)、`M logistics.py`(28/8)、`M inquiries.py`(42/15)、`?? tests/test_repair47a23_audit_transaction.py`、`?? docs/API_BATCH7_REPAIR47A23.md`、`?? docs/adr-phase-47a-23-audit-transaction.md`；HEAD `f41e77c` 未变；未 stage/commit/push |

## 3.52 REPAIR-47A-28（2026-12-07 23:00–23:26）审计事务守卫扩面

| 项 | 结果 |
|---|---|
| 任务定位 | **不改业务代码**。把 47A-23 §7 局限 3 遗留的 7 个「只登记、未自动守卫」站点纳入可重复执行的静态检查 + 行为测试 |
| 覆盖站点 | **7 个**（与文档登记数一致）：`agent_confirmation.py::execute_confirmed` L318/L325/L332 + `consume_workflow_confirmation` L483；`platform_executor.py::execute_dispatch_platform` L146/L173/L178。R1 范围内命中**恰好 7**；R3 另对 L173/L178 追加 `internal_commit`（同行两类风险，不计入 7） |
| 决定性事实（同形不同义） | `agent_confirmation._audit` = `db.add(...)` **不提交**（`helper_commits=False`）；`platform_executor._audit` = `audit_write(...)` 默认 `commit=True`（`helper_commits=True`）。调用点长得一样，语义相反 → 守卫用独立探测，并把该值写进**每条例外取证** |
| 新增守卫 | `backend/tests/audit_guard.py`（328 行，纯 AST，不连库、不 import 业务）：R1 顺序 / R2 静默吞 / R3 服务层内部提交（按 import 解析一层调用图）/ R4 权限异常降级 500 + `audit_helper_commits` + `scan_tree`/`scan_file`。未登记即红、登记须带理由与取证 |
| 负向控制抓出的两个真问题 | ①**R3 原用「函数内首个审计点」作基准** → `execute_dispatch_platform` 的 L173/L178 整段漏检（0 命中却测试全绿）；改为逐个审计点比较后命中。②**R4 原只查位置参数** → 真实写法 `HTTPException(status_code=500)` 全部漏检（测试用的却是 `HTTPException(500,...)` 位置参数形态）。均已在实现中修复并补用例 |
| 测试 | 47A-28 **28 例**、47A-23 **19 例**，合并 **47 / 0 失败 / 0 错误 / 0 skip / 23.0s**；相关回归 **332 / 1 失败 / 0 错误 / 0 skip / 100.3s**；全部 JUnit XML 计数，CI 同级旗标 `-W error` |
| 验收七条 | 七个站点纳入守卫 PASS / 违规能红 PASS（合成 + **真实模块文本注入**：注入 `db.commit()` 后 R1 由 4→9）/ 正确模式能过 PASS / 静默吞能识别 PASS / 服务层内部提交不误判 PASS（`job.set_job_result` 命中、`rbac.has_permission` 不误报）/ 批准例外可识别 PASS / 47A-23 不退化 PASS（19/19 + 两套独立实现交叉验证 `routers` 结果完全一致） |
| 风险分类 | 7 站点**全部 D 类**（需补偿）：外部副作用已发生且不可回滚 → 不能按 C 类失败关闭（会造假失败）；L173/L178 因服务层内部提交，**路由层无法修**。`blocked_by = REPAIR-47A-25`，**只登记不实施** |
| 已知红灯（非本轮） | `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`：工作树 `grep -c "def apply_review"`=0、HEAD=1、`ai.py` diff 6/64 → 他会话未提交回退，**本轮未触碰 `ai.py`** |
| SQLite/PG 之分 | 本任务是纯 AST 静态分析，**无数据库行为**，不存在以 SQLite 替代 PG 事务验证的问题；47A-23 的 PG 结论仍来自 `REPAIR-47A-27`（PG 16.15，19/19 全绿 200.8s），本轮未新增也未复活任何 PG 结论 |
| 自我纠正 | 引擎 `REPAIR-47A-28` 原 evidence 写「缺口来源 ADR §7 局限3」，实际该 ADR 无「局限」章节（§7 是 D5）；缺口原文在 `docs/API_BATCH7_REPAIR47A23.md` §7 局限 3。已订正引用 |
| 门禁 | `REPAIR-47A-24`(D3) / `47A-25`(D4) / `47A-26`(D5) 维持 **NEEDS_APPROVAL**，本任务**未**改动任何审批状态；未引入双写/补偿队列、未改人工确认机制、未开放 Phase 10.4 |
| 工作树 | `?? backend/tests/audit_guard.py`(328)、`?? backend/tests/test_repair47a28_audit_guard_scope.py`(430)、`?? docs/API_BATCH7_REPAIR47A28.md`；HEAD `f41e77c` 未变；staged 0；未 commit / 未 push |

## 3.53 REPAIR-47A-29（2026-12-07 23:40–00:55）knowledge_traceability 审计原子性

| 项 | 结果 |
|---|---|
| 任务定位 | 按 ADR D1 修复 `knowledge_traceability.py` 五处「业务先 commit、`record_audit` 后写」；**不**新增独立审计 Session / 双写 / 补偿队列 |
| 修改范围 | 仅 `create_knowledge_trace` / `update_knowledge_trace` / `approve_knowledge_trace` / `reject_knowledge_trace` / `link_knowledge_document`；`git diff --numstat` = **36/19** |
| 助手语义（判据） | `observability.record_audit(..., commit: bool = True)`：默认 `commit=True` 会 `db.commit()+refresh`，提交的是**入参 Session 全部待提交变更**；`commit=False` 改 `db.flush()`；**无独立 Session**。故修复必须显式 `commit=False` |
| 修法 | `create`：`add` → `flush`(L192 取 id) → `record_audit(commit=False)`(L193) → `commit`(L199)；其余四处：变更 → `record_audit(commit=False)`(L260/300/332/374) → `commit`(L265/305/337/380)。业务语义各自保留 |
| 专项测试 | `tests/test_repair47a29_knowledge_trace_atomicity.py` **31 例**：5 操作 ×（正常 / 审计失败回滚 / 业务失败 / commit 失败）= 20 + flush-ID + 重复请求 + 审计失败重试 + 守卫登记 3 + 负向控制 3 + 精度 1 + 嵌套去重 1 |
| SQLite | **31/31 全绿**（0 失败 / 0 错误 / 0 skip）；每例独立 `tmp_path` SQLite 文件 + 独立 `sqlite3` 连接核对已提交行 |
| PostgreSQL | PG **16.15**（`m1a2-pg`，独占 55445，一次性库 `r47a29`）**31/31 全绿**（0 失败 / 0 错误 / 0 skip / **407.5s**）。隔离：模块级 `DROP SCHEMA public CASCADE` + 函数级 `TRUNCATE ... RESTART IDENTITY CASCADE` |
| 独立核对 | 每例 psycopg2 独立连接直读；结束态 `knowledge_traces=1(id=2)`、`audit_logs=1(entity_id=2, action=knowledge_trace.create)`。`id=2` 是「回滚不回退 sequence」的正常行为，正是回滚真实发生的证据 |
| 守卫扩面 | R1 审计入口扩到 `_audit` + `record_audit`；**新增 R5**「入口未传 `commit=False` 且同函数另有 commit → 自行提交」。当前模块 R1=0/R5=0/scan_tree=0；**HEAD 原版 R1=5/R5=5**（184/250/289/319/360，与修复前行号完全一致） |
| 负向控制 | ①commit 移回审计前（并去掉 `commit=False`，忠实复现旧形态）→ R1+R5 命中 ②删代码里的 `commit=False` → R5 命中 ③`try/except: pass` → R2 命中。注入均断言「替换确实命中代码」 |
| 被证据推翻的收紧 | 曾把 `commit=False` 豁免改为「仅当后续无提交时豁免」，47A-28 交叉验证当场失配：`routers/external_dispatch.py` 的 `submit:380`/`retry:478` 是**合法两段式**（抢占提交 → 结果+审计 `commit=False` → `_commit_operation`）。已恢复原豁免，理由写进 docstring |
| 相关回归 | **342 例 / 1 失败 / 0 错误 / 0 skip / 86.7s**（47A-29 31 + 47A-28 28 + 47A-23 19 + w2_c01 41 + w2_c02/c03 系列 + 47A-17 127 + phase42 56 + 隔离守卫 9）。唯一红为已知 `ai.py::apply_review`（他会话 WIP，未触碰） |
| 退出码 artifact | PG 单跑 31 点全绿但 `exit=1`：safe-delete 守卫拦下 pytest 临时目录批量清理（`count:120 > threshold:50`）。已按 JUnit XML 复核 `failures=0 errors=0 skipped=0`，不以退出码下结论 |
| 已知限制 | `audit_write` 入口未纳入 R1 默认集（`routers/` 实测 2 处先提交后审计，需单独评审）；R1 无法区分「抢占提交」与「业务提交」；R3 一层解析、R2 只认 `pass`/`...`；五处函数**无生产调用方**（仅测试调用） |
| 门禁 | `47A-24`(D3) / `47A-25`(D4) / `47A-26`(D5) 维持 **NEEDS_APPROVAL**；未改人工确认机制、未开放 Phase 10.4 |
| §十一 只读普查 | 全仓 **258** 个审计写入调用点纯 AST 分类（不连库、不改文件）：扩面 R1=**33**（与 47A-23 §2「余 33」逐一对应）、服务层 `record_audit` 形态 **0**（已清零）、R5 命中 **2**、误报 4（`_write_audit` 助手只 `db.add+flush` 不自提交且审计之后另有 `db.commit()`）、误报 51（`_audit` 助手是「add→flush→审计即提交」的一次提交，非假修复） |
| 新登记 | `REPAIR-47A-30`（**NEEDS_APPROVAL**）：`routers/projects.py::create_opening_record:543` / `delete_opening_record:579` —— `db.commit()` 之后才 `audit_write`（默认 `commit=True`）；R1 结构性看不到 `audit_write` 形态、由新增 R5 抓出。**本轮未修、我对该文件改动为 0**（mtime 仍 2026-12-05 20:00）；**订正**：该文件并非干净，已有他会话 WIP `git diff` **164/13**，hunk 全在 `project_dashboard`、未触及开标结果两函数；行号双口径 —— 工作树 540/543、576/579，HEAD 388/392、426/428，缺陷相同 |
| 工作树 | `M backend/knowledge_traceability.py`、`?? tests/test_repair47a29_knowledge_trace_atomicity.py`、`?? docs/API_BATCH7_REPAIR47A29.md`；HEAD `f41e77c` 未变、staged 0、未 commit/push |

## 3.54 REPAIR-47A-30B（2026-12-08 08:00–15:58）projects.py 开标结果审计跨平面映射与事务原子化

| 项 | 内容 |
|---|---|
| 授权 | 30A 材料（`docs/API_BATCH7_REPAIR47A30.md` 前 413 行，`DESIGN_COMPLETE / NEEDS_APPROVAL`）获批：**方案 A**（审计与业务同事务）+ **方案 B1**（精确 canonical 映射优先，无映射降级为 legacy id 写 detail） |
| 根因一（连带） | `audit_logs.project_id` → **canonical** `biz_projects.id`（`models.py:1478` + 基线迁移 + 实际 DDL 三方一致），而 `/api/projects/{project_id}` 的 id 属 **legacy** `projects.id`（`models.py:2755`）。实测本地：`projects` 1~6 属 tenant 3、`biz_projects` 1/2 属 tenant 1 → **同号不是同一实体，是别的租户的项目**；3~6 更是直接 FK 违例（SQLite 亦强制：`database.py:55-61` `PRAGMA foreign_keys=ON`） |
| 根因二 | 两函数业务 `db.commit()` 早于 `audit_write(...)`，后者默认 `commit=True`（`audit_ops.py:42` → `observability.py:196-198`）→ 「业务先提交、审计再提交」两次事务，审计失败时业务已落库、重试造重复数据 |
| 改动面 | **仅** `backend/routers/projects.py`：`git diff --numstat` 164/13 → **251/19**；新增 `AuditProjectMappingError`(L512)、`_audit_project_ref`(L519–565) |
| 终态语句序 | create(def **569**)：解析 L586 → add L588 → flush L606 → audit L609–617(`commit=False`) → **commit L618**；delete(def **625**)：权限 L640 → 404 L646（语义优先）→ 解析 L650 → delete L652 → audit L657–662 → **commit L663** |
| 失败关闭 | 桥接**歧义 / 目标缺失 / 跨租户** → `AuditProjectMappingError` → 500 且**零写入**；无桥接 → `project_id=None` + `detail` **首位** `legacy_project_id=N`（防 `record_audit` 500 字截断丢失归属） |
| 守卫 | R1 **0** / **R5 0**（修复前 `create:543`、`delete:579`）/ R2 0 / R3 0；`routers/` 全目录 112 处为既有台账站点、无新增；`git diff --check` exit **0** |
| 专项测试 | `tests/test_repair47a30_opening_record_audit_atomicity.py` **19 例**：正常+降级 / 合法映射 / 桥自校验 / 脏数据三档 / 原子性四向（审计失败·审计后失败·业务 FK 失败）/ 负向控制 / 原语义六项 |
| SQLite | **19/19**，failures=0 errors=0 skipped=0，**341.582s**，exit **0** |
| PostgreSQL | **16.15**（`m1a2-pg` 独占 55445，一次性库 `r47a30`）**19/19**，0/0/0，**432.668s**，exit **0** |
| 端到端独立核对 | 仓库外脚本双后端读数一致：S1 无桥接 200 / 记录1 / 审计1 / `project_id=None`；S2 跨租户脏桥 **500**（`error_code=AuditProjectMappingError`）且记录 1==1、审计 1==1 **零残留**；S3 合法桥 `project_id=2`（本租户）≠ legacy 1 ≠ 他租户同号 1；S4 delete 200 且审计 `entity_id` 对上；**孤儿引用 0 / 跨租户引用 0** |
| 回归 | **104 / 0 失败 / 0 错误 / 0 skip / exit 0 / 394.990s**（47A-28 28 + 47A-29 31 + 开标 4 + f2_08 8 + 分析 7 + 仪表盘映射 5 + 项目映射 8 + 解析 4 + 隔离守卫 9）。审计基础设施 75 例仅 **1 已知红** `test_phase42_audit_coverage::[ai.py]`：工作树 `grep -c "def apply_review"`=**0**、HEAD=**1**、`ai.py` numstat **6/64 未变** → 他会话未提交回退，**未改该文件/该测试/未加豁免** |
| 夹具要点 | `get_db` 覆盖必须写成**生成器**（每请求一 Session + `finally: close()`）；既有 `lambda: shared_db` 写法会把失败请求里已 flush 的行留在 Session，后续 `commit()` 就写入 → "回滚"断言假绿。SQLite 侧显式 `PRAGMA foreign_keys=ON`，否则跨平面错写在本机根本不报错 |
| 边界 | 未改 `models.py`、未建迁移、未改 `audit_logs` 外键、未动 `project_dashboard` WIP、未跑全量 pytest（约 50 min）、并发/行锁未验证、500 未细化业务错误码 |
| 工作树 | `M backend/routers/projects.py`(251/19)、`?? backend/tests/test_repair47a30_opening_record_audit_atomicity.py`、`?? docs/API_BATCH7_REPAIR47A30.md`（含 30B §13–§17）；HEAD `f41e77c` 未变、staged **0**、未 commit/push |
## 3.55 REPAIR-47A-31（2026-12-09）全仓审计写入覆盖率与自动守卫盲区治理

| 项 | 内容 |
|---|---|
| 任务 | `REPAIR-47A-31`；基线 `HEAD=f41e77c`、staged 0、dirty 352；引擎无 READY → 按实际缺口登记并领取 |
| 核心问题 | 现有审计自动守卫**只覆盖「单函数内、两个入口名、裸名调用」**这一狭窄切片 |
| 普查口径 | `backend/**/*.py`，排除 tests/`__tests__`/alembic/migrations；纯 AST，不 import 业务模块 |
| 存储面 | **7 个写入位置**：`audit_logs`、`governance_events`、`agent_confirmation_events`、`ai_execution_events`、`claim_audits`、`identity_binding_events` + **1 个只写内存的假审计**（`AgentAuditCenter.record_event`） |
| 入口总数 | **48**（原守卫只认 2 个名字） |
| 调用点总数 | **322**（裸名 256 / 属性 66）；R1 结构可见 **190**、**不可见 132** |
| 分类统计 | **A 44 / B 14 / C 23 / D 32 / E 0 / U 209**（U 64.9%，未批量上调） |
| 三级盲区 | ①13 个入口名不可见 ②`_audit_calls` 只匹配 `ast.Name`（`self._audit` 100% 漏） ③`silent_audit_swallow` 硬编码 `fn.name != "_audit"` |
| 真实命中 | R6（新增）= **14**：auth 4（D）+ crud 8（C）+ proposal_generation 2（C）；R7（新增）= **2**：`_log_checkpoint_to_audit` 是 `pass`、`AgentAuditCenter.record_event` 只写内存 |
| 负向控制 | **10 项注入**（N1–N9 + N6b），每次断言副本 sha256 变化、仓库文件 sha256 不变；4 正控抓到（R1/R2/R4/R5）、6 盲区确认漏检、N10 扫真实文件 0 命中 |
| 本轮修复 | 仅 `backend/tests/audit_guard.py`（未跟踪）：`_audit_calls` 支持属性形式；R2 扩到 13 个入口名；新增 R6/R7。`AUDIT_ENTRY_NAMES` 保持两元素 **不变**（保 47A-23 交叉验证） |
| 新增测试 | `backend/tests/test_repair47a31_audit_coverage_matrix.py` **32 例**：入口识别 3 / 属性可见 3 / 语义不按名 5 / R6 台账 6 / R7 2 / 负向控制 10 / 契约不漂移 3 |
| 回归 | **147 / 0 失败 / 0 错误 / 0 skip / exit 0**：守卫与历史 **128**（80.961s）+ 开标结果原子性 **19**（293.280s）（47A-23 + 47A-28 + 47A-29 + 47A-21 + 隔离守卫 + 47A-31，`-W error` + CI 同级忽略）；`git diff --check` exit 0 |
| 已知红灯（非本轮） | `test_phase42_audit_coverage::[ai.py]`：56 例中 1 红，`apply_review` 工作树 0 / HEAD 1 / `ai.py` numstat 6/64 未变 → 他会话 WIP，**未触碰、未改测试、未豁免** |
| 新登记 | `REPAIR-47A-32`（F-1/F-2 空审计实现）、`REPAIR-47A-33`（crud 8 + proposal 2 事务原子化）、`REPAIR-47A-34`（30 个路由 `_audit` 默认自提交 + orchestrator 嵌套提交）—— 均 `--kind manual`，未改既有审批状态 |
| 已通过 | 47A-30 开标结果原子性 **19/19**、0/0/0、293.280s、exit 0（SQLite；本轮无业务事务改动，按指令不启 PG） |
| 未运行 | PostgreSQL（本轮仅静态守卫改动，按指令不启库）；全量 pytest（约 50 min）；U 类 209 项逐点定性（只做聚类+抽样）；盲区⑩ 跨租户/跨项目静态规则（未实现） |
| 报告 | `docs/API_BATCH7_REPAIR47A31.md`；证据 `D:/r47a31_phase23_evidence.md`、`D:/r47a31_phase4_matrix.md`、`D:/r47a31_negctl.py`、`D:/r47a31_reg.xml` |
| 工作树 | `?? backend/tests/audit_guard.py`（已改）、`?? backend/tests/test_repair47a31_audit_coverage_matrix.py`、`?? docs/API_BATCH7_REPAIR47A31.md`；HEAD 未变、staged 0、未 commit/push |

## 3.56 REPAIR-47A-32（2026-12-10）审计空实现持久化治理

| 项 | 内容 |
|---|---|
| 任务 | `REPAIR-47A-32`（manual）；基线 `HEAD=f41e77c`、staged 0、dirty 354、stash 0；引擎 69 任务（59 COMPLETED / 1 BLOCKED / 6 NEEDS_APPROVAL / 3 READY），无 CLAIMED/EXECUTING，无锁 |
| 缺陷 | F-1 `AgentAuditCenter.record_event` 只 append `_pending_records`（每请求新建即丢）；F-2 `ExecutionCheckpoint._log_checkpoint_to_audit` 为注释 + `pass` |
| 选型 | 复用 **`ai_execution_events`（`AIExecutionEvent`）+ `ExecutionPersistenceService.persist_audit_event`**：零迁移、自带脱敏与 sha256 完整性哈希；否决 `audit_logs`（`entity_id` 为 Integer、`detail` 截断 500）、`governance_events`（`actor_user_id` NOT NULL FK）、新建表（改 PG 表计数） |
| 修复 | `audit_center.py` +185/−51：`record_event` 落库（`commit=True` 默认自提交，失败 rollback+raise）、删除内存缓冲、读路径全部改为查库、`verify_append_only` 改为逐行复算哈希；`checkpoint.py` +71/−6：写入 `CHECKPOINT_SAVED` 事件（`event_id=<checkpoint_id>-saved`，`execution_id` 落列、`checkpoint_id` 落 details），失败不吞 |
| 契约 | `record_event` 新增 `commit: bool = True` 关键字参数；`save_checkpoint` 新增末位 `commit: bool = True`。**未改任何路由审计调用、未动 30 个 `_audit`、未动 orchestrator 嵌套提交** |
| 新增测试 | `backend/tests/test_repair47a32_audit_persistence.py` **22 例**（落库 5 / 事务 5 / 读路径 7 / checkpoint 4 / 守卫回归 1），独立 `:memory:` SQLite + StaticPool + `PRAGMA foreign_keys=ON` |
| SQLite | **22/22**，0/0/0，exit **0** |
| PostgreSQL 16 | 隔离实例 `m1a2-pg:55445`，定向冒烟 **17/17 PASS**，事务内验证后 ROLLBACK，残留 tenant=0 / 事件=0；序列前进属 PG 非事务特性，非残留数据 |
| 合并回归 | **263 / 0 失败 / 0 错误 / 0 skip / exit 0 / 16m05s**（47A-32 22 + 47A-31 33 + 47A-28 28 + 47A-23 19 + 47A-21 9 + 隔离守卫 9 + execution_runtime 25 + agent_optimization 30 + agent_console 22 + agent_confirmation 16 + 47A-29 31 + 47A-30 19） |
| 守卫 | 两个文件 R1/R2/R5/R6 均 0；**R7 `audit_entry_noop` 全仓 2 → 0**；47A-31 的 `R7_LEDGER` **收缩为空**，原条目移入 `R7_FIXED` 并新增 `test_fixed_entries_still_write` 防复活（未扩大任何 allowlist） |
| 已知红灯（非本轮） | `test_phase42_audit_coverage::[ai.py]`：56 例中 1 红，`apply_review` 工作树 0 / HEAD 1 / `ai.py` numstat 6/64 未变 → 他会话 WIP，**未触碰、未改测试、未豁免** |
| 新登记 | `REPAIR-47A-35`（检查点本体持久化：`load_checkpoint` 返回伪检查点、`list_checkpoints` 恒 `[]`、`delete_checkpoint` 恒 `True`、`save` 不落库）、`REPAIR-47A-36`（agent 审计写入点缺失：端点已读真实库但生产路径无 `record_event` 调用）—— 均 manual，未改既有审批状态 |
| 未运行 | 全量 pytest（约 50 min）；PG 侧 pytest 全套（PG 依赖型用例在 CI 无 PG 时会红）；47A-33/34 未动 |
| 报告 | `docs/API_BATCH7_REPAIR47A32.md`；`docs/adr-phase-47a-32-audit-persistence.md`；PG 脚本 `D:/tmp_r47a32_pg.py`；JUnit `D:/tmp_r47a32_junit.xml` |
| 工作树 | `M backend/agent_governance/audit_center.py`、`M backend/execution_runtime/checkpoint.py`、`?? backend/tests/test_repair47a32_audit_persistence.py`、`?? docs/API_BATCH7_REPAIR47A32.md`、`?? docs/adr-phase-47a-32-audit-persistence.md`；HEAD 未变、staged 0、未 commit/push |

## 3.57 REPAIR-47A-35（2026-12-11）检查点本体持久化

| 项 | 内容 |
|---|---|
| 缺陷 | `ExecutionCheckpoint` 四方法全是桩：`save_checkpoint` 只构造内存 dict、`load_checkpoint` 返回伪造检查点（节点全空 + `created_at` 为当前时间）、`list_checkpoints` 恒 `[]`、`delete_checkpoint` 恒 `True`；崩溃恢复**从未真正可用** |
| 关键取证 | 全仓生产构造点仅 `agent_optimization/performance_analyzer.py:149`（构造后不再使用）→ 四桩**无生产调用方**；`models.py` / `__tablename__` / 迁移中 `checkpoint` **零命中**，确认无现成表可复用 |
| 选型 | 新建专用表 `execution_checkpoints`（否决 `AgentExecutionStep` 步骤日志、`ai_execution_events` 事件流、`audit_logs` Integer 主键、`governance_events` actor FK）→ ADR `docs/adr-phase-47a-35-checkpoint-persistence.md` |
| 模型 | `backend/models.py` 追加 `ExecutionCheckpointRow`：`checkpoint_id` 唯一、`tenant_id` NOT NULL FK + 索引、节点集合存 JSON 文本、`(execution_id,id)` / `(tenant_id,id)` 双索引 |
| 迁移 | 新建 `backend/alembic/versions/144034_execution_checkpoints.py`（`down_revision=144033`，`upgrade`/`downgrade` 均带 `_has_table`/`_has_index` 幂等探测）；head `144033 → 144034`；`EXPECTED_HEAD_TABLES` **161 → 162** |
| 实现 | `save` 落库 + `flush` 提前暴露约束错误 + 同事务写 `CHECKPOINT_SAVED`；`load` 无记录如实返回 `None`；`list` 按 `id` 升序真实查询；`delete` 改为**租户过滤 + ORM 对象级删除**（弃用 Core bulk，避免 identity map 脏对象与 bulk 写纪律冲突）；`tenant_id=None` → `ValueError` fail closed |
| 契约 | 对外 dict 键集合与改造前一致；`save_checkpoint` / `delete_checkpoint` 新增末位 `commit: bool = True`。**未改任何业务调用方、未动 47A-33/34 事务边界** |
| 新增测试 | `backend/tests/test_repair47a35_checkpoint_persistence.py` **31 例**（跨 Session 5 / 保存语义 4 / 读路径 4 / 删除 4 / 失败语义 5 / 租户隔离 4 / 并发 3 / 迁移 2） |
| 夹具改造（诚实记录） | `tests/execution_runtime/test_execution_runtime.py::TestExecutionCheckpoint` 两例原用 `Mock()` 会话，实测 `TypeError: the JSON object must be str, bytes or bytearray, not Mock`；新增 `checkpoint_db` 真实 SQLite 夹具替换，**断言未改、用例未删、未加 skip/xfail** |
| SQLite | 专项 **31/31**，0/0/0，exit **0**，10.29s；迁移主链三例（upgrade / downgrade base / 零漂移）exit **0** |
| PostgreSQL 16 | 隔离 schema `r47a35_verify` 定向实测 **16/16 PASS**，exit 0；结束 `DROP SCHEMA CASCADE`，`public.execution_checkpoints` = 0（未污染 public） |
| 合并回归 | **163 tests / 162 passed / 1 failed / 0 error / 0 skip / exit 1 / 86.31s**（47A-35 31 + 47A-32 22 + 47A-31 33 + execution_runtime 25 + agent_optimization 30 + 迁移 22） |
| 唯一红灯（非本轮） | `test_alembic_migration::TestInitDbStateMachine::test_legacy_db_stamped_without_data_loss` → `table retrospectives already exists`；报错发生在 `144028 → 144029`，**早于** `144034`；`144029` 为他会话未提交文件（`??`）且幂等探测 **0** 处；**未改他人文件、未改测试、未豁免** |
| 工程事实 | 文件型 SQLite 全量 `create_all`（141 表）~35s → 夹具只建 3 张（0.83s）；本机 `--basetemp` 在 D: 盘时 `tmp_path` 每例 15–17s（换 C: 盘 0.02s），夹具改用 `tempfile.mkdtemp` 后 31 例 10s |
| 未运行 | 全量 pytest（~50 min）；PG 侧 pytest 全套；47A-33/34/36 未动；Phase 10.4 未开放 |
| 报告 | `docs/API_BATCH7_REPAIR47A35.md`；ADR `docs/adr-phase-47a-35-checkpoint-persistence.md`；PG 脚本 `D:/tmp_r47a35_pg.py`；JUnit `D:/tmp_r47a35_junit.xml` |
| 工作树 | `M backend/models.py`、`M backend/execution_runtime/checkpoint.py`、`M backend/tests/execution_runtime/test_execution_runtime.py`、`M backend/tests/test_alembic_migration.py`、`?? backend/alembic/versions/144034_execution_checkpoints.py`、`?? backend/tests/test_repair47a35_checkpoint_persistence.py`；HEAD 未变、staged 0、未 commit/push |
## 3.58 REPAIR-47A-37（2026-12-11）迁移 144029 幂等性 —— **COMPLETED**

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETED**：代码修复 + SQLite 10/10 + **PG16 13/13** + 回归 53/53（严格 `-W error`）全部实测通过 |
| 授权 | MANUAL，用户明确批准改 `144029` 的 `upgrade()`/`downgrade()` 与 docstring |
| 修复后 | **186 行 / 8295 B** / sha256 `3b72a7ce…` / 全 LF；差异 `+140/−56` |
| 语义 | 表不存在才建；表存在则**核验必要列**，缺列 `RuntimeError` 明确失败；索引不存在才建、存在但列不匹配同样失败；downgrade 索引/表存在才删 |
| 零变更证明 | `sa.Column` 定义 **29 = 29 逐字相同**、约束定义 **7 = 7 逐字相同**、被移除行中含列/约束定义者 **0**；`revision`/`down_revision` 未变 |
| A/B 因果 | A（原始副本 `6dba8f5b…`）**FAIL `table retrospectives already exists` exit 1**；B（仓库真实文件）**PASS `144034` / 163 表 exit 0** |
| `init_db` 全断言 | A **FAIL 1/1 exit 1**；B **PASS 7/7 exit 0**（`action='stamped'`、`biz=162`、`projects` 唯一约束、`score_items` FK） |
| SQLite 验收 | **10/10 PASS** exit 0：全量 create_all→head、stamp→head、重复 upgrade×3、缺索引补建、downgrade 存在性、数据零丢失、空库全链、`init_db` 真实路径、缺列明确失败、索引列不匹配明确失败 |
| PG16 验收 | **13/13 PASS**（`m1a2-pg` = PostgreSQL 16.15、`0.0.0.0:55445`、独立 schema `r47a37f_*`）：旧库预建表 / 真实数据 / legacy stamp / upgrade head / 到达 `144034` / 重复 upgrade 幂等 / 缺索引补建 / 缺列明确失败 / 索引列不匹配明确失败 / 数据零丢失 / 结构约束索引终态 / schema 清理 / public 零变化 |
| public 快照 | 表 **162→162**、表名→OID 映射一致、`alembic_version` **144033→144033**、`retrospectives` **11→11**、`findings` **19→19**（前后各实时读取，未沿用历史值） |
| 回归 | **53 tests / 0 failures / 0 errors / 0 skipped / 446.822 s / exit 0**（`-W error` 严格模式；修复前 53 / **1** / 0 / 0 / 236.251 s / exit **1**）；JUnit `D:/tmp_r47a37f_after.xml` |
| 144030–144034 审计 | 144032/33/34 四次操作全幂等；**144031 upgrade 不幂等**（`index ix_ai_jobs_project already exists`）；**144030/144031 downgrade 重复执行失败** → 已登记 `REPAIR-47A-38`/`REPAIR-47A-39` = NEEDS_APPROVAL，**未顺手修改** |
| 工程事实 | `bid_cases`/`ai_jobs`/`source_retrospective_id`/`ix_ai_jobs_project` **均不在 `models.py`** → models 与迁移链表集不等价；`stamp` 到中间 revision 会缺表（S2 曾因此误报，已纠正） |
| 环境自纠 | 首轮把 `docker version` 接到 `head` 得空输出 + exit 1，误判「daemon 不可用」；实为管道假阴性，`docker info` 返回 `29.8.0`、`docker ps` 正常后恢复 PG 验收 |
| `local-prod` | **只读**确认 `postgres/api/web` 三容器 `running` + `healthy`、`restarts=0`；未停止 / 未重启 / 未修改 |
| 引擎 | queue **74**；`47A-37` → **COMPLETED**；`47A-38`/`47A-39` 维持 NEEDS_APPROVAL；checkpoint 字段未伪造 |
| 报告 / ADR | `docs/API_BATCH7_REPAIR47A37.md`；`docs/adr-phase-47a-37-migration-idempotency.md` |
| 工作树 | `144029` 内容更新（仍 `??` 未跟踪）；HEAD `f41e77c` 未变；**未 stage / 未 commit / 未 push**；CI 未触发 |

## 3.59 REPAIR-47A-38 + 47A-39（2026-12-13）迁移幂等扩展 —— **VERIFYING（PG16 待补）**

| 项 | 内容 |
|---|---|
| 状态 | 代码 + SQLite **20/20** + 联合回归 **75/75** 全绿；**PG16 因 Docker Desktop 未运行未执行** → 引擎置 VERIFYING（不冒充 COMPLETED） |
| 授权 | 本轮指令明确「不需要重复申请限定范围内的实施授权」 |
| 47A-38 | `144031` **5172 B / 128 行** / sha256 `5ae5ff36…`：索引不存在才建；已存在核验**列 + 顺序 + 唯一性**，不符 `RuntimeError`；回填 SQL 逐字保留 |
| 47A-39 | `144030` **4982 B / 121 行** / sha256 `6020b6b2…`：约束/列存在才删、约束列核验；`144031` downgrade 同步加探测；**无宽泛 except** |
| 零变更 | 两迁移 `revision`/`down_revision` 未变（144030←144029、144031←144030）；列定义与回填语句逐字保留 |
| SQLite 验收 | **20/20**（38 十项、39 八项、公共两项）：重复 upgrade×3、缺索引/缺约束补建、索引列不匹配失败、唯一索引不匹配失败、约束列不匹配失败、部分状态收敛、重复 downgrade、降级对象缺失、往返可逆、既有数据不被覆盖、144029 legacy 全链、head+ORM 结构 |
| 联合回归 | **75 tests / 0 failures / 0 errors / 0 skipped / 572.018 s / exit 0**（CI 同款 `-W error` + starlette/anyio/unraisable 三条精确 ignore） |
| PG16 | **UNVERIFIED**：`docker info` → `failed to connect ... dockerDesktopLinuxEngine`；`tasklist` 0 个 docker 进程；无 55445 监听；`m1a2-pg`、`local-prod` 均无法查询 |
| 阻塞范围 | PG16 联合验收、`local-prod` 只读核查、发布架构镜像核查（均需 Docker） |
| 数据风险 | 两迁移 `downgrade()` 删列即**数据永久丢失**，已在 docstring 显式声明；只在隔离 schema 验证，禁止对真实业务库降级 |
| 四维 | 代码已实现 ✅ / 本地 SQLite 已验证 ✅ / 隔离环境 PG 未验证 ⚠️ / 生产未部署 ✅ |
| 引擎 | `REPAIR-47A-38`、`REPAIR-47A-39` = **VERIFYING**（2026-12-13 09:30） |
| 工作树 | `144030`/`144031` 内容更新（仍 `??`）；HEAD `f41e77c` 未变；**未 stage / 未 commit / 未 push**；CI 未触发 |
## 3.60 发布基线盘点 8.1–8.4（2026-12-13）—— **PARTIAL（只读，未构建未提交）**

| 子项 | 状态 | 关键证据 |
|---|---|---|
| 8.1 工作树治理 | **DONE** | 366 项分 9 类；排除 44 个 `dist.bak*`（37 MB）、5 个 `backend/.tmp_*`、`.tmp/`、`test-results/`、`rc-head.tar`、20+ 根目录一次性脚本 |
| 8.2 发布架构核查 | **PARTIAL** | 4 个一致性缺陷 C1–C4；镜像/已部署 DB 版本未采集（Docker 不可用） |
| 8.3 模块交付差距 | **DONE** | 12-04 矩阵 3 项缺口过期已修正；零取数页面 6→0、mock 页面 5→0；`BROWSER_VERIFIED` 仍 `NOT_RUN` |
| 8.4 任务登记 | **DONE** | `REL-01`/`REL-02`/`REL-03`(dep REL-01)/`REL-04`(dep REL-03) |

**发布架构缺陷（阻塞级）**

| # | 缺陷 | 影响 |
|---|---|---|
| C1 | `VERSION`=1.4.0 vs overlay 1.6.3 / 1.6.3-tenantfix | 无法判定部署版本 |
| C2 | 镜像 tag `bid-platform:local-prod` vs `bid-platform:rel-tenantfix` | PC/NAS 镜像无法按 ID 对齐 |
| C3 | HEAD `BID_ARTIFACT_ROOT="/data"`，修复仅在工作树 | **按 HEAD 构建即制品全 409** |
| C4 | `BID_RELEASE_MODE`/`BID_FEATURE_QUALITY_REMEDIATION` 只在工作树 | **非阻塞**：`APP_ENV: prod` 已使 `schema_create_all_enabled`=False，整改默认关闭（初判阻塞→核验后推翻） |

**待发布迁移集**：`144027`–`144034` 共 8 个未跟踪；链线性至单 head `144034`。
授权归属**已全部取证**（`144027`/`144028`=ADR-005 发布链；`144032`=47A-08；`144033`=47A-11）。
阻塞：ADR-005 记 `144027.down_revision` 仍为 `144026`（待正式调整）→ 排除 144026 需先改指针，本轮未做。
台账冲突：`TASK-REPAIR-34B` 注明「不得建 144032 迁移」，而 144032 已归 47A-08 → 34B 须另择号段。

**未完成（阻塞于 Docker）**：PG16 联合验收、`local-prod` 只读核查、已部署镜像/DB 版本采集。
恢复后先跑 `D:/tmp_r47a3839_pg.py`，再把 `REPAIR-47A-38/39` 由 `VERIFYING` 升 `COMPLETED`。

**Git 终态**：HEAD `f41e77c` 未变、staged 0、dirty 366、stash 0、**未 commit/push**。

## 3.61 REL-02 全量回归取证（2026-12-13）—— **NOT PASS / 未完成**

| 项 | 实测 |
|---|---|
| 永远例 | **4773**（`--co -q -o addopts=""`；`pytest.ini` 的 `addopts=-q` 会叠成 `-qq` 导致不输出 nodeid） |
| 全量 | 推进 **76%** 后人工终止，**2 h 16 m**，**41F+1E**，无 JUnit / 无最终计数 → **NOT PASS** |
| 定向取证 | 11 文件：`D:/` 根 basetemp → **81 FAILED/ERROR**；换 `C:/.../Temp` → **32 FAILED / 0 ERROR** |
| 32 例归属 | 全在 `test_apply_01a/01b/01c`，`mark_for_review() 不接受 content_json` → **他会话 WIP**，与本轮无关 |
| 本轮迁移门禁 | `test_alembic_migration.py` **22/22 PASS，EXIT=0**（C 盘 basetemp） |

**环境陷阱**：`--basetemp=D:/…` 会触发 safe-delete 守卫 trash 失败（`Errno 53` + `SAFE_DELETE_FAIL_CLOSED` + `SystemExit: 1`），
把环境问题伪装成大面积测试失败。**basetemp 必须放 C 盘临时目录**。

**引擎**：`REL-02` = `VERIFYING`；`REL-05` = `NEEDS_APPROVAL`。
## 3.62 发布准入矩阵与定向验收（2026-12-13 · RELEASE-READINESS-02）—— **FAIL（候选不可发布）**

**目标**：把「发布候选是否准入」从定性判断改为可复核矩阵；对可离线判定的项补齐本轮实测证据，
不沿用历史结论、不重复约两小时的全量回归。

**本轮新增实测（全部 C 盘 basetemp，`-o addopts=""` 规避 `-qq` 叠加）**

| 批次 | 文件数 | 结果 | 退出码 |
|---|---|---|---|
| 迁移门禁 | 1（`test_alembic_migration.py`） | **22 passed** | 0 |
| 审计家族 | 13 | **217 passed / 1 failed** | 1 |
| 安全家族 | 10（`test_security*`） | **134 passed** | 0 |
| 人工审批契约 + 制品下载 | 3 | **56 passed** | 0 |
| 前端构建（临时 outDir，不污染 `frontend/dist`） | — | **EXIT=0 / 19.00s**，js 887.11 kB + css 78.89 kB | 0 |
| 运行时 API 装配 | — | **485 paths / 559 operations，重复方法 0** | 0 |

**关键归属结论（本轮新增，为前轮未识别的事实）**

1. 审计家族唯一失败 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`
   并非 HEAD 缺陷：工作树 `routers/ai.py` 被他会话删除 `POST /reviews/{execution_id}/apply`
   （`git diff HEAD`：+6/−64，`apply_review` 函数消失）。
   **证明方式**：`git archive HEAD` 导出快照到仓库外，单跑该文件 **56/56 PASS**
   —— 不动工作树、不动 `.git`、不 checkout。
2. 同一根因连带三处表现：审计 FAIL、API FAIL（OpenAPI 中 `/api/ai/reviews/{id}/apply` MISSING）、
   人工审批 FAIL（32 例 `mark_for_review(content_json)` 签名不匹配）。
   **汇总时按「一处根因」计，不重复计为三个工单。**
3. 运行时 OpenAPI **559 operations** 高于静态 558，差异来自 `APP_ENV` 门控（dev 下质量整改族 15 路径），
   非路由重复 —— 与 C4「排除闸门仅隐式生效」的判断一致，再次反证 C4 非阻塞。

**矩阵（详见 `docs/RELEASE_ENVIRONMENT_STATUS.md` §13）**

| 状态 | 计数 | 项 |
|---|---|---|
| PASS | 2 | 前端（构建）、安全 |
| FAIL | 6 | 审计、制品、人工审批、API、浏览器、回归 |
| BLOCKED | 2 | 镜像、数据库 |
| UNVERIFIED | 2 | 迁移、AI |

**未升级项（守住「不得包装」红线）**

- `REPAIR-47A-38/39` 保持 **VERIFYING**：SQLite 本轮 22/22，但 PG16 因 Docker 不可用仍缺证。
- 迁移在矩阵中记 **UNVERIFIED**，不因 SQLite 全绿写成 PASS。
- AI 记 **UNVERIFIED**：本轮未发起真实 provider 调用（涉外部额度与凭据，未获授权）。
- Docker 三项（镜像 digest、部署 DB revision、PG16）保持 **BLOCKED**，未重试、未绕道。

**下一轮目标**：`NEXT-01`～`NEXT-07` 见 `docs/RELEASE_ENVIRONMENT_STATUS.md` §14，
其中 `NEXT-01`（APPLY WIP 收敛）与 `NEXT-03`（Docker 处置）需他人/用户动作，本会话不代改。

## 3.63 C3 制品存储根修复实施（2026-12-13 · C3-ARTIFACT-ROOT-01）—— **离线 PASS / 部署 UNVERIFIED**

**授权来源**：用户本轮指令（`C3-ARTIFACT-ROOT-01`），引擎任务由 `NEEDS_APPROVAL` → `VERIFYING`。

**改动（4 处，全部未提交）**

| 文件 | 改动 |
|---|---|
| `deploy/local-prod/compose.release.yml` | `BID_ARTIFACT_ROOT=/data/bid-artifacts` + `BID_DATA_ROOT=/data`（HEAD 只有前者且为 `/data`） |
| `deploy/local-prod/docker-compose.yml` | 同上（含层级约定注释） |
| `backend/config/__init__.py` | `bid_data_root` 落地 + 新增 `_validate_storage_roots`：两根相等即 `ValidationError` 拒绝启动 |
| `backend/template_library.py` / `backend/import_intel_service.py` | `_root()` / `artifact_root()` 改走 `get_settings()`，消除裸读 env 导致 `.env` 半生效的分叉 |
| `backend/tests/test_artifact_root_resolution.py`（新增） | 24 例，含真实 compose 加载、双向控制、历史制品回读 |

**关键实测**

| 项 | 读数 |
|---|---|
| 新增测试 | **24 passed / EXIT=0**（3.64s） |
| 历史制品（只读回读） | **32 文件 / 1,177,578 B → READ_OK 32 / FAIL 0**，零迁移零写入 |
| 负向控制（HEAD 配置） | `{"BID_ARTIFACT_ROOT": "/data"}` → `ValidationError`，消息含 `BID_DATA_ROOT` |
| 负向控制（错根） | 少一层 `bid-artifacts` → `_path` 不等于真实文件位置 → `artifact binary missing`（复现 409 前置） |
| 正向控制 | 同文件在正确根下回读成功 |
| 制品/模板/导入回归 | **149 passed**（10 文件） |
| 安全 + 租户回归 | **157 passed**（13 文件） |
| 配置/prod/治理 | **104 passed / 1 failed** |
| 审计家族 | **217 passed / 1 failed** |
| 路由装配 + OpenAPI + prod | **65 passed** |

**两处失败归因（均非本次改动）**

1. `test_llm_config_path::test_loopback_hint_only_when_containerized`：
   `os.path.abspath("/data")` 在 **D 盘 cwd** 下 = `D://data`（存在且可写）→ `is_containerized()` 为真。
   `git archive HEAD` 快照在 C 盘运行 **9 passed**、在 D 盘运行 **同样 1 failed** ⇒ 盘符环境依赖。
2. `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`：`WIP-APPLY-01` 删除
   `POST /reviews/{execution_id}/apply`（+6/−64）；HEAD 快照同文件 56/56 PASS。

**状态边界**

- 发布矩阵：制品 **FAIL → UNVERIFIED**（不是 PASS）。容器内真实下载 200 未验（Docker 不可用）。
- 未启动 Docker/WSL、未触碰 local-prod、未改迁移、未改 APPLY WIP、未 stage/commit/push。
- Git：HEAD `f41e77c` 未变，staged 0，stash 0，`git diff --check` EXIT=0。
