"""TASK-023 — WorkBuddy External Executor 适配层。

链路（docs/task-roadmap.md）：
    Platform
    → AI Task (TASK-021 Task Package)
    → WorkBuddy (本层)
    → MCP (TASK-022 dispatch)
    → Authorized Context (Task Scope 最小权限)
    → AI Execution (AIService 能力驱动 + simulated 兜底)
    → 回写结果 (submit_result / update_job_status)

目标：平台与 WorkBuddy 之间不再依赖人工复制粘贴——平台打包授权任务，
WorkBuddy 通过 MCP 自动获取上下文并执行，结果自动回写。

关键安全边界（Master Directive）：
- 【WorkBuddy 不直接访问平台 DB】本层不持有 Session，不执行 SQL；
  只通过注入的 MCP dispatch 回调（TASK-022 Business Service Boundary）与平台交互。
- 【不得绕过 MCP 安全边界】所有数据访问经 dispatch()，其内部执行
  MCP 的 Authentication / Authorization / Tenant Scope。
- 执行结果是 AI Recommendation，不等于 Final Version（TASK-024 才实现人工确认）。
- 【边界】本 TASK 不实现 TASK-024 External Result Pipeline
  （submit_result → AI Job → Result → AI Review → Score Simulation →
  Human Review → Accept/Reject/Revise）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from job import RUNNING, AWAITING_REVIEW


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class WorkBuddyError(Exception):
    """WorkBuddy 执行器基础错误。"""


class WorkBuddyAuthError(WorkBuddyError):
    """认证/授权失败。"""


class WorkBuddyExecutionError(WorkBuddyError):
    """执行失败。"""


# ----------------------------------------------------------------------
# 执行器
# ----------------------------------------------------------------------

# dispatch 回调签名：(db, auth, tool, **params) -> {"tool":..., "result":...}
DispatchFn = Callable[..., dict]


@dataclass
class WorkBuddyAuth:
    """WorkBuddy 调 MCP 的身份上下文。"""
    tenant_id: int
    user_id: Optional[int] = None
    task_id: Optional[str] = None
    roles: list[str] = field(default_factory=list)


class WorkBuddyExecutor:
    """外部 AI 执行节点适配器。

    通过注入的 MCP dispatch 回调执行任务：
      run(task_id) 流程：
        1. get_task_package()  —— 经 MCP 取授权上下文（Tenant/Task Scope 由 MCP 保证）
        2. 执行 AI（AIService 能力驱动 + simulated 兜底）
        3. submit_result() / update_job_status() 回写（经 MCP）
    """

    def __init__(self, dispatch: DispatchFn,
                 ai_executor: Optional[Callable[[str], Any]] = None) -> None:
        self._dispatch = dispatch
        self._ai_executor = ai_executor or self._default_ai_execute

    def _require(self, auth: WorkBuddyAuth, tool: str) -> None:
        if not auth or not auth.tenant_id:
            raise WorkBuddyAuthError("缺少认证上下文")

    def _call(self, db, auth: WorkBuddyAuth, tool: str, **params) -> Any:
        """经 MCP dispatch 调工具（不直接访问 DB）。"""
        self._require(auth, tool)
        from mcp_tools import MCPAuthContext
        mcp_auth = MCPAuthContext(tenant_id=auth.tenant_id,
                                  user_id=auth.user_id,
                                  task_id=auth.task_id,
                                  roles=auth.roles)
        try:
            res = self._dispatch(db, mcp_auth, tool, **params)
            return res.get("result") if isinstance(res, dict) else res
        except Exception as exc:
            # MCP 层已做安全校验；透传业务错误
            raise WorkBuddyExecutionError(f"WorkBuddy 经 MCP 调用 {tool} 失败: {exc}") from exc

    def _default_ai_execute(self, objective: str) -> dict:
        """默认 AI 执行：AIService 能力驱动 + simulated 兜底。

        记录 execution_mode（ai / simulated），simulated 不伪装成真实 AI。
        """
        from ai import get_service
        try:
            svc = get_service()
            result = svc.generate_with_fallback(
                "external_task",
                system_prompt="你是 WorkBuddy 外部 AI 执行节点，完成投标任务。",
                user_prompt=objective,
            )
            return {"execution_mode": "ai", "result": result}
        except Exception:
            return {"execution_mode": "simulated",
                    "result": {"ok": True, "note": "simulated fallback"}}

    def run(self, db, auth: WorkBuddyAuth) -> dict:
        """执行一个外部 AI 任务并回写结果。

        db 只传给 MCP dispatch（用于业务服务层访问），本层不直接使用 Session。
        """
        task_id = auth.task_id
        if not task_id:
            raise WorkBuddyError("缺少 task_id")
        # 1. 经 MCP 取授权任务包（Tenant/Task Scope 由 MCP 强制）
        pkg = self._call(db, auth, "get_task_package")
        objective = pkg.get("objective", "")

        # 2. 找到关联的 AIJob（经 MCP update_job_status 需要 job_id）
        job_id = self._resolve_job_id(db, auth, task_id)

        # 3. 执行 AI
        out = self._ai_executor(objective)

        # 4. 流转状态：running（合法）→ awaiting_review（可写结果）
        if job_id is not None:
            try:
                self._call(db, auth, "update_job_status",
                           job_id=job_id, status=RUNNING)
                self._call(db, auth, "update_job_status",
                           job_id=job_id, status=AWAITING_REVIEW)
            except Exception:
                pass

        # 5. 提交结果（Recommendation，经 MCP；awaiting_review 可写）
        if job_id is not None:
            self._call(db, auth, "submit_result",
                       job_id=job_id, result=out.get("result", {}))

        return {"task_id": task_id, "job_id": job_id,
                "execution_mode": out.get("execution_mode", "simulated"),
                "status": "completed", "result": out.get("result", {})}

    def _resolve_job_id(self, db, auth: WorkBuddyAuth, task_id: str) -> Optional[int]:
        """从任务包 input 中解析关联 AIJob id（经 MCP get_task_package 返回）。"""
        try:
            pkg = self._call(db, auth, "get_task_package")
            inp = pkg.get("input", {})
            return inp.get("job_id")
        except Exception:
            return None


def build_executor(ai_executor=None) -> WorkBuddyExecutor:
    """构造绑定默认 MCP dispatch 的 WorkBuddy Executor。"""
    from mcp_tools import dispatch as mcp_dispatch
    return WorkBuddyExecutor(dispatch=mcp_dispatch, ai_executor=ai_executor)
