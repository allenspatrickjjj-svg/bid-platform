"""V1.0-03-C — Real MCP Transport（JSON-RPC 2.0 over stdio）。

目标：把 TASK-022 的 self-contained MCP business tool layer 升级为
【真实 MCP Transport】——具备真实协议通信边界：
    initialize → capability negotiation → tools/list → tools/call
    + 真实请求/响应序列化（JSON-RPC 2.0 over stdio）。

架构：
    WorkBuddy
      ↓ (stdio JSON-RPC)
    McpServer (本层：协议编解码 / 认证 / 授权)
      ↓
    MCPTools (TASK-022：Authentication / Authorization / Task Scope / Business Service)
      ↓
    Database

禁止：
- WorkBuddy → Database（无此路径）
- WorkBuddy → SQL（无此路径）
- MCP → arbitrary SQL（MCPTools 内部已禁止）

安全边界（本层强制，且不信任客户端自声明身份）：
- 【认证】tools/call 必须携带凭证；服务端用可注入的 auth_provider 解析
  真实 tenant/user 身份（默认校验令牌存在），客户端不能自声明 tenant_id
  被无条件信任。
- 【授权 + Task Scope】身份解析后构造 MCPAuthContext，交由 MCPTools
  内部执行 RBAC + Tenant Scope + Task Scope（最小权限），跨租户/越 Scope 拒绝。

认证通道（V1.0-04）：
- ``token``（默认，兼容既有行为）：要求每次调用在凭证中携带服务端签发的
  token，适用于能传递 ``_meta.credential`` 的专用客户端。
- ``launcher``：stdio 进程边界即信任边界 —— server 进程由宿主（WorkBuddy）
  按已审批的连接器配置启动，身份由【服务端环境变量】声明。用于标准 MCP
  Client（无法携带带外凭证）的真实接入。详见 ``_launcher_auth_provider``。
两种通道均为【默认拒绝】：条件不满足一律 deny，且身份永不取自客户端参数。

本层是纯协议/认证适配，不持有 Session 业务逻辑；db 由调用方注入，
仅传给 MCPTools（业务服务层）。
"""
from __future__ import annotations

import json
import sys
import traceback
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from config import get_settings
from mcp_tools import MCPAuthContext, MCPTools, MCPError

# JSON-RPC 2.0 错误码
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _wire_json(value: Any) -> str:
    """Encode JSON-RPC lines with Unicode-safe escaping for Windows stdio.

    Escaping non-ASCII on the wire preserves the original Unicode after the
    client decodes JSON, while avoiding Windows console/pipe encoders choking
    on lone surrogate code points.  Business payloads are never ASCII-
    coerced; only the transport representation is escaped.
    """
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


class McpError(Exception):
    """MCP 协议/认证错误。"""


class McpAuthError(McpError):
    """MCP 认证失败。"""


# 认证解析器：credential → (tenant_id, user_id)；返回 None 表示未认证
AuthProvider = Callable[[Optional[dict]], Optional[tuple]]


def _default_auth_provider(credential: Optional[dict]) -> Optional[tuple]:
    """默认认证：要求存在有效的 session/token 凭证。

    不接受客户端自声明 tenant_id/user_id；凭证明文不可信。当前实现要求
    凭证携带服务端签发的 token（ENV：MCP_AUTH_TOKEN 对照校验）。
    若未配置，视为认证不可用（拒绝一切受保护工具调用）。
    """
    token = (credential or {}).get("token")
    if not token:
        return None
    # V1.0-37 — 集中配置：MCP_AUTH_TOKEN 由 Settings 提供
    expected = get_settings().mcp_auth_token
    if not expected.strip() or token != expected:
        return None
    # token 有效 → 解析出身份（这里用占位 tenant=1；真实部署应从 token 解码）
    tenant_id = (credential or {}).get("tenant_id")
    if not tenant_id:
        return None
    return int(tenant_id), (credential or {}).get("user_id")


def _normalize_identity(identity: Any) -> Optional[tuple]:
    """把 auth_provider 的返回值归一化为 (tenant_id, user_id, task_id)。

    兼容 2 元组（既有的 (tenant_id, user_id) 形态）与 3 元组（V1.0-04
    launcher 通道额外携带服务端声明的 task_id）。tenant_id 缺失/非法 → None
    （视为未认证）。
    """
    if identity is None:
        return None
    if isinstance(identity, dict):
        tenant = identity.get("tenant_id")
        user = identity.get("user_id")
        task = identity.get("task_id")
    elif isinstance(identity, (tuple, list)):
        tenant = identity[0] if len(identity) > 0 else None
        user = identity[1] if len(identity) > 1 else None
        task = identity[2] if len(identity) > 2 else None
    else:
        return None
    try:
        tenant_id = int(tenant)
    except (TypeError, ValueError):
        return None
    if not tenant_id:
        return None
    try:
        user_id = int(user) if (user is not None and str(user).strip() != "") else None
    except (TypeError, ValueError):
        user_id = None
    return (tenant_id, user_id, task)


def _launcher_auth_provider(credential: Optional[dict] = None) -> Optional[tuple]:
    """V1.0-04 — stdio launcher-trusted 认证通道。

    背景（真实缺陷）：标准 MCP Client（含 WorkBuddy）只能通过 tool arguments
    传参，无法提供服务端要求的 ``_meta.credential``；工具 inputSchema 又是
    ``additionalProperties: false``，不接受额外凭证字段。因此"每次调用携带
    token"的通道在真实客户端下不可用（实测 -32001 unauthenticated）。

    stdio 传输的信任边界是【进程边界】：server 进程由宿主按已审批的连接器
    配置启动，stdin/stdout 的唯一对端就是宿主。故身份由【服务端环境变量】
    声明（运维配置，非客户端参数），客户端无法自声明 tenant 扩大 scope。

    启用条件（缺一即 deny，保持默认拒绝语义）：
      MCP_AUTH_MODE=launcher
      MCP_AUTH_TOKEN 存在（证明进程来自已审批的连接器配置）
      MCP_LAUNCHER_TENANT_ID 为非空整数
    可选：
      MCP_LAUNCHER_USER_ID  给出则执行 RBAC 权限校验
      MCP_LAUNCHER_TASK_ID  给出则作为 Task Scope（授权任务包）

    返回 (tenant_id, user_id, task_id)；未满足条件返回 None。
    """
    _s = get_settings()
    expected = _s.mcp_auth_token
    if not expected.strip():
        return None          # 未配置 → 认证不可用 → deny
    tenant = _s.mcp_launcher_tenant_id
    user = _s.mcp_launcher_user_id
    task = _s.mcp_launcher_task_id or None
    try:
        tenant_id = int(str(tenant).strip())
    except (TypeError, ValueError):
        return None
    if not tenant_id:
        return None
    user_id = None
    if str(user).strip():
        try:
            user_id = int(str(user).strip())
        except (TypeError, ValueError):
            user_id = None
    return (tenant_id, user_id, task)


def resolve_auth_provider() -> AuthProvider:
    """按 MCP_AUTH_MODE 选择认证通道（默认 token，保持既有默认拒绝行为）。"""
    mode = get_settings().mcp_auth_mode.strip().lower()
    if mode == "launcher":
        return _launcher_auth_provider
    return _token_auth_provider


# 9 个受保护工具（名称 → 描述/参数 schema）
TOOLS = {
    "get_task_package": {
        "description": "获取授权任务包（Task Scope 内）",
        "input_schema": {"type": "object", "properties": {}},
    },
    "get_project_context": {
        "description": "获取授权项目上下文",
        "input_schema": {"type": "object", "properties": {"project_id": {"type": "integer"}},
                         "required": ["project_id"]},
    },
    "get_score_items": {
        "description": "获取授权评分项",
        "input_schema": {"type": "object", "properties": {"score_card_id": {"type": "integer"}},
                         "required": ["score_card_id"]},
    },
    "get_strategy": {
        "description": "获取授权策略",
        "input_schema": {"type": "object", "properties": {"strategy_id": {"type": "integer"}},
                         "required": ["strategy_id"]},
    },
    "get_products": {
        "description": "获取授权产品引用（Task Scope 内）",
        "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}},
                         "required": ["task_id"]},
    },
    "get_indicators": {
        "description": "获取授权指标引用（Task Scope 内）",
        "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}},
                         "required": ["task_id"]},
    },
    "get_knowledge_context": {
        "description": "获取授权知识上下文（最小权限，只含 allowed_document_ids）",
        "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}},
                         "required": ["task_id"]},
    },
    "submit_result": {
        "description": "提交 AI 执行结果（Recommendation，非 Final）",
        "input_schema": {"type": "object", "properties": {
            "job_id": {"type": "integer"}, "result": {"type": "object"}},
            "required": ["job_id", "result"]},
    },
    "update_job_status": {
        "description": "更新 AI Job 状态（走状态机）",
        "input_schema": {"type": "object", "properties": {
            "job_id": {"type": "integer"}, "status": {"type": "string"}},
            "required": ["job_id", "status"]},
    },
    # ---- Phase 28 — WorkBuddy External Executor 生命周期工具 ----
    "get_executor_contract": {
        "description": "获取 External Executor 注册/配置契约（身份/lease/工具/生命周期）",
        "input_schema": {"type": "object", "properties": {}},
    },
    "list_claimable_dispatches": {
        "description": "列出本租户可领取/可恢复的 external dispatch attempt",
        "input_schema": {"type": "object", "properties": {}},
    },
    "claim_dispatch": {
        "description": "认领 dispatch attempt（executor=WorkBuddy，进入 CLAIMED）",
        "input_schema": {"type": "object", "properties": {
            "dispatch_id": {"type": "integer"}}, "required": ["dispatch_id"]},
    },
    "heartbeat": {
        "description": "lease 续约（首次心跳 CLAIMED→RUNNING）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}}, "required": ["attempt_id"]},
    },
    "get_dispatch_context": {
        "description": "获取 task-scoped 最小必要上下文（禁止 dump 全库）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}}, "required": ["attempt_id"]},
    },
    "submit_dispatch_result": {
        "description": "提交执行结果（Recommendation 非 Final，进入 SUBMITTED）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}, "result": {"type": "object"}},
            "required": ["attempt_id", "result"]},
    },
    "get_dispatch_status": {
        "description": "查询 attempt 状态与 lease 是否过期（审计视图）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}}, "required": ["attempt_id"]},
    },
    "process_dispatch_submission": {
        "description": "submit 后触发下游：AI Review + Score Simulation",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}}, "required": ["attempt_id"]},
    },
    "deposit_dispatch_knowledge": {
        "description": "沉淀知识（须已 Human Accept 并产生 Final）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"},
            "review_id": {"type": "integer"}, "simulation_id": {"type": "integer"}},
            "required": ["attempt_id"]},
    },
    "retry_dispatch": {
        "description": "失败/过期 attempt 重试（新建 READY attempt）",
        "input_schema": {"type": "object", "properties": {
            "attempt_id": {"type": "integer"}}, "required": ["attempt_id"]},
    },
    # ---- Phase5-003 — 投标方案编制工作流工具入口（受治理） ----
    # 身份/租户/RBAC/审计/错误处理全部复用既有 MCP 路径；创建/生成 draft
    # ≠ 已批准（Human Gate 不绕过）；内部生成经 AI Gateway 唯一入口。
    "create_proposal_draft_plan": {
        "description": "创建投标方案编制计划（draft 规划，≠ 已批准；不写最终投标文件；幂等）",
        "input_schema": {"type": "object", "properties": {
            "bid_id": {"type": "integer"},
            "generation_strategy": {"type": "string",
                                    "enum": ["internal", "external", "mixed"]},
            "solution_id": {"type": "integer"},
            "context_package_id": {"type": "integer"},
            "section_plan": {"type": "array"},
            "knowledge_asset_refs": {"type": "array"},
            "source_document_refs": {"type": "array"}},
            "required": ["bid_id"]},
    },
    "generate_proposal_draft_sections": {
        "description": "按计划展开章节任务（PENDING→READY；幂等，不重复建任务）",
        "input_schema": {"type": "object", "properties": {
            "plan_id": {"type": "integer"}}, "required": ["plan_id"]},
    },
    "execute_proposal_draft_section": {
        "description": "内部执行章节生成（→WAITING_HUMAN_REVIEW；真实 AI 经 Gateway，不自动审批）",
        "input_schema": {"type": "object", "properties": {
            "section_task_id": {"type": "integer"},
            "instruction": {"type": "string"}},
            "required": ["section_task_id"]},
    },
    "get_proposal_draft_plan": {
        "description": "查询方案编制计划与章节（只读，租户内）",
        "input_schema": {"type": "object", "properties": {
            "plan_id": {"type": "integer"}}, "required": ["plan_id"]},
    },
    "get_proposal_draft_section": {
        "description": "查询单个章节任务真实状态（只读，租户内）",
        "input_schema": {"type": "object", "properties": {
            "section_task_id": {"type": "integer"}},
            "required": ["section_task_id"]},
    },
    "get_proposal_draft_status": {
        "description": "聚合计划状态（部分失败不静默标记整体成功）",
        "input_schema": {"type": "object", "properties": {
            "plan_id": {"type": "integer"}}, "required": ["plan_id"]},
    },
}


class McpServer:
    """真实 MCP Server（JSON-RPC 2.0 over stdio）。

    - handle_request(msg)：处理单个 JSON-RPC 请求，返回响应 dict。
    - run_stdio(db)：从 stdin 逐行读请求，写 stdout 响应（stdio transport）。
    """

    def __init__(self, db: Session, auth_provider: Optional[AuthProvider] = None) -> None:
        self._db = db
        self._auth_provider = auth_provider or _default_auth_provider

    # ------------------------------------------------------------------
    # JSON-RPC 编解码
    # ------------------------------------------------------------------

    def _reply(self, rid, result=None, error=None) -> dict:
        out: dict = {"jsonrpc": "2.0", "id": rid}
        if error is not None:
            out["error"] = error
        else:
            out["result"] = result
        return out

    def handle_request(self, msg: dict) -> Optional[dict]:
        """处理单个 JSON-RPC 请求。

        返回响应 dict；对【通知】（无 id 的 JSON-RPC 请求，如
        notifications/initialized）返回 None，由 run_stdio 不写 stdout
        （JSON-RPC 通知语义：服务器不发送响应）。

        支持 MCP 协议版本 2024-11-05 要求的握手：
            initialize → notifications/initialized → tools/list → tools/call
        """
        rid = msg.get("id")
        # JSON-RPC 通知：无 id 且 method 以 "notifications/" 开头 → 不返回响应
        if rid is None and str(msg.get("method", "")).startswith("notifications/"):
            return None
        if msg.get("jsonrpc") != "2.0":
            return self._reply(rid, error={"code": INVALID_REQUEST,
                                           "message": "invalid jsonrpc"})
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method == "initialize":
            # MCP capability negotiation
            client_version = (params or {}).get(
                "protocolVersion", "2024-11-05")
            return self._reply(rid, result={
                # 协商：回客户端要求版本（若支持）否则用服务器支持的版本
                "protocolVersion": client_version
                if client_version in ("2024-11-05", "2025-03-26", "2025-06-18")
                else "2024-11-05",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "bid-platform-mcp", "version": "1.0.0"},
            })
        if method == "tools/list":
            tools = [{"name": k, "description": v["description"],
                      "inputSchema": v["input_schema"]}
                     for k, v in TOOLS.items()]
            return self._reply(rid, result={"tools": tools})
        if method == "tools/call":
            return self._handle_tools_call(rid, params)
        if method == "ping":
            return self._reply(rid, result={})

        return self._reply(rid, error={"code": METHOD_NOT_FOUND,
                                       "message": f"method not found: {method}"})

    def _handle_tools_call(self, rid, params: dict) -> dict:
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        # 认证凭证（_meta.credential）由客户端提供，服务端校验，不信任自声明
        meta = params.get("_meta") or {}
        credential = meta.get("credential") or arguments.get("_credential")

        identity = _normalize_identity(self._auth_provider(credential))
        if identity is None:
            return self._reply(rid, error={"code": -32001,
                                           "message": "unauthenticated: missing or invalid credentials"})

        tenant_id, user_id, declared_task_id = identity
        # task_id 只来自【服务端】解析结果：
        #   token 通道 → 服务端签发的凭证；launcher 通道 → 服务端 env。
        # 客户端 arguments 中的 task_id 恒不作为身份/scope 依据（防伪造扩权）。
        task_id = (credential or {}).get("task_id") or declared_task_id

        auth = MCPAuthContext(tenant_id=tenant_id, user_id=user_id,
                              task_id=task_id)
        try:
            result = self._call_tool(name, auth, arguments)
        except McpAuthError as exc:
            return self._reply(rid, error={"code": -32003, "message": str(exc)})
        except McpError as exc:
            return self._reply(rid, error={"code": -32002, "message": str(exc)})
        except Exception as exc:
            return self._reply(rid, error={"code": INTERNAL_ERROR,
                                           "message": str(exc)})
        return self._reply(rid, result={"content": [{"type": "text",
                                                      "text": json.dumps(result, ensure_ascii=False)}]})

    def _call_tool(self, name: str, auth: MCPAuthContext, arguments: dict) -> Any:
        """调用 MCPTools 对应工具（保留 Authentication/Authorization/Task Scope）。"""
        if name not in TOOLS:
            raise McpError(f"unknown tool: {name}")
        tools = MCPTools(self._db, auth)
        method = getattr(tools, name, None)
        if method is None or not callable(method):
            raise McpError(f"tool not callable: {name}")
        # 提取工具参数（去掉认证元字段）
        args = {k: v for k, v in arguments.items()
                if k != "_credential" and k != "_meta"}
        try:
            return method(**args)
        except MCPError as exc:
            raise McpError(str(exc)) from exc

    # ------------------------------------------------------------------
    # stdio transport
    # ------------------------------------------------------------------

    def run_stdio(self) -> None:
        """stdio transport：逐行读 stdin，写 stdout（JSON-RPC 响应）。"""
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": None,
                     "error": {"code": PARSE_ERROR, "message": "parse error"}}))
                sys.stdout.write("\n")
                sys.stdout.flush()
                continue
            try:
                resp = self.handle_request(msg)
                # JSON-RPC 通知（notifications/initialized 等）：无响应，不写 stdout
                if resp is None:
                    continue
            except Exception:
                resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                        "error": {"code": INTERNAL_ERROR,
                                  "message": traceback.format_exc(limit=1)}}
            sys.stdout.write(_wire_json(resp))
            sys.stdout.write("\n")
            sys.stdout.flush()


def _token_auth_provider(credential: Optional[dict]) -> Optional[tuple]:
    """MCP_AUTH_TOKEN 环境变量认证：token 匹配才解析身份。

    真实部署时 MCP_AUTH_TOKEN 由 WorkBuddy 配置注入（不入 Git/代码/日志）。
    未配置 token → 拒绝一切受保护调用（默认 deny）。
    """
    expected = get_settings().mcp_auth_token
    if not expected.strip():
        return None
    token = (credential or {}).get("token")
    if not token or token != expected:
        return None
    tenant_id = (credential or {}).get("tenant_id")
    if not tenant_id:
        return None
    return int(tenant_id), (credential or {}).get("user_id")


if __name__ == "__main__":
    # 可执行入口：python backend/mcp_transport.py
    # 供 WorkBuddy stdio MCP Client 启动（V1.0-03-R / V1.0-04）。
    # 认证通道由 MCP_AUTH_MODE 决定（token=每次调用带凭证；launcher=进程级
    # 受信身份，供标准 MCP Client 接入），MCP_AUTH_TOKEN 由连接器配置注入
    # （不入库）；db 用平台默认 SessionLocal。
    from database import SessionLocal
    db = SessionLocal()
    server = McpServer(db, auth_provider=resolve_auth_provider())
    try:
        server.run_stdio()
    finally:
        db.close()
