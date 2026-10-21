"""外部结果回传测试（A 方案：暂存区 + 人工接受后才落正文）。

锁定架构红线：
- 回传正文进 proposal_section_drafts（PENDING），**不写 SolutionContent**；
- 人工接受后草稿标 ACCEPTED，正文仍由 Assembly 落盘；
- 编排器源码不得出现 write_content(（由 test_phase5_002 守卫强制）；
- 空正文 / 非外部路径 / 非法状态如实拒绝；
- result_hash 锚定正文。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (LegacyUserMembership, Solution, SolutionContent, Tenant,
                    Tender, User)
from models_proposal_generation import (
    STATUS_DRAFT_ACCEPTED,
    STATUS_DRAFT_PENDING,
    ProposalGenerationPlan,
    ProposalSectionDraft,
    ProposalSectionTask,
    STATUS_ACCEPTED,
    STATUS_QUEUED,
    STATUS_WAITING_HUMAN_REVIEW,
)
from proposal_generation_orchestrator import (
    MODE_EXTERNAL,
    MODE_INTERNAL,
    InvalidStateTransitionError,
    OrchestratorError,
    ProposalGenerationOrchestrator,
)
from routers.proposal_generation import build_orchestrator_context
from tests.test_external_agent_identity_bridge import bind_and_grant
from tests.test_proposal_generation import PG_PERMS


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


def _mk_orch(db, username="exec1"):
    tenant = Tenant(code=f"t-{uuid.uuid4().hex[:8]}", name="测试租户")
    db.add(tenant)
    db.flush()
    user = User(username=username, password_hash="x")
    db.add(user)
    db.flush()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id))
    db.commit()
    _u, _tu, tenant_id = bind_and_grant(db, username, PG_PERMS)
    tender = Tender(tenant_id=tenant_id, title="招标")
    db.add(tender)
    db.commit()
    sol = Solution(tenant_id=tenant_id, tender_id=tender.id, name="目标方案")
    db.add(sol)
    db.commit()
    ctx = build_orchestrator_context(db, _u, tenant_id)
    return ProposalGenerationOrchestrator(db, ctx), tenant_id, sol


def _mk_section(db, tenant_id, sol, mode=MODE_EXTERNAL, status=STATUS_QUEUED,
                created_by=999):
    plan = ProposalGenerationPlan(tenant_id=tenant_id, bid_id=sol.tender_id,
                                  solution_id=sol.id, created_by=created_by,
                                  generation_strategy="external")
    db.add(plan)
    db.commit()
    st = ProposalSectionTask(plan_id=plan.plan_id, tenant_id=tenant_id,
                             solution_id=sol.id,
                             section_type="PROJECT_UNDERSTANDING",
                             execution_mode=mode, status=status)
    db.add(st)
    db.commit()
    return st


def test_submit_stores_pending_draft_without_writing_content(db):
    orch, tid, sol = _mk_orch(db)
    st = _mk_section(db, tid, sol)
    r = orch.submit_external_result(st.section_task_id, "外部执行端正文。",
                                    executor="WorkBuddy")
    assert r["success"] is True and r["requires_human_review"] is True
    db.refresh(st)
    assert st.status == STATUS_WAITING_HUMAN_REVIEW
    # 暂存区有记录
    d = db.query(ProposalSectionDraft).filter(
        ProposalSectionDraft.tenant_id == tid).first()
    assert d is not None and d.status == STATUS_DRAFT_PENDING
    assert d.content == "外部执行端正文。"
    # 红线：未写方案正文
    assert db.query(SolutionContent).filter(
        SolutionContent.tenant_id == tid).count() == 0


def test_pending_draft_not_visible_to_assembly(db):
    """未人工接受的暂存草稿不得被组装器当作正文来源。"""
    orch, tid, sol = _mk_orch(db)
    st = _mk_section(db, tid, sol)
    orch.submit_external_result(st.section_task_id, "未审核正文",
                                executor="豆包")
    from proposal_assembler import ProposalAssembler
    asm = ProposalAssembler.__new__(ProposalAssembler)
    asm.db, asm.tenant_id, asm._orch = db, tid, orch
    assert asm._section_content(st) is None


def test_accepted_draft_becomes_assembly_source(db):
    """人工接受后，暂存草稿成为组装正文来源。"""
    orch, tid, sol = _mk_orch(db)
    st = _mk_section(db, tid, sol)
    orch.submit_external_result(st.section_task_id, "已审核正文",
                                executor="中转站")
    # 人工接受（职责分离：审核者 != 计划创建者 999）
    orch.review_section(st.section_task_id, approved=True, notes="通过")
    db.refresh(st)
    assert st.status == STATUS_ACCEPTED
    d = db.query(ProposalSectionDraft).filter(
        ProposalSectionDraft.tenant_id == tid).first()
    assert d.status == STATUS_DRAFT_ACCEPTED
    from proposal_assembler import ProposalAssembler
    asm = ProposalAssembler.__new__(ProposalAssembler)
    asm.db, asm.tenant_id, asm._orch = db, tid, orch
    assert asm._section_content(st) == "已审核正文"


def test_empty_content_rejected(db):
    orch, tid, sol = _mk_orch(db)
    st = _mk_section(db, tid, sol)
    with pytest.raises(OrchestratorError):
        orch.submit_external_result(st.section_task_id, "  ", executor="X")
    assert db.query(ProposalSectionDraft).filter(
        ProposalSectionDraft.tenant_id == tid).count() == 0


def test_internal_mode_rejected(db):
    orch, tid, sol = _mk_orch(db)
    from proposal_generation_orchestrator import STATUS_GENERATING
    st = _mk_section(db, tid, sol, mode=MODE_INTERNAL, status=STATUS_GENERATING)
    with pytest.raises(OrchestratorError):
        orch.submit_external_result(st.section_task_id, "正文", executor="X")


def test_illegal_status_rejected(db):
    orch, tid, sol = _mk_orch(db)
    st = _mk_section(db, tid, sol, status=STATUS_ACCEPTED)
    with pytest.raises((InvalidStateTransitionError, OrchestratorError)):
        orch.submit_external_result(st.section_task_id, "正文", executor="X")
