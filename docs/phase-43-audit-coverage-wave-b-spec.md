# Phase 43 — 业务写审计清偿 Wave B（方案生成 / 外部 Agent 协同 / 派发）

> 承接 `docs/phase-42-audit-coverage-spec.md` §5 的 Wave B 建议（29 个写端点）。
> 属工程债清偿，无架构/产品裁决需求。

## 1. 范围与结论速览

| 模块 | 写端点 | 本批处置 |
| --- | --- | --- |
| `external_dispatch.py` | 8 | **路由层全部留痕**（7 个状态流转 + 心跳仅首次） |
| `proposal_generation.py` | 13 | 2 处路由层新增；10 处**服务层已审计**（核实链路）；1 处只读豁免 |
| `external_agent_collaboration.py` | 8 | **服务层已审计**（Gateway `_write_audit` 全覆盖，不重复写） |

**关键发现（改变了本批的判断方式）**：这两个业务域并非「没有审计」，而是
**审计在服务层**——`ExternalAgentGateway` 有 8 个 `_write_audit` 动作、
`ProposalGenerationOrchestrator` 有 9 个、`ProposalAssembler.assemble` 有 1 个。
Phase 40 的盘点脚本只看路由函数体，因此把它们误判为「零审计」。
本批不重复写路由级审计（会造成同一动作两行记录、报表重复计数），而是
**为服务层链路补可执行证明**。

## 2. 交付明细

### 2.1 `external_dispatch.py`（路由层，8/8）

| 端点 | action | 备注 |
| --- | --- | --- |
| `POST ""`（create_dispatch） | `dispatch` | detail 记 task / requested_by / attempt |
| `/{id}/claim` | `claim` | detail 记 executor + dispatch |
| `/attempts/{id}/heartbeat` | `heartbeat_start` | **仅首次 CLAIMED→RUNNING** 落审计 |
| `/attempts/{id}/submit` | `submit` | detail 记 job + digest 前 12 位 |
| `/attempts/{id}/process` | `process` | |
| `/attempts/{id}/deposit-knowledge` | `deposit` | detail 记文档数与 final_version |
| `/attempts/{id}/retry` | `retry` | detail 记来源 attempt 与重试计数 |
| `/attempts/{id}/fail` | `fail` | detail 记失败原因（截断 120） |

**心跳策略（有意取舍）**：heartbeat 是高频 liveness 信号，逐次写审计会污染
`audit_logs`；其「是否存活」证据本就在 `attempt.heartbeat_at` /
`lease_expires_at`。因此只在**状态跃迁那一刻**（CLAIMED→RUNNING）记录
`heartbeat_start`，续约不重复记账。

### 2.2 `proposal_generation.py`（13）

- 路由层新增 2 处：
  - `generate_outlines` → `generate_outlines`（detail 记生成章节数与是否用 LLM）
  - `save_outline` → `outline_confirm` / `outline_update`（**按 `confirm` 区分**：
    确认大纲进入任务包属人工批准动作，与普通改写不可混记）
- 服务层已审计 10 处（守卫逐条断言）：`create_plan` / `generate_sections` /
  `assemble_plan` / `execute_internal` / `execute_external` / `advance_external` /
  `submit_external_result` / `review_section` / `retry_section` / `cancel_section`。
- 只读豁免 1 处：`plan_staleness`（`check_plan_staleness` 无 db 写，POST 仅载请求体）。

### 2.3 `external_agent_collaboration.py`（8，服务层）

Gateway 动作与路由一一对应：`task_submit`（context-package / task 创建共用）/
`task_approved_gate_a` / `task_dispatched` / `task_cancelled` / `task_retried` /
`result_reviewed` / `result_imported_as_draft`，另有 `authorization_denied` 记录越权。

## 3. 顺带修复的真实缺陷

回归暴露：`AttributeError: 'Depends' object has no attribute 'id'`。
根因：部分测试/内部代码**直接调用路由函数**，此时 `user` 形参仍是
`Depends(get_current_user)` 默认值（不是 `User`），Wave A/B 的审计 helper 一律
`user.id` 取值 → 崩溃。

修复：新增 `audit_ops.principal_of(db, tenant_id, user)` —— 仅当 `id` 为 `int`
才解析身份桥，否则返回 `None`（`record_audit` 记 `user_id=None`）。
六处 helper（scorestrategy / workspace / bidops / projects / external_dispatch /
proposal_generation）统一改用它，同时消除了重复的 `resolve_principal` 调用。
**语义保持**：绝不会因取身份失败而冒用他人身份，也不会 500。

## 4. 守卫扩展（`tests/test_phase42_audit_coverage.py`）

1. `COVERED_MODULES`：8 → **11**（新增 Wave B 三模块）。
2. 新增 `SERVICE_LAYER_AUDIT`（18 条）：每条断言三件事——
   ① 路由函数仍在；② 路由体确有对服务方法的调用；
   ③ 服务方法体内确有该 `_write_audit(action=...)` 字面量。
   链路断裂（改方法名、删审计、换调用）→ 测试直接红。
3. `EXEMPT_READ_ONLY` 增 `plan_staleness`，仍要求「无 db.add/commit/delete/flush」。
4. 路由层断言**排除**服务层覆盖与只读豁免的函数（避免双重标准），
   但这两类各自有专门测试，不是放行。

## 5. 数字（口径区分）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | **128**（Phase 42 的 118 + 本批 10） |
| 路由层未留痕 | 91 |
| 其中：服务层已审计（有链路证明） | **18** |
| 其中：只读豁免（自证不落库） | 1（`plan_staleness`） |
| **真实缺口** | **72** |

> 注意：`NO_AUDIT=91` 是**路由层**口径；对外汇报「仍未覆盖」时必须减掉
> 18 条服务层证据与 1 条只读豁免，否则会把已治理的动作算成债务。

## 6. 剩余真实缺口 72 个（Wave C 候选）

| 模块 | 数量 | 说明 |
| --- | --- | --- |
| `tenant.py` | 9 | 租户/组织/成员/资源治理 |
| `governance.py` | 8 | 治理域（需核对是否已有独立治理审计通道，避免双记） |
| `auth.py` | 7 | 会话/用户管理（**禁记密码/令牌等敏感值**） |
| `ai.py` | 6 | AI 配置写入（**api_key 只记「已变更」**） |
| `workflow.py` | 5 | 流程编排 |
| `knowledge` 系（4 文件） | 7 | 知识入库/质量/飞轮 |
| `agent_execution.py` / `agents.py` | 6 | Agent 执行与确认 |
| `flywheel.py` / `capability.py` / `canonical.py` / `business_ai.py` / `platform.py` / `mcp.py` / `ops.py` / `identity_binding.py` / `rbac.py` / `bid_commander.py` / `bid_knowledge_center.py` / `biddoc.py` | 24 | 平台/内部运维面，需先判定「是否应进业务审计」 |

**建议**：Wave C 先做 `tenant` + `governance`（业务可感知、含敏感字段需专门脱敏规则），
`platform`/`mcp`/`ops` 建议单独出「是否纳入业务审计」的判定结论，再决定补或不补。

## 7. 门禁

- Wave B 相关 15 个套件（external_agent_collaboration / e2e_acceptance /
  identity_bridge / import_draft / dispatch_identity_boundary / dispatch_pipeline /
  phase28_external_executor / proposal_external_result / proposal_generation(+api) /
  proposal_outline(+llm) / outline_llm_regression / task_package / phase42 守卫）全绿。
- 后端全量回归：**2759 例 collected，100% 进度 0 F/E**（18m01s）。
- CI（push `ae97b49`）：run **40092989323** —— test / test-postgres / frontend-test /
  docs-gate 全 success，browser-e2e **仅「Upload E2E evidence」失败**（见 §7.1）。
- CI（FULL 门禁 `40095051497`，head `bfb4d58`）：**六 job 全 success**
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build 同步 success。

### 7.1 制品配额事件与门禁语义修正（Phase 43 附带）

- **现象**：`40092989323` browser-e2e 在 `Upload E2E evidence` 步骤失败，
  日志明写 `Failed to CreateArtifact: Artifact storage quota has been hit`
  （GitHub 制品配额，**账户级**）；`Run browser E2E` 本身通过。
- **处置**：证据上传改 `continue-on-error: true` + `retention-days: 14 → 3`。
- **门禁语义未降级**：新增双端守卫（后端 `test_ci_workflow_structure.TestE2EGateIntegrity`
  + 前端 `e2e-isolation.test.js`）——
  「Run browser E2E」步骤**不得** `continue-on-error`；证据上传**必须** best-effort
  且保留期 ≤3 天。前端原守卫是对整个 job 块一刀切（会与本次合理例外冲突），
  已改为按步骤粒度断言（更精确，未放宽）。
- **注意**：制品配额是外部约束，若后续仍报配额，需要清理历史 artifacts，
  本 Phase 不再临时改动门禁语义。
- 前端未改动。
