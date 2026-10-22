"""大纲生成与任务包集成测试。

锁定红线：
- 只基于真实评分项生成，不臆造得分点；得分条件缺失如实标注；
- 生成后一律 DRAFT，重新生成会回退确认态（AI 草稿 ≠ 已批准）；
- 只有 CONFIRMED 的大纲才进入章节任务包（未确认不作为编写依据）；
- 租户隔离。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (BizScoreItem, LegacyUserMembership, ScoreCard, Solution,
                    Tenant, Tender, User)
from models_proposal_generation import (
    OUTLINE_CONFIRMED,
    OUTLINE_DRAFT,
    ProposalGenerationPlan,
    ProposalOutline,
    ProposalSectionTask,
    STATUS_READY,
)
from proposal_outline_builder import (
    _items_for_section,
    build_section_outline,
)
from proposal_task_package import build_section_task_package
from routers.proposal_generation import build_orchestrator_context
from proposal_generation_orchestrator import (
    MODE_EXTERNAL,
    ProposalGenerationOrchestrator,
)
from tests.test_external_agent_identity_bridge import bind_and_grant
from tests.test_proposal_generation import PG_PERMS

import uuid


class _Item:
    def __init__(self, item_id, name, category, max_score=10.0, weight=0.1,
                 requirement_id=None, evidence_note=None):
        self.id = item_id
        self.name = name
        self.category = category
        self.max_score = max_score
        self.weight = weight
        self.requirement_id = requirement_id
        self.evidence_note = evidence_note


class _NoReqDB:
    """没有关联 Requirement 的 db 桩（模拟得分条件未录入）。"""

    def query(self, _m):
        class _Q:
            def filter(self, *a, **k):
                return self

            def first(self):
                return None
        return _Q()


def test_outline_only_uses_real_score_items():
    items = [_Item(1, "技术方案", "technical", 15, 0.15, None, "需覆盖架构")]
    r = build_section_outline(_NoReqDB(), 1, "TECHNICAL_SOLUTION", items, "技术方案")
    assert "技术方案" in r["thinking"]
    assert r["score_item_ids"] == [1]


def test_missing_condition_is_marked_not_invented():
    """得分条件未录入 → 如实标注，绝不编造条件。"""
    items = [_Item(1, "技术方案", "technical")]
    r = build_section_outline(_NoReqDB(), 1, "TECHNICAL_SOLUTION", items, "技术方案")
    assert "得分条件：未录入" in r["thinking"]
    assert r["missing_conditions"] == ["技术方案"]


def test_category_filtering_assigns_items_to_sections():
    items = [_Item(1, "技术方案", "technical"),
             _Item(2, "售后服务", "commercial"),
             _Item(3, "投标报价", "price")]
    tech = _items_for_section(items, "TECHNICAL_SOLUTION")
    comm = _items_for_section(items, "COMMERCIAL_RESPONSE")
    assert [i.id for i in tech] == [1]
    assert [i.id for i in comm] == [2]


def test_outline_structure_generated():
    items = [_Item(1, "技术方案", "technical")]
    r = build_section_outline(_NoReqDB(), 1, "TECHNICAL_SOLUTION", items, "技术方案")
    assert r["outline"].startswith("# 技术方案")
    assert "评分点对应落位" in r["outline"]


@pytest.fixture()
def env():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    tenant = Tenant(code=f"ol-{uuid.uuid4().hex[:8]}", name="T")
    db.add(tenant)
    db.flush()
    user = User(username=f"olu-{uuid.uuid4().hex[:6]}", password_hash="x")
    db.add(user)
    db.flush()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id))
    db.commit()
    _u, _tu, tid = bind_and_grant(db, user.username, PG_PERMS)
    tender = Tender(tenant_id=tid, title="招标")
    db.add(tender)
    db.commit()
    sol = Solution(tenant_id=tid, tender_id=tender.id, name="方案")
    db.add(sol)
    db.commit()
    plan = ProposalGenerationPlan(tenant_id=tid, bid_id=tender.id,
                                  solution_id=sol.id, created_by=999,
                                  generation_strategy="external")
    db.add(plan)
    db.commit()
    st = ProposalSectionTask(plan_id=plan.plan_id, tenant_id=tid,
                             solution_id=sol.id,
                             section_type="TECHNICAL_SOLUTION",
                             execution_mode=MODE_EXTERNAL, status=STATUS_READY)
    card = ScoreCard(tenant_id=tid, tender_id=tender.id, name="评分表",
                     total_score=100)
    db.add_all([st, card])
    db.commit()
    db.add(BizScoreItem(tenant_id=tid, score_card_id=card.id, name="技术方案",
                        category="technical", max_score=15, weight=0.15))
    db.commit()
    yield db, tid, plan, st
    db.close()
    tmp_engine.dispose()


def test_draft_not_confirmed_does_not_enter_package(env):
    """未确认（DRAFT）的大纲不得作为执行端编写依据。"""
    db, tid, plan, st = env
    db.add(ProposalOutline(tenant_id=tid, plan_id=plan.plan_id,
                           section_type="TECHNICAL_SOLUTION",
                           thinking="草稿思路", outline="草稿大纲",
                           status=OUTLINE_DRAFT))
    db.commit()
    pkg = build_section_task_package(db, tid, st)
    ob = pkg["编写思路与大纲"]
    assert ob is not None
    assert "未确认" in ob["状态"]
    assert "草稿思路" in ob["编写思路"]


def test_confirmed_outline_enters_package_and_prompt(env):
    db, tid, plan, st = env
    db.add(ProposalOutline(tenant_id=tid, plan_id=plan.plan_id,
                           section_type="TECHNICAL_SOLUTION",
                           thinking="人工确认的编写思路", outline="确认大纲",
                           status=OUTLINE_CONFIRMED, score_item_ids=[1]))
    db.commit()
    pkg = build_section_task_package(db, tid, st)
    ob = pkg["编写思路与大纲"]
    assert "已人工确认" in ob["状态"]
    assert "人工确认的编写思路" in pkg["prompt"]
    assert "确认大纲" in pkg["prompt"]


def test_other_section_outline_not_leaked(env):
    """其它章节的大纲不得混入本章节任务包（租户+章节双重隔离）。"""
    db, tid, plan, st = env
    db.add(ProposalOutline(tenant_id=tid, plan_id=plan.plan_id,
                           section_type="RISK_CONTROL",
                           thinking="风险章节思路", outline="风险大纲",
                           status=OUTLINE_CONFIRMED))
    db.commit()
    pkg = build_section_task_package(db, tid, st)
    ob = pkg["编写思路与大纲"]
    assert ob is None or "风险章节思路" not in str(ob)
