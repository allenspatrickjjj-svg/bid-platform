"""Phase 11.3 — AI 调用告警规则与评估。

基于 :mod:`ai_metrics` 的窗口聚合结果做阈值判定，产出可直接消费的告警列表。

设计取舍（诚实边界）：
- **规则不落库**：阈值以「内置默认值 + 查询参数覆盖」的方式生效，不引入新表与迁移。
  这样告警立刻可用且完全确定性、易测；后续若需多租户自定义持久化再单独演进。
- **小样本抑制**：窗口内调用数低于 ``min_calls`` 时不触发任何告警（避免 1 次失败
  =100% 错误率 的噪声告警），并在响应中置 ``suppressed_small_sample=True``。
- **分级**：超阈值 = warning；超阈值 2 倍 = critical。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from ai_metrics import MAX_WINDOW_MINUTES, ai_metrics

# 内置默认阈值
DEFAULT_THRESHOLDS: dict[str, float] = {
    "error_rate": 0.05,        # 错误率（0~1）
    "p95_latency_ms": 3000.0,  # P95 延迟（毫秒）
    "cost": 100.0,             # 窗口成本（元）
    "min_calls": 5.0,          # 触发告警所需最小样本量
}

# 规则名 → (取值来源路径, 中文名, 单位, 比较方向描述)
RULES = {
    "error_rate": {"label": "错误率", "unit": ""},
    "p95_latency_ms": {"label": "P95 延迟", "unit": "ms"},
    "cost": {"label": "窗口成本", "unit": "元"},
}


class AlertingError(Exception):
    """告警层基础错误。"""


class AlertingValidationError(AlertingError):
    """告警参数非法。"""


def _resolve_thresholds(overrides: Optional[dict[str, Any]] = None) -> dict[str, float]:
    merged = dict(DEFAULT_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if value is None or value == "":
            continue
        if key not in merged:
            raise AlertingValidationError(f"未知阈值项: {key}")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise AlertingValidationError(f"阈值 {key} 必须是数字")
        if key == "error_rate" and not 0.0 <= number <= 1.0:
            raise AlertingValidationError("error_rate 阈值必须在 0~1 之间")
        if key in {"p95_latency_ms", "cost", "min_calls"} and number < 0:
            raise AlertingValidationError(f"{key} 阈值不能为负数")
        merged[key] = number
    return merged


def evaluate_alerts(
    db: Session,
    tenant_id: int,
    *,
    window_minutes: int = 60,
    thresholds: Optional[dict[str, Any]] = None,
    project_id: Optional[int] = None,
    agent: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    execution_mode: Optional[str] = None,
) -> dict:
    """按窗口指标判定告警（租户隔离）。"""
    if not isinstance(window_minutes, int) or not 1 <= window_minutes <= MAX_WINDOW_MINUTES:
        raise AlertingValidationError(
            f"window_minutes 必须是 1~{MAX_WINDOW_MINUTES} 的整数")

    effective = _resolve_thresholds(thresholds)
    metrics = ai_metrics(
        db, tenant_id, window_minutes=window_minutes,
        bucket_minutes=max(1, window_minutes // 24) or 1,
        project_id=project_id, agent=agent, provider=provider,
        model=model, execution_mode=execution_mode,
    )
    totals = metrics["totals"]
    calls = int(totals["calls"] or 0)
    min_calls = int(effective["min_calls"])

    alerts: list[dict[str, Any]] = []
    suppressed = calls < min_calls

    if not suppressed:
        observations = {
            "error_rate": float(totals["error_rate"] or 0.0),
            "p95_latency_ms": float(totals["p95_latency_ms"] or 0.0),
            "cost": float(totals["cost"] or 0.0),
        }
        for rule, meta in RULES.items():
            value = observations[rule]
            limit = float(effective[rule])
            if value <= limit:
                continue
            severity = "critical" if value >= limit * 2 else "warning"
            shown_value = f"{value * 100:.1f}%" if rule == "error_rate" else \
                f"{value:.4g}{meta['unit']}"
            shown_limit = f"{limit * 100:.1f}%" if rule == "error_rate" else \
                f"{limit:.4g}{meta['unit']}"
            alerts.append({
                "rule": rule,
                "label": meta["label"],
                "severity": severity,
                "value": round(value, 4),
                "threshold": round(limit, 4),
                "message": f"{meta['label']} {shown_value} 超过阈值 {shown_limit}",
            })

    alerts.sort(key=lambda item: (item["severity"] != "critical", item["rule"]))

    return {
        "tenant_id": tenant_id,
        "window": metrics["window"],
        "thresholds": effective,
        "sample": {"calls": calls, "min_calls": min_calls},
        "suppressed_small_sample": suppressed,
        "alerts": alerts,
        "alert_count": len(alerts),
        "critical_count": sum(1 for item in alerts if item["severity"] == "critical"),
        "health": "critical" if any(a["severity"] == "critical" for a in alerts)
                  else ("warning" if alerts else "ok"),
    }
