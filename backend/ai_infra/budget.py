"""WAVE2 C-5.4 — Tenant Token Budget（D-12 裁决，2026-10-31）。

租户月度 Token 预算子系统：

1. **配置**（``AITenantBudget``，一租户一行）：``monthly_token_limit``
   nullable 语义 = **无限制**；``enabled`` = 显式停用开关（暂停强制而
   不丢失限额配置）。
2. **用量**（不落本表，禁第二权威）：由 ``ai_executions`` 按**日历月
   窗口**聚合派生——``total_tokens`` 全状态 sum（保守口径：pending /
   error 执行也可能已消耗 provider 额度，只计 success 会低估支出）。
   阻断时 provider 从未调用，无 token 发生，不产生自馈循环。
3. **强制语义三分**（向后兼容，未配置租户行为不变）：

   - 未配置行 / ``enabled=False`` / ``enabled=True 且 limit=None``
     → **不强制**；
   - ``enabled=True 且 limit 非空`` → ``used + estimate >= limit``
     即阻断（``estimate`` 缺省 0，退化为 D-12 基准式 ``used >= limit``；
     Gateway 传入 ``request.max_tokens`` 作为调用前消耗估计）。

4. **fail closed**：``check()`` 自身异常（DB 故障等）一律包装为
   ``BudgetCheckError`` **阻断**（支出管控安全方向，不静默放行）；
   ``BudgetExceededError`` 原样透传（防误包）。
5. **窗口口径**：日历月（本地时间基准，与 Phase 62 ``_deadline_date``
   等代码库惯例一致）；``now`` 可注入保测试确定性；窗口比较基于
   ISO 字符串（定宽格式字典序 = 时间序）。

租户标识：预算表 ``tenant_id`` 为 Integer FK→``tenants.id``。digit
字符串（如 Gateway ``AIExecutionContext.tenant_id``）自动归一为 int；
非数字标识（如单测 ``"t-001"``）不匹配任何预算行 → 不强制（SQLite）；
PG 下该比较本身报错 → 经 ``check`` 包装为 ``BudgetCheckError`` 阻断
（保守方向）。

设计约束：
- 本模块**禁导入 gateway**（防环）；依赖方向 budget ← gateway。
- 只读配置 + 聚合用量，不删改 ``ai_executions``（审计不可毁）。
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Optional, Tuple, Union

from sqlalchemy import func
from sqlalchemy.orm import Session

# Import models from the root backend models module (not relative import to ai_infra)
try:
    from models import AIExecution, AITenantBudget
except ImportError:
    # Fallback for when running tests in different contexts
    from ..models import AIExecution, AITenantBudget


class BudgetError(RuntimeError):
    """预算子系统基础异常。error_code 稳定，供 API/日志/测试消费。"""

    error_code = "budget_error"


class BudgetInputError(BudgetError):
    """预算输入非法（limit 非正整数、tenant_id 无法归一、estimate 为负）。

    调用契约违例——非基础设施故障；``check()`` 中该异常**直抛不包装**
    （与 BudgetCheckError 的可诊断性区分）。
    """

    error_code = "budget_invalid_input"


class BudgetExceededError(BudgetError):
    """租户月度 Token 预算已耗尽（enabled 且 used + estimate >= limit）。"""

    error_code = "budget_exceeded"


class BudgetCheckError(BudgetError):
    """预算检查自身失败（DB 故障等）→ fail closed 阻断，不静默放行。"""

    error_code = "budget_check_failed"


def month_window(
    now: Optional[Union[datetime.datetime, datetime.date]] = None,
) -> Tuple[str, str, str]:
    """日历月窗口 → ``(label, start_iso, next_iso)``。

    - ``label``：``YYYY-MM``（展示键）；
    - ``start_iso`` / ``next_iso``：窗口闭开区间 ``[start, next)`` 的
      ISO 字符串边界（本地时间，naive）；
    - ``now`` 可注入（测试确定性）；缺省 ``datetime.datetime.now()``；
     感知datetime 先转本地 naive，``date`` 按当日 00:00 处理。
    """
    if now is None:
        now = datetime.datetime.now()
    elif isinstance(now, datetime.datetime):
        if now.tzinfo is not None:
            now = now.astimezone().replace(tzinfo=None)
    elif isinstance(now, datetime.date):  # date（非 datetime）按 00:00
        now = datetime.datetime(now.year, now.month, now.day)
    else:
        raise BudgetInputError(
            "month_window(now=...) expects datetime/date/None, "
            f"got {type(now).__name__}"
        )
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        nxt = start.replace(year=start.year + 1, month=1)
    else:
        nxt = start.replace(month=start.month + 1)
    return start.strftime("%Y-%m"), start.isoformat(), nxt.isoformat()


class TenantBudgetService:
    """租户 Token 预算服务（配置 CRUD + 窗口用量 + 强制检查）。

    用法::

        service = TenantBudgetService(db)
        service.upsert_budget(tenant_id=3, monthly_token_limit=1_000_000, enabled=True)
        status = service.status(3)            # GET 视图（不强制）
        status = service.check(3, estimate_tokens=512)  # 闸门（超限抛错）
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- 配置 CRUD ----

    def get_budget(self, tenant_id: Union[int, str]) -> Optional[AITenantBudget]:
        """查询租户预算配置行；未配置返回 None（= 不强制）。"""
        key = self._coerce_tenant_id(tenant_id)
        return (
            self.db.query(AITenantBudget)
            .filter(AITenantBudget.tenant_id == key)
            .first()
        )

    def upsert_budget(
        self,
        tenant_id: Union[int, str],
        monthly_token_limit: Optional[int],
        enabled: bool,
    ) -> AITenantBudget:
        """创建或更新租户预算（幂等 create-or-update，一租户一行）。

        校验：``monthly_token_limit`` 为**正整数或 None**（None = 无限制，
        显式不限流）；``enabled`` 必须为 bool。非法输入抛
        ``BudgetInputError``（不落半条状态）。
        """
        key = self._coerce_tenant_id(tenant_id)
        limit = self._validate_limit(monthly_token_limit)
        if not isinstance(enabled, bool):
            raise BudgetInputError(
                f"enabled must be a boolean, got {type(enabled).__name__}"
            )
        now_iso = datetime.datetime.now().isoformat()
        row = self.get_budget(key)
        if row is None:
            row = AITenantBudget(
                tenant_id=key,
                monthly_token_limit=limit,
                enabled=enabled,
                created_at=now_iso,
                updated_at=now_iso,
            )
            self.db.add(row)
        else:
            row.monthly_token_limit = limit
            row.enabled = enabled
            row.updated_at = now_iso
        self.db.commit()
        self.db.refresh(row)
        return row

    # ---- 用量与状态 ----

    def window_usage(
        self,
        tenant_id: Union[int, str],
        now: Optional[Union[datetime.datetime, datetime.date]] = None,
    ) -> Dict[str, Any]:
        """日历月窗口用量（全状态 sum(total_tokens) + 执行计数）。

        窗口基于 ``ai_executions.created_at`` ISO 字符串区间比较
        （``[start, next)``）。异常不包装（由调用方决定语义）。
        """
        key = self._coerce_tenant_id(tenant_id)
        label, start_iso, next_iso = month_window(now)
        row = (
            self.db.query(
                func.coalesce(func.sum(AIExecution.total_tokens), 0),
                func.count(AIExecution.id),
            )
            .filter(
                AIExecution.tenant_id == key,
                AIExecution.created_at >= start_iso,
                AIExecution.created_at < next_iso,
            )
            .one()
        )
        return {
            "window": label,
            "window_start": start_iso,
            "window_end": next_iso,
            "used_tokens": int(row[0] or 0),
            "executions": int(row[1] or 0),
        }

    def status(
        self,
        tenant_id: Union[int, str],
        now: Optional[Union[datetime.datetime, datetime.date]] = None,
    ) -> Dict[str, Any]:
        """GET 端点视图：配置 + 当前窗口用量（只读，不强制、不抛预算异常）。"""
        key = self._coerce_tenant_id(tenant_id)
        budget = self.get_budget(key)
        usage = self.window_usage(key, now=now)
        return self._build_status(key, budget, usage, estimate=0)

    def check(
        self,
        tenant_id: Union[int, str],
        now: Optional[Union[datetime.datetime, datetime.date]] = None,
        estimate_tokens: int = 0,
    ) -> Dict[str, Any]:
        """预算闸（Gateway 调用）：超限抛 ``BudgetExceededError``。

        返回与 ``status()`` 同构的状态 dict（含 enforced / remaining）。
        fail closed：除 ``BudgetExceededError`` 外的任何异常（DB 故障
        等）包装为 ``BudgetCheckError`` 阻断——支出管控不静默放行。
        输入校验（tenant_id / estimate）在 try 之外，``BudgetInputError``
        直抛（调用契约违例，可诊断性优先）。
        """
        key = self._coerce_tenant_id(tenant_id)
        estimate = self._validate_estimate(estimate_tokens)
        try:
            budget = self.get_budget(key)
            usage = self.window_usage(key, now=now)
            status = self._build_status(key, budget, usage, estimate=estimate)
            if status["enforced"] and (
                status["used_tokens"] + estimate >= status["monthly_token_limit"]
            ):
                raise BudgetExceededError(
                    f"tenant {key} monthly token budget exceeded: used "
                    f"{status['used_tokens']} + estimate {estimate} >= limit "
                    f"{status['monthly_token_limit']} (window {status['window']})"
                )
            return status
        except BudgetExceededError:
            raise
        except Exception as exc:  # noqa: BLE001 — fail closed：一律转阻断
            raise BudgetCheckError(
                f"budget check failed for tenant {key!r}: {exc}"
            ) from exc

    # ---- 内部 ----

    def _build_status(
        self,
        tenant_key: int,
        budget: Optional[AITenantBudget],
        usage: Dict[str, Any],
        estimate: int,
    ) -> Dict[str, Any]:
        """配置 × 用量 → 状态视图（三分强制语义的唯一事实源）。"""
        configured = budget is not None
        enabled = bool(budget.enabled) if configured else False
        limit = budget.monthly_token_limit if configured else None
        enforced = bool(configured and enabled and limit is not None)
        used = int(usage["used_tokens"])
        remaining = max(int(limit) - used, 0) if enforced else None
        return {
            "tenant_id": tenant_key,
            "configured": configured,
            "enabled": enabled,
            "monthly_token_limit": int(limit) if limit is not None else None,
            "enforced": enforced,
            "estimate_tokens": estimate,
            "used_tokens": used,
            "remaining_tokens": remaining,
            "window": usage["window"],
            "window_start": usage["window_start"],
            "window_end": usage["window_end"],
            "executions": usage["executions"],
        }

    @staticmethod
    def _coerce_tenant_id(tenant_id: Union[int, str]) -> Union[int, str]:
        """归一租户标识：int 原样；digit 字符串转 int；其余原样返回。

        非数字标识（如单测 ``"t-001"``）不匹配任何预算行 → 不强制；
        空值/类型非法抛 ``BudgetInputError``。
        """
        if isinstance(tenant_id, bool):
            raise BudgetInputError("tenant_id must not be a boolean")
        if isinstance(tenant_id, int):
            return tenant_id
        if isinstance(tenant_id, str):
            text = tenant_id.strip()
            if not text:
                raise BudgetInputError("tenant_id must not be empty")
            try:
                return int(text)
            except ValueError:
                return tenant_id
        raise BudgetInputError(
            f"tenant_id must be int or str, got {type(tenant_id).__name__}"
        )

    @staticmethod
    def _validate_limit(value: Optional[int]) -> Optional[int]:
        """限额校验：正整数或 None（None = 无限制）。bool 显式排除。"""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise BudgetInputError(
                "monthly_token_limit must be a positive integer or null, "
                f"got {value!r}"
            )
        if value <= 0:
            raise BudgetInputError(
                "monthly_token_limit must be a positive integer or null, "
                f"got {value!r}"
            )
        return value

    @staticmethod
    def _validate_estimate(value: int) -> int:
        """调用前消耗估计校验：非负 int（Gateway 传 request.max_tokens）。"""
        if isinstance(value, bool) or not isinstance(value, int):
            raise BudgetInputError(
                f"estimate_tokens must be a non-negative integer, got {value!r}"
            )
        if value < 0:
            raise BudgetInputError(
                f"estimate_tokens must be a non-negative integer, got {value!r}"
            )
        return value
