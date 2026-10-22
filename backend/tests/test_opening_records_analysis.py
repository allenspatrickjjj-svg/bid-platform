"""V1.0-38 — 竞争单位分析（开标结果跨项目聚合）测试。

锁定：
- 空数据不产出任何占位数字（has_data=False，数值字段全 None）；
- 我方战绩：参战项目数 / 中标次数 / 名次分布 / 报价区间，全部来自真实登记行；
- 对手画像：同场次数、报价区间、名次区间、最近出现、与我方同场数；
- 租户隔离经 HTTP 端点实测（他人租户的登记行绝不进入分析）；
- 静态路由 /opening-records/analysis 先于 /{project_id}/opening-records 解析。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    BidOpeningRecord,
    LegacyUserMembership,
    Tenant,
    TenantUser,
    User,
)
from tenant import create_tenant


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    s = Session()
    t1 = Tenant(id=9101, code="an-9101", name="分析租户A")
    t2 = Tenant(id=9102, code="an-9102", name="分析租户B")
    u = User(id=9101, username="an9101", password_hash="x")
    s.add_all([t1, t2, u])
    s.commit()
    yield s
    s.close()
    tmp_engine.dispose()


def _rows(db, tenant_id):
    return (db.query(BidOpeningRecord)
            .filter(BidOpeningRecord.tenant_id == tenant_id)
            .order_by(BidOpeningRecord.project_id, BidOpeningRecord.id).all())


# ---------------------------------------------------------------- 纯函数

def test_empty_analysis_has_no_numbers():
    """无登记数据：has_data=False，一切数值留空，绝不占位。"""
    from routers.projects import _opening_analysis

    a = _opening_analysis([])
    assert a["has_data"] is False
    assert a["record_count"] == 0
    assert a["competitors"] == []
    assert a["self"]["participations"] == 0
    assert a["self"]["wins"] == 0
    assert a["self"]["ranking_distribution"] == {}
    assert a["self"]["quote_range"] == {"min": None, "max": None, "avg": None}


def test_analysis_aggregates_self_and_rivals(db):
    """两个项目的真实登记：我方战绩 + 对手画像逐字段核对。"""
    from routers.projects import _opening_analysis

    db.add_all([
        # 项目 1：我方中标；甲、乙落标
        BidOpeningRecord(tenant_id=9101, project_id=1, competitor_name="我方公司",
                         quote_amount=800.0, ranking=1, is_self=True,
                         recorded_at="2026-09-01 10:00"),
        BidOpeningRecord(tenant_id=9101, project_id=1, competitor_name="甲公司",
                         quote_amount=900.0, ranking=2, recorded_at="2026-09-01 10:01"),
        BidOpeningRecord(tenant_id=9101, project_id=1, competitor_name="乙公司",
                         quote_amount=950.0, ranking=3, recorded_at="2026-09-01 10:02"),
        # 项目 2：我方第二；甲公司中标
        BidOpeningRecord(tenant_id=9101, project_id=2, competitor_name="我方公司",
                         quote_amount=500.0, ranking=2, is_self=True,
                         recorded_at="2026-10-01 09:00"),
        BidOpeningRecord(tenant_id=9101, project_id=2, competitor_name="甲公司",
                         quote_amount=480.0, ranking=1, recorded_at="2026-10-01 09:01"),
        # 他租户数据不得混入
        BidOpeningRecord(tenant_id=9102, project_id=1, competitor_name="丙公司",
                         quote_amount=999.0, ranking=1, is_self=True),
    ])
    db.commit()

    a = _opening_analysis(_rows(db, 9101))
    assert a["has_data"] is True and a["record_count"] == 5

    self_block = a["self"]
    assert self_block["participations"] == 2
    assert self_block["wins"] == 1
    assert self_block["ranking_distribution"] == {"1": 1, "2": 1}
    assert self_block["quote_range"] == {"min": 500.0, "max": 800.0, "avg": 650.0}

    rivals = {c["name"]: c for c in a["competitors"]}
    assert set(rivals) == {"甲公司", "乙公司"}
    jia = rivals["甲公司"]
    assert jia["participations"] == 2
    assert jia["quote_count"] == 2
    assert jia["min_quote"] == 480.0 and jia["max_quote"] == 900.0
    assert jia["avg_quote"] == 690.0
    assert jia["wins"] == 1
    assert jia["best_ranking"] == 1 and jia["worst_ranking"] == 2
    assert jia["avg_ranking"] == 1.5
    assert jia["last_seen"] == "2026-10-01"
    assert jia["co_bid_count"] == 2          # 两场都与我方同场
    yi = rivals["乙公司"]
    assert yi["participations"] == 1 and yi["co_bid_count"] == 1
    assert yi["last_seen"] == "2026-09-01"
    # 排序：同场次数降序，甲公司在前
    assert a["competitors"][0]["name"] == "甲公司"


def test_missing_quotes_and_rankings_stay_none(db):
    """报价/名次未登记（废标、未公布）时字段为 None；我方未登记时战绩留空。"""
    from routers.projects import _opening_analysis

    db.add_all([
        BidOpeningRecord(tenant_id=9101, project_id=1, competitor_name="甲公司",
                         quote_amount=None, ranking=None, remark="废标"),
        BidOpeningRecord(tenant_id=9101, project_id=1, competitor_name="乙公司",
                         quote_amount=700.0, ranking=None),
    ])
    db.commit()

    a = _opening_analysis(_rows(db, 9101))
    assert a["self"]["participations"] == 0
    assert a["self"]["quote_range"] == {"min": None, "max": None, "avg": None}
    jia = {c["name"]: c for c in a["competitors"]}["甲公司"]
    assert jia["quote_count"] == 0
    assert jia["min_quote"] is None and jia["max_quote"] is None
    assert jia["avg_quote"] is None and jia["best_ranking"] is None
    assert jia["worst_ranking"] is None and jia["avg_ranking"] is None
    assert jia["wins"] == 0
    assert jia["co_bid_count"] == 0          # 我方未参战，无同场
    # recorded_at 由模型默认值填充（登记时刻），last_seen 取日期部分
    import re
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", jia["last_seen"] or "")


def test_rival_without_self_rows_has_zero_cobid(db):
    """只有对手行、无我方行：co_bid_count 全 0，我方战绩为空壳。"""
    from routers.projects import _opening_analysis

    db.add(BidOpeningRecord(tenant_id=9101, project_id=7, competitor_name="甲公司",
                            quote_amount=100.0, ranking=1))
    db.commit()
    a = _opening_analysis(_rows(db, 9101))
    assert a["self"]["participations"] == 0
    assert a["competitors"][0]["co_bid_count"] == 0


# ---------------------------------------------------------------- HTTP 层

@pytest.fixture()
def client(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Session = sessionmaker(bind=engine)
    db = Session()
    Base.metadata.create_all(engine)
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _authed(client, db, tenant_code, tenant_name):
    """登录 + 建租户 + 身份桥，返回带租户请求头的客户端。"""
    auth = client.post("/api/auth/login",
                       json={"username": "admin", "password": "123456"}).json()
    tenant = create_tenant(db, tenant_code, tenant_name)
    principal = TenantUser(
        tenant_id=tenant.id, username=f"{tenant_code}#u", name="U",
        password_hash=hash_password("pw"), status="active",
    )
    db.add(principal)
    db.commit()
    db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(
        user_id=user.id, tenant_id=tenant.id,
        tenant_user_id=principal.id, role_code="member",
    ))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}",
               "X-Tenant-ID": str(tenant.id)}
    return headers, tenant


def test_analysis_endpoint_tenant_isolated(client):
    """HTTP 实测：只返回本租户登记行；静态路由正确解析（不被 /{project_id}/ 吞并）。"""
    c, db = client
    headers, my_tenant = _authed(c, db, "an1", "分析租户1")
    other = Tenant(id=9102, code="an-other", name="他租户")
    db.add(other)
    db.commit()
    db.add_all([
        BidOpeningRecord(tenant_id=my_tenant.id, project_id=1, competitor_name="我方",
                         quote_amount=800.0, ranking=1, is_self=True),
        BidOpeningRecord(tenant_id=my_tenant.id, project_id=1, competitor_name="甲公司",
                         quote_amount=900.0, ranking=2),
        # 他租户：同 project_id=1，绝不可见
        BidOpeningRecord(tenant_id=9102, project_id=1, competitor_name="己公司",
                         quote_amount=12345.0, ranking=1, is_self=True),
    ])
    db.commit()

    r = c.get("/api/projects/opening-records/analysis", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_data"] is True and body["record_count"] == 2
    names = [x["name"] for x in body["competitors"]]
    assert names == ["甲公司"]
    assert body["self"]["wins"] == 1


def test_analysis_endpoint_empty_tenant(client):
    """新租户无任何登记：has_data=False，不产出占位数字。"""
    c, db = client
    headers, _ = _authed(c, db, "an2", "分析租户2")
    r = c.get("/api/projects/opening-records/analysis", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["has_data"] is False
    assert body["competitors"] == []
    assert body["self"]["quote_range"] == {"min": None, "max": None, "avg": None}


def test_analysis_endpoint_requires_auth(client):
    """未登录：fail closed 401。"""
    c, _ = client
    r = c.get("/api/projects/opening-records/analysis")
    assert r.status_code == 401
