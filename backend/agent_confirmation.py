"""Phase 9.4 — 写工具的可信人工确认机制（签发 → 服务端执行，fail closed）。

与 ``agent_console.py``（对话闭环）刻意互补：模型在对话中请求写工具时，
``build_bid_agent_runtime(db)`` 不带确认器 → ``AgentRuntime.execute_tool``
抛 ``AgentToolConfirmationRequiredError``，**始终 fail closed**。人工确认走
本模块的显式两步流程：

1. **签发**（``issue_confirmation``）：服务端先重验主体绑定、Agent 目录、
   RBAC 权限、Task Scope 归属与参数 Schema，全部通过才创建**短时效、单次使用**
   的确认凭据（参数以签发时刻快照固化，执行阶段客户端不能改写）。
2. **执行**（``execute_confirmed``）：服务端重验凭据归属（租户 / 主体 / Agent /
   工具 / Task Scope 一致）与状态（未消费、未过期），条件 UPDATE 原子消费后，
   携带 ``confirmation_ref`` 经 ``AgentRuntime.execute_tool`` 的完整门禁
   （allowlist → 身份 → RBAC → Task Scope → 确认 → Schema）执行工具。

红线（对齐 identity_bridge / agent_console 语义）：
- 身份一律来自服务端会话经 ``resolve_principal`` 解析的 TenantUser 主体；
- 凭据只绑定签发主体本人，跨主体 / 跨租户 / 跨 Agent 使用一律拒绝；
- 每次签发 / 消费 / 拒绝都向 ``agent_confirmation_events`` 追加审计事件
  （append-only，永不更新删除）。
"""
from __future__ import annotations

import datetime
import json
import uuid
from typing import Any, Optional

from jsonschema import Draft7Validator
from sqlalchemy.orm import Session

from agent_console import (
    AgentCatalogNotFoundError,
    AgentChatToolRejectedError,
    PrincipalNotBoundError,
)
from ai.agent.bid_tools import build_bid_agent_runtime
from ai.agent.registry import AgentNotFoundError
from ai.agent.tools import (
    AgentToolAuthenticationError,
    AgentToolAuthorizationError,
    AgentToolConfirmationRequiredError,
    AgentToolError,
    AgentToolExecutionContext,
    AgentToolInputValidationError,
    AgentToolNotAllowedError,
    AgentToolNotFoundError,
    AgentToolScopeError,
    AgentToolRisk,
)
from identity_bridge import resolve_principal
from models import AgentConfirmation, AgentConfirmationEvent
from rbac import has_permission
from structured_logging import current_request_id
import task_package


CONFIRMATION_TTL_SECONDS = 600          # 签发后 10 分钟内有效
MAX_TOOL_NAME_CHARS = 100
MAX_TASK_ID_CHARS = 200
MAX_ARGUMENTS_JSON_CHARS = 8000


class AgentConfirmationError(Exception):
    """确认凭据基础错误。"""


class AgentConfirmationInputError(AgentConfirmationError):
    """签发输入不符合服务端契约（工具 / 参数 / 任务范围）。"""


class AgentConfirmationRejectedError(AgentConfirmationError):
    """凭据校验或执行未通过安全策略（归属 / 状态 / 过期 / 权限）。"""


def _now() -> datetime.datetime:
    return datetime.datetime.now()


def _now_iso() -> str:
    return _now().isoformat(timespec="seconds")


def _require_text(value: Any, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AgentConfirmationInputError(f"{label} 必须是非空字符串")
    text = value.strip()
    if len(text) > limit:
        raise AgentConfirmationInputError(f"{label} 超过 {limit} 字符上限")
    return text


def _load_definition(runtime: Any, agent_id: str, tool_name: str):
    """工具必须在 Agent allowlist 内；返回 (definition, agent)。"""
    try:
        agent = runtime.registry.get(agent_id)
    except AgentNotFoundError as exc:
        raise AgentCatalogNotFoundError(f"Agent 不存在: {agent_id}") from exc
    for item in runtime.list_tools(agent_id):
        if item.name == tool_name:
            return item, agent
    raise AgentConfirmationInputError("工具不在该 Agent 的可信目录中")


def _audit(db: Session, *, confirmation_id: str, tenant_id: int,
           principal_id: int, agent_id: str, tool_name: str,
           action: str, detail: Optional[str]) -> None:
    db.add(AgentConfirmationEvent(
        confirmation_id=confirmation_id,
        tenant_id=tenant_id,
        principal_id=principal_id,
        agent_id=agent_id,
        tool_name=tool_name,
        action=action,
        detail=detail,
        created_at=_now_iso(),
    ))


def issue_confirmation(
    db: Session,
    *,
    agent_id: str,
    tenant_id: int,
    user_id: int,
    tool_name: Any,
    task_id: Any,
    arguments: Any,
    request_id: Optional[str] = None,
) -> dict[str, Any]:
    """为写工具签发短时效、单次使用的人工确认凭据（服务端全量预检）。"""
    tool_name = _require_text(tool_name, "tool_name", MAX_TOOL_NAME_CHARS)
    task_id = _require_text(task_id, "task_id", MAX_TASK_ID_CHARS)
    if not isinstance(arguments, dict):
        raise AgentConfirmationInputError("arguments 必须是 JSON 对象")
    arguments_json = json.dumps(arguments, ensure_ascii=False)
    if len(arguments_json) > MAX_ARGUMENTS_JSON_CHARS:
        raise AgentConfirmationInputError(
            f"arguments 超过 {MAX_ARGUMENTS_JSON_CHARS} 字符上限")

    principal = resolve_principal(db, user_id, tenant_id)
    if principal is None:
        raise PrincipalNotBoundError(
            "会话用户在当前租户未绑定 TenantUser 主体（fail closed）")

    runtime = build_bid_agent_runtime(db)
    definition, agent = _load_definition(runtime, agent_id, tool_name)
    if definition.risk not in {AgentToolRisk.WRITE, AgentToolRisk.EXTERNAL}:
        raise AgentConfirmationInputError(
            "只读工具无需人工确认，请直接经对话调用")

    # 签发前完整重验 RBAC 与 Task Scope（与执行时同源，不信任客户端声明）。
    if not has_permission(db, tenant_id, principal.id, definition.permission):
        raise AgentConfirmationRejectedError(
            f"缺少工具所需权限 {definition.permission}")
    try:
        package = task_package.get_scoped_task_package(db, tenant_id, task_id)
    except task_package.TaskPackageError as exc:
        raise AgentConfirmationRejectedError(str(exc)) from exc
    if package.agent and package.agent != agent.agent_id:
        raise AgentConfirmationRejectedError("Task Scope 未授权给当前 Agent")

    schema_errors = sorted(
        Draft7Validator(definition.input_schema).iter_errors(arguments),
        key=lambda error: list(error.absolute_path))
    if schema_errors:
        raise AgentConfirmationInputError("工具参数不符合注册的 JSON Schema")

    issued_at = _now()
    record = AgentConfirmation(
        confirmation_id=uuid.uuid4().hex,
        tenant_id=tenant_id,
        principal_id=principal.id,
        agent_id=agent.agent_id,
        tool_name=tool_name,
        task_id=task_id,
        arguments_json=arguments_json,
        status="issued",
        issued_at=issued_at.isoformat(timespec="seconds"),
        expires_at=(issued_at + datetime.timedelta(
            seconds=CONFIRMATION_TTL_SECONDS)).isoformat(timespec="seconds"),
        request_id=request_id or current_request_id(),
    )
    db.add(record)
    db.flush()
    _audit(db, confirmation_id=record.confirmation_id, tenant_id=tenant_id,
           principal_id=principal.id, agent_id=agent.agent_id,
           tool_name=tool_name, action="issue",
           detail=f"ttl_seconds={CONFIRMATION_TTL_SECONDS}")
    db.commit()
    return {
        "confirmation_id": record.confirmation_id,
        "agent_id": agent.agent_id,
        "tool_name": tool_name,
        "task_id": task_id,
        "status": record.status,
        "issued_at": record.issued_at,
        "expires_at": record.expires_at,
        "ttl_seconds": CONFIRMATION_TTL_SECONDS,
        "arguments": arguments,
    }


def execute_confirmed(
    db: Session,
    *,
    agent_id: str,
    tenant_id: int,
    user_id: int,
    confirmation_id: Any,
    request_id: Optional[str] = None,
) -> dict[str, Any]:
    """消费确认凭据并以服务端身份执行快照参数（单次使用，fail closed）。"""
    confirmation_id = _require_text(
        confirmation_id, "confirmation_id", MAX_TOOL_NAME_CHARS)

    principal = resolve_principal(db, user_id, tenant_id)
    if principal is None:
        raise PrincipalNotBoundError(
            "会话用户在当前租户未绑定 TenantUser 主体（fail closed）")

    # with_for_update：PG 下对凭据行加锁后再校验状态，保证「检查 + 消费」原子；
    # SQLite 单写者天然串行（FOR UPDATE 为 no-op）。注意租户会话守卫禁止
    # query.update() 等 Core 写，必须走 validated ORM 对象变更。
    record = (db.query(AgentConfirmation)
              .filter(AgentConfirmation.confirmation_id == confirmation_id)
              .with_for_update()
              .first())
    if record is None:
        raise AgentConfirmationRejectedError("确认凭据不存在或已失效")

    def _reject(detail: str) -> AgentConfirmationRejectedError:
        _audit(db, confirmation_id=record.confirmation_id,
               tenant_id=record.tenant_id, principal_id=record.principal_id,
               agent_id=record.agent_id, tool_name=record.tool_name,
               action="reject", detail=detail)
        db.commit()
        return AgentConfirmationRejectedError(detail)

    if record.tenant_id != tenant_id or record.principal_id != principal.id:
        # 不泄露凭据归属细节，只拒绝。
        raise _reject("凭据归属与当前主体不一致")
    if record.agent_id != agent_id:
        raise _reject("凭据未签发给当前 Agent")
    if record.status != "issued":
        raise _reject(f"凭据状态不可执行（{record.status}）")
    if _now() >= datetime.datetime.fromisoformat(record.expires_at):
        record.status = "expired"
        raise _reject("凭据已过期")

    # 执行前重验 RBAC 与 Task Scope（签发 → 执行窗口内权限可能变化）。
    runtime = build_bid_agent_runtime(db)
    try:
        definition, _agent = _load_definition(
            runtime, agent_id, record.tool_name)
    except (AgentCatalogNotFoundError, AgentConfirmationInputError) as exc:
        raise _reject(str(exc)) from exc
    if not has_permission(db, tenant_id, principal.id, definition.permission):
        raise _reject(f"缺少工具所需权限 {definition.permission}")
    try:
        package = task_package.get_scoped_task_package(db, tenant_id, record.task_id)
    except task_package.TaskPackageError as exc:
        raise _reject(str(exc)) from exc
    if package.agent and package.agent != agent_id:
        raise _reject("Task Scope 未授权给当前 Agent")

    # 单次使用：行锁内二次确认状态后以 ORM 变更消费（并发重复执行只有一方成功）。
    consumed_at = _now_iso()
    if record.status != "issued":
        raise _reject(f"凭据状态不可执行（{record.status}）")
    record.status = "consumed"
    record.consumed_at = consumed_at
    db.commit()

    def _verifier(definition, ctx) -> bool:
        return (
            definition.name == record.tool_name
            and ctx.confirmation_ref == record.confirmation_id
            and int(ctx.tenant_id or 0) == tenant_id
            and int(ctx.user_id or 0) == principal.id
            and (ctx.task_id or "") == record.task_id
        )

    confirmed_runtime = build_bid_agent_runtime(db, confirmation_verifier=_verifier)
    context = AgentToolExecutionContext(
        agent_id=agent_id,
        tool_name=record.tool_name,
        arguments=json.loads(record.arguments_json),
        tenant_id=tenant_id,
        user_id=principal.id,
        task_id=record.task_id,
        confirmation_ref=record.confirmation_id,
        request_id=request_id or current_request_id() or record.request_id,
        metadata={"source": "agent_confirmation",
                  "principal_id": principal.id},
    )
    try:
        result = confirmed_runtime.execute_tool(context)
    except AgentToolInputValidationError as exc:
        _audit(db, confirmation_id=record.confirmation_id, tenant_id=tenant_id,
               principal_id=principal.id, agent_id=agent_id,
               tool_name=record.tool_name, action="reject",
               detail="执行时参数校验失败")
        db.commit()
        raise AgentConfirmationInputError("工具参数不符合注册的 JSON Schema") from exc
    except AgentToolError as exc:
        _audit(db, confirmation_id=record.confirmation_id, tenant_id=tenant_id,
               principal_id=principal.id, agent_id=agent_id,
               tool_name=record.tool_name, action="reject",
               detail=f"执行被安全策略拒绝: {type(exc).__name__}")
        db.commit()
        raise AgentChatToolRejectedError("工具执行被安全策略拒绝") from exc

    _audit(db, confirmation_id=record.confirmation_id, tenant_id=tenant_id,
           principal_id=principal.id, agent_id=agent_id,
           tool_name=record.tool_name, action="consume", detail=None)
    db.commit()
    return {
        "confirmation_id": record.confirmation_id,
        "agent_id": agent_id,
        "tool_name": record.tool_name,
        "task_id": record.task_id,
        "result": result,
        "final": False,
    }
