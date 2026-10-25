# Phase 46 — 审计清偿 Wave E（工作流 / RAG 同步 / RBAC 治理通道）

> 前置：`docs/authorization-decisions-v1.2.md` D-04——用户授权本轮先推进 Wave E 工程债。
> 范围：`rbac.py` 4 + `workflow.py` 5 + 知识系 7（`knowledge` / `api_bid_knowledge` /
> `knowledge_flywheel` / `knowledge_quality`）= 16 个写端点。

## 1. 处置分类（16/16）

### 1.1 路由层新增 AuditLog（4 处）

| 端点 | action | detail（脱敏） |
| --- | --- | --- |
| `POST /api/workflow/run` | `run` | `workflow=… run=… succeeded=…`，**不记 input 内容** |
| `POST /api/workflow/confirmations/prepare` | `confirmation_prepare` | `workflow=… run=… node=…`，**不记工具参数** |
| `POST /api/workflow/confirmations/execute` | `confirmation_execute` | 加 `confirmation=…`，结果仍为 Recommendation |
| `POST /api/knowledge/rag/sync` | `sync`（`entity_type=rag_sync`） | 只记返回字段名，**不记语料内容** |

> 为何 run 也要留痕：它会创建 run 级 `AITaskPackage`（真实 Task Scope），
> 属可追溯的执行动作；evidence 与「试运行无业务副作用」并不冲突——审计表
> 不是业务状态（见 §4 对既有测试的精确化）。

### 1.2 RBAC 走治理事件通道（2 处）

`create_role_api` → `governance.create_tenant_role` → `GovernanceEvent(tenant.role_created)`；
`assign_perm_api` → `governance.grant_role_permission` → `tenant.role_permission_granted`。
与 Phase 44 的治理域同一通道，**不重复写 AuditLog**，由 `SERVICE_LAYER_AUDIT` 三段链路证明。

### 1.3 恒 403 非写（2 处）

`delete_role_api`、`revoke_perm_api` 首条语句即 `raise 403`（需专用治理流程）
→ `ALWAYS_FORBIDDEN` 守卫：首条必须是 `raise`，且函数体无 `db.add/commit/delete/flush`。

### 1.4 只读豁免（8 处）

| 端点 | 依据 |
| --- | --- |
| `workflow/validate` | 纯定义校验（`_runnable_definition`），不落库 |
| `workflow/templates/{id}/instantiate` | 只返回定义体，不落库 |
| `api_bid_knowledge` 三个（cases/rank、solutions/discover、solutions/draft） | `BidCaseRetriever` / `SolutionReuseEngine` 全文件 **0 处 db 写入** |
| `knowledge_flywheel` 两个（feedback、experience） | `KnowledgeFlywheelRuntime` 全文件 0 处 db 写入 |
| `knowledge_quality/evaluate-retrieval` | `KnowledgeQualityEvaluation` 全文件 0 处 db 写入 |

## 2. 功能观察项（本 Phase 不修，登记 backlog）

上述 6 个「知识系」端点在**当前实现中不持久化任何结果**：

- `submit_knowledge_feedback`：反馈未落库（调用后无记录可查）
- `extract_bid_experience`：经验抽取结果未落库
- `evaluate_retrieval_quality`：评估结果未落库

这不是「已经合规」，而是**功能缺口**。守卫注释已显式标注：
一旦这些端点改为落库，必须删除只读豁免并补审计，否则守卫会红。

## 3. 数字（口径）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | **147**（Wave D 的 143 + 本批 4） |
| 路由层未留痕 | 72 |
| 其中：服务层已审计（链路证明） | 36（Wave B 18 + Wave C 治理 8 + tenant 转发 2 + RBAC 2 + proposal 6… 见下注） |
| 其中：治理/安全事件留痕 | 1 |
| 其中：恒 403 非写 | 4（tenant 2 + rbac 2） |
| 其中：只读豁免 | 12 |

> 为避免口径漂移，逐模块解释求和 = **49**：
> proposal_generation 11（10 服务层 + 1 只读）、external_agent 8（服务层）、
> governance 8（服务层）、rbac 4（2 服务层 + 2 恒 403）、tenant 4（2 服务层 + 2 恒 403）、
> ai 3（只读）、api_bid_knowledge 3（只读）、knowledge_flywheel 2（只读）、
> projects 2（只读）、workflow 2（只读）、knowledge_quality 1（只读）、matches 1（只读）。
> **真实缺口 = 72 − 49 = 23**。

## 4. 既有测试的精确化（未放宽契约）

`tests/test_bid_workflow_templates.py::TestNoPersistence` 原断言「instantiate + run 后
所有表行数零变化」（含 `audit_logs`）。本批新增 run 审计后该断言必然失败。

处置：**不放宽业务表约束**，只把 `audit_logs` 单列并断言 `+1`，其余表仍要求
`after == before`（含 `ai_task_packages` 的既有 `+1` 预期）。语义更精确：
「工作流试运行不产生业务副作用，但必须留 1 条执行审计」。

## 5. 剩余真实缺口 23（Wave F）

| 模块 | 数量 | 初判 |
| --- | --- | --- |
| `agent_execution.py` / `agents.py` | 3 / 3 | 业务可感知（Agent 执行与确认）→ 需查 `ExecutionPersistence` 是否已留痕，否则补 |
| `flywheel.py` | 3 | 业务可感知（飞轮编排） |
| `business_ai.py` | 2 | 业务可感知（AI 执行投影） |
| `capability.py` | 2 | 能力目录写入 |
| `biddoc.py` | 1 | 招标文件解析写入 |
| `canonical.py` | 1 | 单轨化投影写入 |
| `platform.py` | 2 | **平台运维面**：先判定是否纳入业务审计 |
| `identity_binding.py` | 2 | 身份绑定：安全相关，建议纳入（可走 GovernanceEvent） |
| `mcp.py` / `ops.py` | 1 / 1 | 平台运维面：先判定 |
| `bid_commander.py` / `bid_knowledge_center.py` | 1 / 1 | 单点补齐 |

**建议**：Wave F 先做 `agent_execution`/`agents` 6 + `flywheel` 3 + `business_ai` 2 +
`biddoc`/`canonical` 2 + `capability` 2 = 15（业务可感知），
`platform`/`mcp`/`ops` 4 与 `identity_binding` 2、`bid_commander`/`bid_knowledge_center` 2
先出「是否纳入业务审计」判定，再决定补或不补 → 收敛到 0 或显式白名单。

## 6. 门禁

- 新增 `tests/test_phase46_wave_e_audit.py`（5 例）：角色创建/授权写治理事件；
  删除/撤销恒 403 且 `AuditLog` 零新增；workflow run 落 AuditLog 且 **detail 不含 input 内容**；
  RAG 同步落 AuditLog。
- 回归：`test_workflow_api` / `test_bid_workflow_templates` / `test_workflow_agent_tools` /
  `test_rbac` / `test_knowledge_products` / `test_legacy_rag` / `test_governance_security` /
  `test_phase42_audit_coverage` / `test_phase46_wave_e_audit` 全绿。
- 后端全量回归：**2803 例 collected，无失败**（20m41s）。
- CI（push `da52ba0`）：run **40155574589** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40155574582** success。
- 前端未改动。
