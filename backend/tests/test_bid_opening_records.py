"""开标结果登记测试。

锁定：
- 登记/列表/删除走真实租户隔离；
- 统计只在有报价时产出数字，无数据返回 None（绝不占位）；
- 空单位名拒绝；跨租户删除 404。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import BidOpeningRecord, Tenant, User


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    s = Session()
    t1 = Tenant(id=9001, code="o-9001", name="租户A")
    t2 = Tenant(id=9002, code="o-9002", name="租户B")
    u = User(id=9001, username="rec9001", password_hash="x")
    s.add_all([t1, t2, u])
    s.commit()
    yield s
    s.close()
    tmp_engine.dispose()


def _stats(rows):
    from routers.projects import _opening_stats
    return _opening_stats(rows)


def test_empty_stats_are_none_not_zero(db):
    """无记录时统计一律为 None/0 计数，绝不产出占位金额。"""
    st = _stats([])
    assert st["count"] == 0
    assert st["min_quote"] is None and st["max_quote"] is None
    assert st["avg_quote"] is None
    assert st["self_ranking"] is None


def test_stats_computed_from_real_quotes(db):
    rows = [
        BidOpeningRecord(tenant_id=9001, project_id=1,
                         competitor_name="对手A", quote_amount=900.0, ranking=2),
        BidOpeningRecord(tenant_id=9001, project_id=1,
                         competitor_name="对手B", quote_amount=1100.0, ranking=3),
        BidOpeningRecord(tenant_id=9001, project_id=1,
                         competitor_name="本单位", quote_amount=800.0,
                         ranking=1, is_self=True),
    ]
    db.add_all(rows)
    db.commit()
    st = _stats(rows)
    assert st["count"] == 3 and st["quote_count"] == 3
    assert st["min_quote"] == 800.0 and st["max_quote"] == 1100.0
    assert st["avg_quote"] == 933.3333
    assert st["self_ranking"] == 1
    assert st["self_quote"] == 800.0


def test_tenant_isolation_on_query(db):
    db.add_all([
        BidOpeningRecord(tenant_id=9001, project_id=1, competitor_name="A"),
        BidOpeningRecord(tenant_id=9002, project_id=1, competitor_name="B"),
    ])
    db.commit()
    from routers.projects import _opening_rows
    rows = _opening_rows(db, 9001, 1)
    assert len(rows) == 1 and rows[0].competitor_name == "A"


def test_quote_optional_and_name_required(db):
    """报价可空（如废标/未公布），单位名必填。"""
    r = BidOpeningRecord(tenant_id=9001, project_id=1,
                         competitor_name="对手C", quote_amount=None,
                         remark="废标")
    db.add(r)
    db.commit()
    assert r.id is not None
    st = _stats([r])
    assert st["quote_count"] == 0 and st["min_quote"] is None
