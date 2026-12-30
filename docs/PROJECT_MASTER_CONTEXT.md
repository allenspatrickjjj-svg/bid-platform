# PROJECT_MASTER_CONTEXT

> 平台全局主上下文。**新会话第一入口**：先读本文件与 `SESSION_HANDOFF.md`，再核对实际 Git/环境状态。
> 更新时间：2026-12-04 14:00（GMT+8） · 对应 HEAD：`f41e77c` · 证据来源：本轮只读审计（见 §J）

---

## A. 项目身份

| 项 | 内容 |
|---|---|
| 正式名称 | 投标作战管控大数据一张图平台 |
| 定位 | 面向投标全流程的作战管控平台：从招标文件解析 → 评分策略 → 方案编制 → 质控 → 报价 → 成果交付 |
| 最终目标 | 一个项目主数据中心、一套业务服务、一套 API 契约、一套前端交互、一份可持续的全局上下文 |
| 核心原则 | ① Project 为业务主对象；② 租户隔离 + 项目隔离服务端强制；③ 不重复开发，优先复用；④ 禁止虚假完成（Mock/接口存在/页面打开 ≠ 可用）；⑤ 迁移单 head、发布模式不得 create_all 改结构 |

## B. 当前代码基线

| 项 | 值 |
|---|---|
| 权威仓库 | `D:/bid-platform/bid-platform` |
| 分支 / 上游 | `master` / `origin/master` |
| HEAD | `f41e77cb2856d503e32ea0f320970187e8433b72` |
| 工作树 | 202 项（54 修改 / 148 未跟踪 / 0 暂存），未提交 |
| 开发版本 | 后端含 M1C 代码；isolated DB 144028 |
| 规模 | 后端 67 routers / 137 models / 558 routes；前端 65 页面 / 63 路由 / 387 api 方法 |
| 测试资产 | pytest 265 文件；vitest 33 文件 |

## C. 18 模块进度（摘要，明细见 `PLATFORM_CAPABILITY_MATRIX.md`）

| # | 模块 | 后端 | 前端 | 入口接通 | 浏览器 |
|---|---|---|---|---|---|
| 1 | AI 总览 | 有 | 有 | 是 | 渲染通过 |
| 2 | 项目中心 | 有 | 有 | 是 | 渲染通过 |
| 3 | 数据驾驶舱 | 部分 | 有（Mock） | 否 | 渲染通过，数据为假 |
| 4 | 决策中枢 | 有（Commander/Workflow） | 有 | 部分 | 渲染通过 |
| 5 | 智能投标 | 有 | 有 | 是 | 渲染通过 |
| 6 | 招标文件分析 | 有 | 有 | 是 | 渲染通过 |
| 7 | 评分策略 | 有 | 有 | 是 | 渲染通过 |
| 8 | 方案编制 | 有 | 有 | 部分（ProposalCenter 全 Mock） | 渲染通过 |
| 9 | 审查与质控 | 有 | 有 | 是 | 预警页 503 卡"加载中" |
| 10 | 成本报价 | 有 | 有 | 部分（PricingCenter 全 Mock） | 渲染通过 |
| 11 | 产品主数据 | 有 | 有 | 部分 | 渲染通过 |
| 12 | 产品寻源 | 有 | 有 | 是 | 渲染通过 |
| 13 | 知识库 | 有 | 有 | 是 | 渲染通过 |
| 14 | 模板库 | 有 | 双份（其一不可达） | 部分 | 渲染通过 |
| 15 | 投标结果 | 部分 | 静态页 | 否 | 渲染通过，无取数 |
| 16 | 工作台 | 有 | 有（13 分区，7+ 接入） | 是 | 渲染通过 |
| 17 | AI 执行中心 | 有 | 有（多处 Mock） | 部分 | 渲染通过 |
| 18 | 系统管理 | 有 | 有 | 是 | 渲染通过 |

## D. 已完成任务（有验收证据）

| 任务 | 状态 | 关键证据 |
|---|---|---|
| M1B 智能建项保护 | COMPLETE | 编号规范化/查重/并发唯一索引/409 契约；后端 25 项、浏览器 A/B 19/19 |
| M1C 智能立项 | COMPLETE | 六类抽取 + 字段级追溯 + 七段核验；后端 15 项、Chromium 19/19 |
| COMPAT-02 发布架构核验 | PARTIAL | B′ 链可升级可降级；缺表 500 与 create_all 旁路被发现 |
| COMPAT-03 + R1 | COMPLETE | 两处 P0 修复；场景 A/B 真启动；51 项回归通过 |

## E. 未完成事项（不合并成笼统"未完成"）

- **PARTIAL**：COMPAT-02（历史 144026 兼容仅有 `--purge` 路径；当轮缺表 500 未修，已在 COMPAT-03 修复）
- **BLOCKED**：无（COMPAT-03-R1 后环境已恢复）
- **NOT_RUN**：18 模块的**端到端业务闭环**浏览器验收（本轮只做路由渲染冒烟 + 少量页面探测）
- **FAIL**：`/quality-alerts` 在功能关闭时永久停留"加载中"（页面未处理 503）

## F. 架构决策（详见 `ARCHITECTURE_DECISION_LOG.md`）

1. Project 主数据：`biz_projects` 为权威身份，legacy `projects` 经 `canonical_entity_links` 桥接
2. Tender 归属：`tenders.biz_project_id`；业务数据一律经 JOIN 过滤，禁止前端传 project_id 代替授权
3. 项目上下文：`projectStore` + `useProjectScope`（路由 id 优先，绝不 `projects[0]` 兜底）
4. 租户隔离：`require_legacy_tenant` + 身份桥 fail-closed + `has_permission`
5. 迁移策略：单 head；B′ 目标链 `144025 → 144027 → 144028`
6. 发布模式：`BID_RELEASE_MODE=1` 禁止 `create_all`；历史 144026 库走 `stamp --purge 144025`
7. 功能闸门：质量整改默认关闭，缺表/关闭均 503 结构化码，不回显 SQL
8. 文件追溯：`import_fields` 7 列位置 + `raw_excerpt`；拿不到位置一律 NULL

## G. 生产环境

| 项 | 值 |
|---|---|
| API 镜像 | `sha256:90a23129ce516a6f08debaa74ca650f856a561325b47f549e85af2c59590169f` |
| Web 镜像 | `sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10` |
| PostgreSQL | 16.15，`144025`，159 表 |
| 容器 | api/web/pg 均 healthy；启动 `2026-12-04T05:04:49Z`（用户重启 Docker 时一并重启，非部署） |
| 未发布 | M1C（144028）未上生产；144026 排除策略未落地到正式迁移链 |
| 回滚 | 保留 `bid-platform:pre-upgrade-*` 镜像；DB 降级路径已验证 |

## H. 当前风险

| ID | 级别 | 影响 | 证据 | 状态 |
|---|---|---|---|---|
| R-01 | P0 | **仅 BidAICenter 仍为 Mock**；SelectionCenter 为静态页。PricingCenter/BidDashboard 已接入真实接口，ProposalCenter/BidAgentCenter 经复核早已接入 | REPAIR-02 后复核 | OPEN（大幅收敛） |
| R-02 | P0 | 60 个控件无 onClick/href | 已分类：8 FALSE_POSITIVE / 51 PLANNED / 1 随页面修复 | OPEN（部分） |
| R-03 | P1 | `/templates` 路由重复定义 | 已拆为 `/templates` + `/templates/builtin` | **CLOSED** |
| R-04 | P1 | `/quality-alerts` 503 处理 | 状态机 + 未包含态 + 重试 | **CLOSED** |
| R-05 | P1 | 51 个 api 方法无前端调用（含分析确认/方案详情等） | 全前端扫描 | OPEN |
| R-06 | P1 | 144027→144026 依赖未解 | `down_revision` 实测 | OPEN（COMPAT-03 已备方案） |
| R-07 | P2 | 开发库 144028 vs 生产 144025 漂移 | 实测 | 已知 |

## I. 下一步

- **最高优先级**：修复 R-01/R-02（Mock 页面与死按钮），这是"虚假完成"的主要来源
- **正在执行**：本次平台整合审计（TASK-PLATFORM-INTEGRATION-AUDIT-AND-GOVERNANCE-01）
- **阻塞**：无
- **下一阶段（需授权）**：B′ 正式迁移链落地 + 发布预检；144026 独立发布线
- **禁止自动进入**：生产迁移 / 镜像替换 / nginx reload / RBAC 扩大

## J. 本轮审计证据位置

```
.tmp/platform-audit/audit.json          路由/页面/控件/API 全量解析
.tmp/platform-audit/backend_routes.json 558 条后端路由清单
.tmp/platform-audit/page_api.json       65 页面 → api 方法映射
.tmp/platform-audit/smoke.js            25 路由真实 Chromium 冒烟
```

## K. 维护约定

发生以下任一情况必须更新本文件与 `SESSION_HANDOFF.md`：阶段完成、重要功能实现、测试结果变化、架构决策变化、数据库迁移、镜像构建、正式发布、风险发现/解除、任务阻塞。
每次更新必须写明：更新时间 + Git HEAD + 证据来源。


## 2026-12-05 阶段补充（设计冻结）

- 当前 Alembic head：**144031**（开发库与 `bid_mig_test` 一致）。
- 流程编排：仍为**纯试运行、无持久化**。34A 设计完成；ADR-A **PROPOSED**；
  实施 34B **NEEDS_APPROVAL**。Phase 10.4 工具执行仍关闭。
- 治理员初始化、风险等级规则、canonical/legacy 收敛均为 DESIGN_ONLY（ADR-C/G/H PROPOSED）。
- 已落地的真实能力：复盘→案例投影（144030）、AI 任务项目归属（144031）、
  并发建项 409 契约、断连自愈。


## 2026-12-05 REPAIR-39 安全基线
- 结构化日志仅白名单字段（14 个具名字段），未知 extra 不序列化；消息与异常类型脱敏。
- 所有内部异常统一由 `safe_errors.internal_error()` 映射为脱敏 500，禁止 `detail=str(e)`。
- 可观测性端点（traces/metrics/alerts/audits）服务端 tenant_id + project_id 双校验。


## 2026-12-05 REPAIR-40 任务链路
- AI 任务经 `biz_project_id`/`tender_id` 与项目/招标关联；
  `/api/jobs/{id}/chain` 服务端按真实外键聚合技术分析、方案、报价、交付、复盘，
  前端任务详情可查看。人工确收门禁与 Phase 10.4 未改动。


## 2026-12-06 REPAIR-41 入口一致性
- 20 个核心模块页面均真实发起 API 请求，无 JS 异常、无非 2xx。
- 驾驶舱已展示后端 `risk_signals`（事实值，非等级）；`risk_level` 仍 null（ADR-G）。
- 已登记但未实施：流程持久化（ADR-A）、治理员初始化（ADR-C）。


## 2026-12-06 REPAIR-42 错误契约
- 后端所有未捕获异常 → 500 `INTERNAL_ERROR`（固定文案）。
- 4xx 统一 `error_code`；422 附 `field_errors`；503/429 标 `retryable`。
- 前端 `api.js` 统一超时与状态映射，页面可用 `err.status/errorCode/retryable` 分支。


## 2026-12-06 REPAIR-43 Provider 链路
- Provider 配置含掩码密钥、连通性测试、停用开关；执行前（preview 与 run）均校验 enabled。
- AI 结果只写 WorkbenchTask draft + 新版本，正式成果仍须人工确收。
- 本轮未调用任何真实外部 Provider（隔离 127.0.0.1 关闭端口验证失败路径）。


## 2026-12-06 REPAIR-44 项目上下文
- 全平台唯一项目状态在 `store/projectStore`（租户绑定 + localStorage），
  `useProjectScope` 规则：路由 > store > 空态，禁止回退第一个项目。
- 顶栏切换与页面内筛选统一写 store；AI 任务页已由局部 state 改接 store。


## 2026-12-13 REPAIR-47A-38 / 47A-39 迁移幂等扩展（VERIFYING：PG16 待补）

- `144031`（AI 任务项目归属）的 `upgrade()` 改为**索引存在性探测 + 结构核验**
  （列 / 顺序 / 唯一性），不符即 `RuntimeError`；重复执行不再报
  `index ix_ai_jobs_project already exists`。
- `144030`（复盘→案例联动）与 `144031` 的 `downgrade()` 改为**按对象存在性删除**，
  重复降级不再报 `No such constraint` / `no such index`；约束删前核验列定义。
- 两迁移 `revision`/`down_revision` 未变；回填 SQL 语义逐字保留（只填 NULL、
  不按 id 猜、不覆盖已有来源）。
- 验证：SQLite 20/20；联合回归 75/75（CI 同款参数）。**PG16 未执行**（Docker
  Desktop 未运行，0 进程），故引擎状态为 `VERIFYING` 而非 `COMPLETED`。
- 数据风险：两迁移 downgrade 删列即丢数据，已写入 docstring；禁止对真实业务库降级。
- 当前 head 仍为 `144034`；开发库与生产库版本差（R-07）未变。

## 2026-12-13 发布基线盘点（8.1–8.4，只读）

- **工作树 366 项分 9 类**（修改/删除/未跟踪）：后端 68/–/13、前端 28/2/58、
  测试 9/–/55、迁移 –/–/8、部署 5/–/4、文档 –/–/51、CI –/–/2、工具 –/–/3、
  根目录 1/–/59。排除清单含 44 个
  `frontend/dist.bak*`（37 MB）、5 个 `backend/.tmp_*`、`.tmp/`、`test-results/`、
  `rc-head.tar`、20+ 根目录一次性脚本（详见 `RELEASE_ENVIRONMENT_STATUS.md` §9.1）。
- **HEAD `f41e77c` 不是可发布状态**：4 个一致性缺陷中 **C3 为唯一阻塞级**——
  overlay 的 `BID_ARTIFACT_ROOT="/data"` 会让制品读取落在 `/data/tenant-N/`
  （实际文件在 `/data/bid-artifacts/tenant-N/`）→ 全 409；代码侧拆分与部署侧修正
  均**未提交**（ADR-2026-12-13-B）。C1（`VERSION`=1.4.0 vs overlay 1.6.3）、
  C2（`bid-platform:local-prod` vs `rel-tenantfix`）阻塞候选定版与镜像对齐。
- **C4 已推翻**：初判"HEAD 会 `create_all` 并开放整改 API"，核到
  `docker-compose.yml:26 APP_ENV: prod` → `is_release_mode` 真 →
  `schema_create_all_enabled` False；`quality_remediation_enabled` 默认关闭。
  属防御性显式化，非缺陷。**记录此误判以防后续据此误判发布**。
- **迁移授权已全部取证**：`144027`/`144028` = ADR-005 发布链（`144025→144027→144028`）；
  `144032` = 47A-08；`144033` = 47A-11；其余 4 个属 47A-35/37/38/39。
  阻塞：ADR-005 记 `144027.down_revision` 仍为 `144026`，排除 144026 需先改指针（未做）。
- **前端已无 Mock、无孤儿页**：63 页面 / 63 Route（唯一 63）/ 引用 63 / 孤儿 0；
  零取数页面 0（12-04 记 6）；真实 mock 页面 0（12-04 记 5）。
- **最大交付差距**：`BROWSER_VERIFIED` 全平台仍 `NOT_RUN`（除 REPAIR-02 单点）。
- 已登记 `REL-01`（干净候选构建）/`REL-02`（完整回归）/`REL-03`（Docker 隔离验收）/
  `REL-04`（浏览器闭环）；生产迁移、镜像切换、commit/push 仍须单独授权。
