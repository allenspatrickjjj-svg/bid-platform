# C3-ARTIFACT-ROOT-01 制品存储根目录修复 · 实施报告

- **日期**：2026-12-13
- **基线**：HEAD `f41e77cb2856d503e32ea0f320970187e8433b72`（`master`）
- **引擎任务**：`C3-ARTIFACT-ROOT`（本轮由 `NEEDS_APPROVAL` → `VERIFYING`）
- **状态**：**代码与配置修复完成，离线验收 PASS；部署/PG/浏览器验收 UNVERIFIED（Docker 不可用）**
- **2026-12-21 后续**：已提交（`528c5ec`～`1c702b8`，HEAD `1c702b8`，测试 24→34 例），见 §11；§8「未提交」状态已被取代，§9 未验证项与制品 `UNVERIFIED` 口径不变。
- **2026-12-21 追加（P0-d，见 §12）**：隔离候选容器内真实下载 200 已验证（tenant 3 3/3 制品 200 + digest 一致，日志 0 错误），制品维度 `UNVERIFIED` → `PASS`（限定：覆盖式候选镜像，非干净全量重建）；§9 其余未验证项状态不变。
- **红线遵守**：未 stage / 未 commit / 未 push；未启动 Docker / WSL；未触碰 local-prod；
  未修改迁移 144027–144034；未修改 `WIP-APPLY-01`；未移动或删改任何历史制品。

---

## 1. 修复前后配置差异

| 位置 | 修复前（HEAD `f41e77c`） | 修复后（工作树） |
|---|---|---|
| `deploy/local-prod/compose.release.yml` | `BID_ARTIFACT_ROOT: "/data"`（无 `BID_DATA_ROOT`） | `BID_ARTIFACT_ROOT: "/data/bid-artifacts"` + `BID_DATA_ROOT: "/data"` |
| `deploy/local-prod/docker-compose.yml` | `BID_ARTIFACT_ROOT: /data`（无 `BID_DATA_ROOT`） | 同上（含层级约定注释） |
| `backend/config/__init__.py` | 仅 `bid_artifact_root`（默认 `<backend>/data/bid-artifacts`） | 新增 `bid_data_root`（默认 `/data`）+ **`_validate_storage_roots` 不变量** |
| `backend/template_library.py` `_root()` | `os.environ.get("BID_ARTIFACT_ROOT", "/data")` | `get_settings().bid_data_root` |
| `backend/import_intel_service.py` `artifact_root()` | 同上（`BID_ARTIFACT_ROOT`） | `get_settings().bid_data_root` |

**新增运行时保护**：`BID_ARTIFACT_ROOT` 与 `BID_DATA_ROOT` 解析后相同 → `Settings` 构造期
`ValidationError` fail closed，拒绝启动。理由：两者相同即意味着制品落到 `<root>/tenant-<id>/`，
与历史落盘 `<root>/bid-artifacts/tenant-<id>/` 不一致，必然 409；宁可启动失败也不要静默错位。

> **升级注意（运维必读）**：本次之后，仍配置 `BID_ARTIFACT_ROOT=/data` 且未设 `BID_DATA_ROOT`
> 的旧环境**将无法启动**（默认 `BID_DATA_ROOT=/data` → 两值相同 → 校验失败）。
> 发布的两份 overlay 均已符合要求；仅可能影响遗留的本地 `.env` 副本。

## 2. 实际路径映射（唯一权威规则）

| 逻辑对象 | 解析链 | 最终物理路径 |
|---|---|---|
| 制品目录 | `get_settings().bid_artifact_root` ← `BID_ARTIFACT_ROOT` | `/data/bid-artifacts` |
| 制品文件 | `artifact_store._path(tenant, key)` = `root / f"tenant-{tenant}" / key` | `/data/bid-artifacts/tenant-3/assembly-1/v1/<uuid>.docx` |
| 模板原件 | `template_library._root() / "templates" / <tenant> / <sha16>_<name>` | `/data/templates/3/<sha16>_x.docx` |
| 导入原件 | `import_intel_service.artifact_root() / "imports" / <tenant>` | `/data/imports/3/...` |
| 诊断回显 | `routers/platform_info`（直接读 env，未纳入本次改动） | 与上表一致（compose 注入 env 时） |

**解析优先级**：OS 环境变量 > `backend/.env` > 字段默认值（`pydantic-settings`）。
**tenant 拼接唯一发生在** `LocalArtifactStore._path()`；业务侧各自拼 `templates/`、`imports/`，不共享变量。
**写/读/删同源**：`put_once` / `read_verified` / `delete_if_exists` 三个入口全部经 `_path()`（证据见 §4）。

## 3. 历史制品兼容性证据（零迁移）

| 项 | 实测值 |
|---|---|
| 历史制品根 | `D:\bid-platform\bid-platform\backend\data\bid-artifacts` |
| 文件数 / 总字节 | **32 / 1,177,578 B** |
| 布局 | `tenant-1/assembly-1/v1/<uuid>.docx`、`tenant-3/assembly-1/...` |
| 全量只读回读 | **READ_OK 32 / READ_FAIL 0**（逐个算 sha256 后 `read_verified`） |
| 样例 | `tenant-1/assembly-1/v1/00966f61…docx` sha256=`85b9ebdf7bbfc2a2…` 36,799 B |
| 目录变更 | **零写入、零移动、零重命名**（测试全部在 `tmp_path` 造数据） |

结论：修复只改「读取侧取值」，历史文件所在位置不变 → **不需要迁移**。未登记迁移任务。

## 4. 多租户隔离证据（`tests/test_artifact_root_resolution.py`）

| 用例 | 断言 |
|---|---|
| `test_tenant1_upload_and_read` / `test_tenant2_upload_and_read` | 各自 `put_once` → `read_verified` 回读字节一致 |
| `test_same_key_is_physically_isolated_between_tenants` | 同 key 两租户 digest 不同、`_path` 不同、回读互不串味 |
| `test_cross_tenant_read_is_denied` | tenant-2 读 tenant-1 的 key → `ArtifactStoreError("artifact binary missing")` |
| `test_path_escape_is_denied` | `../escape.docx`、`/abs.docx` 均被拒 |
| `test_all_operations_resolve_to_identical_path` | 写入落点 == `_path()`；删除命中同一位置 |

## 5. 负向控制与正向控制结果

| 控制 | 用例 | 结果 |
|---|---|---|
| 负向 1（配置层） | `test_negative_control_head_buggy_overlay_is_rejected`：HEAD 的 `{"BID_ARTIFACT_ROOT": "/data"}` | **PASS** —— `Settings` 抛 `ValidationError`，消息含 `BID_DATA_ROOT` |
| 负向 2（路径层） | `test_negative_control_wrong_root_cannot_read`：根少一层 `bid-artifacts` | **PASS** —— `_path` 不等于历史文件真实位置，`read_verified` 抛 `artifact binary missing`（复现 409 前置条件） |
| 正向 | `test_positive_control_correct_root_reads_history` | **PASS** —— 同一文件在正确根下回读成功 |

**结论**：原始错误配置**无法通过**，修复配置**通过**；且两处控制用的是同一份历史文件形状，
不是各写一套 fixture 的自证。

## 6. SQLite / 本地文件系统测试结果

```
pytest -o addopts="" -q --basetemp=C:/.../c3_t2 tests/test_artifact_root_resolution.py
24 passed in 3.64s        EXIT=0
```

覆盖指令要求的 14 类：①实际部署配置加载（真实 `compose.release.yml` / `docker-compose.yml`）
②默认配置 ③OS env 覆盖 ④overlay 覆盖 ⑤缓存刷新（`get_settings() is first` → `reload_settings()` 换实例）
⑥⑦双租户读写 ⑧跨租户拒绝 ⑨历史布局可读（合成 + 真实 32 文件）⑩文件不存在 ⑪重复上传
⑫删除后不可读 ⑬错误根负向 ⑭正确根正向；另加 3 条：写/读/删同路径、等值根拒绝、env→默认构造器端到端。

**与旧测试的关键差别**：既有 4 个制品测试全部 `monkeypatch.setattr("artifact_store.get_settings", ...)`
到 `tmp_path` 正确根 —— 部署取值错到极致也全绿。本文件直接解析仓库内真实 compose 并构造 `Settings`，
把「部署配置是否正确」变成可失败断言。

## 7. 回归结果（全部 C 盘 basetemp）

| 批次 | 文件数 | 结果 | 退出码 |
|---|---|---|---|
| 制品/模板/导入（含新增） | 10 | **149 passed** | 0 |
| 配置/prod/治理 | 7 | **104 passed / 1 failed** | 1 |
| 安全 + 租户 | 13 | **157 passed** | 0 |
| 审计家族 | 13 | **217 passed / 1 failed** | 1 |
| 路由装配 + OpenAPI + prod | 3 | **65 passed** | 0 |

**两处失败归因（均与本次改动无关，已实证）**

1. `test_llm_config_path.py::test_loopback_hint_only_when_containerized`
   —— `os.path.abspath("/data")` 在 **D 盘 cwd** 下解析为 `D:\data`（存在且可写）→
   `is_containerized()` 为真 → 断言失败。
   **反证**：`git archive HEAD` 快照在 **C 盘**运行 → 9 passed；同一 HEAD 快照在 **D 盘**运行 → 同样 1 failed。
   ⇒ 环境（盘符）依赖，非代码回归。
2. `test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]`
   —— 工作树 `routers/ai.py` 被他会话删除 `POST /reviews/{execution_id}/apply`（+6/−64），
   属 `WIP-APPLY-01`；HEAD 快照同文件 56/56 PASS。与本次改动无关。

**前端构建**：接口契约未变（未新增/删除任何路由，仅配置校验与路径解析）→ 按指令「如接口契约发生变化」未触发；
上一轮同树构建结果 `EXIT=0 / 19.00s` 可参考。

## 8. Git 工作树边界

| 项 | 值 |
|---|---|
| HEAD / 分支 | `f41e77c` / `master`（未变） |
| staged / stash | 0 / 0 |
| dirty | 366（与实施前同一数量；本文件为新增 untracked → 计入后仍为 366 是因为 git 只统计已跟踪改动，见下注） |
| `git diff --check` | EXIT=0 |
| 本次改动文件 | 改：`backend/config/__init__.py`、`backend/template_library.py`、`backend/import_intel_service.py`；新增：`backend/tests/test_artifact_root_resolution.py`（370 行，全 LF，无 BOM，尾随空白 0） |

注：`dirty=366` 计数为已跟踪文件的变更条目数，新增文件以 `??` 计入同一口径。
**未提交任何内容**，等待下一阶段授权。

## 9. Docker / PG 未验收事项（保持 UNVERIFIED / BLOCKED）

| 项 | 状态 | 原因 |
|---|---|---|
| 容器内实际下载 200（真实 409 消除） | `UNVERIFIED` | Docker daemon 不可用；不允许启动 Desktop/WSL |
| 部署镜像 digest / 部署 DB revision | `BLOCKED` | 同上；`local-prod` 只读 |
| PG16 迁移幂等（47A-38/39） | `BLOCKED` | 同上（`PG16-VERIFY-38-39`） |
| 浏览器 E2E 下载链路 | `FAIL`（未运行） | 需隔离后端 + 独立 SQLite |

**未验证项一律不标 PASS**。C3 在发布矩阵中由 `FAIL` → **`UNVERIFIED`**（缺陷已修，部署侧未证）。

## 10. 发布准入矩阵更新

| 维度 | 上一轮 | 本轮 | 依据 |
|---|---|---|---|
| 制品 | `FAIL` | **`UNVERIFIED`** | 代码+配置修复完成，24 例含真实 overlay 加载与双向控制；容器内 200 未验 |
| 其余 11 项 | 不变 | 不变 | 未产生新证据，不升级 |

矩阵计数：PASS 2 / **FAIL 5** / BLOCKED 2 / UNVERIFIED 3 / NOT_APPLICABLE 0。

---

## 附：三条经验

1. **测试把配置 patch 到「正确值」，等于把被测对象删掉**。
   4 个制品测试全绿却漏掉发布级 409，根因不是覆盖不足，而是**覆盖了错误的东西**：
   `monkeypatch` 掉 `get_settings` 后，部署 overlay 再无任何断言。补盲要点是「让真实配置文件进入断言」，
   而不是再加几个 tmp_path 用例。
2. **「文件不存在」与「配置里根就错了」在 API 层长得一模一样**（都是 409）。
   区分手段是双向控制：同一份历史文件，错误根必须失败、正确根必须成功；
   只做正向会永远绿，只做负向会掩盖修复。
3. **环境依赖失败要先换维度复现，再判定是否为回归**。
   本例 `test_llm_config_path` 在 C 盘过、D 盘挂 —— 因为 `/data` 是**盘符相对**路径。
   用 `git archive HEAD` 在两种盘符各跑一次，5 分钟即可把「代码回归」与「环境陷阱」彻底分开。

---

## 11. 后续交付记录（2026-12-21）

> 承接 §8「未提交」，经 `C3-ARTIFACT-ROOT-05-DIFF-REVIEW-02` 独立复审 `PASS` 并获用户授权后提交。
> §1–§10 保留为 2026-12-13 的原始实施记录；未提交状态以本节为准。

### 11.1 提交链（`f41e77c` → `1c702b8`）

| 提交 | 说明 |
|---|---|
| `528c5ec` | C3 主体：§1/§2 所述改动（6 文件 9 hunk，+503/−4；测试 24→26 例） |
| `b973e1a` | O2：`LocalArtifactStore.__init__` 去除隐式 `mkdir`，目录只在 `put_once()` 写入时创建；+5 例（31） |
| `b4844b3` | O3：`template_library` / `import_intel_service` docstring 与测试注释同步为 `BID_DATA_ROOT` |
| `a5e6294` | O1：`routers/platform_info` 的 `artifact_root` / `data_root` 改由 `get_settings()` 提供（修正 §2 表中「诊断回显直接读 env」）；+1 例（32） |
| `1c702b8` | R1：只读旧布局核对脚本 `scripts/ops/check_c3_business_data_layout.py` + runbook `docs/C3_BUSINESS_DATA_COMPAT_RUNBOOK.md` + 2 例（34） |

其余会话 WIP（含上述三文件工作树内未提交改动）未被纳入提交；本会话未 push、未构建镜像、未启动 Docker/WSL。

### 11.2 新增验证

- `test_artifact_root_resolution.py`：**34 passed**（worktree / `G:/` cwd / `git archive HEAD` 快照一致；G 盘未产生 `G:\data`）。
- 核心回归 9 文件 **155 passed**；配置三项 48 passed。

### 11.3 仍未验证（口径不变）

- §9 各项（容器内 200、部署镜像 digest / DB revision、PG16 迁移幂等、浏览器 E2E）状态不变；制品维度仍 **`UNVERIFIED`**。
- R1 脚本只读承诺：仅 `os.scandir` 统计与判定，不写盘、不迁移；实际生产卷核对需运维另行授权执行，执行前须按 runbook §2 确认 `restart` / `BID_AUTO_MIGRATE=1` 不会触发自动迁移。

> 注：本节所写 `HEAD`=`1c702b8` 均指 C3 代码提交链顶端；同步本节的文档提交位于其之上（仅改 `docs/`，不改代码树）。

---

## 12. 部署侧验证（2026-12-21 · P0-d · 制品维度 PASS）

> 承接 §9「容器内实际下载 200 = UNVERIFIED」与 §11.3。经用户授权分两步执行，仓库代码树未改动；完整证据见 `C:/Users/louka/c3_follow07/`。

### 12.1 两步

| 步骤 | 环境 | 结果 | 结论效力 |
|---|---|---|---|
| 1 | 运行中 `local-prod`（镜像 2026-12-02 构建，早于 C3） | 4/4 制品 200，sha 与 DB 一致，日志无 ERROR/WARNING，卷/DB 只读核对未变 | 仅证明环境 + 卷布局不再 409；**不代表 HEAD 代码** |
| 2 | 隔离栈：候选镜像 `bid-platform:c3-candidate-1c702b8`（`FROM bid-platform:local-prod` + `COPY backend/ /app/`，后端来自 `git archive HEAD 53960df`）+ PG16 副本 + appdata 卷副本 + `127.0.0.1:18082` | tenant 3 的 3/3 制品 200 且 sha 一致；`/api/platform/info` 200 回显 `/data/bid-artifacts` 与 `/data`；双根相等 fail closed（exit 1）；日志 0 ERROR/WARNING；`local-prod` 零改动 | **HEAD 后端部署侧决定性证据**（限定：非干净全量重建） |

### 12.2 关键事实

- 容器内 5 个关键文件（`artifact_store.py`、`config/__init__.py`、`template_library.py`、`import_intel_service.py`、`routers/platform_info.py`）
  与 `git show HEAD` 逐字节一致（LF 归一比对）。
- 全量 `docker build` 两次失败：`deb.debian.org` 502 Bad Gateway（`apt-get install postgresql-client-16` 退出 100）；
  候选为覆盖式构建，前端 dist 与 pip 依赖继承基线镜像。
- HEAD 下载端点契约：多租户用户须显式 `tenant_id`（无租户 → 403）；`TENANT_ARTIFACT_ACCESS_FIX_01` 资源锚定属他会话未提交 WIP。
- 数据绑定现状：admin 在 `legacy_user_memberships` 对 tenant 1、2 的 `tenant_user_id IS NULL` → 这两租户制品在 HEAD 下 403；
  tenant 2 文件本身 `read_verified` 可读（36770 B，sha 一致）。属既有数据问题，非 C3 缺陷。
- 验证后已删除隔离容器/网络/卷与生产数据临时副本；未触碰 `local-prod` 容器、卷、数据库。

### 12.3 §9 未验证项状态变化

| §9 项 | 原状态 | 现状态 |
|---|---|---|
| 容器内实际下载 200（真实 409 消除） | `UNVERIFIED` | **`PASS`**（隔离候选容器，tenant 3 3/3 制品 200 + digest 一致） |
| 部署镜像 digest / 部署 DB revision | `BLOCKED` | 不变（`local-prod` 仍旧镜像；干净全量重建待 `NEXT-05`） |
| PG16 迁移幂等（47A-38/39） | `BLOCKED` | 不变（`NEXT-04`） |
| 浏览器 E2E 下载链路 | `FAIL`（未运行） | 不变（`NEXT-06`） |

### 12.4 矩阵口径

制品维度：`UNVERIFIED` → **`PASS`**（限定：隔离派生候选容器 + HEAD 后端覆盖，非干净全量重建；tenant 2 制品 403 属数据未绑定）。
矩阵计数变为 PASS **3** / FAIL **5** / BLOCKED **2** / UNVERIFIED **2**（迁移、AI）。§10 表与 §9 第一项以本节为准；其余状态不变。

### 12.5 遗留

- 干净全量镜像重建与版本/tag/digest 口径（`NEXT-05`）；运行中 `local-prod` 仍是 2026-12-02 旧镜像。
- tenant 1/2 身份绑定或 `TENANT_ARTIFACT_ACCESS_FIX_01` 收敛（后者他会话）。
- R1 生产卷只读核对（运维）；PG16 14 项；浏览器 E2E；CI 真实 runner。

> 注：本节所写 `HEAD`=`53960df` / `1c702b8`：C3 代码链顶端为 `1c702b8`，`53960df` 为其上仅改 `docs/` 的文档提交，后端代码树与 `1c702b8` 相同。

---

## 13. 干净全量重建与复验（2026-12-21 · P0-e）

> 承接 §12：§12.1 的候选镜像为覆盖式 overlay（当时 `deb.debian.org` 502 阻断全量构建）。本轮全量构建成功并复验。

- 构建：官方源两次 `BUILD_EXIT=1`（`deb.debian.org` `trixie/main Packages` 连接失败 / 404）；改用仅将 apt 源替换为
  `mirrors.tuna.tsinghua.edu.cn` 的构建用 Dockerfile（仓库 `Dockerfile` 未改）→ `BUILD_EXIT=0`（20m21s）。
  镜像 `bid-platform:c3-clean-5d6c787` = `sha256:9a2ac410931f…`（548,006,623 B），源码 `git archive HEAD 5d6c787`。
- 核验：镜像内 5 个关键文件与 HEAD 逐字节一致；`_validate_storage_roots` 存在、构造器零副作用、默认双根正确、`/frontend/dist/index.html` 存在；
  后端依赖按 `requirements.lock` 安装。
- 第二套隔离栈（`127.0.0.1:18083`，PG16 副本 + appdata 只读复制）：tenant 3 的 3/3 制品 200 且 digest 一致；`/api/platform/info` 200 回显双根；
  双根相等 fail closed；日志 12 请求 / 0 ERROR/WARNING；`local-prod` 零改动（StartedAt / restarts / DB / 卷文件均未变）。
- 口径：§12.4 制品 `PASS` 依据升级为干净全量重建镜像，「覆盖式候选、非干净全量重建」限定解除；
  其余限定（tenant 2 数据绑定、`local-prod` 仍旧镜像）不变；矩阵计数不变。证据 `C:/Users/louka/c3_follow08/`（`SHA256SUMS` 21/21 OK）。
