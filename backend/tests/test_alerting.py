"""Phase 11.3 — AI 调用告警规则与评估（alerting + REST）。

覆盖：
- 无数据 / 正常：health=ok，无告警
- 小样本抑制：样本不足不告警且如实标记 suppressed_small_sample
- 三条规则：错误率 / P95 延迟 / 成本，超阈值告警、超 2 倍升级 critical
- 阈值覆盖：min_calls 等可用参数调整
- 参数校验：窗口与阈值非法一律 AlertingValidationError（HTTP 400）
- 租户隔离
- 排序：critical 在前

隔离：独立内存 SQLite + StaticPool，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alerting import (
    DEFAULT_THRESHOLDS,
    AlertingValidationError,
    evaluate_alerts,
)
from database import Base, get_db
import main as app_main
from models import AITrace, Tenant

TENANT_A = 9001
TENANT_B = 9002
TIME_FORMAT = "%Y-%m-%d %H:%M"


def _at(minutes_ago: int) -> str:
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes_ago)).strftime(TIME_FORMAT)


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


def _trace(db, *, minutes_ago=5, tenant_id=TENANT_A, latency=10, cost=0.0,
           failure=None):
    row = AITrace(
        id=200000 + db.query(AITrace).count(),
        tenant_id=tenant_id,
        trace_id=f"a-{db.query(AITrace).count()}",
        agent="bid-agent", provider="p1", model="m1", execution_mode="ai",
        token_usage=1, cost=cost, latency_ms=latency, failure=failure,
        created_at=_at(minutes_ago),
    )
    db.add(row)
    db.commit()
    return row


def _seed(db, *, ok=10, failed=0, latency=10, cost=0.0, tenant_id=TENANT_A):
    for i in range(ok):
        _trace(db, minutes_ago=5 + i, tenant_id=tenant_id, latency=latency, cost=cost)
    for i in range(failed):
        _trace(db, minutes_ago=5 + ok + i, tenant_id=tenant_id, latency=latency,
               cost=cost, failure="boom")


class TestHealthy:

    def test_no_data_is_healthy(self, db):
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        assert result["health"] == "ok"
        assert result["alerts"] == []
        assert result["alert_count"] == 0
        assert result["suppressed_small_sample"] is True

    def test_normal_traffic_no_alerts(self, db):
        _seed(db, ok=12)
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        assert result["health"] == "ok"
        assert result["alert_count"] == 0
        assert result["suppressed_small_sample"] is False


class TestSmallSampleSuppression:

    def test_small_sample_suppressed(self, db):
        # 2 次全失败 = 100% 错误率，但样本不足不应告警
        _seed(db, ok=0, failed=2)
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        assert result["suppressed_small_sample"] is True
        assert result["alerts"] == []
        assert result["sample"]["calls"] == 2
        assert result["sample"]["min_calls"] == int(DEFAULT_THRESHOLDS["min_calls"])

    def test_min_calls_override_disables_suppression(self, db):
        _seed(db, ok=0, failed=2)
        result = evaluate_alerts(db, TENANT_A, window_minutes=60,
                                 thresholds={"min_calls": 1})
        assert result["suppressed_small_sample"] is False
        assert result["alert_count"] >= 1


class TestRules:

    def test_error_rate_critical(self, db):
        _seed(db, ok=7, failed=3)  # 30% > 5%，且 ≥2 倍 → critical
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        rule = next(a for a in result["alerts"] if a["rule"] == "error_rate")
        assert rule["severity"] == "critical"
        assert rule["value"] == 0.3
        assert result["health"] == "critical"
        assert result["critical_count"] >= 1

    def test_error_rate_warning_when_below_double(self, db):
        _seed(db, ok=9, failed=1)  # 10%
        result = evaluate_alerts(db, TENANT_A, window_minutes=60,
                                 thresholds={"error_rate": 0.08})
        rule = next(a for a in result["alerts"] if a["rule"] == "error_rate")
        assert rule["severity"] == "warning"
        assert result["health"] == "warning"

    def test_p95_latency_rule(self, db):
        _seed(db, ok=10, latency=5000)
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        assert any(a["rule"] == "p95_latency_ms" for a in result["alerts"])

    def test_cost_rule(self, db):
        _seed(db, ok=10, cost=20.0)  # 合计 200 元 > 100
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        assert any(a["rule"] == "cost" for a in result["alerts"])

    def test_critical_sorted_first(self, db):
        _seed(db, ok=7, failed=3, latency=5000)
        result = evaluate_alerts(db, TENANT_A, window_minutes=60)
        severities = [a["severity"] for a in result["alerts"]]
        assert severities == sorted(severities, key=lambda x: x != "critical")

    def test_tenant_isolation(self, db):
        _seed(db, ok=0, failed=8, tenant_id=TENANT_B)
        assert evaluate_alerts(db, TENANT_A, window_minutes=60)["health"] == "ok"
        assert evaluate_alerts(db, TENANT_B, window_minutes=60)["health"] == "critical"


class TestValidation:

    @pytest.mark.parametrize("window", [0, -1, 10 ** 9])
    def test_invalid_window_rejected(self, db, window):
        with pytest.raises(AlertingValidationError):
            evaluate_alerts(db, TENANT_A, window_minutes=window)

    @pytest.mark.parametrize("thresholds", [
        {"error_rate": 1.5}, {"error_rate": -0.1},
        {"p95_latency_ms": -1}, {"cost": -1}, {"min_calls": -2},
        {"unknown_rule": 1}, {"error_rate": "abc"},
    ])
    def test_invalid_thresholds_rejected(self, db, thresholds):
        with pytest.raises(AlertingValidationError):
            evaluate_alerts(db, TENANT_A, window_minutes=60, thresholds=thresholds)

    def test_empty_and_none_overrides_ignored(self, db):
        result = evaluate_alerts(db, TENANT_A, window_minutes=60,
                                 thresholds={"error_rate": None, "cost": ""})
        assert result["thresholds"]["error_rate"] == DEFAULT_THRESHOLDS["error_rate"]
        assert result["thresholds"]["cost"] == DEFAULT_THRESHOLDS["cost"]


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


class TestAlertsHttp:

    def test_unauth_401(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/alerts")
        assert r.status_code == 401, r.text

    def test_invalid_window_400(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/alerts?window_minutes=0", headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_valid_returns_alert_shape(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/ai/alerts?window_minutes=60", headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["health"] in {"ok", "warning", "critical"}
        assert isinstance(body["alerts"], list)
        assert "thresholds" in body and "sample" in body
