"""章节任务包（多执行端共用输入依据）测试。

锁定：任务包包含平台装配的完整写作依据，缺失数据置空而非编造，
并渲染出可直接粘贴给任意执行端的中文提示词。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from proposal_task_package import (
    WRITING_RULES,
    build_section_task_package,
    render_task_package_prompt,
)


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    s = Session()
    yield s
    s.close()
    tmp_engine.dispose()


class _FakePlan:
    bid_id = 7
    knowledge_asset_refs = []
    source_document_refs = []


class _FakeSectionTask:
    section_task_id = 11
    plan = _FakePlan()
    section_type = "系统总体架构设计"
    writing_instruction = None


def test_package_contains_all_required_sections(db):
    pkg = build_section_task_package(db, 3, _FakeSectionTask())
    for key in ("章节", "招标项目", "必须响应项", "评分项", "投标策略",
                "产品与技术指标", "产品选型", "写作规则", "格式要求",
                "允许使用的依据", "禁止事项"):
        assert key in pkg


def test_missing_data_is_empty_not_fabricated(db):
    """无数据（空库）时：如实置空/声明缺失，绝不生成占位事实。"""
    pkg = build_section_task_package(db, 3, _FakeSectionTask())
    assert pkg["招标项目"] is None
    assert pkg["必须响应项"] == []
    assert pkg["评分项"] == []
    assert "请勿编造" in pkg["prompt"] or "暂无数据" in pkg["prompt"]


def test_prompt_is_rendered_and_mentions_section(db):
    pkg = build_section_task_package(db, 3, _FakeSectionTask())
    assert isinstance(pkg["prompt"], str) and pkg["prompt"]
    assert "系统总体架构设计" in pkg["prompt"]
    for rule in WRITING_RULES:
        assert rule in pkg["prompt"]


def test_prompt_includes_instruction_when_provided(db):
    pkg = build_section_task_package(db, 3, _FakeSectionTask(),
                                     instruction="重点突出国产化适配")
    assert "重点突出国产化适配" in pkg["prompt"]
    assert pkg["章节"]["补充说明"] == "重点突出国产化适配"


def test_render_handles_empty_rows():
    out = render_task_package_prompt({
        "章节": {"类型": "实施方案"},
        "必须响应项": [],
        "写作规则": ["规则A"],
        "格式要求": [],
        "禁止事项": ["禁止B"],
        "允许使用的依据": [],
    })
    assert "暂无数据" in out
    assert "规则A" in out and "禁止B" in out

def test_section_type_is_chinese(db):
    """章节类型不得裸露英文枚举（TECHNICAL_SOLUTION → 技术方案）。"""
    pkg = build_section_task_package(db, 3, _Section("TECHNICAL_SOLUTION"))
    assert pkg["章节"]["类型"] == "技术方案"


class _Section:
    def __init__(self, section_type):
        self.section_task_id = 1
        self.plan = _FakePlan()
        self.section_type = section_type
        self.writing_instruction = None


def test_scoring_items_deduplicated(db):
    """同一得分点多张评分卡重复时，任务包内必须去重（避免诱导重复论述）。"""
    from models import BizScoreItem, ScoreCard, Tender

    tender = Tender(id=7, tenant_id=3, title="去重测试项目", code="T-1")
    card_a = ScoreCard(id=1, tenant_id=3, tender_id=7, name="卡A", total_score=100)
    card_b = ScoreCard(id=2, tenant_id=3, tender_id=7, name="卡B", total_score=100)
    db.add_all([tender, card_a, card_b])
    db.flush()
    for cid in (1, 2):  # 同一得分点出现在两张卡上
        db.add(BizScoreItem(tenant_id=3, score_card_id=cid, name="技术响应方案",
                            category="technical", weight=0.4, max_score=40.0))
    db.commit()

    pkg = build_section_task_package(db, 3, _Section("TECHNICAL_SOLUTION"))
    names = [i["评分项"] for i in pkg["评分项"]]
    assert names.count("技术响应方案") == 1
    # 类别不得裸露英文
    assert all(i["类别"] not in ("technical", "commercial", "price")
               for i in pkg["评分项"])
