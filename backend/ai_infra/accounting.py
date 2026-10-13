"""WAVE2 AI Gateway Foundation — Token 记账（Phase 6）。

当前实现为**内存 mock sink**：进程重启即丢失，仅用于验证记账链路
（Gateway → Accounting）与成本估算口径。持久化记账（DB 表 / 指标导出）
属于后续 Phase，不在本任务范围（ Known limitations 记录）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class TokenUsage:
    """单次 AI 调用的 token 用量与成本记录。

    必备字段（任务 Phase 6）：input_tokens / output_tokens /
    total_tokens / estimated_cost / provider / model / execution_id。
    ``tenant_id`` 为可选扩展字段：由 ExecutionContext 带入，用于后续
    按租户归集成本；当前内存 sink 不做强隔离校验。
    """

    input_tokens: int
    output_tokens: int
    provider_id: str
    model_id: str
    execution_id: str
    estimated_cost: float = 0.0
    currency: str = "CNY"
    tenant_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise ValueError("TokenUsage token counts must not be negative")
        if not self.execution_id:
            raise ValueError("TokenUsage.execution_id must not be empty")
        if not self.provider_id or not self.model_id:
            raise ValueError("TokenUsage.provider_id / model_id must not be empty")
        if self.estimated_cost < 0:
            raise ValueError("TokenUsage.estimated_cost must not be negative")

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class TokenAccounting:
    """Token 记账器（内存 mock sink，线程安全由 GIL + 简单 append 保证）。

    典型链路：Gateway.execute() 在 Provider 返回后调用 ``record()``，
    每条记录携带 ``execution_id``（= ExecutionContext.request_id），
    可与执行上下文关联回溯。
    """

    def __init__(self, max_records: int = 10_000) -> None:
        if max_records <= 0:
            raise ValueError("TokenAccounting.max_records must be positive")
        self._records: List[TokenUsage] = []
        self._max_records = max_records

    def record(self, usage: TokenUsage) -> None:
        if not isinstance(usage, TokenUsage):
            raise TypeError("TokenAccounting.record expects a TokenUsage instance")
        self._records.append(usage)
        # 有界缓冲：超出上限丢弃最旧记录（mock sink，防内存无界增长）。
        if len(self._records) > self._max_records:
            del self._records[: len(self._records) - self._max_records]

    def records(self) -> Tuple[TokenUsage, ...]:
        return tuple(self._records)

    def count(self) -> int:
        return len(self._records)

    def totals(self) -> Dict[str, float]:
        """聚合总量：input / output / total tokens 与 estimated_cost。"""
        return {
            "input_tokens": sum(r.input_tokens for r in self._records),
            "output_tokens": sum(r.output_tokens for r in self._records),
            "total_tokens": sum(r.total_tokens for r in self._records),
            "estimated_cost": round(sum(r.estimated_cost for r in self._records), 6),
            "records": float(len(self._records)),
        }

    def totals_by_model(self) -> Dict[str, Dict[str, float]]:
        out: Dict[str, Dict[str, float]] = {}
        for r in self._records:
            bucket = out.setdefault(
                r.model_id,
                {"input_tokens": 0.0, "output_tokens": 0.0,
                 "total_tokens": 0.0, "estimated_cost": 0.0, "records": 0.0},
            )
            bucket["input_tokens"] += r.input_tokens
            bucket["output_tokens"] += r.output_tokens
            bucket["total_tokens"] += r.total_tokens
            bucket["estimated_cost"] += r.estimated_cost
            bucket["records"] += 1
        for bucket in out.values():
            bucket["estimated_cost"] = round(bucket["estimated_cost"], 6)
        return out
