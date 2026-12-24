# REPAIR-47A-34 — 路由审计助手默认自提交与嵌套提交架构审计（C 类审计）

> 状态：**审计完成 + F-5 编排器嵌套提交修复**（2026-12-24）
> 关联：`REPAIR-47A-23/31` 审计台账、ADR-2026-12-07（D3/D4/D5 = 47A-24/25/26 NEEDS_APPROVAL）、`REPAIR-47A-33`（crud/proposal 已修）。

## 1. 审计口径与总量

- 只读 AST 扫描 `backend/routers/*.py`（41 个含审计调用的路由文件）：
  - 审计助手 **32 个**（`_audit` 系列 + `_audit_write` / `_audit_route` / `_audit_account` / `_write_audit` / `_event` 等）；
    其中 **29 个未暴露/转发 `commit` 参数**（默认经 `audit_write → record_audit` 自提交），仅
    `external_dispatch._audit` 暴露 `commit`；`crud._audit_write`、`proposal_generation._audit_route` 已按 47A-33 加 `commit` 并在路由侧以 `commit=False` 统一提交。
  - 路由审计调用点 **197 个**：
    - **业务本地 commit 之后审计（post-commit）30 处 / 25 函数** —— 与 `test_repair47a23` 的
      `ALLOWED_POST_COMMIT_AUDIT` 台账逐条一致（auth 4 / biddoc 1 / canonical 4 / commercial 3 /
      pricing 3 / selection 8 / sourcing 1 / v11 6）；业务已落库、审计第二次提交 → 假失败/重试重复写风险。
    - **审计先于路由 commit（audit-before-commit）28 处**：`_audit` 默认自提交会把当前 Session 待提交业务一起提交，
      紧随的路由 `db.commit()` 为空操作 —— 单事务成立但提交职责隐式；若之后还有业务改动会被切到第二次提交。
    - **无本地 commit 118 处**：实际是否原子取决于被调用服务是否内部 `commit()`（见下表 business service commits）。
- `import_intel._audit` / `scoring_workbench._audit` 保留 `except` 但记录 ERROR 日志（47A-21 口径，不静默吞）。

## 2. 逐路由审计结果（41 文件）

> business service commits 为路由导入的业务服务模块内 `db.commit()` 计数（已排除 auth/rbac/governance/observability/tenant 等基础设施）。
| router | helper(s) | sites | post-commit | audit-before-commit | no-local-commit | business service commits | 判定/归属 |
|---|---|---:|---:|---:|---:|---|---|
| agent_execution.py | — | 1 | 0 | 0 | 1 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| agents.py | _audit | 3 | 0 | 0 | 3 | agent_confirmation:9 | 含 agent_confirmation（D4） |
| ai.py | — | 1 | 0 | 1 | 0 | rag:2 | E 服务层内部 commit（需 47A-24 架构审批） |
| ai_infra.py | _audit | 1 | 0 | 0 | 1 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| analysis.py | _audit | 10 | 0 | 0 | 10 | analysis_service:9 | E 服务层内部 commit（需 47A-24 架构审批） |
| auth.py | _audit_account,_security_event | 7 | 4 | 0 | 3 | 0 | 路由直写：4 处 post-commit（可纯位移，需安全评审） |
| bid_assembly.py | _audit | 9 | 0 | 0 | 9 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| bid_commander.py | _audit | 1 | 0 | 0 | 1 | business_ai_launcher:1 | E 服务层内部 commit（需 47A-24 架构审批） |
| bid_knowledge_center.py | _audit | 1 | 0 | 0 | 1 | knowledge_traceability:7 | E 服务层内部 commit（需 47A-24 架构审批） |
| biddoc.py | _audit | 1 | 1 | 0 | 0 | rag:2 | D4 外部副作用（47A-25） |
| bidops.py | _audit | 10 | 0 | 0 | 10 | enterprise:6 tender:5 | E 服务层内部 commit（需 47A-24 架构审批） |
| business_ai.py | _audit | 1 | 0 | 0 | 1 | business_ai_launcher:1 | E 服务层内部 commit（需 47A-24 架构审批） |
| canonical.py | _audit | 7 | 4 | 0 | 3 | canonical_bridge:2 canonical_cutover:1 | E 服务层 commit（47A-24/26） |
| capability.py | _audit | 2 | 0 | 0 | 2 | capability:2 enterprise:6 strategy:9 | E 服务层内部 commit（需 47A-24 架构审批） |
| commercial.py | _audit | 3 | 3 | 0 | 0 | 0 | ADR：A 可修但留 D3 裁决 |
| crud.py | _audit_write | 8 | 0 | 8 | 0 | analysis_service:9 canonical_cutover:1 scoring:4 | 已修（47A-33） |
| external_dispatch.py | _audit | 10 | 2 | 9 | 1 | flywheel:2 job:3 platform_executor:3 result_pipeline:2 | D4 外部派发（47A-25） |
| flywheel.py | _audit | 3 | 0 | 0 | 3 | flywheel:2 tender:5 | E 服务层内部 commit（需 47A-24 架构审批） |
| identity_binding.py | — | 2 | 0 | 2 | 0 | identity_binding:4 | E 服务层内部 commit（需 47A-24 架构审批） |
| import_intel.py | _audit | 3 | 0 | 0 | 3 | import_intel_service:5 | E 服务层内部 commit（需 47A-24 架构审批） |
| inquiries.py | _audit | 7 | 0 | 7 | 0 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| knowledge.py | — | 1 | 0 | 0 | 1 | legacy_rag:1 rag:2 | E 服务层内部 commit（需 47A-24 架构审批） |
| logistics.py | _audit | 3 | 0 | 3 | 0 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| matches.py | — | 1 | 0 | 0 | 1 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| mcp.py | _audit | 6 | 0 | 0 | 6 | mcp_tools:3 | E 服务层内部 commit（需 47A-24 架构审批） |
| milestones.py | _audit | 9 | 0 | 9 | 0 | reminder_service:1 | E 服务层内部 commit（需 47A-24 架构审批） |
| ops.py | — | 1 | 0 | 1 | 0 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| platform.py | — | 1 | 0 | 1 | 0 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| pricing.py | _audit | 13 | 3 | 0 | 10 | quote_service:10 | E 服务层 commit（47A-24） |
| projects.py | — | 4 | 0 | 4 | 0 | canonical_bridge:2 | E 服务层内部 commit（需 47A-24 架构审批） |
| proposal_generation.py | _audit_route | 2 | 0 | 2 | 0 | business_ai_launcher:1 proposal_assembler:1 proposal_generation_orchestrator:19 proposal_quality_gate:1 | 已修（47A-33） |
| retrospective.py | _audit | 8 | 0 | 0 | 8 | retrospective_service:10 | E 服务层内部 commit（需 47A-24 架构审批） |
| scorestrategy.py | _audit | 14 | 0 | 1 | 13 | enterprise:6 scoring:4 strategy:9 tender:5 | E 服务层内部 commit（需 47A-24 架构审批） |
| scoring_workbench.py | _audit | 4 | 0 | 0 | 4 | scoring_workbench:4 | E 服务层内部 commit（需 47A-24 架构审批） |
| selection.py | _audit | 11 | 8 | 0 | 3 | selection_service:4 | E 服务层 commit（47A-24） |
| solution_templates.py | — | 1 | 0 | 0 | 1 | builtin_templates:1 | E 服务层内部 commit（需 47A-24 架构审批） |
| sourcing.py | — | 1 | 1 | 0 | 0 | selection_service:4 | ADR：A 可修但留 D3 裁决（跨域） |
| tenant.py | _audit | 5 | 0 | 1 | 4 | 0 | 路由单提交/无业务服务提交（基本原子，建议显式 commit=False） |
| v11.py | _audit | 8 | 6 | 0 | 2 | doc_autofill:5 tender:5 | D5 兼容层（47A-26） |
| workflow.py | _audit | 3 | 0 | 0 | 3 | agent_confirmation:9 task_package:1 | 含 agent_confirmation（D4） |
| workspace.py | _audit | 10 | 0 | 0 | 10 | enterprise:6 job:3 result_pipeline:2 review:1 simulation:1 solution:5 tender:5 | E 服务层内部 commit（需 47A-24 架构审批） |

## 3. 分类结论与处置建议

### 3.1 已修（47A-33）：`crud.py`（8 处） + `proposal_generation.py`（2 处）
- 统一 `flush → audit(commit=False) → 单次 commit`，见 `docs/API_BATCH7_REPAIR47A33.md`。

### 3.2 本轮修复（F-5）：`proposal_generation_orchestrator.py` 嵌套提交
- 原链路：`advance_section_external` → `ExternalAgentGateway.import_result_as_draft()`（同一 Session 内
  `self.db.commit()` 于 L809）→ 返回后继续改 `st` → `_write_audit` → `self.db.commit()`，事务被切两段，
  审计仅覆盖后半段。
- 修复：`import_result_as_draft(..., commit: bool = True)` 新增可选 `commit`（默认 True 保持既有直接调用语义）；
  编排器调用传 `commit=False` → 网关内 `flush`（草稿 + 其审计 flush）→ 编排器更新 `st` + `_write_audit`
  → **单次 `self.db.commit()`** 原子提交。Gate B 失效复位的无条件 commit（L737，随后 409）保留。
- 测试：`test_repair47a34_nested_commit_guard.py`（2 例静态守卫）；`test_proposal_generation.py` /
  `test_proposal_generation_api.py` / `test_external_agent_identity_bridge.py` **56 passed**；
  `test_external_agent_service_boundary_c519.py` 通过（含 gateway import 路径）。

### 3.3 剩余 30 处 post-commit 站点（与 47A-23 台账一致；需按 ADR 分类处置）
| 分组 | 文件 / 站点 | 依赖模块 commit | 处置 |
|---|---|---|---|
| B-D3/E（服务层内部 commit） | `canonical.py` 4（canonical_bridge 2 / canonical_cutover 1）、`pricing.py` 3（quote_service 10）、`selection.py` 8（selection_service 4） | 有 | **47A-24 / 26 NEEDS_APPROVAL**：先把服务改「只 flush、端点统一 commit」 |
| D5/E（兼容层） | `v11.py` 6（create_artifact/decide×2/submit/result/create_quote_snapshot；含 doc_autofill/tender 内部 commit） | 有 | **47A-26 NEEDS_APPROVAL**：与 canonical 语义对齐（flush + 移 refresh） |
| D4/D（外部副作用） | `biddoc.py::analyze` 1（LLM/文件解析不随 DB 回滚）；另 `agents.py`/`workflow.py` 走 `agent_confirmation`（9 commits）、`external_dispatch.py`（flywheel/job/platform_executor commit + 外部派发） | 有/外部 | **47A-25 NEEDS_APPROVAL**：outbox / 补偿状态机 |
| A（可纯位移，未修） | `commercial.py` 3（service 0 commit，ADR 记「合规留痕口径待业务确认」）；`sourcing.py::add_to_selection` 1（跨域寻源→选型，与 selection 一并评审） | 0 / selection 4 | 按 ADR §5 留 D3 一并裁决 |
| 路由直写（可纯位移，待安全评审） | `auth.py` 4（change_password/create_user/update_user/delete_user）；`login/refresh/logout` 3 处无本地 commit（`_audit_account` 自提交单事务） | 0 | 建议先补 auth 模块回归/安全评审后迁移 `flush + audit(commit=False) + 单次 commit` |

### 3.4 其余 118 处无本地 commit 站点
- 若路由导入的业务服务模块**有内部 commit**（analysis_service 9、retrospective_service 10、quote_service 10、
  selection_service 4、import_intel_service 5、scoring_workbench 4、knowledge_traceability 7、solution 5、
  enterprise/tender/bidops、workspace 多服务 23、scorestrategy 多服务 24 等）→ 业务已在服务层提交，`_audit`
  自提交为第二次提交，**同样属于 47A-24/25/26 的 E/D 类**（见上表「E 服务层内部 commit」行）。
- 少数无业务服务 commit 的路由（`agent_execution` / `ai_infra` / `bid_assembly` / `matches` / `ops` / `platform` /
  `projects`? 等）：`_audit` 自提交是当前唯一提交点，单事务成立；仍建议后续统一迁移到
  `commit=False + 显式单次 commit`，避免「审计助手提交业务」的隐式契约。

## 4. 守卫/台账同步说明（诚实边界）

- 仓库内已跟踪门禁：`test_repair47a23` 相关 allowlist 仍与 30 处 post-commit 站点一致；本轮未改业务路由。
- 工作树中 `backend/tests/audit_guard.py`、`test_repair47a31_audit_coverage_matrix.py`、`test_repair47a23_audit_transaction.py`
  为前序会话**未跟踪**文件，其中 R6 台账仍按 47A-33 之前 10 处 C 类断言，故 47A-33 后本地会红；未擅自纳入本次提交，
  建议单独立项同步并纳入版本控制。
- `local-prod` 全程未触碰；本轮仅改 orchestrator/gateway + 测试 + 文档。

## 5. 验证与证据

- 静态守卫新测试 2 passed；proposal/gateway 相关 56 passed；`test_repair47a33_audit_atomicity.py` 9 passed（回归）。
- 真实 CI（`148ce00`，FULL gate run `51553551228`）：**success 6/6** —— Full `4091 passed / 1 skipped`（811.35s）、
  Strict `-W error` `4091 passed / 1 skipped`（800.86s）、browser-e2e 103 passed、frontend 456 passed、PG-SMOKE ALL PASSED、docs-gate。
  注：attempt1/2 的 `test` 在慢 runner 上撞 30 分钟 job 超时被取消（非用例失败），attempt3 通过（28m59s 总时长内）。
- 证据：`C:/Users/louka/c3_follow21/repair47a34/`（`route_audit_inventory.json`、`table.md`、`audit_routes.py`、
  `tests_orch.log`、`tests_boundary.log`、`ci_run.log`、`SHA256SUMS`）。
