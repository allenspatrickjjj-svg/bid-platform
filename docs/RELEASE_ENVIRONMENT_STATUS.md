# RELEASE_ENVIRONMENT_STATUS

> 环境事实快照。**每次采集以实测为准**，不沿用上一份报告。
> 采集时间：2026-12-04 13:40–14:00 GMT+8 · HEAD `f41e77c`
> **最近一次采集尝试：2026-12-13 09:20–09:35 GMT+8 · Docker Desktop 未运行，生产/隔离环境均未采集（见 §8）**
> **最近更新：2026-12-21 · HEAD `1c702b8`**（C3 双根修复及 4 项后续已提交，见 §17；§16.4「未提交」状态已被取代）。发布准入矩阵口径不变（制品 = `UNVERIFIED`）。
>
> **2026-12-21 追加（P0-d，见 §18）**：隔离候选容器内真实下载 200 已验证，制品维度 **`UNVERIFIED` → `PASS`**（限定：隔离派生候选镜像 + HEAD 后端 overlay，非干净全量重建）；矩阵计数改为 PASS 3 / FAIL 5 / BLOCKED 2 / UNVERIFIED 2。上句「制品 = `UNVERIFIED`」为 §17 时点口径，已被 §18 取代。
>
> **2026-12-22 追加（见 §20）**：按用户授权对两项 `BLOCKED` 维度重判——镜像 `BLOCKED`→`FAIL`（可从 HEAD 构建，但 C1/C2 版本 / tag 未统一）、数据库 `BLOCKED`→`PASS`（只读快照 `alembic_version=144025` / 159 表）。矩阵计数：PASS 4 / FAIL 6 / BLOCKED 0 / UNVERIFIED 2；发布判定仍「不满足准入」。
>
> **2026-12-23 追加（NEXT-05，见 §21）**：版本 / 镜像口径已定并落地构建侧——`Dockerfile` 增加 build-arg + OCI labels（version / revision / created，`1a33621`），CI 注入 build-args；干净构建带标签候选镜像 `bid-platform:rel-1.6.3-tenantfix-1a33621`（`sha256:23d9976bea32…`）；canonical tag 规范与单一来源分层写入 §21。**镜像维度仍 `FAIL`**（运行中 `local-prod` 仍旧镜像、未 push / 无 digest、overlay 未指向新构建 commit），矩阵计数不变（PASS 4 / FAIL 6 / BLOCKED 0 / UNVERIFIED 2）。
>
> **2026-12-23 追加（NEXT-04，见 §22）**：PG16 14 项验收（144030/144031 = `REPAIR-47A-38/39`）在隔离 PG16 副本 + 独立 schema 上 **14/14 PASS**、`public` 零污染（159 表 / 144025 / 关键计数前后一致）、`local-prod` 零改动；迁移维度 **`UNVERIFIED` → `PASS`**，`REPAIR-47A-38/39` → `COMPLETED`。矩阵计数：**PASS 5 / FAIL 6 / BLOCKED 0 / UNVERIFIED 1（AI）**；发布判定仍「不满足准入」。
>
> **2026-12-23 追加（NEXT-06，见 §23）**：干净 HEAD 导出（`83e7e66`）上跑 12 个关键路径 Playwright spec / 40 用例 → **40/40 PASS**（`E2E_KEY_RC=0`，4.3m，retries=0），留存 40 视频 + 40 截图 + 80 trace；每 spec 独立后端 + 独立临时 SQLite。浏览器维度 **`FAIL` → `PASS`（关键路径限定）**；矩阵计数：**PASS 6 / FAIL 5 / BLOCKED 0 / UNVERIFIED 1（AI）**；发布判定仍「不满足准入」。
>
> **2026-12-23 追加（真实 CI，见 §24）**：已 push 到 `origin/master`（remote = `a0a0d8f`）。首轮 CI 暴露 `biddoc` 示例解析回归（42e3d31 引入）→ 修复并加回归测试（`a0a0d8f`）；FULL gate 真实 CI run `51265745033` **6/6 job 全绿**：`test` 4071 passed / 1 skipped（Full + Strict `-W error`）、`browser-e2e` 103 passed、`frontend-test` 455 passed、`test-postgres` PG-SMOKE ALL PASSED、`docker-build`+`security-scan` success。矩阵：审计/人工审批/API/回归 → `PASS`（冻结候选 `a0a0d8f` 真实 CI；不含工作树 WIP），浏览器升为全量 CI PASS；计数 **PASS 10 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 1（AI）**；发布判定仍「不满足准入」（镜像部署侧 + AI 真实调用未闭环）。
>
> **2026-12-23 追加（镜像候选，见 §25）**：从 HEAD `fb3e8fb` 重建带 OCI 标签的镜像 `bid-platform:rel-1.6.3-tenantfix-fb3e8fb` = `sha256:2284fcff0551…`（labels/revision/运行时探测一致）；GHCR push 因 gh token 缺 `write:packages` 被拒（`permission_denied`）。镜像维度仍 `FAIL`（待提供带 `write:packages` 的凭据或授权 CI 发布 workflow，以及部署替换授权）。
>
> **2026-12-23 追加（CI 发布 workflow，见 §26）**：新增手动触发 `publish-image.yml`（`GITHUB_TOKEN` + `packages: write` 仅限 job 级），已成功推送 GHCR 并取得 digest：`ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-be16224` = `sha256:6121de85d25d…`（labels 实查一致）；修复 `ci-security.test.js` 最小权限守卫（手动发布 workflow 受约束例外 + 本地 6 passed）；最终 commit `be16224` 全部门禁成功（见 §26）。镜像维度仍 `FAIL`（仅剩部署替换未授权/未做）。
>
> **2026-12-23 追加（AI 复验，见 §27）**：经真实 HTTP 端点 `POST /api/ai/rewrite` 发起 1 次真实 provider 调用（`starsea/deepseek-v4.1-flash`，上游 200，16.07s）→ 业务 200 `engine=llm` / `review_state=WAITING_HUMAN`；隔离 SQLite 审计落库核对：`ai_executions` 1、`ai_execution_events` 2（EXECUTION_CREATED + HUMAN_REVIEW_REQUIRED，含 integrity_hash）、`ai_execution_reviews` 1；`/api/ai/audit/{id}` 200 total=2；无密钥泄露。AI 维度 **`UNVERIFIED` → `PASS`**（隔离临时库限定）；矩阵 **PASS 11 / FAIL 1（镜像，按用户指示本轮跳过部署替换）/ BLOCKED 0 / UNVERIFIED 0**；发布判定仍「不满足准入」。
>
> **2026-12-23 追加（发布镜像实拉验收，见 §28）**：按用户「部署替换先跳过」的前提，从 GHCR 按 digest 实拉 `sha256:6121de85…`（`PULL_RC=0`，1m1s），隔离容器运行 **healthy**、`GET /api/ready` 200、`_version()=1.6.3-tenantfix` / `_commit()=be162246a3ae`，labels 与 commit 一致；容器已清理、已 logout，`local-prod` 未触碰。镜像维度仍 `FAIL`（唯一缺口=部署替换跳过）；矩阵 **PASS 11 / FAIL 1 / BLOCKED 0 / UNVERIFIED 0**。
>
> **2026-12-23 追加（部署替换尝试与回滚，见 §29）**：尝试将 `local-prod` 切到 GHCR 候选镜像 `sha256:6121de85…`（`be16224`）→ 启动 healthy 但**隐式创建被排除的 `remediation_tasks` 表（159→160）**，验收失败已完整回滚（API 回旧镜像 `90a23129…`、删空表恢复 159 表/144025/计数与序列一致、appdata 23 文件 sha 不变、overlay 还原、备份转储删除）。根因：`BID_RELEASE_MODE` 等发布守卫仅在未提交工作树 WIP，候选镜像不含该防护（`BID_AUTO_MIGRATE=0` 时 HEAD `init_db` 无条件 `create_all`）。镜像维度仍 `FAIL`；矩阵 **PASS 11 / FAIL 1 / BLOCKED 0 / UNVERIFIED 0**；发布判定仍「不满足准入」。
>
> **2026-12-23 追加（release-mode 防护逻辑提交，见 §30）**：按用户指令精确提交工作树中 release-mode 防护逻辑（`9a3d35a`：`config` 设置/属性、`database.init_db` 发布模式禁止 `create_all`、`quality_governance_api` 功能闸门+存储错误脱敏、`test_m1c_release_guard.py` 9 例、overlay 发布开关；未夹带同文件其它 WIP）。干净暂存版本定向测试 33 passed；FULL CI attempt 2 **6/6 success**（`test` 4080 passed/1 skipped Full+Strict；browser-e2e 103 passed；frontend 456 passed；PG smoke pass）；locker：首轮 test job 因慢 runner 在 Strict 61% 撞 30min 超时被取消（Full 18m），rerun 后通过。镜像维度仍 `FAIL`（候选镜像 `be16224` 不含此防护；需重建/重发镜像后再部署）。
>
> **2026-12-24 追加（防护镜像发布与部署成功，见 §31）**：按 `d6fad86` 发布 GHCR 镜像 `sha256:57cae7ed…`（含 `9a3d35a` release-mode 防护），先在隔离库副本验证「159 表保持、`remediation_tasks` 不建」；随后更新 overlay `BID_BUILD_COMMIT=d6fad86` 并将 `local-prod` 切至该镜像：healthy、`/api/ready` 200、探测 `1.6.3-tenantfix / d6fad86`、DB **159 表 / 144025 / 无 `remediation_tasks` / 计数不变**、appdata 23 文件 sha 不变、日志 0 ERROR。镜像维度 `FAIL`→**`PASS`**；矩阵 **PASS 12 / FAIL 0 / BLOCKED 0 / UNVERIFIED 0**；发布判定更新为「满足发布候选准入（local-prod 18080 已部署候选镜像，限定见 §31.3）」。
>
> **2026-12-21 追加（P0-e，见 §19）**：干净全量重建镜像 `bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f…`（唯一偏差：构建时 apt 源临时替换为镜像站，仓库 `Dockerfile` 未改）已在第二套隔离栈复验：tenant 3 3/3 制品 200 + digest 一致、日志 0 错误、`local-prod` 零改动；制品 `PASS` 依据升级为干净全量镜像，矩阵计数不变。

## 1. 四类环境

| 环境 | 入口 | 代码/镜像 | 数据库 | 状态 |
|---|---|---|---|---|
| 开发（本机进程） | `127.0.0.1:18095`（审计期临时启动） | 当前工作树（含 M1C） | `m1a2-pg/bid` @55445 · `144028` · 160 表 | 可用 |
| 隔离测试（B′） | 脚本按需启动 | 当前工作树 | `m1c_t_b` @55445 · `144028` · 159 表 | 可用 |
| 隔离测试（历史 144026） | 脚本按需启动 | 当前工作树 | `m1c_t_a` @55445 · `144028` · 160 表 | 可用 |
| 正式生产 | `bid-platform-local-prod-*` | API `90a23129ce51` / Web `65645c7b…` | `144025` · 159 表 | healthy |
| 候选构建 | 无 | — | — | 未建立 |

## 2. 生产容器实测

| 容器 | 镜像 | 启动时间 | 健康 |
|---|---|---|---|
| `bid-platform-local-prod-api-1` | `sha256:90a23129ce516a6f08debaa74ca650f856a561325b47f549e85af2c59590169f` | 2026-12-04T05:04:49Z | healthy |
| `bid-platform-local-prod-web-1` | `sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10` | 2026-12-04T05:04:54Z | healthy |
| `bid-platform-local-prod-postgres-1` | `sha256:1a6ab3f5345eb6dbe04a1349529caabdb0ab09293a09590fad07b2246bfa4b54` | 2026-12-04T05:04:53Z | healthy |

> 启动时间变化来自用户重启 Docker Desktop，**不是一次发布**；镜像未变、未执行迁移。

## 3. 生产数据库（只读采集）

- PostgreSQL `16.15 (Debian 16.15-1.pgdg13+2)`
- `alembic_version = 144025`
- 业务表 `159`
- 未执行任何迁移；M1C（144028）未上线

## 4. 隔离数据库清单（m1a2-pg @55445）

| 库 | revision | 表数 | remediation_tasks | 用途 |
|---|---|---|---|---|
| `bid` | 144028 | 160 | 有 | 开发主库 |
| `m1c_arch` | 144028 | 159 | 无 | COMPAT-02 B′ 验证 |
| `m1c_fresh` | 144028 | 159 | 无 | 空库初始化验证 |
| `m1c_opta` | 144028 | 160 | 有 | 方案 A 对照 |
| `m1c_rel` | 144028 | 160 | 有 | 发布基线模拟 |
| `m1c_t_a` | 144028 | 160 | 有（1 条记录） | COMPAT-03 场景 A |
| `m1c_t_b` | 144028 | 159 | 无 | COMPAT-03 场景 B |

`m1a-pg` @55444 保留，`bid` @144027、159 表、无 remediation_tasks（只读样本）。

## 5. 环境差异与风险

| 差异 | 影响 | 状态 |
|---|---|---|
| 生产 144025 vs 开发 144028 | M1C 未上线，功能不可用 | 已知，待发布决策 |
| 生产镜像构建自 `6cd2756`，不含 M1C/质量整改代码 | 与开发行为不一致 | 已知 |
| 发布链仍未落地 B′（`144026` 原位） | 直接上 M1C 会引入整改表 | 待授权调整 |
| 无候选构建环境 | 发布前无法做镜像级验证 | OPEN |

## 6. 发布前必须完成

1. 迁移链调整（144026 移出主链） + 历史库兼容脚本
2. 候选镜像构建与隔离验收
3. 生产预检：`version=144025`、备份、回滚镜像标签
4. 发布后：`nginx -s reload`、健康检查、`/api/ready`

## 7. 回滚能力

- 镜像：`bid-platform:pre-upgrade-*` 标签保留（`upgrade.sh` 自动打）
- 数据库：`alembic downgrade 144025` 已验证可行，追溯列数据会丢（列被删），业务数据保留
- 回滚前须扫重复项目编号（降级会删唯一索引）

## 8. 2026-12-13 采集尝试：**未采集（Docker 不可用）**

| 项 | 实测 | 结论 |
|---|---|---|
| `docker info --format "{{.ServerVersion}}"` | `failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine ... The system cannot find the file specified.` | daemon 不可用 |
| Docker 进程 | `tasklist` 匹配 `docker` = **0** | Docker Desktop 未启动 |
| 端口 | 55445 / 5432 均无监听 | `m1a2-pg` 不可达 |
| `m1a2-pg` | `exited`（无法 `docker inspect`，daemon 不可达） | 隔离 PG 不可用 |
| `local-prod` 三容器 | **未采集**（需 daemon） | 沿用 2026-12-11 22:50 的历史读数（healthy / restarts=0），**本轮未复核** |
| 生产数据库 revision / 表数 | **未采集** | 历史读数 `144025` / 159 表（12-04），**本轮未复核** |

> 因此本轮 PG16 联合验收（47A-38/39）与发布架构镜像核查**未执行**，状态为
> `UNVERIFIED`，不以 12-04 / 12-11 的历史读数替代。
> 恢复条件：启动 Docker Desktop 后重跑 `D:/tmp_r47a3839_pg.py`（独立 schema
> `r47a3839_*`，public 零污染）。

## 9. 发布基线盘点（2026-12-13 · 只读，未构建 / 未提交 / 未改生产）

> 方法：`git status --porcelain` + 按区域分类脚本 + 逐文件核对。
> **不使用整棵 dirty 工作树作为发布源码**；下列清单为纳入 / 排除判据。

### 9.1 工作树分类（366 项，HEAD `f41e77c`）

| 区域 | 修改 | 删除 | 未跟踪 | 发布语义 |
|---|---|---|---|---|
| 后端代码（`backend/` 非测试） | 68 | — | 13 | 纳入（逐文件审） |
| 前端代码（`frontend/src/`） | 28 | 2 | 58 | 纳入（逐文件审） |
| 测试（`backend/tests/`、前端测试） | 9 | — | 55 | 纳入（须全绿） |
| 迁移（`backend/alembic/versions/`） | — | — | 8 | **条件纳入**（见 9.3） |
| 部署（`deploy/`） | 5 | — | 4 | **待决策**（见 9.2 冲突） |
| 文档（`docs/`） | — | — | 51 | 纳入（不参与镜像） |
| CI（`.github/`） | — | — | 2 | 纳入 |
| 工具脚本（`tools/`） | — | — | 3 | 纳入 |
| 根目录/其它 | 1 | — | 59 | **大部分排除**（见 9.1.2） |

### 9.1.1 纳入清单

1. `backend/`：36 个修改 router + `services/` 修改 + 新增 `routers/project_context.py`、`routers/retrospective.py`（两者均已在 `main.py` 注册，`project_context` 在 `PROTECTED` 列表内）。
2. `frontend/src/`：37 项（含 `BidAICenter.tsx` 替换 `BidAICenter.jsx`、`PricingCenter.tsx` 替换 `PricingCenter.jsx`，两个 `.jsx` 已删除）。
3. `backend/alembic/versions/144027`–`144034`：8 个**未跟踪**迁移，链为线性 `144026 → 144027 → … → 144034`，单 head `144034`。
4. `backend/tests/`（59 项）与前端测试目录。
5. `docs/`（51 项，含本轮 6 份文档更新）。
6. `.github/workflows/`（2 项）。

### 9.1.2 排除清单（临时产物 / 构建缓存 / 一次性脚本）

| 类别 | 具体项 | 依据 |
|---|---|---|
| 前端构建缓存 | `frontend/dist.bak*`（**44 个**，37 MB）、`.dist-check/`、`.dist-m1b/` | 历史 `build` 备份，可再生产 |
| 后端临时目录 | `backend/.tmp_c57_full/`、`.tmp_c57_service_final/`、`.tmp_c57_service_full/`、`.tmp_p57console/`、`.tmp_p57full/` | 会话临时 |
| 仓库根临时 | `.tmp/`、`test-results/`、`rc-head.tar`（4.9 MB）、`shard_nodes/`、`shard_nodes_fixed/` | 证据缓存 / 打包残留 |
| 畸形/散件 | `{{.Destination}}`、`temp.jsx`、`all_test_nodes_fixed.txt`、`canonical_node_count.txt`、`test_nodes*.txt`、`final_governance_report.txt` | 非源码 |
| 一次性验证脚本（根目录） | `e2e_18080_part1/2.py`、`live_gateway_e2e*.py`、`s01`–`s05*.py`、`journey.py`、`run_shards.py`、`test_login.py`、`validate_*.py`、`verify_ancestry.py`、`verify_version_change.py` | 一次性 E2E / 校验 |
| 前端临时测试目录 | `frontend/tests-gate/`、`tests-tpl/`、`tests-tpl2/`、`tests-ui7/` | 会话临时 |

### 9.1.3 需 REVIEW（不擅自纳入，也不排除）

`docs/tasks/`（41 项任务档案）、`ops/`、`reports/`、`tools/`、`scripts/project-cleaner/`、
12 份 `NAS_*.md|json`、`TASK-M1C-RELEASE-COMPAT-*-FINAL.md`、`PROJECT-COMPLETION-TRACKER.md`。
理由：可能是有效交付资产（任务证据 / NAS 基线），但不确定是否属发布源码面 → 交由发布决策逐项确认。

### 9.2 发布架构核查（只读可完成部分）

**已确认事实**

- HEAD overlay（`deploy/local-prod/compose.release.yml`）声明 `BID_BUILD_COMMIT=6cd2756`、`BID_BUILD_VERSION=1.6.3`、`BID_AUTO_MIGRATE=0`；`6cd2756` 是 HEAD 的**祖先**（2026-12-01 `feat(quality): cross-project quality dashboard`）。
- `6cd2756..HEAD` 仅 **4 个提交 / 13 文件 / +730 −4**：`0a5e320`(pin 6cd2756/1.6.3)、`dada661`(质量预警中心)、`062616f`(pin dada661/1.6.4)、`f41e77c`(回退到 1.6.3)。
- 镜像定义：`deploy/local-prod/docker-compose.yml` 固定 `image: bid-platform:local-prod` + `build: context ../..`；NAS 模板声明 `BID_IMAGE=bid-platform:rel-tenantfix`。

**发现的 4 个一致性缺陷（均未修复，仅记录）**

| # | 缺陷 | 实测证据 | 发布影响 |
|---|---|---|---|
| C1 | 版本号三处不一致 | `VERSION`=**1.4.0**、HEAD overlay=`1.6.3`、工作树 overlay=`1.6.3-tenantfix` | `/api/platform/info` 与运维台账对不上，无法判定"部署的是哪版" |
| C2 | 镜像标签两套 | `bid-platform:local-prod`（PC）/ `bid-platform:rel-tenantfix`（NAS） | 同一提交可产出两个不同 tag 的镜像，NAS 与 PC 无法用 ID 对齐 |
| C3 | **制品目录 409 缺陷修复未提交** | HEAD 的 `BID_ARTIFACT_ROOT: "/data"`；工作树改为 `/data/bid-artifacts` 并新增 `BID_DATA_ROOT`；`artifact_store._path()` = `root / f"tenant-{tenant_id}" / key` | **按 HEAD 构建的镜像，制品读取路径变成 `/data/tenant-N/…`（实际文件在 `/data/bid-artifacts/tenant-N/…`）→ 所有制品下载 409** |
| C4 | 排除 144026 的闸门「仅隐式生效」 | HEAD 无 `BID_RELEASE_MODE` / `BID_FEATURE_QUALITY_REMEDIATION`；但 `docker-compose.yml:26` 有 `APP_ENV: prod` → `is_release_mode` 为真 → `schema_create_all_enabled`=False；且 `quality_remediation_enabled` 默认关闭 | **非阻塞**：当前配置下 create_all 已被禁用、整改 API 已关闭。工作树两变量属防御性显式化 |

> **自我更正（2026-12-13 09:58）**：C4 初判为"阻塞级"，依据是 `compose.release.yml` 注释。
> 逐层核到代码与配置后推翻：`backend/config/__init__.py` 的 `is_release_mode = is_production or BID_RELEASE_MODE`，
> 而 `docker-compose.yml:26` 已是 `APP_ENV: prod`，故 create_all 本就不执行；
> `quality_remediation_enabled` 默认 `""` 亦为关闭。**记录此误判，避免后续据此做出错误发布决策。**

> 结论：**当前 HEAD 不是可发布状态**。发布候选必须是「HEAD + 工作树 deploy/代码修复 + 显式迁移集」，
> 且 C1/C2 需在候选构建前给出唯一版本号与唯一镜像 tag。**C3 为唯一阻塞级缺陷**（按 HEAD 构建即全 409）。

**未采集（Docker 不可用）**：PC 已部署镜像 ID / 已部署 DB `alembic_version` / `local-prod` 容器健康 /
M1C 发布链实测状态 —— 见 §8，状态 `UNVERIFIED`。

### 9.3 待发布迁移集与授权归属（**已全部取证**）

| 迁移 | 内容（docstring 自证） | 授权归属 | 纳入候选 |
|---|---|---|---|
| `144027` | `project_code` 唯一 + 导入追溯 | ADR-005 发布链目标 `144025 → 144027 → 144028` | **可**（但见下方阻塞） |
| `144028` | 导入字段原文摘录块 | ADR-005 同上 | **可** |
| `144029` | `retrospectives` 复盘表 | REPAIR-47A-37（COMPLETED） | **可** |
| `144030` | 案例溯源关联（本轮修复幂等） | REPAIR-47A-39（VERIFYING） | **条件可**（PG 未验） |
| `144031` | `ai_jobs` 项目关联（本轮修复幂等） | REPAIR-47A-38（VERIFYING） | **条件可**（PG 未验） |
| `144032` | 知识库编码收敛到租户内（`uq_knowledge_base_tenant_code`） | **REPAIR-47A-08**（BACKLOG 记 `FIXED`） | **可** |
| `144033` | 分析版本状态补 `REJECTED`（`ck_analysis_version_status`） | **REPAIR-47A-11** | **可** |
| `144034` | 执行检查点表 | REPAIR-47A-35（COMPLETED） | **可** |

> **取证方式**：读各迁移 docstring 首行（自证任务号）+ `ARCHITECTURE_DECISION_LOG` ADR-005 + BACKLOG 台账交叉核对。
> 上一版本写「`144027/144028/144032/144033` 授权归属未取证」**已被本轮取证推翻**。

**发现两处台账问题（未擅自修改台账结论，仅登记）**

| 问题 | 证据 | 影响 |
|---|---|---|
| P1 排除 144026 无法直接实施 | ADR-005 明记「`144027.down_revision` 当前仍为 `144026`（待正式调整）」 | 要排除 144026 必须先把 `144027.down_revision` 改为 `144025`；本轮**未做**（修改迁移历史需单独授权） |
| P2 台账冲突 | BACKLOG 同时存在 `47A-08 \| FIXED \| …迁移 144032` 与 `TASK-REPAIR-34B \| NEEDS_APPROVAL \| 未授权：不得建 144032 迁移/建表` | 34B 若实施需另择号段；当前 `144032` 归属 47A-08 无歧义，但**台账需人工清理** |

### 9.4 模块交付差距（复核 `PLATFORM_CAPABILITY_MATRIX` 12-04 缺口，不做全仓审计）

对 12-04 矩阵 7 项已知缺口逐一实测，**3 项已过期**：

| 模块 | 12-04 记录 | 本轮实测（2026-12-13） | 判定 |
|---|---|---|---|
| #15 投标结果 `ResultsCenter` | 静态页、0 取数 | `api.getResults()` 真实取数 + 错误态 | **已修复** |
| #17 `BidAICenter` | 仍 `loadMockData` | mock 常量全删；改接 `/api/bid-knowledge/cases|failures`；"AI 推荐" tab 显式 `not-implemented` | **已修复**（诚实未接入） |
| #12 `SelectionCenter` | 82 行、0 state/0 取数 | 146 行、`useState`×2、1 处取数 | **部分改善**（仍薄） |

全局重算（跨行感知统计，修正单行正则假阴性）：

- 真实页面 **63** 个（排除 2 个 test），**零取数页面 = 0**（12-04 记录 6 个）。
- 含真实 mock 数据的页面 = **0**（12-04 记录 5 个；`BidAICenter.tsx` 仅存一行说明注释）。
- `api.js` 方法 **402** 个，全前端无调用 **50** 个（约 12.4% 接口面未被消费）。
- 仍存缺口：`SelectionCenter` 薄、`ProjectWorkspace` 分区占位、`BidDashboard` 中标指标无数据源。
- **`BROWSER_VERIFIED` 维度全平台仍为 `NOT_RUN`**（除 REPAIR-02 成本报价单点闭环），这是当前最大实际交付差距。

### 9.4.1 18 模块逐项判定

> 依据：`6cd2756..HEAD` 仅 4 提交 / 13 文件（`quality*` + `ops` pin），故**除质量预警外的模块代码均在已发布基线 6cd2756 内**。
> 判定只用四类：**已实现未发布 / 已发布但缺浏览器闭环 / 明确缺口 / 设计边界**。

| # | 模块 | 判定 | 依据 |
|---|---|---|---|
| 1 | AI 总览 | 已发布，缺浏览器闭环 | 页面 + API 已闭合；`BROWSER_VERIFIED` 未做 |
| 2 | 项目中心 | **明确缺口** | 工作台 13 分区仍有占位区（12-04 记录 2 区） |
| 3 | 数据驾驶舱 | **明确缺口** | 中标指标无数据源，显示「—」 |
| 4 | 决策中枢 | 已发布，缺浏览器闭环 | Commander 定位只读投影（**设计边界**，非缺陷） |
| 5 | 智能投标 | 已发布，缺浏览器闭环 | 写工具需人工确认（设计边界） |
| 6 | 招标文件分析 | 已发布，缺浏览器闭环 | 分析页按招标而非项目维度（**产品取舍**） |
| 7 | 评分策略 | 已发布，缺浏览器闭环 | — |
| 8 | 方案编制 | 已发布，缺浏览器闭环 | 无计划数据时为空态（真实空态，非 mock） |
| 9 | 审查与质控 | **已实现未发布**（质量预警中心）+ 已发布（其余） | `dada661` 提交 + 工作树 `QualityAlerts.tsx`，在 6cd2756 之后 |
| 10 | 成本报价 | 已发布，**单点浏览器闭环已验证** | REPAIR-02 写入/算价/刷新恢复 |
| 11 | 产品主数据 | 已发布，缺浏览器闭环 | — |
| 12 | 产品寻源 | **明确缺口** | `SelectionCenter` 146 行 / 1 处取数，仍薄 |
| 13 | 知识库 | 已发布，缺浏览器闭环 | — |
| 14 | 模板库 | 已发布，缺浏览器闭环 | `/templates` 与 `/templates/builtin` 已拆为两条独立路由 |
| 15 | 投标结果 | 已发布，缺浏览器闭环 | `api.getResults()` 已接真实接口（12-04 缺口已修） |
| 16 | 工作台 | 已发布，缺浏览器闭环 | — |
| 17 | AI 执行中心 | 已发布，缺浏览器闭环 | `BidAICenter` 已接 `/api/bid-knowledge/*`；"AI 推荐" tab 显式未接入 |
| 18 | 系统管理 | 已发布，缺浏览器闭环 | — |

**汇总**：已实现未发布 **1**（质量预警中心）；明确缺口 **4**（#2 #3 #12，及 #17 的推荐维度）；
设计边界 **3**（#4 #5 #6）；其余 **10** 为"已发布但缺浏览器闭环"。
**没有**任何模块处于"只有后端接口、无页面"状态（页面/路由/API 三者 63:63:63 闭合）。

### 9.5 下一阶段任务（已通过引擎登记）

| ID | 任务 | 优先级 | 依赖 | 授权边界 |
|---|---|---|---|---|
| `REL-01` | 干净发布候选构建（按 9.1 清单派生干净树 + 本地构建，不 push） | 1 | — | 构建需单独确认 |
| `REL-02` | 发布候选完整前后端回归（全量 pytest + vitest + build） | 1 | — | 只读执行 |
| `REL-03` | 隔离 Docker 镜像验收（`m1a2-pg` 独立库 + 健康 + 迁移 dry-run） | 1 | `REL-01` | 需 Docker |
| `REL-04` | 真实浏览器跨模块闭环（18 模块提交/持久化/刷新恢复） | 2 | `REL-03` | 需 Docker + 浏览器 |

> 生产迁移、镜像切换、`git commit/push` **不在上述任务内**，仍须单独授权。

## 10. REPAIR-47A-38 / 47A-39 对发布候选的影响（2026-12-13）

- 两个迁移已改为幂等 + 结构核验：`144031` 的 `ix_ai_jobs_project`、`144030` 的 `uq_<table>_source_retro`。
- **SQLite 20/20 PASS**，联合回归 75/75（572 s，exit 0），`git diff --check` 干净。
- **PG16 UNVERIFIED**（Docker 不可用，0 进程）→ 引擎状态 `VERIFYING`，**未冒充 COMPLETED**。
- 因此候选构建若包含 `144030`/`144031`，其 PG 侧重复执行行为**尚未取证**；
  建议 `REL-01` 产出镜像后先跑 `REL-03`（PG16 隔离库），再决定是否进入生产预检。

## 11. REL-02 回归取证（2026-12-13）—— **PARTIAL（全量未完成）**

### 11.1 全量回归：终止于 76%

| 项 | 实测 |
|---|---|
| 用例总数 | **4773**（`pytest tests --co -q -o addopts=""`，收集 40.31 s） |
| 执行方式 | `pytest tests -q --basetemp=D:/tmp_rel02_bt` + CI 同款 `-W error` 三条 ignore |
| 进度 | 推进至 **76%**，历时 **2 h 16 m** 后人工终止 |
| 已观察 | **41 F + 1 E**（无最终计数、无 JUnit —— 中途终止不产出汇总） |
| 速度异常 | 后段 20 分钟仅推进约 20 例（约 0.66%/分钟），按此速率无法在本轮窗口完成 |
| 判定 | **NOT PASS（未完成）**，不得记为通过，也不得据此判定发布就绪 |

> 说明：`pytest.ini` 有 `addopts = -q`，与命令行 `-q` 叠加成 `-qq`，导致
> `--co` 不输出 nodeid —— 需 `-o addopts=""` 才能取得用例清单。这是本轮的实际踩坑。

### 11.2 定向取证：失败归属已查明

按 4773 例的顺序定位 11.5%–16% 区间（第 549–763 例），覆盖 12 个文件，
逐个排除后确认失败**全部集中在 3 个文件**，且**与本轮 REPAIR-47A-38/39 无关**。

| 批次 | basetemp | 结果 | 归属 |
|---|---|---|---|
| 11 文件定向（含 `test_apply_01a/01b/01c`） | `D:/tmp_rel02_seg` | **81 FAILED/ERROR** | ❌ 大部分为环境假失败（见 11.3） |
| 同上，仅换 basetemp | `C:/.../Temp/rel02_seg2` | **32 FAILED / 0 ERROR** | ✅ 真实失败 |
| `tests/test_alembic_migration.py`（22 例） | `C:/.../Temp/rel02_mig` | **22/22 PASS，EXIT=0** | ✅ 本轮迁移门禁通过 |

**32 个真实失败的文件分布**

| 文件 | 失败数 | 根因 |
|---|---|---|
| `test_apply_01b_frame.py` | 12 | `TypeError: HumanGateService.mark_for_review() got an unexpected keyword argument 'content_json'. Did you mean 'content_hash'?` |
| `test_apply_01c_strategy_handler.py` | 11 | 同上（同一签名不匹配的下游断链） |
| `test_apply_01a_content_persistence.py` | 9 | 同上 |

→ 归属：**他会话 WIP（REPAIR-APPLY-01A/01B/01C）未完成**：测试已按 `content_json` 写入，
服务方法签名未同步。**不是本轮引入**，也不由本轮修复（红线：不改他会话 WIP）。

### 11.3 环境陷阱：`--basetemp` 放在 `D://` 根会制造大量假失败

```
OSError: [Errno 53] 找不到网络路径。: '\\?\D://tmp_rel02_seg'
[safe-delete][SAFE_DELETE_FAIL_CLOSED] {"target":"\\?\D://tmp_rel02_seg","reason":"trash-failed"}
[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":66,"threshold":50,...}
E   SystemExit: 1
```

- **现象**：fixture setup 阶段 `OSError` / `SystemExit: 1`，81 个 ERROR/FAILED，看起来像大面积回归崩溃。
- **真因**：safe-delete 守卫对 `D://` 根下的 basetemp 走 trash 时失败（Errno 53），
  守卫 fail-closed → `SystemExit: 1` 向上冒泡成 fixture 错误。
- **对照**：同一批文件、同一参数，仅把 basetemp 换成 `C://Users//<user>//AppData//Local//Temp//…`，
  错误从 81 降到 0，只剩 32 个真实失败。
- **结论**：`--basetemp` **不得使用 `D://` 根或网络盘路径**；这也是用户记忆里
  「safe-delete 守卫可吞 pytest 汇总、伪报 exit=1」的同一机制。
- **对本轮结论的影响**：全量回归的 41 F **可能含同类假失败**，未逐例复核 → 全量结果只能记 `NOT PASS`，
  不得写成「41 个代码缺陷」。

### 11.4 结论

| 维度 | 状态 | 证据 |
|---|---|---|
| 本轮两迁移的迁移回归 | **PASS** | `test_alembic_migration.py` 22/22，EXIT=0（C 盘 basetemp） |
| 本轮两迁移的 SQLite 联合验收 | **PASS** | 20/20（前一轮） |
| 本轮两迁移的 PostgreSQL 验收 | **UNVERIFIED** | Docker 不可用 |
| 全平台全量回归 | **NOT PASS / 未完成** | 76% 终止，无汇总 |
| 已知真实失败归属 | **他会话 WIP** | `apply_01a/01b/01c` 签名不匹配，32 例 |

## 12. 磁盘与环境治理（2026-12-13）

> 分类口径：**SAFE**（本轮产生、无引用、无进程占用）/ **REVIEW** / **HOLD** / **PROTECTED**。
> 纪律：不 `git clean`、不做 Docker 全局 prune、不清理他会话 WIP、不删回滚镜像、不绕过 safe-delete 守卫。

| 项 | 路径 | 体积 | 处置 | 实际释放 |
|---|---|---|---|---|
| 本轮 pytest basetemp（47A-38/39） | `D:/tmp_r47a3839_bt` | 31.1 MB | **已删** | 31.1 MB |
| 定向批次 basetemp（对照实验 A） | `C:/.../Temp/rel02_seg2` | 1.5 MB | **已删** | 1.5 MB |
| 迁移回归 basetemp | `C:/.../Temp/rel02_mig` | 32 MB | **已删** | 32 MB |
| 定向批次 basetemp（守卫失败批次） | `D:/tmp_rel02_seg` | 32 MB | **已删** | 32 MB |
| 全量回归 basetemp | `D:/tmp_rel02_bt` | **215 MB / 587 文件** | **HOLD（未删）** | 0 |

**合计实际释放 ≈ 96.6 MB**；**HOLD 215 MB**。

**HOLD 原因（如实记录，不绕过守卫）**

```
[safe-delete][SAFE_DELETE_BULK_GUARD_ERROR] bulk guard timed out
```

`shutil.rmtree('D:/tmp_rel02_bt')` 被 safe-delete 守卫的 bulk 守卫超时拦下（该目录 587 文件、
多层嵌套），单目录反复重试均被拦截。按纪律**不得绕过 safe-delete 守卫**，
故保留为 HOLD，需后续以合规方式（守卫允许的分批/白名单）清理。

**逻辑清理量 vs 实际磁盘释放量**

- 逻辑清理：**4 个目录**
- 实际释放：**≈ 96.6 MB**（不等于逻辑清理量的原因：HOLD 项 215 MB 未释放）

**REVIEW（本轮不处置）**：`frontend/dist.bak*`（44 个 / 37 MB）、`backend/.tmp_c57_*`（5 个）、
`.tmp/`、`test-results/`、`rc-head.tar`、根目录 20+ 一次性脚本 —— 均为历史会话或构建残留，
是否可删需人工确认，见 §9.1.2。

**PROTECTED**：`D:/tmp_r47a3839_pg.py`（PG16 验收脚本，待 Docker 恢复执行）、
`D:/tmp_rel02_backend.log`、`D:/tmp_rel02_seg*.log`、`D:/tmp_rel02_mig.xml`（本轮回归证据）。


---

## 13. RELEASE_READINESS_MATRIX（2026-12-13 · 发布候选准入矩阵）

> 本章是 RELEASE-READINESS-02 第七章要求的准入清单，**每一项均标注本轮实测证据**，
> 不使用历史结论代替实测。命令统一为 `pytest -o addopts="" -q`，
> `--basetemp` 一律落在 `C:/Users/louka/AppData/Local/Temp/...`（规避 safe-delete 假失败，见 §11.3）。

### 13.1 状态判定纪律（先定口径，后填表）

| 状态 | 判定标准 | 禁止行为 |
|---|---|---|
| `PASS` | 本轮有可复现命令 + 真实计数 + 退出码 0，且覆盖面与本项验收目标一致 | 不得以历史 PASS 顶替；不得以部分文件推断全量 |
| `FAIL` | 本轮实测存在失败用例或实测缺陷 | 不得删除测试/改断言/加豁免换取绿 |
| `BLOCKED` | 验收所必需的执行环境不可用（Docker / 部署实例 / 凭据） | 不得用「等同验证」替代；不得无限重试 |
| `UNVERIFIED` | 环境可用但本轮未取得该项决定性证据 | **不得自动升级为 PASS** |
| `NOT_APPLICABLE` | 该项不适用于当前候选 | 不得用于回避可验证项 |

**统一限定**：本轮所有结论的适用范围是**当前工作树（HEAD `f41e77c` + 366 处未提交变更）**，
不是某个已冻结的发布候选 commit。凡工作树与 HEAD 结论不同的项，表中并列记录，不合并成一个状态。

### 13.2 矩阵

| # | 维度 | 状态 | 本轮实测证据 | 归属 / 阻塞原因 | 解除条件 |
|---|---|---|---|---|---|
| 1 | 迁移 | `UNVERIFIED` | SQLite：`test_alembic_migration.py` **22/22 PASS, EXIT=0**；47A-38/39 单测 **20/20**；联合回归 **75/75** | PostgreSQL 侧 **未验** —— Docker daemon 不可用，`PG16-VERIFY-38-39`=BLOCKED；SQLite 不证明 PG 行锁/schema 行为 | 独立 schema 跑 14 项 PG16 验收（脚本已就绪） |
| 2 | 审计 | `FAIL` | 审计家族 13 文件 **217 passed / 1 failed**；失败为 `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`（`apply_review` 路由已不存在） | **他会话未提交 WIP**：`routers/ai.py` 删除 `POST /reviews/{execution_id}/apply`（`git diff HEAD`：+6/−64）。`git archive` 导出 HEAD 快照单跑该文件 **56/56 PASS** → 非 HEAD 缺陷 | WIP 作者补 `SERVICE_LAYER_AUDIT` 映射或恢复端点 |
| 3 | 制品 | `FAIL` | C3 根因闭环：路径实验 **9/10 PASS**，场景 9 复现 409、场景 10 反证正确根可读；单测 4 例 PASS 属盲区（全 monkeypatch 正确根） | HEAD overlay `BID_ARTIFACT_ROOT=/data` → 读取 `/data/tenant-N/…`，实际落盘 `/data/bid-artifacts/tenant-N/…` → `FileNotFoundError` → **全部下载 409** | 部署双根 + 代码双根（工作树已改、**未提交**），需授权后提交并补 overlay 一致性测试 |
| 4 | AI | `UNVERIFIED` | 本轮**未发起**真实 provider 调用；容器内验证受 Docker 阻塞 | 真实调用消耗外部额度、涉及凭据使用，未获本轮授权；mock 测试不能证明线上 provider 可用 | 授权后做 1 次真实 provider 调用 + 审计落库核对 |
| 5 | 人工审批 | `FAIL` | 契约层：`test_human_gate_batch_contract` + `test_approval_audit_atomicity_contract` **56/56 PASS, EXIT=0**；应用层：APPLY 链路 **32 FAILED / 0 ERROR** | `TypeError: HumanGateService.mark_for_review() got an unexpected keyword argument 'content_json'`（应为 `content_hash`）→ 属 **WIP-APPLY-01**（他会话未提交） | WIP 作者适配新签名；契约层已绿，不需重做 |
| 6 | 前端 | `PASS` | `vite build --outDir <temp>` **EXIT=0 / 19.00s**；产物 `index-*.js` 887.11 kB + `index-*.css` 78.89 kB（仅 chunk>500 kB 警告）；静态一致性 63 页面 / 63 Route / 唯一 path 63 / 孤儿 0 | 限「可构建 + 路由自洽」；**不含浏览器行为**（见第 10 项） | — |
| 7 | API | `FAIL` | 运行时装配 **485 paths / 559 operations**，重复方法 **0**；`test_openapi_route_uniqueness` PASS；`/api/health`、`/api/bid-artifacts/{id}/download`、`/api/ai/reviews/{id}/approve` 均 PRESENT；**`/api/ai/reviews/{id}/apply` MISSING** | 与第 2、5 项**同一根因**（WIP 删除 apply 端点）；559 vs 静态 558 的差异属 `APP_ENV` 门控（质量整改族 15 路径），非缺陷 | 同上（WIP 收敛后复测 OpenAPI） |
| 8 | 镜像 | `BLOCKED` | 无镜像 digest 可采集（daemon 不可用）；C2：`bid-platform:local-prod` vs `bid-platform:rel-tenantfix` 两套 tag；C1：`VERSION`=1.4.0 / HEAD overlay=1.6.3 / 工作树=1.6.3-tenantfix | Docker；且 `restart: unless-stopped` + `BID_AUTO_MIGRATE=1`，daemon 恢复即自动 `alembic upgrade head` | 先定 tag/版本口径 → 隔离环境构建 → 采集 digest |
| 9 | 数据库 | `BLOCKED` | 部署实例 revision **无法采集**（`docker exec` 不可用）；仅取得 SQLite head 迁移链 22/22 | `local-prod` 只读红线，禁连库/禁重启 | Docker 恢复后只读采集 `alembic_version` 与业务表快照 |
| 10 | 浏览器 | `FAIL` | `BROWSER_VERIFIED` 全平台 **NOT_RUN**（除 REPAIR-02 成本报价单点）；本轮未执行 Playwright E2E | E2E 依赖后端 + `frontend/dist`；本轮未构建 dist（避免覆盖共享产物）、后端受 Docker 阻塞 | 隔离后端 + 独立 SQLite 跑关键路径 E2E |
| 11 | 回归 | `FAIL` | 全量回归在 **76% 处终止**（2h16m，无汇总）；定点取证 **32 FAILED / 0 ERROR**，全部落在 `test_apply_01a(9)/01b(12)/01c(11)`；对照实验证明 D 盘 basetemp 会额外制造 49 例**环境假失败** | 32 例全部归 **WIP-APPLY-01**；本轮未重跑全量（遵守「不重复启动约两小时回归」） | WIP 收敛后，以 CI 真实 runner 为最终门禁重跑 |
| 12 | 安全 | `PASS` | 安全家族 10 文件 **134/134 PASS, EXIT=0**（`test_security*` 全家族，含租户隔离、IDOR、越权写、扫描规则）；审计守卫覆盖见第 2 项 | 限安全家族定向批次；全量回归未完成（第 11 项） | — |

### 13.3 汇总

| 状态 | 计数 | 项 |
|---|---|---|
| `PASS` | **2** | 前端（构建）、安全 |
| `FAIL` | **6** | 审计、制品、人工审批、API、浏览器、回归 |
| `BLOCKED` | **2** | 镜像、数据库 |
| `UNVERIFIED` | **2** | 迁移、AI |
| `NOT_APPLICABLE` | 0 | — |

### 13.4 结论：**当前不满足发布候选准入**

- **6 项 FAIL**，其中 **3 项（审计 / API / 人工审批）同源于一个他会话未提交的 APPLY WIP**，
  属「一处根因、三处表现」，**不是三个独立缺陷**；汇总时不得重复计数为三个修复工单。
- **1 项 FAIL 为真实产品缺陷**：制品（C3）——HEAD 配置下**所有租户、所有制品下载 409**，
  与 WIP 无关，且工作树的修复**尚未提交**。
- **2 项 BLOCKED 全部指向 Docker**；`2 项 UNVERIFIED` 一项缺 PG 环境、一项缺真实调用授权。
- **2 项 PASS 均为局部 PASS**（前端构建、安全家族），**不得表述为「前端可交付」或「安全验收通过」**。

### 13.5 若要求最短路径达到可发布（不作为承诺，仅列依赖顺序）

1. `WIP-APPLY-01` 由原作者收敛 → 第 2/5/7 项同时转绿（一次性解 3 项）。
2. 授权提交 C3 双根修复（代码 + overlay）并补 overlay 一致性测试 → 第 3 项转绿。
3. Docker 环境处置（先定 overlay 组合或改 `restart` 策略）→ 解第 8/9 项，并放行第 1 项 PG16 验收。
4. PG16 14 项验收通过 → 第 1 项转 PASS，`REPAIR-47A-38/39` 才可升 COMPLETED。
5. 隔离后端 + 独立 SQLite 跑关键路径 E2E → 第 10 项。
6. CI 真实 runner 全量回归 → 第 11 项；真实 provider 调用 → 第 4 项。

---

## 14. 下一轮明确执行目标（NEXT-*）

> 仅列**可执行且未被红线阻断**的目标；每项标注依赖与所需授权。
> `NEEDS_APPROVAL` 项在获得授权前不得实施（第八章红线）。

| ID | 目标 | 依赖 | 所需授权 | 判定完成的证据 |
|---|---|---|---|---|
| `NEXT-01` | 请 APPLY WIP 作者收敛 `mark_for_review(content_json)` 签名不匹配 + 恢复/改写 `apply` 端点与审计映射 | 他会话 | **他人动作**，本会话不代改 | 32 例转绿 + 审计家族 218/218 + OpenAPI 出现 apply 端点 |
| `NEXT-02` | 提交 C3 双根修复（`config.bid_data_root` + 两模块 `_root()` + `compose.release.yml` 双值）并补 overlay 一致性回归测试 | 授权 | **需要**（`C3-ARTIFACT-ROOT`=NEEDS_APPROVAL） | 新增测试覆盖 overlay 取值；下载端点 200 且 digest 校验通过 |
| `NEXT-03` | Docker 环境处置：确认启动前 overlay 组合（`compose.release.yml` 才有 `BID_AUTO_MIGRATE=0`）或改 `restart` 策略 | 用户决策 | **需要**（`DOCKER-DEV-ENV`=BLOCKED） | daemon 可用且 `local-prod` 库 revision **未变化** |
| `NEXT-04` | 执行 PG16 14 项验收（`D:/tmp_r47a3839_pg.py`，独立 schema，public 前后快照） | `NEXT-03` | 沿用既有授权范围 | 14/14 且 public 零污染 |
| `NEXT-05` | 统一版本与镜像口径：`VERSION` / 两个 compose / tag / digest 一条链 | `NEXT-03` | **需要**（C1/C2 涉部署配置） | `源码 commit → 镜像 digest → 实例 → DB revision` 可追溯 |
| `NEXT-06` | 隔离后端 + 独立 SQLite 跑关键路径 Playwright E2E | 无（不依赖 Docker） | 不需要（本地隔离） | spec 级通过并留存截图/视频 |
| `NEXT-07` | CI 真实 runner 全量回归，作为发布最终门禁 | `NEXT-01` | 推送需授权 | CI jobs 实际结论（**不以本地通过代替**） |

> **2026-12-21 更新**：`NEXT-02` **已完成**（代码/测试/overlay 修复提交为 `528c5ec`～`1c702b8`，HEAD `1c702b8`，见 §17）；其证据列中「下载端点 200 且 digest 校验通过」属部署侧验证，仍随 `NEXT-03` 待做。`NEXT-01`、`NEXT-03`～`NEXT-07` 状态不变。
>
> **2026-12-21 追加**：上述「下载端点 200 且 digest 校验通过」已在隔离候选容器上取得决定性证据（tenant 3 制品 200 + digest 一致，见 §18）；`NEXT-03`～`NEXT-07` 仍未做。

**本轮不再重试**：Docker 启动、PG16 验收、`D:/tmp_rel02_bt`（215 MB，HOLD 中）。

---

## 15. 附：C3 实施方案 v1（**待授权 · 未实施**）

> 依据第四章「先登记独立任务并提交实施方案等待授权」。本方案**不含代码改动**，仅为可评审文本。
> 引擎任务：`C3-ARTIFACT-ROOT`（`NEEDS_APPROVAL`）。

### 15.1 改动清单（工作树已有实现，需授权后提交）

| # | 文件 | 行 | 改动 | 状态 |
|---|---|---|---|---|
| 1 | `backend/config/__init__.py` | 140 | 新增 `bid_data_root: str = Field(default="/data", alias="BID_DATA_ROOT")` | 工作树已改 |
| 2 | `backend/template_library.py` | `_root()` | 由 `BID_ARTIFACT_ROOT` 改读 `BID_DATA_ROOT or "/data"` | 工作树已改 |
| 3 | `backend/import_intel_service.py` | `artifact_root()` | 同上 | 工作树已改 |
| 4 | `deploy/local-prod/compose.release.yml` | 12–13 | `BID_ARTIFACT_ROOT=/data/bid-artifacts` + 新增 `BID_DATA_ROOT=/data` | 工作树已改 |
| 5 | `deploy/local-prod/docker-compose.yml` | 47–52 | 同上（含解释注释） | 工作树已改 |

**HEAD 侧缺陷**：`compose.release.yml` 只有 `BID_ARTIFACT_ROOT: "/data"`，无 `BID_DATA_ROOT`
→ 制品读取路径与落盘路径错位 → 全量下载 409。

### 15.2 提交前必须补的测试（当前盲区）

新增 `backend/tests/test_deploy_overlay_artifact_root.py`，断言：

1. 解析 `deploy/local-prod/compose.release.yml` 与 `docker-compose.yml` 的 `environment`；
2. `BID_ARTIFACT_ROOT` **必须**以 `/bid-artifacts` 结尾；
3. `BID_DATA_ROOT` **必须**存在且 **≠** `BID_ARTIFACT_ROOT`；
4. `BID_DATA_ROOT` 下的 `templates/`、`imports/` 不与制品树同名冲突；
5. 反例校验：把 `BID_ARTIFACT_ROOT` 改回 `/data` 时，断言必须失败关闭（防回归）。

理由：现有 4 个制品测试（9 处引用）全部 `monkeypatch` 到 `tmp_path` 正确根，
**从不校验部署取值** —— 这正是「测试全绿、生产 409」的成因。

### 15.3 验收与回滚

| 阶段 | 动作 | 通过标准 |
|---|---|---|
| 静态 | 新增 overlay 测试 + 现有 4 个制品测试 | 全绿且反例失败关闭 |
| 单点 | 隔离环境启动 → 上传 1 个制品 → 下载 | HTTP 200 且 `sha256` 一致 |
| 回归 | `tests/test_artifact_download_tenant_access.py` 等 4 文件 | 全绿 |
| 回滚 | 仅回退 overlay 两行与 `config` 一字段 | 恢复原状，**落盘文件零迁移** |

**零迁移性质**：双根拆分**不改动任何既有文件位置**（历史文件本就在
`/data/bid-artifacts/tenant-N/…` 与 `/data/templates/…`），只修正读取侧取值。

### 15.4 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 仅改代码未改 overlay（或反之） | 一侧继续错位，409 复现 | 用 §15.2 测试强制两者同时成立 |
| 忽略 HEAD 仍为错误配置 | 按 HEAD 构建的镜像仍 409 | 提交后再构建，构建前不得宣称可发布 |
| 既有资产被误迁移 | 数据风险 | 明确「零迁移」，禁止任何 `mv`/`rsync` |

---

## 16. C3 修复实施记录（2026-12-13 · C3-ARTIFACT-ROOT-01）

> 完整实施报告：`docs/C3_ARTIFACT_ROOT_IMPLEMENTATION_REPORT.md`（含 10 项验收输出）。
> 本节只记对**发布准入矩阵**的影响与仍需守住的未验证项。

### 16.1 做了什么

| 层 | 改动 | 状态 |
|---|---|---|
| 部署 | `compose.release.yml` / `docker-compose.yml`：`BID_ARTIFACT_ROOT=/data/bid-artifacts` + `BID_DATA_ROOT=/data` | 已改（未提交） |
| 配置 | `config.Settings` 新增 `bid_data_root` 与 **`_validate_storage_roots` 不变量**（两值相等即拒绝启动） | 已改（未提交） |
| 解析 | `template_library._root()`、`import_intel_service.artifact_root()` 统一走 `get_settings()`（OS env > `.env` > 默认） | 已改（未提交） |
| 测试 | 新增 `backend/tests/test_artifact_root_resolution.py`（24 例，含真实 compose 加载与双向控制） | 新增（未提交） |

### 16.2 矩阵更新

| 维度 | 原状态 | 新状态 | 理由 |
|---|---|---|---|
| 制品 | `FAIL` | **`UNVERIFIED`** | 缺陷已从代码/配置层消除（24 例 PASS、32/32 历史制品可读），但**容器内真实 200 未验**（Docker 不可用）。按口径「不能把 UNVERIFIED 升级为 PASS」，此处只前进一格。 |

矩阵计数：PASS **2** / FAIL **5**（审计、人工审批、API、浏览器、回归）/ BLOCKED **2**（镜像、数据库）/
UNVERIFIED **3**（迁移、AI、制品）/ NOT_APPLICABLE 0。

### 16.3 仍然禁止的动作

- 不得因离线测试全绿而宣称「C3 已解决、可发布」——容器内 409 是否真正消失，必须等 Docker 恢复后验证。
- 不得启动 Docker Desktop / WSL 以「顺手验证」：`restart: unless-stopped` + `BID_AUTO_MIGRATE=1` 会在
  daemon 恢复瞬间自动 `alembic upgrade head`，触碰 local-prod 只读红线。
- 不得在未设置 `BID_DATA_ROOT` 的旧环境直接升级：新不变量会让其**启动即失败**（这是预期行为，
  部署前须同步更新 env）。

### 16.4 待授权事项

代码与配置改动**未提交**（staged 0 / stash 0 / HEAD 未变）。提交、构建镜像、部署验证
均需下一阶段授权；`C3-ARTIFACT-ROOT` 任务状态为 `VERIFYING`（离线 PASS，部署待验）。

> **状态更新（2026-12-21）**：上述「未提交」表述已被取代——§16.1 表中「已改（未提交）」/「新增（未提交）」对应改动已提交为 `528c5ec`、`b973e1a`、`b4844b3`、`a5e6294`、`1c702b8`（HEAD `1c702b8`），详见 §17。`C3-ARTIFACT-ROOT` 仍为 `VERIFYING`（离线 PASS / 部署待验）；§16.2 矩阵与 §16.3 禁令不变。

---

## 17. C3 后续交付记录（2026-12-21 · HEAD `1c702b8`）

> 承接 §16 与 `docs/C3_ARTIFACT_ROOT_IMPLEMENTATION_REPORT.md` §11。`C3-ARTIFACT-ROOT-05-DIFF-REVIEW-02`
> 独立复审判定 `PASS` 后，经用户授权（「方案决策者 + 执行者」及「按 P0-a 到 P0-c 顺序执行」）提交。
> 本节只记录已提交事实与口径变化；**不改变 §16.2 的矩阵结论**。

### 17.1 提交链（`f41e77c` 之后，`master`）

| 提交 | 标题 | 内容 |
|---|---|---|
| `528c5ec` | `fix(storage): separate artifact root from business data root (C3)` | 6 文件 +503/−4：`config` 双根 + `_validate_storage_roots` 不变量、`template_library`/`import_intel_service` 走 `get_settings()`、`artifact_store`、测试 26 例、`compose.release.yml` / `docker-compose.yml` 双根取值 |
| `b973e1a` | `fix(storage): make LocalArtifactStore construction side-effect free` | 修复复审观察项 O2：构造器不再 `mkdir`，目录只在 `put_once()` 写入时创建；+5 例（31） |
| `b4844b3` | `docs(storage): sync C3 docstrings and test comments to BID_DATA_ROOT` | 修复 O3：两模块 docstring 与测试注释与实现一致（+5/−5） |
| `a5e6294` | `fix(platform-info): report storage roots from Settings instead of raw env` | 修复 O1：`/api/platform/info` 的 `artifact_root`/`data_root` 改走 `get_settings()`；+1 例（32） |
| `1c702b8` | `feat(ops): add read-only legacy business data layout checker (R1)` | R1：`scripts/ops/check_c3_business_data_layout.py` + `docs/C3_BUSINESS_DATA_COMPAT_RUNBOOK.md` + 2 例（34） |

最终 HEAD = `1c702b8`；staged 0。本会话**未 push、未构建镜像、未启动 Docker/WSL、未触碰 local-prod / 迁移 / NAS**；其余会话 WIP（含 `template_library`、`import_intel_service`、`platform_info` 工作树未提交改动）未被纳入提交。

### 17.2 验证证据（均为离线证据）

- `backend/tests/test_artifact_root_resolution.py`：**34 passed**（worktree、`G:/` 盘 cwd、`git archive HEAD` 隔离快照三种方式一致；G 盘运行后确认未产生 `G:\data`）。
- 核心回归（`b973e1a` 时点，9 个文件）：**155 passed**；配置三项 48 passed。
- 证据目录：`C:/Users/louka/c3_review_02/`（DIFF-REVIEW-02 复审）、`C:/Users/louka/c3_follow06/`（后续 5 提交），均附 `SHA256SUMS`。

### 17.3 矩阵与未验证项（无变化）

- 制品维度：仍为 **`UNVERIFIED`**——容器内真实下载 200 未验证（Docker 不可用，U1）。矩阵计数（PASS 2 / FAIL 5 / BLOCKED 2 / UNVERIFIED 3）不变。
- §16.3 三条禁令继续有效：不得据离线全绿宣称可发布；不得擅自启动 Docker Desktop/WSL；不得在未同步 `BID_DATA_ROOT` 的旧环境直接升级。
- R1：已提供只读核对脚本（退出码 0/2/2/1）与 runbook；**实际生产卷核对仍待运维在授权下执行**，仓库代码不做任何迁移。
- 遗留：`WIP-APPLY-01`（他会话 WIP，`routers/ai.py` apply 端点 / 审计映射，本会话不代改）；`NEXT-03`～`NEXT-07`（Docker 处置、PG16 14 项、版本/镜像口径、浏览器 E2E、CI 真实 runner）均需单独授权。

> **2026-12-21 追加**：上条「制品维度仍 `UNVERIFIED`」已被 §18 取代（隔离候选容器真实 200）；矩阵其他维度、§16.3 禁令、R1 运维核对与遗留项不变。

> 注：本节所写 `HEAD`=`1c702b8` 均指 C3 代码提交链顶端；同步本节的文档提交位于其之上（仅改 `docs/`，不改代码树）。

---

## 20. 矩阵维度重判（2026-12-22 · 镜像 `BLOCKED`→`FAIL`，数据库 `BLOCKED`→`PASS`）

> 用户指令（2026-12-22）：「D 和 D 的决策你按最稳妥的来，先定」——指 §19.3 遗留的两项维度改判（镜像 / 数据库）。
> 判定按 §13.1 口径：`PASS` 需可复现命令 + 真实计数 + 覆盖面一致；`FAIL` 以实测缺陷为准；两项原 `BLOCKED`
> 的唯一前提「Docker daemon 不可用」已解除，故按实测事实重判，不再保留 `BLOCKED`。

### 20.1 判定

| 维度 | 原状态 | 新状态 | 依据（本轮实测） | 限定 / 未做 |
|---|---|---|---|---|
| 8 镜像 | `BLOCKED` | **`FAIL`** | Docker 可用；已隔离干净构建 HEAD 镜像 `bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f…`（§19）；但**版本 / tag 口径实测不一致**：`VERSION`=1.4.0，release overlay `BID_BUILD_VERSION=1.6.3-tenantfix`，运行镜像 `bid-platform:local-prod`=`90a23129ce51…`（2026-12-02 构建），NAS 用 `BID_IMAGE` 变量（C1/C2 未收敛）；镜像仅本地未 push，无 registry digest | 仅证明「可从 HEAD 构建」；不等于版本定版 / 推送 / 部署替换 |
| 9 数据库 | `BLOCKED` | **`PASS`**（限定） | 只读采集（`psql -A -t`，未写入）：`alembic_version=144025`、`public` 表 **159**、`bid_artifacts=4`、`users=4`、`session_tokens=0`、`governance_events=171`，与 §1/§2 历史记录一致 | **仅限只读部署快照**；不含迁移幂等 / PG16 行为（第 1 项迁移仍 `UNVERIFIED`）、不含数据修复 |

### 20.2 汇总（2026-12-22）

| 状态 | 计数 | 项 |
|---|---|---|
| `PASS` | **4** | 前端（构建）、安全、制品（干净全量镜像隔离复验）、数据库（只读快照） |
| `FAIL` | **6** | 审计、人工审批、API、镜像（C1/C2）、浏览器、回归 |
| `BLOCKED` | **0** | — |
| `UNVERIFIED` | **2** | 迁移、AI |

**结论不变**：`RELEASE-READINESS-02` 仍为「当前不满足发布候选准入」。审计 / 人工审批 / API 仍同源于 `WIP-APPLY-01`；
镜像 `FAIL` 的 C1/C2 属部署配置与版本口径，需授权处理（`NEXT-05`）；§16.3 禁令不变。

---

## 19. P0-e 干净全量镜像重建与复验（2026-12-21 · 制品 PASS 依据升级）

> 承接 §18.2/§18.6：§18 的候选镜像是「覆盖式 overlay」（`FROM bid-platform:local-prod` + `COPY backend/ /app/`），
> 原因 `deb.debian.org` 502 阻断全量重建。本轮重试全量构建成功，并在第二套隔离栈复验同一组下载。

### 19.1 构建

| 尝试 | 命令 | 结果 |
|---|---|---|
| 1 | `docker build -f src/Dockerfile`（源码 = `git archive HEAD 5d6c787`） | `BUILD_EXIT=1`：apt 阶段 `deb.debian.org` `trixie/main Packages` 连接失败 / 404 |
| 2 | 同上重试 | `BUILD_EXIT=1`：同一位置失败 |
| 3 | `docker build -f Dockerfile.clean-mirror src/` | **`BUILD_EXIT=0`**（20m21s） |

- `Dockerfile.clean-mirror` 与仓库 `Dockerfile` 唯一差别：apt 阶段用 `sed` 将 `deb.debian.org` 替换为 `mirrors.tuna.tsinghua.edu.cn`
  （仅下载源；仓库 `Dockerfile` 未改；该文件存于 `C:/Users/louka/c3_follow08/`）。
- 干净镜像：`bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f6edc9494340e64c50b7735904157f9a16b93b1e4f4f019c2aece`
  （created `2026-12-21T15:18:19Z`，548,006,623 B）；前端 `dist` 由构建内 node 阶段产出（`/frontend/dist/index.html` 存在），
  后端依赖按 `requirements.lock` 安装。
- 镜像内 5 个关键后端文件与 `git show HEAD` LF 归一后逐字节一致；`_validate_storage_roots=True`、构造器无 `mkdir`、
  默认 `artifact_root=/app/data/bid-artifacts`、`data_root=/data`。
- **局限**：apt 源被替换（仅下载源不同）；镜像仅本地构建、未 push，无 registry digest（使用本地 image ID）；
  前端阶段命中同一源码上下文前两次构建的缓存层（该缓存本身由 HEAD 源码的 `npm ci` + `vite build` 生成）。

### 19.2 第二套隔离栈复验（端口 `127.0.0.1:18083`）

- 资源：`c3iso2-net`、`c3iso2-pg`（postgres:16；`pg_dump` 1,233,690 B 恢复 rc=0，计数与 local-prod 一致
  `artifacts=4 sessions=0 users=4 governance_events=171 alembic=144025`）、`c3iso2-appdata`（local-prod appdata 只读复制 2.2 MB）、
  `c3iso2-api`（`bfea024b5e09…`，4s 内 `/api/ready` 200 / healthy）；env 由 local-prod 容器 env 派生（仅替换隔离库口令、强制 `BID_AUTO_MIGRATE=0`）。
- 结果：tenant 3 的 id=2/3/4 **200**（37502 / 37066 / 37066 B，sha `4c062734…` / `6be4762a…` / `6334b400…` 与 DB、`X-Artifact-SHA256` 一致）；
  id=1（tenant 2）**403**（既有数据绑定问题，容器内 `read_verified` 直读 36770 B 成功）；不带租户 **403**（HEAD 契约）；99999 → **404**；
  `/api/platform/info` + `X-Tenant-ID: 3` → **200** 回显 `/data/bid-artifacts` 与 `/data`；双根相等反例 fail closed（exit 1）；
  日志 12 个 HTTP 请求（含 3 个健康检查）/ `ERROR_OR_WARNING=0`。
- `local-prod` 零改动：api 容器 STARTED `12:05:35Z`、restarts=0、DB `governance_events=171`、卷内 4 个制品大小 / mtime / sha 全部未变。
- 复验后已删除全部 `c3iso2-*` 容器 / 网络 / 卷与临时敏感文件。

### 19.3 口径影响

- 制品维度 `PASS` 依据升级为**干净全量重建镜像（HEAD `5d6c787`）**，§18.5 的「覆盖式候选、非干净全量重建」限定解除；
  tenant 2 数据绑定、`local-prod` 仍运行 2026-12-02 旧镜像两条限定不变。矩阵计数不变（PASS 3 / FAIL 5 / BLOCKED 2 / UNVERIFIED 2）。
- 供用户决策（本轮不改判）：「Docker daemon 不可用」已解除——已只读采集 `alembic_version=144025` 与业务表计数（第 9 项「数据库」解除条件），
  也能在隔离环境构建并取得 image ID（第 8 项「镜像」）；但 C1/C2（`VERSION`=1.4.0 vs 应用 1.6.3、两套 tag）未统一，镜像维度仍不能 PASS。
  是否改判「镜像」= `FAIL`、「数据库」= `PASS` 待用户确认（2026-12-22 已决定并落地：见 §20）。
- 证据：`C:/Users/louka/c3_follow08/`（`P0E_CLEAN_BUILD_REPORT.md`、`p0d_clean_result.json`、`iso/*`、`SHA256SUMS` 21/21 OK）。

---

## 18. P0-d 部署侧验证记录（2026-12-21 · 隔离候选容器 · 制品维度 PASS）

> 承接 §17.3「容器内真实下载 200 未验证（Docker 不可用，U1）」。本轮在用户授权下（「继续 P0-d，先做容器内真实 200 的验证」→
> 「继续，按你说的方案起隔离栈重跑验证」）分两步完成。本节记录**部署侧实测结果与矩阵口径变化**；仓库代码树未改动。

### 18.1 两步验证

| 步骤 | 对象 | 结果 | 能否作为 HEAD 结论 |
|---|---|---|---|
| 1 | 运行中的 `local-prod` 栈（web `127.0.0.1:18080` → `bid-platform-local-prod-api-1`） | 4/4 历史制品（含 tenant 2 的 id=1）HTTP **200**；sha256 / 字节数 / `X-Artifact-SHA256` 与 DB 一致；窗口内无 ERROR/WARNING；卷内文件 mtime 与 sha 未变；DB 仅新增 `auth.login` / `auth.logout` 两条审计 | **不能**：运行镜像 `90a23129…` 构建于 **2026-12-02**（早于 C3 提交链），容器内无 `_validate_storage_roots`、`template_library._root()` 仍读 env、构造器仍含 `mkdir`。只证明「环境 + 卷布局不再 409」 |
| 2 | **隔离栈**：候选镜像（`git archive HEAD 53960df` 后端覆盖）+ 独立网络/卷 + `pg_dump` 恢复的 PG16 副本 + 独立端口 `127.0.0.1:18082` | tenant 3 的 3/3 制品（id=2/3/4）**200** 且 sha 一致；`/api/platform/info` 200 回显双根；双根相等反例 fail closed（exit 1）；日志 0 ERROR/WARNING；**local-prod 零改动** | **能**（限定见 18.4 / 18.5） |

### 18.2 隔离栈与候选镜像

- 候选镜像：`bid-platform:c3-candidate-1c702b8` = `sha256:3df2cf2b45e46e2c8ab52bb366463d33b42b5dab11a05ea30b8b8c153cb2a16e`
  （`FROM bid-platform:local-prod` + `COPY backend/ /app/`，created `2026-12-21T14:20:35Z`）。
- **全量构建失败 ×2**：`Dockerfile` 在 `apt-get install postgresql-client-16` 阶段因 `deb.debian.org` 返回 **502 Bad Gateway** 退出 100
  （`image_build.log` / `image_build2.log`）；故采用派生覆盖式候选，**前端 dist 与 pip 依赖继承 2026-12-02 基线镜像**——不是干净全量重建。
- 容器内 5 个关键后端文件（`artifact_store.py`、`config/__init__.py`、`template_library.py`、`import_intel_service.py`、`routers/platform_info.py`）
  与 `git show HEAD:backend/…` 经 LF 归一后**逐字节一致**（`iso/code_equivalence.txt`）。
- 隔离资源：`c3-iso-api`（`f69e0e32…`，4s 内 `/api/ready` 200 / healthy）、`c3-iso-pg`（postgres:16）、`c3-iso-net`、`c3-iso-appdata`
  （local-prod appdata 卷只读复制）、`c3-iso-pgdata`；`pg_dump --no-owner --no-privileges`（1,233,690 B）恢复后计数与 local-prod 一致
  （`artifacts=4 sessions=0 users=4 governance_events=171 alembic=144025`）；`BID_AUTO_MIGRATE=0`、`BID_RELEASE_MODE=1`、双根 env 与 release overlay 一致。
- 验证后已删除全部 `c3-iso-*` 容器/网络/卷与含生产数据的临时文件；候选镜像保留供复核。

### 18.3 隔离栈真实 HTTP 结果（`p0d_iso_result.json`）

| 请求 | 结果 |
|---|---|
| `POST /api/auth/login`（admin） | 200，token 64 字符 |
| `GET /api/bid-artifacts/2/download?tenant_id=3` | **200**，37502 B，sha256 `4c062734…`，与 DB / `X-Artifact-SHA256` 一致 |
| `GET /api/bid-artifacts/3/download?tenant_id=3` | **200**，37066 B，sha256 `6be4762a…`，一致 |
| `GET /api/bid-artifacts/4/download?tenant_id=3` | **200**，37066 B，sha256 `6334b400…`，一致 |
| `GET /api/bid-artifacts/1/download?tenant_id=2` | **403** `缺少 bid_assembly.read 权限或未绑定身份主体`（数据绑定问题，见 18.4；`read_verified(2, …)` 直读 36770 B，sha `411b7eaa…` 一致） |
| `GET /api/bid-artifacts/2/download`（不带租户） | **403** `缺少唯一有效的租户成员关系，请指定已授权租户`（HEAD 契约对照） |
| `GET /api/bid-artifacts/99999/download?tenant_id=3` | **404** |
| `GET /api/platform/info` + `X-Tenant-ID: 3` | **200**，`artifact_root="/data/bid-artifacts"`、`data_root="/data"`（O1 修复在容器内生效） |
| `POST /api/auth/logout` | 200 |
| 镜像内 `config.get_settings()`（`BID_ARTIFACT_ROOT=/data`、`BID_DATA_ROOT=/data`） | `ValidationError` fail closed，退出码 1 |
| 隔离容器日志 | 37 个 HTTP 请求（含 8 个健康检查），`ERROR_OR_WARNING=0`，无 Traceback / 5xx |

### 18.4 两条既有事实（均非 C3 缺陷，部署前须处理）

1. **HEAD 下载端点契约**：HEAD `_actor()` 要求多租户用户显式指定 `tenant_id`（或 `X-Tenant-ID`），否则 403；把租户锚定到
   资源上的 `TENANT_ARTIFACT_ACCESS_FIX_01` 属他会话**未提交 WIP**、不在 HEAD。§18.3 的 200 均按 HEAD 契约携带 `tenant_id` 取得。
2. **tenant 1/2 身份未绑定**：local-prod DB 中 admin 在 `legacy_user_memberships` 对 tenant 1、2 的 `tenant_user_id IS NULL`，
   HEAD `_actor` 无 legacy 回退 → 这两个租户的制品在 HEAD 代码下 HTTP 403（id=1 即此例；文件本身完整可读）。
   属数据/绑定问题，需在授权范围内补齐绑定，或待上述 WIP 收敛提交。

### 18.5 矩阵更新

| 维度 | 原状态 | 新状态 | 依据 / 限定 |
|---|---|---|---|
| 制品 | `UNVERIFIED`（§16.2） | **`PASS`** | 隔离候选容器（HEAD 后端覆盖 + 双根 env + 真实数据副本）下 tenant 3 全部制品真实 200 且 digest 校验一致；O1 诊断回显双根；反例 fail closed；日志 0 错误。**限定**：候选为覆盖式构建（非干净全量重建）；tenant 2 制品 HTTP 403 属数据未绑定；`local-prod` 运行镜像仍为 2026-12-02 旧镜像，部署替换未做。干净重建与版本/digest 口径归「镜像」维度（仍 `BLOCKED`） |

矩阵计数：PASS **3**（前端构建、安全、制品）/ FAIL **5**（审计、人工审批、API、浏览器、回归）/ BLOCKED **2**（镜像、数据库）/
UNVERIFIED **2**（迁移、AI）/ NOT_APPLICABLE 0。

**不因本节改变的口径**：§16.3 三条禁令继续有效（不得据离线/隔离验证宣称可发布；不得擅自启动 Docker Desktop/WSL；不得在未同步
`BID_DATA_ROOT` 的旧环境直接升级，否则启动即 fail closed）；镜像/数据库仍 `BLOCKED`，迁移/AI 仍 `UNVERIFIED`，
`RELEASE-READINESS-02` 结论仍为「当前不满足发布候选准入」。

### 18.6 遗留（本会话未做，均需单独授权）

- 干净全量镜像重建（`deb.debian.org` 502 阻断）与 `VERSION`/tag/digest 口径统一（`NEXT-05`）；运行中 `local-prod` 仍是旧镜像，C3 尚未进入任何运行容器。
- 候选镜像保留后如需删除：`docker rmi bid-platform:c3-candidate-1c702b8`；隔离栈重建方法见 `C:/Users/louka/c3_follow07/P0D_STEP2_REPORT.md`。
- R1 生产卷只读核对（运维）；PG16 14 项（`NEXT-04`）；浏览器 E2E（`NEXT-06`）；CI 真实 runner（`NEXT-07`）；`WIP-APPLY-01`（他会话）。
- 证据：`C:/Users/louka/c3_follow07/`（`P0D_STEP1_REPORT.md`、`P0D_STEP2_REPORT.md`、`p0d_result.json`、`p0d_iso_result.json`、`iso/*`、`SHA256SUMS` 23/23 OK）。

---

## 21. NEXT-05 版本 / 镜像口径统一（2026-12-23 · 构建侧落地，镜像仍 `FAIL`）

> 承接 §20.1 镜像维度 `FAIL` 的 C1/C2 与用户「继续下一步」。详细证据见
> `C:/Users/louka/c3_follow09/next05/NEXT05_PROVENANCE_REPORT.md`。

### 21.1 口径决定（单一来源分层）

| 层 | 唯一来源 | 当前值 | 约束 |
|---|---|---|---|
| 产品基线版本 | `VERSION`（+ `frontend/package.json`、`backend/main.py`、`CHANGELOG.md`） | `1.4.0` | 已封印 v1.4.0 契约（`scripts/verify_release.py`、`test_release_contract.py` 锁定）；**不得用于判定部署版本** |
| 部署候选版本 | `BID_BUILD_VERSION` | `1.6.3-tenantfix`（工作树 overlay / NAS 模板） | 运行时单一版本来源；HEAD overlay 仍 `1.6.3`（他会话部署 WIP，未代改） |
| 镜像源码身份 | OCI label `org.opencontainers.image.revision` | 构建源 commit 全 40 位（本次 `1a33621a3481…`） | 必须是实际构建源 commit，不再沿用基线 `6cd2756` 作为新镜像身份 |
| 镜像版本 / 时间 | OCI `...version` / `...created` | `1.6.3-tenantfix` / RFC3339 | `--build-arg` 注入；默认 `unknown`，裸 `docker build` 可用 |
| 实例版本 | 容器 env `BID_BUILD_VERSION` + `BID_BUILD_COMMIT` | 与镜像标签同值 | 镜像内无 `/app/VERSION`；`platform_info` 回落 env，env 缺失报 `unknown` 而非假报 `1.4.0` |
| 数据库版本 | `alembic_version.version_num` | `144025` | 只读采集 |
| 镜像 tag | canonical：`bid-platform:rel-<BID_BUILD_VERSION>-<short7>` | `bid-platform:rel-1.6.3-tenantfix-1a33621` | 环境别名（`bid-platform:local-prod` / NAS `BID_IMAGE`）只是指针，部署时必须指向同一 image ID |

### 21.2 代码与测试（提交 `1a33621`）

- `Dockerfile`：`ARG BID_BUILD_VERSION/BID_BUILD_COMMIT/BID_BUILD_CREATED` + 4 条 OCI labels（title / version / revision / created）。
- `.github/workflows/docker-build.yml`：`build-args: BID_BUILD_VERSION=ci, BID_BUILD_COMMIT=${{ github.sha }}`。
- `backend/tests/test_image_provenance_contract.py`：新增 4 例（labels/args；镜像不拷 `VERSION`；overlay 版本对格式；CI build-args）。
- 定向测试（`-W error` + CI 三条 ignore）：`test_image_provenance_contract.py` + `test_release_contract.py` = **14 passed**，退出码 0。

### 21.3 构建与实测证据

- 源码 `git archive HEAD 1a33621`；构建用 `Dockerfile.clean-mirror`（仅 apt 源临时替换为 TUNA，仓库 `Dockerfile` 未改）；
  build-args `BID_BUILD_VERSION=1.6.3-tenantfix` / `BID_BUILD_COMMIT=1a33621a34814d23a6600a61bfde9ae7013a9023` / `BID_BUILD_CREATED=2026-12-22T14:32:26Z`。
- 镜像 `bid-platform:rel-1.6.3-tenantfix-1a33621` = `sha256:23d9976bea32df5f9c2dbdbd3d4109cdb0084ce00e0e70b4014fe77a1745fe97`
  （created `2026-12-22T14:32:49Z`，548,023,125 B）；labels 实测与 build-args 一致。
- 镜像内 5 个关键后端文件 + 新测试文件与 `git show 1a33621` LF 归一后 **7/7 逐字节一致**。
- 容器内 `/app/VERSION`、`/VERSION` 均不存在；带 env 探测 `_version()=1.6.3-tenantfix`、`_commit()=1a33621a3481`；
  无 env 时 `unknown` / `unknown`。追溯链：`commit 1a33621 → image 23d9976b… → env → platform_info → alembic 144025`。
- `local-prod` 只读核对（2026-12-23T01:34Z）：api healthy、image 仍 `90a23129ce51…`、restarts=0；DB
  `alembic=144025 / artifacts=4 / users=4 / governance_events=171`。注：容器 `StartedAt=2026-12-22T12:58:06Z`
  （宿主机/Docker 重启拉起，`Created` 仍 2026-12-02，非本会话操作）。

### 21.4 矩阵与遗留

- 矩阵计数**不变**：PASS 4 / FAIL 6 / BLOCKED 0 / UNVERIFIED 2；镜像维度仍 `FAIL`，根因收敛为部署侧未完成：
  运行中 `local-prod` 仍为 2026-12-02 旧镜像、候选镜像未 push 无 registry digest、overlay `BID_BUILD_COMMIT` 仍为基线 `6cd2756`。
- 待授权：推送镜像并记录 digest；部署替换（须先把 overlay 的 `BID_BUILD_VERSION` / `BID_BUILD_COMMIT` 更新为本次实际版本与构建 commit，
  且 alias 指向同一 image ID）；NEXT-04 / NEXT-06 / NEXT-07 不变。
- 未触碰他会话部署 WIP（`deploy/` 未代改）；未 push、未部署、未重启、未触碰业务库与卷。
- 证据：`C:/Users/louka/c3_follow09/next05/`（`NEXT05_PROVENANCE_REPORT.md`、`image_build.log`、`build_meta.txt`、
  `Dockerfile.clean-mirror`、`iso/*`、`SHA256SUMS`）。

---

## 22. NEXT-04 PG16 14 项验收（2026-12-23 · 迁移维度 `UNVERIFIED`→`PASS`）

> 承接 §14 `NEXT-04` / §13.5 第 4 步：Docker 阻塞解除后补做 `REPAIR-47A-38/39`（144030/144031）的 PG16 证据。
> 报告：`C:/Users/louka/c3_follow10/next04/NEXT04_PG16_ACCEPTANCE_REPORT.md`。

### 22.1 环境

- 隔离容器 `r47a3839-pg`（`postgres:16`，PostgreSQL **16.15**，`127.0.0.1:55447`）；新建库 `bid_r47test`，
  `public` 为 `local-prod` 只读 `pg_dump`（1,233,690 B）恢复副本（**159 表 / 144025**；
  `users=4 / governance_events=171 / bid_cases=0 / failure_cases=0 / ai_jobs=3 / tenders=5 / bid_artifacts=4`）。
- 独立 schema `r47a3839_pg`：`alembic upgrade 144029`（`search_path` 隔离）全链成功（156.3s，162 表）；
  144030/144031 的全部 upgrade/downgrade 仅作用于该 schema。
- 被测对象为工作树候选迁移集（`144027`～`144034` 仍未跟踪，未 commit/push）。

### 22.2 14 项结果（**14/14 PASS**，`PG14_EXIT=0`）

| # | 项 | 结果 |
|---|---|---|
| 1 | 144029 基线（独立 schema） | PASS：162 表；144030/144031 对象不存在 |
| 2 | 144030 首次 upgrade | PASS：6 列 + 2 唯一约束（列正确） |
| 3 | 144030 重复 upgrade ×2 | PASS：幂等 |
| 4 | 144030 缺约束补齐 | PASS：约束重建、列保留 |
| 5 | 144030 约束列不匹配 | PASS：RuntimeError 失败关闭，不自动重建 |
| 6 | 144031 首次 upgrade + 回填 | PASS：4 列 + 非唯一索引；回填正确、不猜归属 |
| 7 | 144031 重复 upgrade ×2 | PASS：幂等、已有值不被覆盖 |
| 8 | 144031 缺索引补齐 | PASS：索引重建、列与数据保留 |
| 9 | 144031 索引列不匹配 | PASS：RuntimeError 失败关闭 |
| 10 | 144031 唯一索引不匹配 | PASS：RuntimeError 失败关闭 |
| 11 | 144031 重复 downgrade ×2 | PASS：幂等；索引 + 4 列删除 |
| 12 | 144031 downgrade 错误索引 | PASS：失败关闭且列未删（数据保护） |
| 13 | 144030 重复 / 部分降级 | PASS：幂等；部分状态可正常降级 |
| 14 | 144030 downgrade 错误约束 | PASS：失败关闭且列/约束未删 |

`public` 零污染：表 **159→159**、表名→OID 一致、`alembic_version` **144025→144025**、7 张关键表计数前后相同。

### 22.3 只读与清理

- `local-prod`（2026-12-23T02:19Z）：api `running/healthy`、image `90a23129ce51…`、restarts=0、`StartedAt` 未变；DB 计数未变。
- 已删除 `r47a3839-pg` 容器与本地/容器内转储；容器列表确认无残留；未触碰 local-prod 容器、卷、业务库。

### 22.4 口径

- 迁移维度 `UNVERIFIED` → **`PASS`**（SQLite 22/22 + 47A-38/39 SQLite 20/20 + 本轮 PG16 14/14）。
  限定：验证对象为本地恢复副本 + 独立 schema 的候选迁移集，非 local-prod 真实迁移；不含 `144032`～`144034` 的 PG16 专项。
- 矩阵计数：**PASS 5**（前端、安全、制品、数据库、迁移）/ **FAIL 6**（审计、人工审批、API、镜像、浏览器、回归）/
  **BLOCKED 0** / **UNVERIFIED 1**（AI）。发布判定仍「当前不满足发布候选准入」。
- `REPAIR-47A-38`、`REPAIR-47A-39`：`VERIFYING` → **`COMPLETED`**（引擎状态已更新，evidence 记 14/14）。
- 未跑全量 pytest / 未触发真实 CI（`NEXT-07` 需推送授权）；未 commit 迁移文件。

---

## 23. NEXT-06 浏览器 E2E（2026-12-23 · 浏览器维度 `FAIL`→`PASS`，关键路径限定）

> 承接 §14 `NEXT-06` / §13.2 第 10 项解除条件「隔离后端 + 独立 SQLite 跑关键路径 E2E」。
> 报告：`C:/Users/louka/c3_follow11/e2e/NEXT06_BROWSER_E2E_REPORT.md`。

### 23.1 环境与隔离

- 被测代码：`git archive HEAD 83e7e66` 干净导出（不含 364 项未提交 WIP）；`frontend` 在导出目录 `npm run build`
  （Vite 8.3.0，EXIT=0，2.24s；`index-*.js` 838,510 B / `index-*.css` 78,496 B）。
- 运行器：Node v22.23.4、`@playwright/test` 1.63.0、Chromium（本机缓存）；Python 3.13 托管环境；
  `node_modules` 联接共享仓库（`package.json`/`package-lock.json` 无 WIP）。
- 后端隔离：每 spec 独立 uvicorn（OS 分配端口 + 独立临时 SQLite + 真实 Alembic + dev 种子），
  `E2E_BACKEND_START_CONCURRENCY=4`；不注入真实 AI 密钥（simulated）；测试后销毁。
- 执行参数：`E2E_WORKERS=1 E2E_TRACE=on E2E_VIDEO=on E2E_RETRIES=0`（Windows 本地稳定；CI 为 workers=2）；retries=0。
- 仓库与 local-prod：未修改仓库任何文件（`staged=0`、`porcelain=364` 不变）；未触碰 local-prod（running/healthy、restarts=0）。

### 23.2 结果

- 12 个关键路径 spec / **40 用例 → 40 passed（4.3m）**，`E2E_KEY_RC=0`，0 failed / 0 skipped / 0 flaky。
- 覆盖：auth(5)、rbac(2)、projects(3)、tenders(7)、closedloop(6)、results-closed-loop(4)、retrospective(4)、
  delivery-package(1)、phase36-bid-assembly(1)、clarification-letter(2)、governance(4)、phase35-selection(1)。
- 预跑：auth + projects = 8 passed（1.2m，`TRIAL_RC=0`）。
- 证据留存：`head/artifacts/test-results-key/` 下 40 `.webm` + 40 `.png` + 80 `.trace`（含 80 `.network`、4275 帧 jpeg，
  4968 文件 / 196 MB）；`artifacts_manifest.tsv` 列 160 条路径与字节数。

### 23.3 口径

- 浏览器维度：`FAIL` → **`PASS`（关键路径限定）**。限定：非全量 38 spec / 98 例；Windows 本地 workers=1；
  全量以 CI `browser-e2e` 真实 runner 为最终门禁（`NEXT-07`）。
- 矩阵计数：**PASS 6**（前端、安全、制品、数据库、迁移、浏览器）/ **FAIL 5**（审计、人工审批、API、镜像、回归）/
  **BLOCKED 0** / **UNVERIFIED 1**（AI）；发布判定仍「当前不满足发布候选准入」。
- 未跑全量浏览器套件、未触发 CI（未 push）。

---

## 24. 真实 CI 首跑与 biddoc 示例解析修复（2026-12-23 · 冻结候选 `a0a0d8f`）

> 用户指令：「先 push 到 origin/master，触发真实 CI」。证据：`C:/Users/louka/c3_follow12/ci/PUSH_CI_REPORT.md`。

### 24.1 推送与首轮 CI

- push `dada661..0ef6d8c`（16 提交）→ remote master `0ef6d8c`；git 代理改用本机 `127.0.0.1:7897`（仓库配置的 `:7892` 无监听）。
- Run `51260581237`（push `0ef6d8c`，FULL gate）：`classify`/`docs-gate`/`frontend-test`/`test-postgres` success，
  `docker-build` `51260581183`、`security-scan` `51260581217` success；
  **`browser-e2e` failure**：`biddoc-score-closed-loop.spec.ts:48` 步骤 1（`1 failed / 3 did not run / 99 passed / 4.4m`）。
- 根因：`42e3d31` 把无大模型回退改为 `_unparsed_analysis`，仅 `raw_text == SAMPLE_DOC` 才 `_simulate_analysis`；
  但前端「使用示例一键解析」只提交 `filename`（无 file/text），后端 `raw_text=""` → 落入 unparsed（引擎 `none`、项目空、0 评分项）。
  本地干净 HEAD 导出单 spec **确定性复现**（非 flake）。

### 24.2 修复（提交 `a0a0d8f`）

- `backend/routers/biddoc.py`：新增 `is_sample_request`——仅「无 file 且无 text」的裸 `filename` 请求装载 `SAMPLE_DOC`
  并跳过 LLM（示例保持确定性 simulated）；回退分支 `is_sample_request or raw_text == SAMPLE_DOC` → `_simulate_analysis`；
  真实上传（含空文件）/粘贴仍走 `_unparsed_analysis`（42e3d31「绝不返回虚构项目」语义不变）。
- `backend/tests/test_biddoc_example_parse.py`（新增 3 例）：示例请求 → simulated 9 项/100 分且不调 LLM；
  真实文本无 Provider → `none` 且项目为空；上传空文件 → `none` 且不返回演示数据。
- 本地验证：定向 pytest（CI 同款 `-W error`）**12 passed（8.29s）**；隔离 E2E `biddoc-score-closed-loop.spec.ts` **4/4 passed（52.6s）**。

### 24.3 FULL gate 真实 CI（run `51265745033`，headSha `a0a0d8f`，conclusion `success`）

| job | 结果 | 实测 |
|---|---|---|
| `test` — Full regression | success | **4071 passed, 1 skipped (799.51s)** |
| `test` — Strict test（`-W error`） | success | **4071 passed, 1 skipped (789.50s)** |
| `test` — Compile | success | compileall 通过 |
| `browser-e2e` | success | **103 passed (2.9m)**（全量 38 spec，含 biddoc 修复复验） |
| `frontend-test` | success | tsc 通过；vitest **39 files / 455 passed**；vite build `built in 372ms` |
| `test-postgres` | success | `PG-SMOKE ALL PASSED`（表集合零漂移 159 表；upgrade/降级/re-upgrade/seed 幂等） |
| `docs-gate` / `classify` | success | — |
| `docker-build`（`51264011102`）/ `security-scan`（`51264010902`） | success | 构建+容器冒烟；安全扫描 |

> push `a0a0d8f` 的 run `51264010959` 被分类为 FAST（仅 `test`+`docs-gate`，其余 skipped），
> 故对同 commit 触发 `workflow_dispatch gate=FULL`；受 `cancel-in-progress` 影响该 push run 被取代（`cancelled`），
> FULL run `51265745033` 为最终结论。真实 CI 证据以本 run 为准。

### 24.4 矩阵重判（判定对象：已推送冻结候选 `a0a0d8f`）

| 维度 | 原状态 | 新状态 | 依据 / 限定 |
|---|---|---|---|
| 审计 | FAIL | **PASS** | CI `test` 4071 passed / 0 failed（含审计家族）；原 FAIL 仅源自未提交工作树 WIP-APPLY |
| 人工审批 | FAIL | **PASS** | 同上（APPLY 链路在提交态 HEAD 全绿） |
| API | FAIL | **PASS** | 同上（OpenAPI 路由唯一性等测试全绿） |
| 回归 | FAIL | **PASS** | 真实 CI：Full + Strict 各 4071 passed / 1 skipped / 0 failed |
| 浏览器 | PASS（本地关键路径） | **PASS（全量 CI）** | CI `browser-e2e` 103 passed；本地 40/40 关键路径为补充 |
| 镜像 | FAIL | **FAIL** | 运行 `local-prod` 仍旧镜像 `90a23129…`；镜像仅本地未 push 无 digest；overlay commit 未指向实际构建；CI `docker-build` 只构建冒烟（push:false） |
| AI | UNVERIFIED | UNVERIFIED | 未发起真实 provider 调用 |
| 其余 | PASS | PASS | 不变 |

矩阵计数：**PASS 10 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 1（AI）**。
**发布判定**：仍「当前不满足发布候选准入」（镜像部署侧 + AI 真实调用两项未闭环）。
口径：判定对象从「工作树含 366 项 WIP」改为**已推送远程的冻结候选 `a0a0d8f`**；共享工作树的 `WIP-APPLY-01` 未提交、不纳入候选。
> **远端同步注**：记录本文档的提交 `ec266ac` 已随后 push 到 `origin/master`（仅 `docs/` 两文件变更，代码树与 `a0a0d8f` 相同）；
> 该 docs-only push 的 CI（run `51270980223`）`docs-gate` success、`test`/`browser-e2e`/`test-postgres`/`frontend-test` 按分类 skipped；`docker-build`（`51270980273`）success。
> 因此最终 remote master = `ec266ac`，冻结代码候选仍为 `a0a0d8f`。

---

## 25. 镜像候选构建与 registry 推送阻塞（2026-12-23 · 镜像仍 `FAIL`）

> 报告：`C:/Users/louka/c3_follow13/next07/IMAGE_CANDIDATE_REPORT.md`。

### 25.1 候选镜像（`BUILD_EXIT=0`）

- 源码 HEAD `fb3e8fb`（代码树同冻结候选 `a0a0d8f`）；build-args：`BID_BUILD_VERSION=1.6.3-tenantfix`、
  `BID_BUILD_COMMIT=fb3e8fbcea42944e0b2478dc3173a24a1b8d85ad`、`BID_BUILD_CREATED=2026-12-23T08:16:55Z`；
  Dockerfile 仍为构建用 `Dockerfile.clean-mirror`（仅 apt 源临时 TUNA）。
- 本地 tag `bid-platform:rel-1.6.3-tenantfix-fb3e8fb` = `sha256:2284fcff055188e245dee077415bb4ea98faae712d368c1cde311a0e656fabec`
  （created `2026-12-23T08:17:48Z`，548,126,729 B）；labels 实测 `version=1.6.3-tenantfix` / `revision=fb3e8fb…`；
  `routers/biddoc.py`、`tests/test_biddoc_example_parse.py`、`artifact_store.py`、`routers/platform_info.py` 与 `git show HEAD` 全部一致；
  带 env 探测 `version=1.6.3-tenantfix`、`commit=fb3e8fbcea42`。

### 25.2 推送阻塞（USER ACTION REQUIRED）

- `gh auth` token scopes = `gist, read:org, repo, workflow`（**无 `write:packages`**）；`docker login ghcr.io` 可成功，
  但 `docker push ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-fb3e8fb` 返回
  `permission_denied: The token provided does not match expected scopes.`（`PUSH_EXIT=1`）；未产生 registry digest。
- 仓库为 **public**；已 `docker logout ghcr.io` 清理本机凭据。
- 解除路径：① 提供带 `write:packages` 的 PAT；或 ② 授权 CI 发布 workflow（`packages: write` + `GITHUB_TOKEN`）推 GHCR；
  或 ③ 指定其他 registry 与凭据。

### 25.3 状态与未做

- 镜像维度仍 **`FAIL`**：registry 推送被权限阻塞 + 运行 `local-prod` 仍为旧镜像 `90a23129…`（healthy、restarts=0、未触碰）。
- 未更新 `deploy/local-prod/compose.release.yml`（他会话未提交 WIP）；未部署替换 `local-prod`；未 push 代码/文档提交（本轮无仓库改动）。
- 矩阵计数不变：**PASS 10 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 1（AI）**；发布判定仍「不满足准入」。

---

## 26. CI 发布镜像 workflow 与 GHCR digest（2026-12-23 · 镜像 commit→digest 已通）

> 用户授权：「授权新增 CI 发布 workflow，先 push 取 digest」。报告：`C:/Users/louka/c3_follow14/publish/PUBLISH_REPORT.md`。

### 26.1 workflow 与首跑

- 新增 `.github/workflows/publish-image.yml`（提交 `62b6e5d`）：仅 `workflow_dispatch`（input `version`，默认 `1.6.3-tenantfix`）；
  `GITHUB_TOKEN` 登录 GHCR；tag `ghcr.io/<repo>:rel-<version>-<short7>`；build-args 写 OCI labels；输出 `IMAGE_REF/IMAGE_ID/IMAGE_DIGEST`；
  action 固定 SHA 与 `docker-build.yml` 一致；checkout `persist-credentials: false`；`timeout-minutes: 30`。
- 首跑 publish（run `51289735028`，`62b6e5d`）success → `rel-1.6.3-tenantfix-62b6e5d` = `sha256:06ff757428e7…`。
- 同提交 push CI（run `51289714619`）`frontend-test` 失败：`frontend/tests/ci-security.test.js` 最小权限守卫要求所有非 release 工作流顶层
  精确 `permissions: contents: read` 且不得出现 write；本 workflow 顶层 `packages: write` 触发守卫失败（真正保护被触发，不是产品缺陷）。

### 26.2 修复（提交 `be16224`）

- `publish-image.yml`：顶层只保留 `contents: read`；`packages: write` 下移到 `publish` job 级 `permissions`（最小权限）。
- `frontend/tests/ci-security.test.js`：为 `publish-image.yml` 增加**受约束例外**（仅 `workflow_dispatch` 触发、不得 push/PR/tag；
  job 级唯一写权限 `packages: write`，禁止 contents/id-token/actions 写；顶层仍受所有工作流通用守卫约束），并新增守卫用例 1 例。
- 本地验证：`npx vitest run tests/ci-security.test.js` **6 passed**（退出码 0）。

### 26.3 最终发布镜像（registry 实查）

- ref：`ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-be16224`
- **digest：`sha256:6121de85d25d2506b62bf6df4cb2234ddf5e56810bacc93a2e6abc769c1b7c9d`**
  （publish run `51290666607` success；`docker buildx imagetools inspect` 实查 manifest index digest 一致）。
- labels 实查：`version=1.6.3-tenantfix`、`revision=be162246a3aea7faf54b53c56cf4450e56159a50`、`created=2026-12-23T08:49:45Z`、`title=bid-platform`。

### 26.4 最终 commit CI（`be16224`）

| workflow / job | 结果 |
|---|---|
| `CI` run `51290633226`（push，FULL gate） | **success**：`test` Full **4071 passed / 1 skipped（691.37s）**、Strict **4071 passed / 1 skipped（680.14s）**；`frontend-test` tsc + vitest **39 files / 456 passed** + build 307ms；`browser-e2e` **103 passed（3.8m）**；`test-postgres` **PG-SMOKE ALL PASSED**（159 表零漂移）；`docs-gate` success |
| `publish-image` run `51290666607` | success（digest `sha256:6121de85…`） |
| `docker-build` run `51290633098` | success |
| `security-scan` run `51290633186` | success |

### 26.5 口径

- 镜像维度：**commit → registry digest 已打通并实查**（`be16224` → `sha256:6121de85…`）；仍 `FAIL`，仅剩「实例」环节：
  运行 `local-prod` 仍旧镜像 `90a23129…`，`deploy/local-prod/compose.release.yml`（他会话 WIP）仍指基线 commit；部署替换未授权/未做。
- 矩阵计数不变：**PASS 10 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 1（AI）**；发布判定仍「不满足准入」。
- 未触碰 `local-prod`、业务库、共享工作树 WIP。

---

## 27. AI 维度复验（2026-12-23 · 真实 provider 调用 + 审计落库 · `UNVERIFIED`→`PASS`）

> 用户指令：「部署替换那步先跳过，AI 维度再验证一次」。报告：`C:/Users/louka/c3_follow15/ai_verify/AI_VERIFY_REPORT.md`。

### 27.1 方法与隔离

- 干净 HEAD 导出的后端（`C:/Users/louka/c3_follow11/e2e/head/backend`，无共享工作树 WIP）+ 隔离临时 SQLite `tmp_ai.db`（合成租户/用户/项目）。
- 通过**真实 HTTP 端点** `POST /api/ai/rewrite`（真实登录 + RBAC `ai.generate` + 生成门禁）；密钥由环境变量解析、仅内存注入 header。
- 本机环境代理 `53763` 对 httpx 返回 502（`AI_TRANSPORT_ERROR`）→ 切本机 `7897` 代理后出网成功；未触碰 `local-prod`/业务库/工作树。

### 27.2 真实调用结果

- 路由：`module_rewrite` → `starsea/deepseek-v4.1-flash`；上游 `POST https://starseaapi.com/v1/chat/completions` → **HTTP 200**（adapter `duration_ms=16071.26`, `success=True`）。
- 业务响应：`/api/ai/rewrite` **200**（`duration_ms=16272.7`）：`engine="llm"`、`review_state="WAITING_HUMAN"`、
  `title="技术方案（技术类）"`、正文 1223 字符、outline 6 条、`execution_id=req_089453c207ce4316b6763c5aa8ea8528`。

### 27.3 审计落库核对

| 项 | 实测 |
|---|---|
| 表计数变化 | `ai_executions 0→1`、`ai_execution_events 0→2`、`ai_execution_reviews 0→1`、`governance_events 0→1`、`session_tokens 0→1` |
| `ai_executions` | `task_type=module_rewrite`、`status=WAITING_HUMAN`、`tenant_id=2`、`output_digest=a2f3e0bc…` |
| `ai_execution_events` | `EXECUTION_CREATED`（hash `58934761…`）+ `HUMAN_REVIEW_REQUIRED`（status=WAITING_HUMAN，hash `64298537…`） |
| `ai_execution_reviews` | `state=WAITING_HUMAN`、`action=pending`、`content_hash=a2f3e0bc…`、`reviewer=null`、`applied=false` |
| `GET /api/ai/audit/{id}` | 200，`total=2`，与 DB 一致 |
| `GET /api/ai/reviews/{id}` | 200，`WAITING_HUMAN / pending` |
| 密钥安全 | 结果 JSON / DB 均无 API Key（`KEY_IN_DB=False`、`KEY_IN_RESULT=False`） |

> 前置尝试：首次因环境代理 502 失败，失败审计路径亦正确落库（`ai_executions FAILED` + 2 events）；属环境代理问题。
> 观察（不阻塞）：`ai_executions.provider_id/model_id` 为 legacy 默认 `deepseek/deepseek-chat`，与平台实际路由
> `starsea/deepseek-v4.1-flash` 不一致；token/duration 在 `WAITING_HUMAN` 阶段为 0（完成持久化待人工审批后）。

### 27.4 口径

- **AI**：`UNVERIFIED` → **`PASS`**（限定：1 次真实 provider 调用 + 隔离临时 SQLite 审计落库/API 核对；未调用 `local-prod`）。
- 矩阵：**PASS 11 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 0**；发布判定仍「不满足准入」（镜像部署替换按用户指示本轮跳过）。

---

## 28. 发布镜像 digest 实拉与隔离运行验收（2026-12-23）

> 用户「部署替换那步先跳过，AI 维度再验证一次」后的下一步：验证已发布 digest 可拉取并运行（digest → 实例），不触碰 `local-prod`。
> 报告：`C:/Users/louka/c3_follow16/final_image/FINAL_IMAGE_SMOKE_REPORT.md`。

### 28.1 实拉与运行

- 按 digest 拉取：`ghcr.io/allenspatrickjjj-svg/bid-platform@sha256:6121de85d25d2506b62bf6df4cb2234ddf5e56810bacc93a2e6abc769c1b7c9d`
  → **成功**（`PULL_RC=0`，1m1s，逐层 Pull complete）；镜像 ID `sha256:6121de85…`，548,121,489 B。
- 拉取后 labels 实查：`version=1.6.3-tenantfix`、`revision=be162246a3aea7faf54b53c56cf4450e56159a50`、`created=2026-12-23T08:49:45Z`、`title=bid-platform`。
- 隔离容器 `c3-final-smoke`（`127.0.0.1:18085:8000`，容器内临时 SQLite，无业务卷/业务库，`BID_SKIP_DEMO=1`）：
  - 容器 **healthy**；`GET /api/ready` → **200** `{"status":"ok","database":"ok",...}`；
  - 容器内 `_version()=1.6.3-tenantfix`、`_commit()=be162246a3ae`（与 labels/commit 一致）；
  - 启动日志：Alembic 迁移链执行至 `144025 → 144026`，`database initialized outcome=created`，uvicorn 启动完成。
- 清理：`docker rm -f c3-final-smoke`、`docker logout ghcr.io`；无残留容器。

### 28.2 只读确认与口径

- `local-prod` 未触碰：api `running/healthy`、旧镜像 `90a23129ce51…`、StartedAt `2026-12-22T12:58:06Z`、restarts=0；未更新 overlay、未部署替换。
- 镜像维度仍 **`FAIL`**（唯一缺口：`local-prod` 部署替换按用户指示跳过）；`源码 commit → registry digest → 隔离实例` 已实证通过。
- 矩阵不变：**PASS 11 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 0**；发布判定仍「不满足准入」（待部署替换授权）。

---

## 29. 部署替换尝试与回滚（2026-12-23 · 镜像仍 `FAIL`，新增阻塞=release guard 未提交）

> 用户「继续下一步」→ 尝试执行剩余唯一缺口（`local-prod` 替换为 GHCR 候选镜像）。报告：
> `C:/Users/louka/c3_follow17/deploy/DEPLOY_ROLLBACK_REPORT.md`。

### 29.1 结果：验收失败，已完整回滚

| 项 | 实测 |
|---|---|
| 部署 | `bid-platform:local-prod` 临时指向 GHCR `sha256:6121de85…`（`be16224`）；`compose up -d --no-build api` → 新容器 healthy（`10:57:37Z`）、`/api/ready` 200、env `BID_BUILD_VERSION=1.6.3-tenantfix` / `BID_BUILD_COMMIT=be16224`、探测 version/commit 一致 |
| **失败发现** | DB `public_tables` **159→160**：隐式新建 **`remediation_tasks`**（0 行）；违反「排除 144026 / 质量整改模块」红线 → 验收失败 |
| 回滚 | 重打 `local-prod` → 旧 `sha256:90a23129…`，recreate api → healthy（`11:00:57Z`）、`/api/ready` 200；事务内断言 0 行后 `DROP TABLE public.remediation_tasks` → `public_tables` **160→159**、`remediation_exists=false`、`alembic=144025`、`artifacts=4/users=4/session_tokens=0/governance_events=171`、序列 156/156 一致、`/data` 23 文件 sha 与部署前一致 |
| 清理 | overlay `BID_BUILD_COMMIT` 已还原 `6cd2756`（文件恢复部署前 WIP diff）；临时 rollback tag 移除；`pre_deploy_dump.sql`（1,233,690 B，sha `0f5cbf07…`）已删除；三容器 healthy、restarts=0；旧 API 日志 21 行 0 ERROR/0 Traceback |

### 29.2 根因

- 工作树 overlay 设置 `BID_RELEASE_MODE=1` / `BID_FEATURE_QUALITY_REMEDIATION=0`，但对应防护代码
  （`backend/config/__init__.py`、`backend/database.py`、`backend/main.py`、`backend/models.py` 等）**仅在未提交工作树 WIP**，
  **不在冻结候选 `be16224` / 已发布镜像内**。
- 镜像内 HEAD `init_db()` 在 `BID_AUTO_MIGRATE=0` 时无条件 `Base.metadata.create_all`，HEAD `models.py` 含
  `RemediationTask(remediation_tasks)` → 启动即创建排除表（若改用自动迁移则会执行 144026，同样违反排除）。
- 即：**候选镜像当前无法安全替换 144025 库**；需先提交 release-mode guard 工作树 WIP（或完成 REL-05 迁移链调整），
  重建发布镜像并在隔离副本验证「159 表保持」后再部署。

### 29.3 状态

- `local-prod`：旧镜像 `sha256:90a23129ce51…` healthy、restarts=0；DB 基线 159 表 / 144025 / 计数同前；appdata 未变。
- 仓库 HEAD `e1b77c4` 未变、`staged=0`、porcelain 365（既有 WIP 未改；本轮无代码/文档前无仓库提交）。
- 镜像维度仍 **`FAIL`**（部署替换回滚失败，阻塞=候选缺少已提交 release guard/144026 排除实现）。
- 矩阵：**PASS 11 / FAIL 1（镜像）/ BLOCKED 0 / UNVERIFIED 0**；发布判定仍「当前不满足发布候选准入」。

---

## 30. release-mode 防护逻辑提交（2026-12-23 · `9a3d35a`）

> 用户指令：「先提交 work-tree 里的 release-mode 防护逻辑」。仅精确提交该组防护，未夹带同文件其它 WIP。

### 30.1 提交内容（`9a3d35a9fa835a18d04168eb0aa72a32e2e22fe2`，5 files +305/−6）

| 文件 | 仅提交内容 |
|---|---|
| `backend/config/__init__.py` | `bid_release_mode` / `bid_schema_create_all` / `bid_feature_quality_remediation` 设置字段 + `is_release_mode` / `schema_create_all_enabled` / `quality_remediation_enabled` 属性（工作树该文件 diff 全属防护） |
| `backend/database.py` | `init_db()`：发布模式（`APP_ENV=prod` 或 `BID_RELEASE_MODE=1`）下 `BID_AUTO_MIGRATE=0` 不执行 `Base.metadata.create_all`（**排除后的工作树连接池 REPAIR-33A 改动未提交**） |
| `backend/routers/quality_governance_api.py` | `require_quality_remediation` 功能闸门（关闭 → 503 `QUALITY_REMEDIATION_NOT_INCLUDED`）+ `SQLAlchemyError` → 503 `QUALITY_REMEDIATION_STORAGE_UNAVAILABLE` 脱敏（**未提交同文件 REPAIR-47A-17 其它改动/未跟踪 `router_errors.py` 依赖**） |
| `backend/tests/test_m1c_release_guard.py` | 新增 9 例：发布模式/APP_ENV=prod 不建表、非发布保留 create_all、显式关闭、功能关 503、无 SQL/Traceback 泄漏、开启且表存在可用、表缺失 503、非质量端点不受影响 |
| `deploy/local-prod/compose.release.yml` | `BID_RELEASE_MODE=1`、`BID_FEATURE_QUALITY_REMEDIATION=0`、`BID_BUILD_VERSION=1.6.3-tenantfix`（WIP 发布 overlay） |

### 30.2 验证

- 从暂存索引 `git checkout-index` 干净导出到 `D:/tmp_guard_verify`（不含任何未提交 WIP）→
  `pytest tests/test_m1c_release_guard.py tests/test_quality_governance_01.py tests/test_quality_analysis_01.py -W error + CI 三忽略`：
  **33 passed（35.94s）**，退出码 0。
- 未提交的其它 WIP 保留在工作树（如 `database.py` 连接池参数、`quality_governance_api.py` 其它错误映射）→ 已核对 `git diff` 仅剩这些非防护改动。

### 30.3 真实 CI（FULL gate，run `51333272461`，commit `9a3d35a`）

- attempt 1：`classify`/`test-postgres`/`browser-e2e`（103 passed）/`frontend-test`（456 passed）/`docs-gate` 成功；
  `test` 的 Full regression 通过（约 18m，慢 runner），Strict test 至 61% 时撞 **job 30 分钟超时**被取消（非测试失败）。
- attempt 2（`gh run rerun --failed`）：**success 6/6**。
  - `test`：Full **4080 passed / 1 skipped（814.38s）**；Strict `-W error` **4080 passed / 1 skipped（801.89s）**；compile 通过；
  - `browser-e2e` **103 passed（4.2m）**；`frontend-test` 39 files / **456 passed**；`test-postgres` PG-SMOKE ALL PASSED；`docs-gate` success。
- 同 push 触发的 `docker-build`（`51333272204`）、`security-scan`（`51333272257`）均 success。

### 30.4 状态与下一步

- remote master = `9a3d35a`；`local-prod` 仍为旧镜像 `90a23129…`（上一轮回滚后保持 healthy、DB 159 表 / 144025 基线）。
- 镜像维度仍 `FAIL`：已发布候选镜像 `sha256:6121de85…`（commit `be16224`）**不包含本次提交的 release-mode 防护**；
  需按 `9a3d35a` 重新构建并发布镜像（`publish-image.yml`）→ 在隔离副本验证「159 表保持」→ 再执行部署替换。

---

## 31. release-mode 防护镜像发布与 `local-prod` 部署成功（2026-12-24）

> 承接 §29 回滚与 §30 防护提交：重建/发布含防护的候选镜像，隔离验证后部署替换 `local-prod`。

### 31.1 镜像与隔离验证

- 发布：`publish-image.yml` run `51361995035`（`d6fad86`）success →
  `ghcr.io/allenspatrickjjj-svg/bid-platform:rel-1.6.3-tenantfix-d6fad86` =
  **`sha256:57cae7ed435582bcfc99f0d78830e55b6f4f16265238a0dc33e264f1cbaa5c1d`**；
  labels 实查 `version=1.6.3-tenantfix / revision=d6fad86869462bad36645462c790529aa709a039 / created=2026-12-23T14:56:13Z`；
  镜像内 `config_release=2 / database_guard=1 / router_gate=2`。
- 隔离克隆验证：`pg_dump` local-prod（1,233,690 B）恢复进隔离 `postgres:16`（仅测试容器，`fsync=off`），
  以该镜像 + overlay 等价 env（`APP_ENV=prod / BID_AUTO_MIGRATE=0 / BID_RELEASE_MODE=1 / BID_FEATURE_QUALITY_REMEDIATION=0`）运行：
  healthy、`/api/ready` 200、探测 `version=1.6.3-tenantfix / commit=d6fad86`、DB 保持
  **159 表 / `alembic=144025` / `remediation_exists=false` / 业务计数不变**、日志 0 ERROR；隔离容器/网络/env/dump 已清理。

### 31.2 部署替换（成功）

- overlay `deploy/local-prod/compose.release.yml`：`BID_BUILD_COMMIT` 6cd2756 → **`d6fad86`**（随本次提交；其余防护 env 已在 §30 提交）。
- `bid-platform:local-prod` → `sha256:57cae7ed…`；`compose up -d --no-build api` rc=0；
  API **healthy**（`StartedAt=2026-12-23T23:35:59Z`，restarts=0）；`web` / `postgres` healthy、restarts=0。
- 验证：经 18080 的 `/api/ready`、`/api/health`、`/`、`/api/live` 均 **200**；容器内探测
  `version=1.6.3-tenantfix / commit=d6fad86`；env `BID_RELEASE_MODE=1`、`BID_FEATURE_QUALITY_REMEDIATION=0`、
  `BID_AUTO_MIGRATE=0`、`BID_ARTIFACT_ROOT=/data/bid-artifacts`、`BID_DATA_ROOT=/data`。
- 数据：DB **159 表 / `alembic=144025` / `remediation_tasks=false` / `artifacts=4 / users=4 / session_tokens=0 / governance_events=171`**；
  `/data` 23 文件 sha 与部署前完全一致；API 日志 11 行 0 ERROR/0 Traceback；临时回滚 tag 与备份 dump 已清理。

### 31.3 矩阵与发布判定

- 12 项全部 PASS：迁移 / 审计 / 制品 / AI / 人工审批 / 前端 / API / 镜像 / 数据库 / 浏览器 / 回归 / 安全。
- 计数：**PASS 12 / FAIL 0 / BLOCKED 0 / UNVERIFIED 0**。
- **发布判定**：`RELEASE-READINESS-02` 由「当前不满足发布候选准入」更新为
  **「满足发布候选准入（local-prod 18080 已部署 `rel-1.6.3-tenantfix-d6fad86@sha256:57cae7ed…`）」**。
- 限定：候选代码 `9a3d35a`（镜像树 `d6fad86`）+ `local-prod` 环境；CI 仅 1 skipped（既有）；
  **不含 NAS / 远程生产上线**（需另行变更窗口）、不含共享工作树 WIP；AI 为 1 次真实 provider 调用（§27）。
