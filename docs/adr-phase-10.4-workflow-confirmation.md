# ADR — Phase 10.4 工作流工具绑定与写确认（架构裁决）

- 状态：**ACCEPTED（阻塞解除）**
- 日期：2026-09-14
- 接棒裁决：WorkBuddy（自 Codex 接棒，HEAD `f988293`）
- 事实依据：`docs/phase-10.4-template-confirmation-discovery.md`（只读核验，未改任何运行时行为）
- 本 ADR 仅记录裁决与实现契约；**不含代码/迁移变更**，实现属下一独立 TASK。

## 0. 结论速览（三项 Required Decisions）

| # | 裁决点 | 决定 | 与 discovery 推荐 |
|---|--------|------|------------------|
| 1 | Canonical Task Scope | **工作流运行必须从真实 `AITaskPackage.task_id` 启动**；服务端为每次 run 建/复用 package，废弃裸 `workflow:{workflow_id}` | 采纳推荐 |
| 2 | 确认凭据持久化 | **扩展现有 `AgentConfirmation`**（加 workflow 绑定 nullable 列 + 索引），不新建聚合 | 采纳推荐 |
| 3 | 写节点执行语义 | **缺少/失效确认 → 该节点 FAILED → 整次运行失败**（沿用现有 fail-closed）；**不引入**持久化可恢复 `awaiting_confirmation` | 采纳推荐 |

读工具参数绑定采用 discovery 的 server-owned 受限 DSL（仅 `input` / `dependencies.<node_id>.output` 根路径，无表达式/代码/模板/SQL/HTTP），属 additive、schema-free，不构成独立架构 blocker，一并采纳为实现约束。

## 1. 裁决所依据的已核验代码事实

1. 确认签发与执行**两处**都强制真实 Task Scope：
   `agent_confirmation.issue_confirmation`（`agent_confirmation.py:157`）与
   `execute_confirmed`（`:261`）均调用
   `task_package.get_scoped_task_package(db, tenant_id, task_id)`，无 package 行即拒绝。
2. Workflow HTTP 执行现使用合成 id `task_id=f"workflow:{definition.workflow_id}"`
   （`routers/workflow.py:232`）。该 id 在 `ai_task_packages` 表中不存在，
   因此任何写工具确认都会在 scope 校验被拒——决策 1 不可回避。
3. `AgentConfirmation`（`models.py:107-138`）已绑定 tenant / principal(TenantUser) /
   agent / tool / `task_id` / `arguments_json` 快照 + TTL + 单次使用，
   并有 append-only 的 `AgentConfirmationEvent`（`:141`）。仅缺 workflow 维度三元组。
4. 写/外部工具在无有效确认器时**已经** fail closed：
   `ai/agent/tools.py:219-221` 对 `WRITE/EXTERNAL` 在
   `confirmation_verifier is None or not verifier(...)` 时抛
   `AgentToolConfirmationRequiredError`；`workflow_runtime.py:131-132` 明确门禁失败
   「向上抛出，由引擎标记 FAILED」。决策 3 = 保持并显式化现状语义。
5. 工作流运行结果（含 `run_id`）当前为每次执行现建的内存对象，不落库；
   可恢复 `awaiting_confirmation` 必须先持久化 run 与其 DAG 中断点，是显著更大的工程。

## 2. 决策 1 — Canonical Task Scope

**决定**：工作流运行在服务端绑定一个真实 `AITaskPackage`，以其 `task_id` 作为全链路
（allowlist → RBAC → Task Scope → 确认 → Schema）的唯一 scope 标识。

- run 级 scope id 形如 `workflow:{workflow_id}:{run_id}`（`run_id` 由服务端生成），
  替换现行裸 `workflow:{workflow_id}`；同一模板多次运行不得共用 scope。
- `AITaskPackage.allowed_context` 由**服务端**依据本次 `input` 按最小权限组装；
  `agent` 非空时约束可调用 Agent（与现有 `package.agent != agent.agent_id` 校验同源）。
- 读、写节点共用同一个 run 级 package，避免读写两套 scope 机器。
- 客户端不得自行指定/覆盖 `task_id`。

## 3. 决策 2 — 扩展现有 AgentConfirmation（不新建聚合）

**决定**：在 `agent_confirmations` 上增列绑定工作流运行坐标：

- `workflow_definition_hash`（String, nullable）
- `workflow_run_id`（String, nullable）
- `workflow_node_id`（String, nullable）
- 索引：`(tenant_id, workflow_run_id, workflow_node_id)`

规则：

- 普通（非 workflow）确认三列为 NULL，**不回填**历史/已消费凭据。
- 工作流写确认的签发绑定须在现有
  （principal+tenant+agent+tool+task_id+arguments 快照）之上，追加校验
  `workflow_definition_hash + node_id`，使凭据无法被挂到被改动的 DAG/节点。
- 复用既有签发→消费→过期→拒绝状态机与 `agent_confirmation_events` 审计；
  审计事件 detail 增补 workflow 坐标，不新增审计表。
- 迁移为 additive nullable 列 + 索引；表数基线 **58 不变**（仅加列），
  迁移须 inspect 幂等 + 对称 downgrade（对齐 12.x 既有纪律）。

## 4. 决策 3 — 缺确认即整跑失败（不做可恢复态）

**决定**：写节点到达执行点时若无有效、归属一致的确认凭据，工具层抛错，节点置
FAILED，本次 run `succeeded=false`（与现行 fail-closed 完全一致，不新增运行状态）。

- 写确认采用 run 外显式两步：**prepare/confirm（解析参数+主体、建真实 package、
  绑定快照与 workflow 坐标、签发）→ execute（只收不透明 confirmation_id，服务端重载
  冻结快照、重验 RBAC 与 Task Scope、单次消费、把核验过的 ref 注入 workflow context）**。
- `confirmation_ref` 只能来自服务端注入；`node.config` 与请求体里的 ref 一律不被信任。
- 写工具仍只产 Recommendation（如 `bid.task.create` 建 pending 工作项），
  不得产 Final、不得绕过 Human Accept。
- **不**实现持久化 `awaiting_confirmation` / run 断点续跑（明确留待未来，
  需先有持久化 workflow-run 存储，单独立项）。

## 5. 读工具参数绑定（采纳为实现约束）

- 服务端拥有的小型绑定 DSL：只允许以 `input` 或 `dependencies.<node_id>.output`
  为根的显式路径；禁止任意表达式 / 代码 / 模板 / SQL / HTTP。
- 绑定在工具执行前即时解析，施加尺寸/深度上限，再按工具注册的 JSON Schema 校验解析结果。
- 保留确定性 `bid.stage.*` 节点；在读工具节点之外另设节点，确定性阶段只消费
  已校验的依赖输出，不静默替换既有确定性阶段。

## 6. 冻结边界（实现 TASK 不得违反）

- User 仍为登录认证身份、TenantUser 仍为 RBAC 身份；identity bridge 是唯一解析器，
  禁止按名猜主体 / 静默建成员。principal 必须是 TenantUser 主键（数字碰撞越权红线）。
- External Client → MCP → Authentication → Authorization → Task Scope →
  Business Service → Database 链路不变；workflow 与外部 AI 不获得直接 SQL。
- Provider != Model 与既有 AI 链不变。
- Recommendation != Final；只有 Human Accept 产 Final。
- 不把描述性 `tool_binding` 冒充真实执行；不信任客户端插值或客户端 `confirmation_ref`。

## 7. 实现 TASK 开工前置（回滚/演练矩阵）

实现迁移落库前，必须先记录并通过：

1. 干净库 upgrade → 列/索引存在；存量行三列 NULL 且普通签发/执行链路不受影响。
2. downgrade 对称删列/索引；既有非 workflow 确认端点行为零变化。
3. 安全用例：改 DAG/改节点/改参数/跨主体/跨租户/跨 Agent/过期/重复消费 → 全部拒绝。
4. 写节点无确认 → run 失败且不产生任何写副作用（Recommendation 也不落库）。
5. 表数基线 58 不变；同步 pg_smoke / 迁移守卫（仅加列，计数不应改变）。

## 8. 本 ADR 明确不做

- 不改任何运行时 / schema / RBAC / 身份 / 模板 / 确认行为（本批仅裁决落档）。
- 不跑迁移、不写实现代码。
- 不开启持久化 workflow-run 与可恢复 `awaiting_confirmation`。

## 9. confirmed vs pending

- **confirmed（已裁决）**：第 0 节三项决定 + 第 5 节读绑定约束 + 第 6 节冻结边界。
- **pending（实现 TASK 内再定，非架构 blocker）**：run 级 package 的具体生命周期
  （每次 run 新建 vs 幂等复用）、`workflow_definition_hash` 的规范化算法、
  prepare/confirm 两步 HTTP 的具体路径与请求体、确认面板在编排画布上的交互形态。
