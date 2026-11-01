# V1.4.0 封印决策包（W2-E05 准备稿）

> **文档编号**：V140-SEAL-DECISION-PACKAGE-001
> **性质**：**决策准备稿（PROPOSAL）**，不是授权。本文件不执行任何 `VERSION` bump / tag / push / 发布动作。
> **基线**：`HEAD = 0a1146a`（本地优先模式，`master`）；最近发布标签 `v1.2.1`。
> **生成日期**：2026-11-01
> **依据**：`docs/wave2/WAVE2-PRD.md` C2 / P6（WAVE2 目标版本 = **V1.4.0**，实现轮封印时才 bump）、`docs/wave2/WAVE2-DEVELOPMENT-ROADMAP.md` §2.6 W2-E05（封印决策包：bump / tag / push 候选，需 Controller 显式授权后才执行）。

---

## 0. 边界（先读）

| # | 约束 |
|---|------|
| 1 | 本文只**准备**决策，不执行。`VERSION` / `package.json` / `main.py` / `CHANGELOG` 均未被修改。 |
| 2 | 未创建任何 tag，未 push 任何引用。 |
| 3 | 执行需 Architecture Controller 显式授权（§7 逐条授权项）。 |
| 4 | 本地优先模式仍有效：远程 CI 不作前置门禁；但 **tag push 会触发 `release.yml`**，其 provenance 步骤要求同 SHA 的 `workflow_dispatch` FULL gate 通过（见 §6），故 tag 的**推送**与 bump 的**执行**必须分开授权。 |

---

## 1. 版本真值现状（只读实测，2026-11-01）

### 1.1 四元组一致性

`scripts/verify_release.py` 强制校验四元组（strict SemVer + 三处字符串相等 + CHANGELOG 段存在 + tag 名匹配）。实测：

| 出处 | 当前值 | 是否受 `verify_release` 强制 | 备注 |
|------|--------|------------------------------|------|
| `VERSION` | `1.2.1` | ✅ 权威源 | 无尾随内容 |
| `frontend/package.json` → `version` | `1.2.1` | ✅ | |
| `backend/main.py` → `FastAPI(version=...)`（L198） | `1.2.1` | ✅ 正则 `\bversion\s*=\s*["']…` | 首个匹配即被采用 |
| `CHANGELOG.md` → `## [<version>]` | `## [1.2.1]` | ✅ 段存在性 | |
| `frontend/package-lock.json` | `1.2.1`（**2 处**：根 `version` + `packages[""].version`） | ❌ 不校验 | 公约要求同步，否则 `npm ci` 元数据漂移 |
| `backend/tests/test_release_contract.py` L43 | `validate_release(REPO_ROOT, "v1.2.1") == "1.2.1"` | ✅ **测试自身**是门禁 | 封印时必须同步，否则全量套件红 |

**结论：当前四元组自洽于 `1.2.1`。** 封印到 1.4.0 需同时改动上表 6 处（4 强制 + 1 公约 + 1 测试）。

### 1.2 已发布标签与 CHANGELOG 段

- 本地标签：`v1.2.1` / `v1.2.0` / `v1.1.0` / `v1.0.0`（**无 `v1.3.x`**）。
- CHANGELOG 已发布段：`[1.2.1]` / `[1.2.0]` / `[1.1.0]` / `[1.0.0]`。
- `[Unreleased]` 现存 **37 条**（`### Governance` 2 条规划记录 + `### Added` 35 条实现记录）。

### 1.3 未受约束但需评估的版本引用（不属封印必改）

| 位置 | 内容性质 | 建议 |
|------|----------|------|
| `docs/roadmap.md` | 历史演进叙述提到 1.2.1 | 封印后可选择性同步（非门禁） |
| `docs/PROJECT_STATUS.md` L3 | 「Current Authority — V1.2.0 RC Governance Seal」 | **已陈旧**（早于 v1.2.1），建议封印时一并校准 |
| `backend/routers/bidops.py` / `tests/test_bidops.py` 注释 | 「V1.2.1 交付安全项 D2③」 | **历史事实，禁改** |
| `backend/tests/test_ci_workflow_structure.py` 注释 | 「v1.2.1 标签首次真实触发即暴露存量缺陷」 | **历史事实，禁改** |
| `DELIVERY_READINESS_AUDIT_001*.md` | 历史审计报告 | **禁改** |

---

## 2. 候选版本号与 SemVer 依据

**候选：`1.4.0`（minor bump）**

依据：
1. WAVE2 目标版本在 PRD 中两处硬锚定（C2「WAVE2 目标版本 = V1.4.0」；P6「实现轮（R2）封印时才 bump 至 1.4.0」）。
2. 变更性质为**新增能力（additive）**：8 个 Wave2 C-5 分片（**新增表 4 张**：`mcp_tool_versions` / `mcp_tool_dependencies` / `ai_tenant_budgets` / `context_cache`；**新增迁移 6 个**：`143001`、`143002`、`144001`–`144004`；新增端点若干）+ Phases 38–64（时间线、物流、问询函、废标自查、倒计时、审计覆盖 Wave A–G、AI 可观测、模板包等），**无破坏性契约变更**；DB 全部为 additive 迁移（加表/加列，业务表数 129 → 133），无删列无改语义 → 符合 SemVer `MINOR`。
3. **1.3.0 跳号属既定计划**（无 `v1.3.0` 标签、无 `[1.3.0]` 段）。若 Controller 要求最小步进，替代候选为 `1.3.0`；但该选择与 PRD 锚定值冲突，**推荐 1.4.0**。

**不做 2.0.0 的理由**：无 breaking change；`LEGACY_PROJECT_CANONICAL` 409 等收敛闸门是**能力新增**而非兼容性破坏（legacy 数据未删，仅写路径显式拒绝）。

---

## 3. 封印执行清单（bump 部分，需授权后按序执行）

| # | 文件 | 改动 | 校验方式 |
|---|------|------|----------|
| E1 | `VERSION` | `1.2.1` → `1.4.0` | `python scripts/verify_release.py`（无 `--tag` 时应通过） |
| E2 | `frontend/package.json` | `version` → `1.4.0` | 同上 |
| E3 | `frontend/package-lock.json` | **2 处** `version` → `1.4.0`（根 + `packages[""]`） | `node -e "require('./frontend/package-lock.json')"` + grep 复核 |
| E4 | `backend/main.py` L198 | `version="1.4.0"` | 同上 |
| E5 | `CHANGELOG.md` | 新建 `## [1.4.0] — 2026-11-0X` 段，把 `[Unreleased]` 的 37 条**迁入**（`[Unreleased]` 头保留空段供后续）；顺带把 Wave2 C-5 条目按 **5.1→5.8 顺序**归位（当前 5.4/5.5/5.6/5.3/5.2 顺序错乱，属文档缺陷） | `verify_release.py` 段存在性 + 人工顺序核对 |
| E6 | `backend/tests/test_release_contract.py` L43 | `"v1.2.1"` / `"1.2.1"` → `"v1.4.0"` / `"1.4.0"` | 该测试单跑通过 |
| E7 | `docs/PROJECT_STATUS.md` L3 | 「V1.2.0 RC Governance Seal」→ 与封印版本/日期一致 | 人工核对（非门禁） |

**E1–E6 完成后必须重跑的门禁**：`verify_release.py`（无 tag）+ `test_release_contract.py` + backend full + strict + compileall + 前端 tsc/vitest/build + E2E（bump 触及 `main.py` 与前端元数据，不可只跑单测）。

---

## 4. Tag 方案（需独立授权）

**候选：annotated tag `v1.4.0`，指向封印提交（E1–E7 的 commit）**

- 命名必须 `v1.4.0`（`verify_release --tag` 强校验 `tag == f"v{version}"`）。
- 注释建议：`V1.4.0 — WAVE2 seal (Phases 38–64 + Wave2 C-5.1..C-5.8)`。
- **本地创建 tag 与推送 tag 是两个授权项**（见 §6 与 §7）。

---

## 5. Push 方案与本地优先模式约束

| 步骤 | 动作 | 前置条件 |
|------|------|----------|
| P1 | `git push origin master` | GitHub Actions 账单解除（否则 CI 无法运行，且历史 #648 仍待补跑） |
| P2 | `workflow_dispatch` 触发 FULL gate（exact SHA） | P1 完成；取 run id + 逐 job conclusion |
| P3 | `git push origin v1.4.0` | **P2 的 FULL gate 必须 success**——`release.yml` 的 provenance 步骤以 `event=workflow_dispatch` 的同 SHA run 为凭（`scripts/release_full_gate_verify.py`），无合格 run 则 release job 必失败 |

> 若在账单未解除时推送 tag，`release.yml` 会在 provenance 步骤失败（与 v1.2.1 首次触发暴露的存量缺陷同型）。因此**推荐顺序 = P1 → P2 → P3**，不跳步。

---

## 6. 门禁证据汇总（本地优先模式，截至 `0a1146a`）

### 6.1 Wave2 C-5 分片链基线演进（每片 = 契约测试 + 迁移例精确对账）

| 分片 | 裁决 | 实现提交 | 业务表数演进 | backend full（统一口径可复核） |
|------|------|----------|--------------|-------------------------------|
| C-5.1 MCP Tool Ecosystem | D-09 | `3af0db1` | **129 → 130**（迁移 143001 `mcp_tool_versions`） | 见该条 CHANGELOG（口径与后续不统一，见下注） |
| C-5.2 Dependency Graph | D-10 | `ecab438` | **130 → 131**（143002） | 3015（2994 基线 + 20 契约 + 1 迁移例） |
| C-5.3 Composition | D-11 | `afaa73a` | 131（不建新表） | 3037（3015 + 22 契约） |
| C-5.4 Token Budget | D-12 | `2786370` 起 6 提交 | **131 → 132**（144001） | 3074（3037 + 36 契约 + 1） |
| C-5.5 Multi-Provider Routing | D-13 | `44e602d`→`89850f9` | 132（144002 加列） | 3129（3074 + 54 契约 + 1） |
| C-5.6 Context Intelligence | D-14 | `e3517e7`→`4de7b41` + `9c39d61` | **132 → 133**（144003 加表） | 3162（3129 + 32 契约 + 1） |
| C-5.7 Human Gate 批处理 | D-16 | `a4d109b`/`f48e2d5`/`557cd7a` | 133（零迁移） | 3196（3162 + 33 契约 + 1） |
| C-5.8 版本级权限 | D-17 | `310c177`/`c2f881b`/`0a1146a` | 133（144004 加列） | **3216**（3196 + 19 契约 + 1） |

> **注**：C-5.1 条目内自述的 full 计数使用当时的子集口径（与 C-5.2 起统一的「full 全量 + 精确对账」口径不可直接比较），故本表从 C-5.2 起列可复核值，C-5.1 以**表数演进**为准。上表全部数字均可在 `CHANGELOG.md` 对应条目内逐字复核。

### 6.2 最新一轮全量门禁（`0a1146a`，2026-10-31）

| 门禁 | 结果 |
|------|------|
| backend full（`tests agent_governance/__tests__`） | **3216 passed / 0 failed**（15m57s，exit 0） |
| backend strict（CI 同款 `-W error` + 三忽略） | **3216 passed / 0 failed**（16m54s，exit 0） |
| compileall | exit 0 |
| PG16 pg_smoke | **ALL PASSED**（**133 表**零漂移；144003/144004 downgrade/re-upgrade 对称；seed/飞轮幂等） |
| 前端 tsc / vitest / vite build | exit 0 / **419 passed**（35 files）/ exit 0 |
| 本地全量 Browser E2E | **98 passed（4.7m）零失败**（exit 0） |
| local-prod 真实冒烟（`c2f881b` 重建） | Part B 8/8 + Part A 8/8（含 fail-closed 403） |

### 6.3 变更规模

`git rev-list --count v1.2.1..HEAD` = **114 提交**；`[Unreleased]` = **37 条**（Governance 2 + Added 35）；迁移链 `144001`–`144004` 及 Phases 38–64 期间迁移均已在 PG16 全链验证。

---

## 7. 未决项与豁免（封印不阻塞，但须如实记录）

| # | 项 | 状态 | 影响 |
|---|----|------|------|
| 1 | **D-15**：`context_cache` / `agent_context_snapshots` 的 `project_id` FK→legacy `projects.id`，canonical 租户无 legacy 行 | 待裁（未授权未动） | cache/versioning 写路径生产不可达；读/失效端点正常。无生产写侧调用方，不阻塞 |
| 2 | **多级审批工作流**（C5 §3.5 Approval Workflow） | 暂缓（D-16 ④） | 全仓零流程定义数据 = 虚构能力 |
| 3 | **Self-Optimization 自动改选工具**（C5 §3.1） | 待裁 | 自治行为变更，改变执行确定性与审计可复现性 |
| 4 | **`agent_tasks.request_id`** PG `NOT NULL` vs ORM 未声明 `nullable=False` | 待裁（Phase C-2 存量漂移） | 本地造数已撞 `NotNullViolation`；SQLite 夹具不暴露 |
| 5 | **tenant 3 `biz_admin` 无 `mcp.manage`** | 待裁 | 生产侧无法自助登记工具版本（403 fail closed 正确生效） |
| 6 | **单条 approve/reject 端点缺 RBAC 权限点** | 待裁（存量缺口） | 仅会话鉴权；批处理端点沿用同口径 |
| 7 | **`routers/api_bid_workflow.py` 孤儿模块 import 断裂** | 待裁 | 未挂载，无运行影响 |
| 8 | **远程 CI 全量核验** | 暂缓（#648） | 账单解除后按 §5 P1–P3 补跑 |

---

## 8. 逐条授权请求（HARD STOP — 未获授权不执行）

| 授权项 | 内容 | 影响面 |
|--------|------|--------|
| **A1** | 执行 §3 的 E1–E7（bump 到 `1.4.0` + CHANGELOG 迁段 + 测试断言 + 状态文档校准），并重跑 §3 末尾列出的全部门禁 | 6 个文件 + 1 个测试；零运行行为变更（仅版本元数据与文档） |
| **A2** | 创建 annotated tag `v1.4.0` 指向 A1 的提交（**仅本地，不推送**） | 新增 1 个本地引用 |
| **A3** | `git push origin master` + `git push origin v1.4.0` + 触发 `workflow_dispatch` FULL gate 并核验逐 job conclusion | 远程仓库与 CI（**需账单先解除**） |
| **A4** | 前述任一项都不做，改为其它方向（请指定） | — |

---

## 9. 推荐路径

**A1 + A2（本地封印），A3 待账单解除后执行。**

理由：A1/A2 零运行风险、可在本地完整验证（`verify_release.py` + `test_release_contract.py` + 全量门禁），且把「版本一致」这一长期事实固化到仓库；A3 涉及远程与 CI，受账单阻断（#648），不宜与代码封印绑在同一次授权内。

---

## 10. 执行记录（A1 + A2 已授权并执行，2026-11-01）

- **授权**：用户 2026-11-01 明确「A1 + A2」。
- **A1（bump）已执行** —— 封印提交 **`7af3266`**（`chore(release): V1.4.0 封印`，7 files +22/−15）：
  - E1 `VERSION` = `1.4.0`；E2 `frontend/package.json` = `1.4.0`；
  - E3 `frontend/package-lock.json` **仅 root 与 `packages[""]` 两行**（实测该文件存在**第三处** `"version": "1.2.1"`，属依赖 `node_modules/source-map-js@1.2.1` —— **严禁改动**，已用断言固定并验证依赖值未变）；
  - E4 `backend/main.py` `FastAPI(version="1.4.0")`；
  - E5 `CHANGELOG.md`：新增 `## [1.4.0] - 2026-11-01`（含 WAVE2 seal 概要）+ `[Unreleased]` 清空 + **Wave2 C-5 条目按 5.1→5.8 归位**（原序 5.8/5.7/5.4/5.5/5.6/5.3/5.2/5.1 错乱已修正）；
  - E6 `backend/tests/test_release_contract.py` 断言与注释同步 `v1.4.0`；
  - E7 `docs/PROJECT_STATUS.md` Current Authority 校准为 `V1.4.0 Seal (2026-11-01)`。
- **A1 门禁（全部实测）**：
  | 门禁 | 结果 |
  |------|------|
  | `verify_release.py`（无 tag / `--tag v1.4.0`） | 均 `release contract valid: v1.4.0`（exit 0） |
  | `test_release_contract.py` | **10 passed** |
  | backend full | **3216 passed / 0 failed**（22m08s，exit 0） |
  | backend strict（`-W error` + 三忽略） | **3216 passed / 0 failed**（32m11s，机器负载偏高） |
  | compileall | exit 0 |
  | PG16 pg_smoke | **ALL PASSED**（**133 表**；downgrade/re-upgrade 对称） |
  | 前端 tsc / vitest / build | exit 0 / **419 passed**（35 files）/ exit 0 |
  | 本地全量 E2E | **98 passed（7.6m）零失败**（exit 0） |
- **A2（本地 tag）已执行**：annotated tag **`v1.4.0`** → `7af3266eadf7d9b44cd968ba5be052172d45bf9a`（`git cat-file -t` = `tag`；`git describe --exact-match --tags HEAD` = `v1.4.0`）。**未推送**：`master` 本地领先 25 提交，远程无 `v1.4.0`。
- **未执行（待 A3 授权 + 账单解除）**：`git push origin master` → `workflow_dispatch` FULL gate（exact SHA）→ `git push origin v1.4.0`。
- **回退方式（如需）**：`git tag -d v1.4.0` + `git revert 7af3266`（版本元数据回 1.2.1；无运行行为影响）。
