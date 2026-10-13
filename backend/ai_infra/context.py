"""WAVE2 AI Gateway Foundation — 执行上下文（Phase 5）。

``AIExecutionContext`` 是所有 AI 调用的**强制伴生对象**：
- ``tenant_id`` 非空（fail-closed）——从构造上保证调用无法绕过 Tenant Isolation；
- ``request_id`` / ``trace_id`` 贯穿 Gateway → Provider → Accounting，
  用于链路追踪与记账回溯（``execution_id``）；
- ``to_dict()`` 只输出标识字段，**绝不含 prompt 内容**（日志安全）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping


class ExecutionContextError(ValueError):
    """执行上下文校验失败（fail-closed）。error_code 供 API/日志稳定消费。"""

    error_code = "invalid_execution_context"


@dataclass(frozen=True)
class AIExecutionContext:
    """AI 执行上下文。

    必填：tenant_id / task_type / request_id（构造时校验，空值即抛错）。
    可选：user_id / trace_id（缺省派生自 request_id）/ source / metadata。
    """

    tenant_id: str
    task_type: str
    request_id: str
    user_id: str = ""
    trace_id: str = ""
    source: str = "business"
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.tenant_id or not self.tenant_id.strip():
            raise ExecutionContextError("AIExecutionContext.tenant_id must not be empty")
        if not self.task_type or not self.task_type.strip():
            raise ExecutionContextError("AIExecutionContext.task_type must not be empty")
        if not self.request_id or not self.request_id.strip():
            raise ExecutionContextError("AIExecutionContext.request_id must not be empty")
        if not self.trace_id:
            # frozen dataclass：派生默认值需 object.__setattr__
            object.__setattr__(self, "trace_id", self.request_id)

    def to_dict(self) -> Dict[str, Any]:
        """脱敏视图：仅标识字段，用于日志/追踪，绝不含 prompt。"""
        return {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "task_type": self.task_type,
            "request_id": self.request_id,
            "trace_id": self.trace_id,
            "source": self.source,
        }
