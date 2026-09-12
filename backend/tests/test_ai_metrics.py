"""Phase 11.2 — AI 调用指标采集（ai_metrics + REST）。

覆盖：
- 空窗口零值安全（不除零）
- 窗口过滤：窗口外的 trace 不进入统计
- totals：调用量 / 失败数 / 错误率 / token / 成本 / 平均·p50·p95·最大延迟
- 时间序列分桶：落在正确桶、空桶补齐、越界与脏时间不凭空造桶
- 多维分解 by_provider / by_model / by_agent
- 租户隔离：跨租户 trace 不进统计
- 参数校验：window / bucket 非法一律 MetricsValidationError（HTTP 400）
- data_quality：无 created_at 的脏数据如实回报计数

隔离：独立内存 SQLite + StaticPool，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ai_metrics import (
    MAX_SAMPLES,
    MAX_WINDOW_MINUTES,
    MetricsValidationError,
    ai_metrics,
)
from database import Base, get_db
import main as app_main
from models import AITrace, Tenant

TENANT_A = 9001
TENANT_B = 9002
TIME_FORMAT = "%Y-%m-%d %H:%M"


def _now() -> datetime.datetime:
    return datetime.datetime.now()


def _at(minutes_ago: int) -> str:
    return (_now() - datetime.timedelta(minutes=minutes_ago)).strftime(TIME_FORMAT)


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    session.add_all([Tenant(id=TENANT_A, code="ta", name="TA"),
                     Tenant(id=TENANT_B, code="tb", name="TB")])
    session.commit()
    yield session
    session.close()
    tmp_engine.dispose()


def _trace(db, *, minutes_ago=5, tenant_id=TENANT_A, provider="starsea",
           model="m1", agent="bid-agent", latency=100, cost=1.0, tokens=10,
           failure=None, created_at=None):
    row = AITrace(
        id=100000 + db.query(AITrace).count(),
        tenant_id=tenant_id,
        request_id="r",
        trace_id=f"t-{db.query(AITrace).count()}",
        agent=agent,
        provider=provider,
        model=model,
        execution_mode="ai",
        token_usage=tokens,
        cost=cost,
        latency_ms=latency,
        failure=failure,
        created_at=created_at if created_at is not None else _at(minutes_ago),
    )
    db.add(row)
    db.commit()
    return row


class TestEmptyWindow:

    def test_empty_returns_zeroed_totals(self, db):
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        totals = result["totals"]
        assert totals["calls"] == 0
        assert totals["error_rate"] == 0.0
        assert totals["avg_latency_ms"] == 0.0
        assert totals["p95_latency_ms"] == 0.0
        assert result["series"], "空窗口也应返回补齐的时间桶"
        assert all(item["calls"] == 0 for item in result["series"])


class TestWindowFiltering:

    def test_rows_outside_window_excluded(self, db):
        _trace(db, minutes_ago=10, latency=100, cost=1.0)
        _trace(db, minutes_ago=70, latency=999, cost=99.0)
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        assert result["totals"]["calls"] == 1
        assert result["totals"]["cost"] == 1.0

    def test_tenant_isolation(self, db):
        _trace(db, minutes_ago=5, tenant_id=TENANT_A)
        _trace(db, minutes_ago=5, tenant_id=TENANT_B, latency=555)
        assert ai_metrics(db, TENANT_A, window_minutes=60)["totals"]["calls"] == 1
        assert ai_metrics(db, TENANT_B, window_minutes=60)["totals"]["calls"] == 1
        assert ai_metrics(db, 999999, window_minutes=60)["totals"]["calls"] == 0

    def test_rows_without_timestamp_reported(self, db):
        # created_at 有 Python 侧 default，须显式 UPDATE 成 NULL 才是真脏数据
        stale = _trace(db, minutes_ago=5)
        _trace(db, minutes_ago=6)
        db.query(AITrace).filter(AITrace.id == stale.id).update(
            {"created_at": None}, synchronize_session=False)
        db.commit()

        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        assert result["totals"]["calls"] == 1
        assert result["data_quality"]["excluded_without_timestamp"] == 1


class TestAggregates:

    def test_totals_and_percentiles(self, db):
        for latency in (100, 200, 300, 400):
            _trace(db, minutes_ago=5, latency=latency, cost=0.5, tokens=7)
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        totals = result["totals"]
        assert totals["calls"] == 4
        assert totals["tokens"] == 28
        assert totals["cost"] == 2.0
        assert totals["avg_latency_ms"] == 250.0
        assert totals["p50_latency_ms"] == 200.0
        assert totals["p95_latency_ms"] == 400.0
        assert totals["max_latency_ms"] == 400.0

    def test_error_rate(self, db):
        _trace(db, minutes_ago=5, failure=None)
        _trace(db, minutes_ago=6, failure="")
        _trace(db, minutes_ago=7, failure="boom")
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        assert result["totals"]["calls"] == 3
        assert result["totals"]["failures"] == 1
        assert result["totals"]["error_rate"] == round(1 / 3, 4)

    def test_group_breakdowns(self, db):
        _trace(db, minutes_ago=5, provider="p1", model="m1", agent="a1", cost=1.0)
        _trace(db, minutes_ago=6, provider="p1", model="m2", agent="a2", cost=2.0)
        _trace(db, minutes_ago=7, provider="p2", model="m2", agent="a2", cost=4.0)
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        assert result["by_provider"]["p1"]["calls"] == 2
        assert result["by_provider"]["p2"]["calls"] == 1
        assert result["by_provider"]["p1"]["cost"] == 3.0
        assert result["by_model"]["m2"]["calls"] == 2
        assert result["by_agent"]["a2"]["calls"] == 2
        assert result["by_agent"]["a2"]["avg_latency_ms"] >= 0

    def test_dimension_filters(self, db):
        _trace(db, minutes_ago=5, provider="p1")
        _trace(db, minutes_ago=6, provider="p2")
        result = ai_metrics(db, TENANT_A, window_minutes=60, provider="p1")
        assert result["totals"]["calls"] == 1
        assert list(result["by_provider"]) == ["p1"]


class TestSeriesBucketing:

    def test_rows_land_in_correct_buckets(self, db):
        _trace(db, minutes_ago=100, latency=10)
        _trace(db, minutes_ago=10, latency=20)
        result = ai_metrics(db, TENANT_A, window_minutes=120, bucket_minutes=60)
        series = {item["bucket_start"]: item for item in result["series"]}

        older_key = (_now() - datetime.timedelta(minutes=100)).strftime("%Y-%m-%d %H:00")
        newer_key = (_now() - datetime.timedelta(minutes=10)).strftime("%Y-%m-%d %H:00")
        assert series[older_key]["calls"] == 1
        assert series[newer_key]["calls"] == 1
        assert sum(item["calls"] for item in result["series"]) == 2

    def test_garbage_timestamp_does_not_create_buckets(self, db):
        _trace(db, created_at="not-a-time")
        result = ai_metrics(db, TENANT_A, window_minutes=60, bucket_minutes=60)
        assert sum(item["calls"] for item in result["series"]) == 0
        assert result["data_quality"]["excluded_without_timestamp"] == 0

    def test_series_is_time_ordered(self, db):
        _trace(db, minutes_ago=5)
        result = ai_metrics(db, TENANT_A, window_minutes=180, bucket_minutes=60)
        keys = [item["bucket_start"] for item in result["series"]]
        assert keys == sorted(keys)


class TestValidation:

    @pytest.mark.parametrize("window,bucket", [
        (0, 60), (-1, 60), (MAX_WINDOW_MINUTES + 1, 60),
        (60, 0), (60, 1441), (60, 120),
    ])
    def test_invalid_params_rejected(self, db, window, bucket):
        with pytest.raises(MetricsValidationError):
            ai_metrics(db, TENANT_A, window_minutes=window, bucket_minutes=bucket)

    def test_too_many_buckets_rejected(self, db):
        with pytest.raises(MetricsValidationError):
            ai_metrics(db, TENANT_A, window_minutes=MAX_WINDOW_MINUTES, bucket_minutes=1)

    def test_max_samples_constant_sane(self):
        assert 1000 <= MAX_SAMPLES <= 200000


# --------------------------------------------------------------------------- #
# HTTP 面
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


class TestMetricsHttp:

    def test_unauth_401(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/metrics")
        assert r.status_code == 401, r.text

    def test_invalid_params_400(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/metrics?window_minutes=0", headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "window_minutes" in r.json()["detail"]

    def test_valid_returns_metrics_shape(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/metrics?window_minutes=60&bucket_minutes=60",
                  headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["tenant_id"] == 1
        assert body["window"]["window_minutes"] == 60
        assert {"calls", "failures", "error_rate", "tokens", "cost",
                "avg_latency_ms", "p50_latency_ms", "p95_latency_ms"} <= set(body["totals"])
        assert isinstance(body["series"], list)
        assert "data_quality" in body
