"""Phase 11.2 — AI 调用指标采集（时间序列 / 分位延迟 / 错误率）。

与既有 ``observability.trace_summary`` 的区别：

- ``trace_summary`` 是**全量快照**聚合（不过滤时间、只给平均延迟、无错误率）；
- 本模块提供**时间窗口 + 时间分桶 + p50/p95 + 错误率 + 多维分解**，
  供看板与告警消费。

实现约束（跨 SQLite / PostgreSQL 均可跑）：
- ``AITrace.created_at`` 是 ``"YYYY-MM-DD HH:MM"`` 定宽字符串，字典序即时间序，
  因此窗口过滤直接用字符串比较，**不依赖任何方言日期函数**；
- 分桶在 Python 侧完成（样本量受 ``MAX_SAMPLES`` 与分桶数上限双重约束）。

诚实边界：
- 样本超过 ``MAX_SAMPLES`` 时按 id 倒序截断，并在响应中置 ``truncated=True``；
- 无 ``created_at`` 的脏数据不计入窗口统计，但会如实回报
  ``excluded_without_timestamp`` 计数。
"""
from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import AITrace

# 单次查询样本上限（防全表拖垮）
MAX_SAMPLES = 50000
# 窗口上限：30 天
MAX_WINDOW_MINUTES = 43200
# 分桶上限：防止 window/bucket 组合炸出海量桶
MAX_BUCKETS = 720

TIME_FORMAT = "%Y-%m-%d %H:%M"


class MetricsError(Exception):
    """指标层基础错误。"""


class MetricsValidationError(MetricsError):
    """指标查询参数非法。"""


def _percentile(sorted_values: list[int], percentile: float) -> float:
    """最近秩（nearest-rank）分位数；空列表返回 0.0。"""
    if not sorted_values:
        return 0.0
    rank = max(1, int(round(percentile / 100.0 * len(sorted_values))))
    return float(sorted_values[min(rank, len(sorted_values)) - 1])


def _validate(window_minutes: int, bucket_minutes: int) -> None:
    if not isinstance(window_minutes, int) or not 1 <= window_minutes <= MAX_WINDOW_MINUTES:
        raise MetricsValidationError(
            f"window_minutes 必须是 1~{MAX_WINDOW_MINUTES} 的整数")
    if not isinstance(bucket_minutes, int) or not 1 <= bucket_minutes <= 1440:
        raise MetricsValidationError("bucket_minutes 必须是 1~1440 的整数")
    if bucket_minutes > window_minutes:
        raise MetricsValidationError("bucket_minutes 不能大于 window_minutes")
    buckets = window_minutes // bucket_minutes
    if buckets > MAX_BUCKETS:
        raise MetricsValidationError(
            f"分桶数 {buckets} 超过上限 {MAX_BUCKETS}（请调大 bucket_minutes）")


def _floor_to_bucket(moment: datetime.datetime, bucket_minutes: int) -> datetime.datetime:
    floor_minute = (moment.minute // bucket_minutes) * bucket_minutes
    return moment.replace(minute=floor_minute, second=0, microsecond=0)


def ai_metrics(
    db: Session,
    tenant_id: int,
    *,
    window_minutes: int = 1440,
    bucket_minutes: int = 60,
    project_id: Optional[int] = None,
    agent: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    execution_mode: Optional[str] = None,
) -> dict:
    """按时间窗口聚合 AI 调用指标（租户隔离，跨租户即空集）。"""
    _validate(window_minutes, bucket_minutes)

    now = datetime.datetime.now()
    cutoff = now - datetime.timedelta(minutes=window_minutes)
    cutoff_str = cutoff.strftime(TIME_FORMAT)

    query = db.query(AITrace).filter(AITrace.tenant_id == tenant_id)
    if project_id is not None:
        query = query.filter(AITrace.project_id == project_id)
    if agent:
        query = query.filter(AITrace.agent == agent)
    if provider:
        query = query.filter(AITrace.provider == provider)
    if model:
        query = query.filter(AITrace.model == model)
    if execution_mode:
        query = query.filter(AITrace.execution_mode == execution_mode)

    total_matching = query.count()
    windowed = query.filter(
        AITrace.created_at.isnot(None),
        AITrace.created_at >= cutoff_str,
    )
    in_window = windowed.count()
    rows = windowed.order_by(AITrace.id.desc()).limit(MAX_SAMPLES).all()
    rows.reverse()  # 还原为时间正序

    truncated = in_window > MAX_SAMPLES
    excluded_without_timestamp = total_matching - in_window

    latencies = sorted(int(row.latency_ms or 0) for row in rows)
    failures = sum(1 for row in rows if (row.failure or "").strip())
    total = len(rows)

    # --- 时间分桶（含空桶补齐，使前端折线连续） ---
    buckets: dict[str, dict[str, Any]] = {}
    bucket_start = _floor_to_bucket(cutoff, bucket_minutes)
    cursor = bucket_start
    while cursor <= now:
        buckets[cursor.strftime(TIME_FORMAT)] = {
            "bucket_start": cursor.strftime(TIME_FORMAT),
            "calls": 0, "failures": 0, "tokens": 0,
            "cost": 0.0, "latency_sum_ms": 0,
        }
        cursor += datetime.timedelta(minutes=bucket_minutes)

    for row in rows:
        raw = (row.created_at or "").strip()
        try:
            moment = datetime.datetime.strptime(raw[:16], TIME_FORMAT)
        except ValueError:
            continue
        key = _floor_to_bucket(moment, bucket_minutes).strftime(TIME_FORMAT)
        # 越界数据（时钟回拨等）不凭空造桶
        bucket = buckets.get(key)
        if bucket is None:
            continue
        bucket["calls"] += 1
        bucket["failures"] += 1 if (row.failure or "").strip() else 0
        bucket["tokens"] += int(row.token_usage or 0)
        bucket["cost"] += float(row.cost or 0.0)
        bucket["latency_sum_ms"] += int(row.latency_ms or 0)

    series = []
    for key in sorted(buckets):
        item = buckets[key]
        calls = item["calls"]
        series.append({
            "bucket_start": item["bucket_start"],
            "calls": calls,
            "failures": item["failures"],
            "error_rate": round(item["failures"] / calls, 4) if calls else 0.0,
            "tokens": item["tokens"],
            "cost": round(item["cost"], 4),
            "avg_latency_ms": round(item["latency_sum_ms"] / calls, 2) if calls else 0.0,
        })

    def _group(attribute: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = str(getattr(row, attribute) or "(unknown)")
            item = out.setdefault(key, {"calls": 0, "failures": 0, "tokens": 0,
                                        "cost": 0.0, "latency_sum_ms": 0})
            item["calls"] += 1
            item["failures"] += 1 if (row.failure or "").strip() else 0
            item["tokens"] += int(row.token_usage or 0)
            item["cost"] += float(row.cost or 0.0)
            item["latency_sum_ms"] += int(row.latency_ms or 0)
        return {
            key: {
                "calls": item["calls"],
                "failures": item["failures"],
                "error_rate": round(item["failures"] / item["calls"], 4) if item["calls"] else 0.0,
                "tokens": item["tokens"],
                "cost": round(item["cost"], 4),
                "avg_latency_ms": round(item["latency_sum_ms"] / item["calls"], 2)
                if item["calls"] else 0.0,
            }
            for key, item in sorted(out.items())
        }

    return {
        "tenant_id": tenant_id,
        "window": {
            "from": cutoff_str,
            "to": now.strftime(TIME_FORMAT),
            "window_minutes": window_minutes,
            "bucket_minutes": bucket_minutes,
        },
        "totals": {
            "calls": total,
            "failures": failures,
            "error_rate": round(failures / total, 4) if total else 0.0,
            "tokens": sum(int(row.token_usage or 0) for row in rows),
            "cost": round(sum(float(row.cost or 0.0) for row in rows), 4),
            "avg_latency_ms": round(sum(latencies) / total, 2) if total else 0.0,
            "p50_latency_ms": round(_percentile(latencies, 50), 2),
            "p95_latency_ms": round(_percentile(latencies, 95), 2),
            "max_latency_ms": float(latencies[-1]) if latencies else 0.0,
        },
        "series": series,
        "by_provider": _group("provider"),
        "by_model": _group("model"),
        "by_agent": _group("agent"),
        "data_quality": {
            "truncated": truncated,
            "max_samples": MAX_SAMPLES,
            "excluded_without_timestamp": excluded_without_timestamp,
        },
    }
