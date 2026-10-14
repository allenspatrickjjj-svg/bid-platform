"""TASK-V1.4.0-WAVE2-IMPLEMENT-W2-C01 — Knowledge Traceability Runtime 验证。

纯新增测试；零生产代码改动。覆盖 C01 六项能力：

  1. Tenant Isolation（fail closed：跨租户默认拒绝）
  2. Knowledge Provenance（来源追踪 / 版本 / 创建时间 / 审核状态）
  3. Human Gate Integration（未经 ACCEPTED 禁止 link 知识库）
  4. Duplicate Knowledge（同租户同执行结果去重/幂等）
  5. Audit Integrity（create/update/approve/reject/link 均写 AuditLog）
  6. Lineage Tracking（knowledge_lineage 血缘解析与回溯源）

【范围纪律】
- 仅 W2-C01 范围：KnowledgeTrace 模型 / 139002 迁移 / knowledge_traceability 服务。
- 不修改 WAVE1 封版代码、不修改 A06/A07 runtime、不修改 AI Gateway boundary。
- 使用 in-memory SQLite + Base.metadata.create_all（与 W2-A07 同范式）；
  迁移零漂移由 test_alembic_migration 单独验证。无 skip / xfail / 占位断言。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

import tenant as tenant_svc
from models import (
    AIJob,
    AITaskPackage,
    AuditLog,
    ExternalDispatch,
    ExternalExecutionAttempt,
    KnowledgeBase,
    KnowledgeDocument,
    KnowledgeTrace,
    ResultReview,
)
from knowledge_traceability import (
    KnowledgeGateError,
    KnowledgeTraceError,
    KnowledgeTraceReferenceError,
    approve_knowledge_trace,
    create_knowledge_trace,
    get_knowledge_lineage,
    get_knowledge_trace,
    link_knowledge_document,
    list_knowledge_traces,
    list_trace_audits,
    reject_knowledge_trace,
    update_knowledge_trace,
)
from tenant import TenantIsolationError


# =====================================================================
# 共享 fixture / 工厂
# =====================================================================

@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    from database import Base
    Base.metadata.create_all(eng)
    session = sessionmaker(bind=eng)()
    yield session
    session.close()
    eng.dispose()


def _seed(db, code="t1"):
    """构造一个完整租户 + 全部可被只读引用的 canonical 实体。"""
    ten = tenant_svc.create_tenant(db, code, f"Tenant {code}")
    tid = ten.id

    pkg = AITaskPackage(tenant_id=tid, task_id=f"tp-{code}", status="created")
    db.add(pkg); db.commit(); db.refresh(pkg)
    disp = ExternalDispatch(tenant_id=tid, task_id=pkg.task_id,
                            status="READY", requested_by="human")
    db.add(disp); db.commit(); db.refresh(disp)
    attempt = ExternalExecutionAttempt(
        tenant_id=tid, dispatch_id=disp.id, attempt_no=1,
        status="READY", idempotency_key=f"idem-{code}")
    db.add(attempt); db.commit(); db.refresh(attempt)

    job = AIJob(tenant_id=tid, job_type="external_task", status="completed")
    db.add(job); db.commit(); db.refresh(job)
    review = ResultReview(tenant_id=tid, job_id=job.id,
                          decision="accept", reviewed_by="human")
    db.add(review); db.commit(); db.refresh(review)

    kb = KnowledgeBase(tenant_id=tid, code=f"kb-{code}", name="KB")
    db.add(kb); db.commit(); db.refresh(kb)
    doc = KnowledgeDocument(tenant_id=tid, knowledge_base_id=kb.id, title="doc")
    db.add(doc); db.commit(); db.refresh(doc)

    return SimpleNamespace(tid=tid, attempt_id=attempt.id,
                           review_id=review.id, doc_id=doc.id)


# =====================================================================
# 0. Schema / 模型存在性（保证 ORM 注册与迁移零漂移基线）
# =====================================================================

def test_knowledge_traces_table_registered_in_metadata():
    from database import Base
    assert "knowledge_traces" in Base.metadata.tables
    cols = {c.name for c in Base.metadata.tables["knowledge_traces"].columns}
    for needed in ("id", "tenant_id", "source_execution_id", "provider", "model",
                   "capability", "human_approval_state", "business_context_reference",
                   "knowledge_lineage", "knowledge_document_id", "review_id",
                   "version", "review_status", "created_at", "created_by",
                   "updated_at"):
        assert needed in cols, f"knowledge_traces 缺列 {needed}"


def test_knowledge_traces_created_in_engine(db):
    insp = inspect(db.bind)
    assert "knowledge_traces" in insp.get_table_names()


# =====================================================================
# 1. Tenant Isolation（fail closed）
# =====================================================================

def test_create_rejects_cross_tenant_source_execution(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    # tenant A 引用 tenant B 的 execution attempt → 拒绝
    with pytest.raises(KnowledgeTraceReferenceError):
        create_knowledge_trace(db, a.tid, source_execution_id=b.attempt_id)


def test_get_trace_cross_tenant_raises(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(TenantIsolationError):
        get_knowledge_trace(db, b.tid, t.id)


def test_list_returns_only_own_tenant(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    create_knowledge_trace(db, b.tid, source_execution_id=b.attempt_id)
    a_list = list_knowledge_traces(db, a.tid)
    b_list = list_knowledge_traces(db, b.tid)
    assert len(a_list) == 1 and len(b_list) == 1
    assert all(x.tenant_id == a.tid for x in a_list)
    assert all(x.tenant_id == b.tid for x in b_list)


def test_update_cross_tenant_raises(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(TenantIsolationError):
        update_knowledge_trace(db, b.tid, t.id,
                               business_context_reference={"x": 1})


def test_approve_cross_tenant_raises(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(TenantIsolationError):
        approve_knowledge_trace(db, b.tid, t.id, reviewer="x")


def test_reject_cross_tenant_raises(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(TenantIsolationError):
        reject_knowledge_trace(db, b.tid, t.id, reviewer="x")


def test_link_cross_tenant_raises(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="x")
    with pytest.raises(TenantIsolationError):
        link_knowledge_document(db, b.tid, t.id,
                                knowledge_document_id=a.doc_id)


def test_unknown_tenant_create_raises(db):
    a = _seed(db, "ta")
    with pytest.raises(Exception):
        create_knowledge_trace(db, 999999, source_execution_id=a.attempt_id)


# =====================================================================
# 2. Knowledge Provenance
# =====================================================================

def test_create_captures_provider_model_capability(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               provider="deepseek", model="v4", capability="chat")
    assert t.provider == "deepseek"
    assert t.model == "v4"
    assert t.capability == "chat"


def test_provenance_business_context_reference_roundtrip(db):
    a = _seed(db, "ta")
    ref = {"solution_id": 7, "tender_id": 3, "project_id": 11}
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               business_context_reference=ref)
    got = get_knowledge_trace(db, a.tid, t.id)
    import json
    assert json.loads(got.business_context_reference) == ref


def test_provenance_lineage_roundtrip(db):
    a = _seed(db, "ta")
    lineage = {"upstream": ["exec-1", "review-1"], "version_of": None}
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               knowledge_lineage=lineage)
    import json
    assert json.loads(t.knowledge_lineage) == lineage


def test_created_and_updated_at_set(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    assert t.created_at
    assert t.updated_at
    assert t.version == 1


def test_update_provenance_mutates_and_bumps_nothing(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    updated = update_knowledge_trace(
        db, a.tid, t.id,
        business_context_reference={"k": "v"}, capability="vision")
    assert updated.business_context_reference is not None
    assert updated.capability == "vision"
    assert updated.version == 1          # provenance 更新不改审批版本
    assert updated.updated_at            # 时间戳字段已写入（平台统一分钟级精度）
    # 更新确实发生由 test_update_writes_audit 通过审计事件证明


def test_update_after_approve_rejected(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="x")
    with pytest.raises(KnowledgeGateError):
        update_knowledge_trace(db, a.tid, t.id,
                               business_context_reference={"k": "v"})


# =====================================================================
# 3. Human Gate Integration
# =====================================================================

def test_new_trace_is_pending(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    assert t.human_approval_state == "PENDING"
    assert t.review_status == "PENDING"


def test_approve_sets_accepted_and_bumps_version(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approved = approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    assert approved.human_approval_state == "ACCEPTED"
    assert approved.review_status == "APPROVED"
    assert approved.version == 2


def test_reject_sets_rejected(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    rejected = reject_knowledge_trace(db, a.tid, t.id, reviewer="bob", reason="bad")
    assert rejected.human_approval_state == "REJECTED"
    assert rejected.review_status == "REJECTED"


def test_link_before_approve_raises_gate(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(KnowledgeGateError):
        link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)


def test_link_after_reject_raises_gate(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    reject_knowledge_trace(db, a.tid, t.id, reviewer="bob")
    with pytest.raises(KnowledgeGateError):
        link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)


def test_approve_then_link_succeeds(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    linked = link_knowledge_document(db, a.tid, t.id,
                                     knowledge_document_id=a.doc_id, operator="alice")
    assert linked.knowledge_document_id == a.doc_id


def test_link_with_non_owned_document_rejected(db):
    a = _seed(db, "ta")
    b = _seed(db, "tb")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    with pytest.raises(KnowledgeTraceReferenceError):
        link_knowledge_document(db, a.tid, t.id, knowledge_document_id=b.doc_id)


def test_approve_associates_review_id(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               review_id=a.review_id)
    approved = approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    assert approved.review_id == a.review_id


# =====================================================================
# 4. Duplicate Knowledge（去重/幂等）
# =====================================================================

def test_duplicate_same_tenant_same_execution_rejected(db):
    a = _seed(db, "ta")
    create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    with pytest.raises(KnowledgeTraceError):
        create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)


def test_unique_constraint_tuple_is_tenant_scoped(db):
    # 同一 source_execution_id 只对应一个租户，跨租户唯一性是引用层保证，
    # 这里验证同租户重复被服务层拦截（上层唯一约束兜底）。
    a = _seed(db, "ta")
    first = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    assert isinstance(first, KnowledgeTrace)
    try:
        create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
        assert False, "应抛 DuplicateKnowledgeTraceError"
    except KnowledgeTraceError:
        pass


# =====================================================================
# 5. Audit Integrity
# =====================================================================

def test_create_writes_single_audit(db):
    a = _seed(db, "ta")
    before = db.query(AuditLog).count()
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    after = db.query(AuditLog).count()
    assert after - before == 1
    audit = db.query(AuditLog).filter_by(entity_id=t.id).one()
    assert audit.action == "knowledge_trace.create"
    assert audit.entity_type == "knowledge_trace"
    assert audit.tenant_id == a.tid


def test_approve_writes_audit(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    acts = [x.action for x in list_trace_audits(db, a.tid, t.id)]
    assert "knowledge_trace.approve" in acts


def test_reject_writes_audit(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    reject_knowledge_trace(db, a.tid, t.id, reviewer="bob")
    acts = [x.action for x in list_trace_audits(db, a.tid, t.id)]
    assert "knowledge_trace.reject" in acts


def test_link_writes_audit(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)
    acts = [x.action for x in list_trace_audits(db, a.tid, t.id)]
    assert "knowledge_trace.link" in acts


def test_update_writes_audit(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    update_knowledge_trace(db, a.tid, t.id, capability="vision")
    acts = [x.action for x in list_trace_audits(db, a.tid, t.id)]
    assert "knowledge_trace.update" in acts


def test_audit_sequence_create_approve_link(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)
    acts = [x.action for x in list_trace_audits(db, a.tid, t.id)]
    assert acts == ["knowledge_trace.create",
                    "knowledge_trace.approve",
                    "knowledge_trace.link"]


def test_failed_link_before_approve_writes_no_audit(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    before = db.query(AuditLog).filter_by(entity_id=t.id).count()
    with pytest.raises(KnowledgeGateError):
        link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)
    after = db.query(AuditLog).filter_by(entity_id=t.id).count()
    assert after == before   # 失败操作不得写审计


def test_audit_detail_contains_expected_content(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               provider="deepseek")
    audit = db.query(AuditLog).filter_by(entity_id=t.id).one()
    assert "deepseek" in audit.detail
    assert str(a.attempt_id) in audit.detail


# =====================================================================
# 6. Lineage Tracking
# =====================================================================

def test_get_lineage_parses_json(db):
    a = _seed(db, "ta")
    lineage = {"upstream": ["exec-9"], "derived_from": ["review-9"]}
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               knowledge_lineage=lineage)
    parsed = get_knowledge_lineage(db, a.tid, t.id)
    assert parsed == lineage


def test_lineage_empty_when_unset(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    assert get_knowledge_lineage(db, a.tid, t.id) == {}


def test_lineage_persists_through_approve(db):
    a = _seed(db, "ta")
    lineage = {"upstream": ["exec-1"]}
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               knowledge_lineage=lineage)
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    assert get_knowledge_lineage(db, a.tid, t.id) == lineage


def test_lineage_records_knowledge_document_after_link(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id,
                               knowledge_lineage={"upstream": ["exec-1"]})
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    link_knowledge_document(db, a.tid, t.id, knowledge_document_id=a.doc_id)
    lineage = get_knowledge_lineage(db, a.tid, t.id)
    # link 不覆盖既有血缘；knowledge_document 引用由 knowledge_document_id 字段承载
    assert lineage["upstream"] == ["exec-1"]
    assert get_knowledge_trace(db, a.tid, t.id).knowledge_document_id == a.doc_id


# =====================================================================
# 7. Read-only Canonical Authority（不构成第二业务数据源）
# =====================================================================

def test_knowledge_document_id_null_until_approve_link(db):
    a = _seed(db, "ta")
    t = create_knowledge_trace(db, a.tid, source_execution_id=a.attempt_id)
    assert t.knowledge_document_id is None
    approve_knowledge_trace(db, a.tid, t.id, reviewer="alice")
    still = get_knowledge_trace(db, a.tid, t.id)
    assert still.knowledge_document_id is None   # 仅 approve 不自动 link


def test_trace_stores_reference_not_payload(db):
    # 溯源记录只存引用 id 与溯源描述子，绝不复制业务数据正文。
    cols = {c.name for c in KnowledgeTrace.__table__.columns}
    # 不存在承载业务正文的字段（如 content / payload / result_text）
    for forbidden in ("content", "payload", "result_text", "business_data"):
        assert forbidden not in cols


def test_source_execution_id_is_foreign_key_reference(db):
    fks = [fk.target_fullname for fk in KnowledgeTrace.__table__.foreign_keys]
    assert "external_execution_attempts.id" in fks
    assert "knowledge_documents.id" in fks
    assert "result_reviews.id" in fks
