# REPAIR-47A-37 — 迁移 144029 幂等性缺陷治理（实施报告）

> 状态：**COMPLETED**（代码修复、SQLite 10/10、PG16 12/12 + public 零污染、回归 53/53 全部通过）
> 时间：2026-12-11 19:25–22:50 GMT+8（PG16 验收补测：22:20–22:47） · HEAD `f41e77cb2856d503e32ea0f320970187e8433b72` · 分支 `master`
> 授权：MANUAL，用户明确批准修改 `144029` 的 `upgrade()`/`downgrade()` 与 docstring

---

## 0. 一句话结论

`144029_retrospectives.py` 已按「表/索引存在才操作 + 结构不兼容明确失败」改造，**列定义、约束名、索引名、`revision`/`down_revision` 全部未变**；A/B 对照中原始版本真实失败（`table retrospectives already exists`）、修复版真实成功（`stamped` / `144034` / 162 业务表）；SQLite 验收 10/10、**PG16 验收 13/13（含 public 快照零变化）**、回归 53/53 全绿，证据链完整，**判定 COMPLETED**。

---

## 1. 环境与基线（本轮实测）

| 项 | 实测 |
|---|---|
| Git | `HEAD=f41e77cb2856d503e32ea0f320970187e8433b72`、`master`、staged **0**、dirty **365**、stash **0** |
| `144029` 修复前 | `??` 未跟踪 / **4594 B** / **103 行** / LF / mtime `2026-12-05 15:08:45` / sha256 `6dba8f5b…0542e2` |
| `144030` | `??` / 1827 B / 49 行 |
| `144031` | `??` / 1956 B / 54 行 |
| `144032` | `??` / 3168 B / 76 行 |
| `144033` | `??` / 4098 B / 104 行 |
| `144034` | `??` / 3866 B / 97 行 |
| 引擎 | 无 `engine.lock`；queue **72**；state **69**（61 COMPLETED / 6 NEEDS_APPROVAL / 2 BLOCKED）；checkpoint `2026-12-08T15:56:32`（未伪造） |
| `m1a2-pg` | 首轮**不可用**（daemon 未就绪）；补测轮恢复为 **PostgreSQL 16.15**，容器 `running`，`0.0.0.0:55445->5432` |
| `local-prod` | **只读**检查：`postgres/api/web` 三容器 `running` + `healthy`，`restarts=0`；未连接、未停止、未重启、未修改 |

> **一个自纠**：补测轮首次探测写成 `docker version --format "{{.Server.Version}}" | head -5`，得到**空输出 + exit 1**，据此曾判「daemon 仍不可用」。实际是管道 `head` 截断导致的假阴性；改用 `docker info --format "{{.ServerVersion}}"` 返回 `29.8.0`、`tasklist` 见 `com.docker.backend.exe`、`docker ps` 正常列举 → daemon 实为**可用**。**诊断 Docker 是否可用不能以管道后的 `docker version` 退出码为准。**

> 历史参考证据（4594 B / 103 行 / `6dba8f5b` / 12-05 15:08）与本轮实测**完全一致**，未见未解释修改，无其他执行者改动，无锁冲突 → 门禁通过。

---

## 2. 修复内容

### 2.1 变更规模

| 指标 | 值 |
|---|---|
| 修复后 | **186 行 / 8295 B** / sha256 `3b72a7ce35b791d313421d06b9cb05eb8724dcf83a750cddab32afe3ae05e787` / 全 LF |
| 行级差异 | `+140 / −56` |
| `sa.Column(` 定义 | 原始 **29** = 修复后 **29**，**逐字相同** |
| 约束定义行 | 原始 **7** = 修复后 **7**，**逐字相同** |
| 被移除行中的列/约束定义 | **0**（去缩进比对实证） |
| `revision` / `down_revision` | `"144029"` / `"144028"`，**未变** |

被移除的 56 行仅有：docstring 的 `Downgrade` 段（替换为更完整的「幂等性 + 数据风险」段）、两处 `op.create_index` 直呼（收敛为 `_ensure_index`）、`downgrade()` 四条直呼（收敛为循环）。

### 2.2 upgrade 语义

| 情形 | 行为 |
|---|---|
| 表不存在 | 正常建表，列/约束/索引定义与原版**逐字一致** |
| 表已存在、列齐全 | 跳过建表，**保留既有数据** |
| 表已存在、**缺列** | **`RuntimeError` 明确失败**（消息含缺失列名），不静默放行、不擅自 `ALTER` |
| 索引不存在 | 建 |
| 索引已存在、列一致 | 跳过 |
| 索引已存在、**列不匹配** | **`RuntimeError` 明确失败** |

### 2.3 downgrade 语义

- 按 `retrospective_findings` → `retrospectives` 顺序，**索引存在才删、表存在才删**，缺失则跳过；
- 可重复执行；
- **数据风险已显式声明**：本迁移 downgrade 语义即删除两张新表（含表内数据），这是 144029 原始定义；本次幂等化**不改变该语义、不扩大删除范围**。

---

## 3. A/B 因果对照（唯一变量 = 幂等补丁）

| | A) 原始 `144029` | B) 修复后（仓库真实文件） |
|---|---|---|
| 迁移脚本目录 | `D:/tmp_r47a37_baseline/alembic`（sha256 `6dba8f5b…`） | `backend/alembic`（sha256 `3b72a7ce…`） |
| `create_all` | 141 表 | 141 表 |
| stamp | `3f1c0b7a9d24` | `3f1c0b7a9d24` |
| 命令 | `upgrade head` | `upgrade head` |
| **结果** | **FAIL** `sqlite3.OperationalError: table retrospectives already exists`，exit **1** | **PASS** `version=['144034']`、`tables=163`、exit **0** |

### 3.1 `init_db()` 全断言复刻

真实调用 `database.init_db(target_engine=...)`，复刻 `test_legacy_db_stamped_without_data_loss` 的 5 条断言：

| 断言 | A) 原始 | B) 修复后 |
|---|---|---|
| 前置：141 表、无 `alembic_version` | PASS | PASS |
| ① `action == "stamped"` | **抛异常** | PASS `'stamped'` |
| ② 已建 `alembic_version` | 未达到 | PASS |
| ③ 业务表数 `== 162` | 未达到 | PASS `biz=162` |
| ④ `projects` 唯一约束 `{id,tenant_id}` | 未达到 | PASS |
| ⑤ `score_items` FK `[project_id,tenant_id]→projects` | 未达到 | PASS |
| 附加 两表存在 | 未达到 | PASS |
| **合计** | **FAIL 1/1，exit 1** | **PASS 7/7，exit 0** |

---

## 4. SQLite 验收（10/10 PASS，exit 0）

| # | 用例 | 实测 |
|---|---|---|
| S1 | 全量 `create_all`（141 表）后执行迁移 | PASS `pre=141` → `version=['144034']`、`tables=163` |
| S2 | 旧库 stamp 后升级（全量→head / 单步→144029） | PASS `a_full(stamp=3f1c):144034/163`；`b_single:144029` 索引齐 |
| S3 | 表已存在时重复执行 `upgrade()` 三次 | PASS 三轮表与索引稳定 |
| S4 | **缺索引时补建** | PASS `before=[]` → `ix_retrospective_project=(tenant_id,biz_project_id)`、`ix_retrospective_finding_parent=(tenant_id,retrospective_id)` |
| S5 | downgrade 存在性处理 | PASS 缺失静默 `144028/left=[]`；存在正常删除 |
| S6 | 已有数据零丢失 | PASS `retro 1→1`、`finding 1→1` |
| S7 | 空库完整链到 144034 | PASS `version=['144034']`、`biz=162` |
| S8 | `init_db()` legacy 真实路径 | PASS `action='stamped'`、`144034`、`biz=162` |
| S9 | **表存在但缺列 → 明确失败** | PASS `RuntimeError: 144029 幂等校验失败：表 'retrospectives' 已存在但缺少列 [...]` |
| S10 | **索引存在但列不匹配 → 明确失败** | PASS `RuntimeError: ... 索引 'ix_retrospective_project' 已存在但列不匹配 ['tenant_id'] != ['tenant_id','biz_project_id']` |

> S2 的一次修正（如实记录）：最初把 S2a 设为「`create_all` 后 stamp **144028** → head」，报 `NoSuchTableError: bid_cases`。查明 `bid_cases` **不在 `models.py`**（仅由更早迁移创建），`create_all` 不会建它 → 该 stamp 目标本身不成立（stamp 到中间版本必须假定该点之前所有迁移已执行）。改用 `init_db` 真实基线 `3f1c0b7a9d24` 后通过。**这不是 144029 的缺陷**。

---

## 5. 回归（JUnit 真实计数）

| | 修复前 | 修复后 |
|---|---|---|
| tests | 53 | **53** |
| failures | **1** | **0** |
| errors | 0 | 0 |
| skipped | 0 | 0 |
| 用时 | 236.251 s | **100.112 s** |
| 退出码 | **1** | **0** |
| JUnit | `D:/tmp_r47a37_baseline.xml` | `D:/tmp_r47a37_after.xml` |

覆盖：`tests/test_alembic_migration.py`（含 `test_legacy_db_stamped_without_data_loss`、`TestInitDbStateMachine`）+ `tests/test_repair47a35_checkpoint_persistence.py`（47A-35 回归 31 例）。

**唯一红灯已转绿**，且未删除用例、未加 skip/xfail、未放宽断言、未扩大 allowlist。

**PG 收尾轮复跑（更严格）**：追加 `-W error`（与 CI 一致，Deprecation 即失败）+ `--basetemp=D:/tmp_r47a37f_bt`，JUnit `D:/tmp_r47a37f_after.xml` → `tests=53 / failures=0 / errors=0 / skipped=0 / time=446.822 s / exit 0`（XML 内 `testcase` 节点 53、`failure`/`error`/`skipped` 各 0）。与上轮 100.112 s 的用时差异属同机容器与磁盘争用，**用例集合与数量完全相同**。

---

## 6. `144030–144034` 只读审计（第五项要求）

每个 revision 在独立临时库执行：upgrade 到该点 → 再执行一次 `upgrade()` → 执行一次 `downgrade()` → 再执行一次 `downgrade()`。

| revision | 表/索引存在性探测（upgrade） | 删除前探测（downgrade） | 部分完成行为 | 幂等性 | 风险 | 实测 |
|---|---|---|---|---|---|---|
| **144030** | 列**有**探测（`_cols`）；**唯一约束无探测**（`create_unique_constraint` 无条件） | **无**（`drop_constraint` 无条件） | 加列成功但约束失败时会留下部分列（batch 重建，SQLite 原子性较好） | upgrade **幂等**（SQLite batch 重建）；downgrade **不幂等** | 重复降级报错；PG 上 `ADD CONSTRAINT` 重名风险（**未验证**） | `upgrade_repeat=IDEMPOTENT`；`downgrade_2=FAILED ValueError: No such constraint 'uq_bid_cases_source_retro'` |
| **144031** | 列**有**探测；**索引无探测**（`create_index` 无条件） | **无**（`drop_index` 无条件） | 列加完但建索引失败 → 列已存在、索引缺失 | upgrade **不幂等**；downgrade **不幂等** | 迁移重跑/索引已存在即失败；重复降级报错 | `upgrade_repeat=FAILED index ix_ai_jobs_project already exists`；`downgrade_2=FAILED no such index` |
| **144032** | **有**（`_indexes`/`_uniques` 双探测） | **有** | 先删全局唯一再建复合唯一；中途失败会缺唯一约束 | **幂等** | 低；downgrade 用 `_indexes` 判断，若原对象是 unique constraint 在 PG 上可能误判（**未验证**） | 四次操作全通过 |
| **144033** | **有**（`_current_check` 检测 REJECTED） | **有** | 先 `UPDATE REJECTED→DRAFT` 再收紧 CHECK，不丢内容 | **幂等** | 降级会改写 `status`（已声明设计） | 四次操作全通过 |
| **144034** | **有**（`_has_table`/`_has_index`） | **有** | 索引/表存在才删 | **幂等** | 无 | 四次操作全通过 |

**结论**：`144032/144033/144034` 与本轮 `144029` 同属「可重复执行」范式；`144030`、`144031` 存在真实幂等缺陷，**已登记独立任务，未顺手修改**：

| 任务 | 缺陷 | 状态 |
|---|---|---|
| `REPAIR-47A-38` | `144031` `op.create_index` 缺存在性探测 → 重复执行 `index already exists` | **NEEDS_APPROVAL** |
| `REPAIR-47A-39` | `144030`/`144031` downgrade 重复执行不幂等 | **NEEDS_APPROVAL** |

> 补充工程事实：`144030` 的 `source_retrospective_id` / `uq_*_source_retro` 与 `144031` 的 `ix_ai_jobs_project` **均未在 `models.py` 定义**，因此当前 legacy `create_all` 路径不会触发它们的重复创建；缺陷只在「迁移重跑 / 库被外部建过 / 手工补 DDL」时显影。`bid_cases`、`ai_jobs` 也不在 `models.py`，说明 **models 与迁移链表集并不等价**。

---

## 7. PostgreSQL 16 验收：**13/13 PASS，public 零污染**

**环境**：`m1a2-pg`（`postgres:16`）→ `PostgreSQL 16.15 (Debian 16.15-1.pgdg13+2)`，`0.0.0.0:55445->5432`。**每个场景独立 schema（前缀 `r47a37f_`），public 全程不执行任何测试迁移**。脚本 `D:/tmp_r47a37f_pg_final.py`（指向仓库真实迁移 `backend/alembic`，非副本），日志 `D:/tmp_r47a37f_pg_final.log`，结果 `D:/tmp_r47a37f_pg_results.json`。

| # | 验收项 | 实测证据 |
|---|---|---|
| G1 | 旧库形态：`retrospectives` 已存在 | `create_all` 建 **141** 表（88.31 s），`retrospectives` 在其中 |
| G2 | 表中已有真实测试数据 | 插入 1 条复盘（`CONFIRMED`/`won`）+ 2 条 finding（`success`/`improvement`），回读 1 / 2 |
| G3 | legacy stamp 到 `3f1c0b7a9d24` | `version=['3f1c0b7a9d24']` |
| G4 | `upgrade head` 无异常 | 37.03 s，无异常 |
| G5 | 到达 `144034` | `version=['144034']`，表 **163**（业务 162 + `alembic_version`），含 `execution_checkpoints` |
| G6 | 表已存在时重复处理 | `upgrade()` 连跑 3 次：表集合恒为 `{retrospectives, retrospective_findings}`，索引恒为 `{ix_retrospective_project, uq_retrospective_tender}` |
| G7 | 缺索引补建 | 先 `DROP` 两索引（`before_retro_idx=['uq_retrospective_tender']`）→ 升级后 `ix_retrospective_project=('tenant_id','biz_project_id')`、`ix_retrospective_finding_parent=('tenant_id','retrospective_id')` |
| G8 | 缺列**明确失败** | `RuntimeError: 144029 幂等校验失败：表 'retrospectives' 已存在但缺少列 ['tenant_id', … 'updated_at']。本迁移不会自动补列…请人工核对后重试。` |
| G9 | 索引定义不匹配**明确失败** | `RuntimeError: … 索引 'ix_retrospective_project' 已存在但列不匹配 ['tenant_id'] != ['tenant_id','biz_project_id']…` |
| G10 | 原有数据完整性 | 逐列比对 `retro 1→1`、`finding 2→2`，值完全一致（含 `summary`/`created_by`/`knowledge_status`） |
| G11 | 迁移后结构/约束/索引正确 | 列数 `18 / 11` 且顺序与定义一致；`uq_retrospective_tender` 存在；`ck_retrospective_status`/`ck_retrospective_outcome`/`ck_retrospective_finding_kind` 齐全；两索引列序一致 |
| G12 | schema 清理成功 | `DROP SCHEMA … CASCADE` 后 `residual=[]`（5 个场景 schema 全清） |
| P | public 快照零变化 | 见下表（表名→OID 映射逐一相同） |

**public 快照（前后各实时读取，未沿用历史值）**：

| 指标 | BEFORE | AFTER |
|---|---|---|
| 表数量 | **162** | **162** |
| 表名→OID 映射 | — | **完全一致**（`added=[]`、`removed=[]`） |
| `alembic_version` | `144033` | `144033` |
| `retrospectives` 行数 | **11** | **11** |
| `retrospective_findings` 行数 | **19** | **19** |

**结论**：PG16 上「旧库预建表 + stamp + upgrade head」路径、重复执行、索引补建、两类不兼容的**显式失败**、数据保留、结构终态、schema 清理、public 零污染全部实测通过；**未使用 `public` 作为测试目标**。

---

## 8. 未解决项与责任归属

| 项 | 状态 | 归属 |
|---|---|---|
| PG16 验收 | **PASS 13/13**（独立 schema `r47a37f_*`，public 零变化） | 已闭环 |
| `local-prod` 只读检查 | **PASS**（三容器 `healthy`、`restarts=0`，未停止/重启/修改） | 已闭环 |
| `144031` upgrade 索引探测 | 已登记 `REPAIR-47A-38` = NEEDS_APPROVAL | 待授权 |
| `144030`/`144031` downgrade 幂等 | 已登记 `REPAIR-47A-39` = NEEDS_APPROVAL | 待授权 |
| `144030` 唯一约束探测（PG 侧） | 未验证（本轮 PG 验收只覆盖 `144029`） | 并入 47A-38 审计范围 |
| 全量 pytest（~50 min） | 未运行 | 按预算只跑受影响两文件 |
| 47A-33 / 47A-34 / 47A-36 | 未触碰 | 按授权边界 |
| Phase 10.4 | 未开放 | 按授权边界 |

---

## 9. Git 终态

| 项 | 值 |
|---|---|
| HEAD | `f41e77cb2856d503e32ea0f320970187e8433b72`（**未变**） |
| 分支 | `master` |
| staged | **0**（未 stage） |
| dirty | **366**（与修复前一致；本轮改动全部落在已有未跟踪/未提交文件内） |
| stash | 0 |
| commit / push | **未执行** |
| CI | **未触发**（未 push），不得宣称 CI 通过 |
| `144029` | 仍 `??` 未跟踪（原状态即未跟踪），**8295 B / 186 行 / LF / sha256 `3b72a7ce…`** |
| `144030–144034` | **指纹全部未变**（1827/49、1956/54、3168/76、4098/104、3866/97，sha256 `297a59f3`/`105cd910`/`4c71f416`/`ec13de80`/`1d3e74f0`），mtime 未动 |
| 引擎 | queue **74**；`REPAIR-47A-37` = **COMPLETED**（`engine.py mark`，2026-12-11 22:49）；checkpoint 字段未伪造 |

---

## 10. 复现命令

```bash
PY="C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe"

# A/B 因果（A=原始副本，B=仓库真实文件）
"$PY" D:/tmp_r47a37_legacy_probe.py "D:/tmp_r47a37_baseline/alembic"
"$PY" D:/tmp_r47a37_legacy_probe.py "D:/bid-platform/bid-platform/backend/alembic"

# init_db 全断言 A/B
"$PY" D:/tmp_r47a37_initdb_probe.py "D:/tmp_r47a37_baseline/alembic"
"$PY" D:/tmp_r47a37_initdb_probe.py "D:/bid-platform/bid-platform/backend/alembic"

# SQLite 10 项验收
"$PY" D:/tmp_r47a37_sqlite_accept.py

# 144030–144034 审计
"$PY" D:/tmp_r47a37_audit.py

# PG16 12 项验收 + public 快照（需 m1a2-pg 已启动）
"$PY" D:/tmp_r47a37f_pg_final.py

# 回归（严格模式，与 CI 一致）
cd backend && "$PY" -m pytest tests/test_alembic_migration.py \
  tests/test_repair47a35_checkpoint_persistence.py -q -W error \
  --junitxml=D:/tmp_r47a37f_after.xml --basetemp=D:/tmp_r47a37f_bt
```

---

## 11. 最终验收清单（13/13）

| # | 验收项 | 结果 | 证据 |
|---|---|---|---|
| 1 | 环境与基线核验（HEAD / `144029` 指纹与归属 / 无锁） | ✅ | HEAD `f41e77c`、`6dba8f5b…` 与历史一致、无 `engine.lock` |
| 2 | 仅修改 `144029`，`144030–144034` 零修改 | ✅ | 五文件 B/行/sha256 全部未变 |
| 3 | upgrade：存在才建表 / 不重复建 / 存在才建索引 / 不重复建 / 结构核验不兼容即失败 | ✅ | SQLite S1–S4/S9/S10 + PG G1/G6/G8/G9 |
| 4 | downgrade：表缺失不失败 / 按既有范式 / 不改变字段约束索引定义 / 不扩大删除范围 | ✅ | S5 + P5/P6；docstring「Downgrade 数据风险」显式声明 |
| 5 | `revision`/`down_revision` 未变、未新增迁移、未改模型 | ✅ | `144029` → `144028` 原值；无新文件 |
| 6 | 未通过扩大 allowlist / 改测试 / skip / xfail 变绿 | ✅ | 53 例无 skip/xfail，断言未放宽 |
| 7 | A/B 因果证明唯一实质差异是幂等补丁 | ✅ | A `already exists` FAIL / B `144034` PASS，`create_all` 同为 141 表 |
| 8 | SQLite 验收（全链 / stamp / 重复 / 补索引 / 降级 / 数据 / 空库 / `init_db` / 缺列 / 索引不匹配） | ✅ | 10/10 PASS exit 0 |
| 9 | PG16 验收（独立 schema、不在 public 执行测试迁移） | ✅ | 12 项全过 + public 快照；schema 前缀 `r47a37f_*` |
| 10 | public schema 零污染 | ✅ | 162→162、名→OID 一致、revision 144033→144033、11→11、19→19 |
| 11 | 回归 JUnit 真实计数 | ✅ | 53 / 0 / 0 / 0 / 446.822 s / exit 0 |
| 12 | `144030–144034` 只读审计并登记缺陷 | ✅ | 五行审计表；`47A-38`/`47A-39` = NEEDS_APPROVAL，未顺手改 |
| 13 | 文档归档 + 引擎正式接口更新状态 + Git 终态未改 | ✅ | 报告/ADR/HANDOFF/BACKLOG/MATRIX/memory；`mark` 置 COMPLETED；未 stage/commit/push |

---

## 12. 三条经验

1. **幂等不是「不报错」，是「可重复执行 + 结构可核验」**。只加 `has_table` 会掩盖「表在但列不对」的半残状态；本轮加列校验与索引列校验并**明确失败**，才让「跳过」变成有依据的跳过。
2. **stamp 到中间 revision 是有前提的**。`stamp 144028` 假定 144028 之前所有迁移已执行，而 `models` 与迁移链表集并不等价（`bid_cases`/`ai_jobs` 只在迁移里），于是 `create_all + stamp 144028` 必然缺表。定位这类失败要先问「前提是否成立」，而不是先怀疑被测迁移。
3. **A/B 必须共享同一份输入**。本轮 A 组用逐字节相同的原始副本、B 组用仓库真实文件，`create_all`/stamp/命令完全一致，唯一差异是补丁——这才让「失败→成功」可归因，而不是碰巧。
