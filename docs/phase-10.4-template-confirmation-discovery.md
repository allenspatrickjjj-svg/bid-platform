# Phase 10.4 Residual Read-Only Discovery

Status: **RESOLVED — 三项架构裁决已批准，见 [`adr-phase-10.4-workflow-confirmation.md`](adr-phase-10.4-workflow-confirmation.md)（2026-09-14）**。
本文件保留为只读核验事实来源；裁决结论、实现契约与回滚矩阵以 ADR 为准。

<details><summary>历史状态：ARCHITECTURE DECISION REQUIRED（已解除）</summary>

Status: **ARCHITECTURE DECISION REQUIRED**

Scope: the two roadmap residuals only:

1. bind the authoritative bid workflow templates to Agent tool nodes;
2. provide a trusted confirmation channel for write tools inside workflow execution.

No runtime, schema, RBAC, identity, template, or confirmation behavior was changed by this discovery.

## Verified current state

- `bid_workflow.py` exposes stage-level `tool_binding` metadata, but instantiated templates still use
  only deterministic `bid.stage.*` actions. The bindings are descriptive and never execute.
- `agent.invoke_tool` is a real registered workflow action. It resolves the legacy session user through
  `DbPrincipalResolver`, passes the resulting `TenantUser.id` to `AgentToolBridge`, and enforces Agent
  allowlist, RBAC, Task Scope, JSON Schema, and write-confirmation gates.
- Tool arguments are currently literal `node.config.arguments`. There is no trusted binding language for
  workflow input or `dependency_results`.
- The four bid tools require different runtime values: project id, search query, priced item rows, or task
  objective. These values cannot be correctly frozen into a reusable server-side template.
- Workflow HTTP execution creates `task_id = workflow:<workflow_id>`. Confirmation issuance, however,
  requires a real scoped `AITaskPackage` with the exact task id. A synthetic workflow id is not sufficient.
- Existing `AgentConfirmation` binds principal, tenant, Agent, tool, Task Scope and an immutable argument
  snapshot with TTL and single use. It does not bind a workflow definition hash, run id, or node id.
- `execute_confirmed()` consumes the credential and executes the tool immediately outside the workflow.
  `AgentToolBridge` can verify a `confirmation_ref`, but the workflow action has no trusted server-side
  source for that reference.

## Why implementation must not be guessed

Simply copying `tool_binding` into `agent.invoke_tool` would either use empty/static arguments or require
untrusted client-side interpolation. Simply accepting `confirmation_ref` in node config would allow a
caller to attach a credential to a changed DAG/node unless the server also binds and re-verifies the exact
definition, node, arguments, principal and Task Scope. Both shortcuts violate the existing fail-closed
security contract.

## Recommended canonical structure

### Read tools

- Add a small, server-owned argument-binding DSL; allow only explicit paths rooted at `input` or
  `dependencies.<node_id>.output`, with no arbitrary expressions, code, templates, SQL, or HTTP.
- Resolve bindings immediately before tool execution, enforce size/depth limits, then validate the resolved
  object against the registered tool JSON Schema.
- Keep deterministic `bid.stage.*` nodes. Add separate read-tool nodes to the authoritative template and let
  the relevant deterministic stage consume only validated dependency output. Do not silently replace the
  deterministic stages.

### Write tools

- Use a two-step server flow: **prepare/confirm → execute exact snapshot**.
- Preparation must resolve arguments and principal, require a real `AITaskPackage`, and bind the credential
  to `workflow_definition_hash + node_id + tenant_id + principal_id + agent_id + tool_name + task_id +
  arguments_hash`.
- Execution accepts only the opaque confirmation id. The server reloads the frozen snapshot, re-checks RBAC
  and Task Scope, consumes it once, and injects the verified reference into the workflow context. Client
  payload must not be able to replace arguments, identity, tenant, task, node, or definition.
- The write tool remains Recommendation-producing (`bid.task.create` creates pending work); it must not
  create Final output or bypass Human Accept.

## Required architecture decisions

> **裁决（2026-09-14，已全部采纳推荐）**：1 → 真实 `AITaskPackage.task_id` 启动；
> 2 → 扩展现有 `AgentConfirmation`（additive nullable 列 + 索引，表数 58 不变）；
> 3 → 缺/失效确认即整跑失败，不引入持久化可恢复 `awaiting_confirmation`。
> 完整契约、冻结边界与回滚演练矩阵见
> [`adr-phase-10.4-workflow-confirmation.md`](adr-phase-10.4-workflow-confirmation.md)。

1. **Canonical Task Scope**: should a workflow run be launched from an existing `AITaskPackage.task_id`
   (recommended), or should workflows get a new persisted scope mapping? Retaining only
   `workflow:<workflow_id>` is incompatible with the existing confirmation gate.
2. **Confirmation persistence**: extend `AgentConfirmation` with workflow binding fields (recommended for one
   shared confirmation state machine), or introduce a separate workflow-confirmation aggregate.
3. **Execution semantics**: fail the whole run when a required confirmed write node has no/invalid credential
   (recommended), versus returning a resumable `awaiting_confirmation` run state, which would require
   persisted workflow runs and is materially larger.

## Migration and rollback boundary

- Read-tool binding can be additive and schema-free if definitions remain in memory.
- Trusted write confirmation likely needs additive nullable columns plus indexes on the existing confirmation
  table, unless a new aggregate is chosen. Backfill is not required for expired/consumed legacy credentials.
- Rollback disables workflow confirmation issuance first, lets issued credentials expire, then removes the
  workflow binding fields. Existing Agent confirmation endpoints remain unchanged.
- No migration should run before the three decisions above are approved and a dry-run/rollback test matrix is
  recorded.

## Frozen boundaries

- User remains the authentication identity; TenantUser remains the RBAC identity; identity bridge is the only
  resolver. No id guessing or silent membership creation.
- External Client → MCP → Authentication → Authorization → Task Scope → Business Service → Database remains
  unchanged; workflows and external AI never receive direct SQL access.
- Provider != Model and the existing AI chain remain unchanged.
- Recommendation != Final; only Human Accept creates Final.

</details>
