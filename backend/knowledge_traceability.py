"""W2-C01 — Knowledge Traceability 服务层（AI 知识飞轮溯源追踪）。

核心职责：在既有 KnowledgeDocument（唯一知识权威）之上建立【溯源追踪层】，
串起 ``AI Execution Result → Human Approval → Audit Event → Business Result
→ Knowledge Trace``。

设计红线（与 C01 授权一致）：
- 【只读权威】本服务只以只读外键引用 canonical 业务实体
  （external_execution_attempts / result_reviews / knowledge_documents），
  绝不复制业务数据，绝不成为第二知识权威 / 第二业务数据源。
- 【人工门禁】human_approval_state 未经 ACCEPTED，knowledge_document_id
  不得建立（类比 flywheel.deposit_knowledge(confirmed=True) 门禁）。
- 【租户隔离】所有实体绑定 tenant_id；跨租户默认拒绝（fail closed）。
- 【审计集成】create / update / approve / reject / link 每次状态变迁
  都写 AuditLog（复用 observability.record_audit）。
- 【审计原子性】REPAIR-47A-29：审计写入与业务写入**处于同一次提交**
  （`record_audit(..., commit=False)` + 末尾单次 `db.commit()`）。
  修复前的形态是「业务先 `db.commit()`、审计后写」——业务已落库而审计失败时，
  调用方收到失败却无法回滚，重试会产生重复业务数据。
- 【去重/幂等】同一租户内同一 source_execution_id 只许一条溯源记录。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    AuditLog,
    ExternalExecutionAttempt,
    KnowledgeDocument,
    KnowledgeTrace,
    ResultReview,
)
from observability import record_audit
from tenant import TenantIsolationError, get_tenant


# ----------------------------------------------------------------------
# 异常
# ----------------------------------------------------------------------

class KnowledgeTraceError(Exception):
    """溯源追踪基础错误。"""


class KnowledgeGateError(KnowledgeTraceError):
    """人工门禁拒绝（未经 ACCEPTED 不得 link 知识库）。"""


class DuplicateKnowledgeTraceError(KnowledgeTraceError):
    """同一租户内同一 AI 执行结果重复创建溯源记录。"""


class KnowledgeTraceReferenceError(KnowledgeTraceError):
    """只读引用校验失败（引用的 canonical 实体不存在 / 不属于本租户）。"""


# ----------------------------------------------------------------------
# 内部助手
# ----------------------------------------------------------------------

def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _ensure_tenant_scope(db: Session, tenant_id: int) -> None:
    """租户存在性 + 作用域守卫（fail closed）。"""
    get_tenant(db, tenant_id)


def _require_owned(db: Session, tenant_id: int, entity, entity_label: str):
    """校验只读引用的 canonical 实体归属本租户（fail closed）。

    既检查存在性，也检查 tenant_id 一致；任何不符都抛
    KnowledgeTraceReferenceError（绝不静默沿用 / 跨租户引用）。
    """
    if entity is None:
        raise KnowledgeTraceReferenceError(f"{entity_label} 不存在")
    if getattr(entity, "tenant_id", None) != tenant_id:
        raise KnowledgeTraceReferenceError(
            f"{entity_label} 不属于租户 {tenant_id}（跨租户只读引用被拒绝）")
    return entity


def _get_owned_trace(db: Session, tenant_id: int, trace_id: int) -> KnowledgeTrace:
    """按 id 取溯源记录并强制租户归属（fail closed）。"""
    _ensure_tenant_scope(db, tenant_id)
    trace = db.query(KnowledgeTrace).filter(KnowledgeTrace.id == trace_id).first()
    if trace is None:
        raise KnowledgeTraceReferenceError(f"KnowledgeTrace 不存在: {trace_id}")
    if trace.tenant_id != tenant_id:
        raise TenantIsolationError(
            f"租户 {tenant_id} 无权访问租户 {trace.tenant_id} 的溯源记录 {trace_id}")
    return trace


def _resolve_reference(db: Session, tenant_id: int, *,
                       source_execution_id: Optional[int],
                       review_id: Optional[int],
                       knowledge_document_id: Optional[int]) -> None:
    """一次性校验全部只读引用的归属（fail closed）。"""
    if source_execution_id is not None:
        attempt = db.query(ExternalExecutionAttempt).filter(
            ExternalExecutionAttempt.id == source_execution_id).first()
        _require_owned(db, tenant_id, attempt, "ExternalExecutionAttempt")
    if review_id is not None:
        review = db.query(ResultReview).filter(
            ResultReview.id == review_id).first()
        _require_owned(db, tenant_id, review, "ResultReview")
    if knowledge_document_id is not None:
        doc = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.id == knowledge_document_id).first()
        _require_owned(db, tenant_id, doc, "KnowledgeDocument")


# ----------------------------------------------------------------------
# 创建 / 查询 / 列表
# ----------------------------------------------------------------------

def create_knowledge_trace(
    db: Session,
    tenant_id: int,
    *,
    source_execution_id: int,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    capability: Optional[str] = None,
    business_context_reference: Optional[dict | list] = None,
    knowledge_lineage: Optional[dict | list] = None,
    review_id: Optional[int] = None,
    created_by: Optional[str] = None,
) -> KnowledgeTrace:
    """创建一条 AI 执行结果溯源追踪（初始状态 PENDING）。

    - 去重/幂等：同一 (tenant_id, source_execution_id) 已存在则抛
      DuplicateKnowledgeTraceError。
    - 只读引用校验：source_execution_id / review_id 必须存在且归属本租户。
    - 审计：action='knowledge_trace.create'。
    """
    _ensure_tenant_scope(db, tenant_id)

    # 去重
    existing = db.query(KnowledgeTrace).filter(
        KnowledgeTrace.tenant_id == tenant_id,
        KnowledgeTrace.source_execution_id == source_execution_id,
    ).first()
    if existing is not None:
        raise DuplicateKnowledgeTraceError(
            f"租户 {tenant_id} 已存在 source_execution_id={source_execution_id} 的溯源记录"
            f"（id={existing.id}）")

    # 只读引用校验（fail closed）
    _resolve_reference(db, tenant_id,
                       source_execution_id=source_execution_id,
                       review_id=review_id,
                       knowledge_document_id=None)

    ctx_ref = json.dumps(business_context_reference, ensure_ascii=False) \
        if business_context_reference is not None else None
    lineage = json.dumps(knowledge_lineage, ensure_ascii=False) \
        if knowledge_lineage is not None else None

    stamp = _now()
    trace = KnowledgeTrace(
        tenant_id=tenant_id,
        source_execution_id=source_execution_id,
        review_id=review_id,
        knowledge_document_id=None,       # 门禁后由 link 显式设置
        provider=provider,
        model=model,
        capability=capability,
        human_approval_state="PENDING",
        business_context_reference=ctx_ref,
        knowledge_lineage=lineage,
        version=1,
        review_status="PENDING",
        created_at=stamp,
        created_by=created_by,
        updated_at=stamp,
    )
    db.add(trace)
    # REPAIR-47A-29（D1）：审计与业务必须落在**同一次**提交。
    # `db.flush()` 只为取得数据库生成的 id（不提交）；`record_audit(..., commit=False)`
    # 让审计参与当前事务；末尾 `db.commit()` 一次提交两者。
    #   审计失败 → 同一事务回滚 → 业务不落库 → 失败是真失败，重试安全；
    #   提交失败 → 业务与审计一起消失，不会出现「有业务、无审计」的部分成功。
    # 显式 `commit=False` 是刻意为之：`record_audit` 默认 `commit=True` 会**自己提交**
    # （observability.py:189/196-198），那会把提交边界推回审计之前 —— 正是本任务要消除的形态。
    db.flush()
    record_audit(db, tenant_id, user_id=None,
                 entity_type="knowledge_trace", entity_id=trace.id,
                 action="knowledge_trace.create",
                 detail=f"source_execution_id={source_execution_id} "
                        f"provider={provider} model={model} capability={capability}",
                 commit=False)
    db.commit()
    db.refresh(trace)
    return trace


def get_knowledge_trace(db: Session, tenant_id: int, trace_id: int) -> KnowledgeTrace:
    """按 id 取溯源记录（强制租户归属，fail closed）。"""
    return _get_owned_trace(db, tenant_id, trace_id)


def list_knowledge_traces(
    db: Session,
    tenant_id: int,
    *,
    approval_state: Optional[str] = None,
    source_execution_id: Optional[int] = None,
) -> list[KnowledgeTrace]:
    """列出本租户的溯源记录（禁止跨租户，仅按 tenant_id 过滤）。"""
    _ensure_tenant_scope(db, tenant_id)
    q = db.query(KnowledgeTrace).filter(KnowledgeTrace.tenant_id == tenant_id)
    if approval_state is not None:
        q = q.filter(KnowledgeTrace.human_approval_state == approval_state)
    if source_execution_id is not None:
        q = q.filter(KnowledgeTrace.source_execution_id == source_execution_id)
    return q.order_by(KnowledgeTrace.id).all()


# ----------------------------------------------------------------------
# 更新（provenance，仅 PENDING 阶段允许）
# ----------------------------------------------------------------------

def update_knowledge_trace(
    db: Session,
    tenant_id: int,
    trace_id: int,
    *,
    business_context_reference: Optional[dict | list] = None,
    knowledge_lineage: Optional[dict | list] = None,
    capability: Optional[str] = None,
    updated_by: Optional[str] = None,
) -> KnowledgeTrace:
    """更新溯源 provenance（仅 PENDING 阶段允许，避免污染已审批记录）。

    审计：action='knowledge_trace.update'。
    """
    trace = _get_owned_trace(db, tenant_id, trace_id)
    if trace.human_approval_state != "PENDING":
        raise KnowledgeGateError(
            "仅 PENDING 阶段允许更新 provenance；已审批/已拒绝记录不可更改")

    if business_context_reference is not None:
        trace.business_context_reference = json.dumps(
            business_context_reference, ensure_ascii=False)
    if knowledge_lineage is not None:
        trace.knowledge_lineage = json.dumps(
            knowledge_lineage, ensure_ascii=False)
    if capability is not None:
        trace.capability = capability

    trace.updated_at = _now()
    # 审计与业务同一次提交（理由见 create_knowledge_trace 内注释）。
    record_audit(db, tenant_id, user_id=None,
                 entity_type="knowledge_trace", entity_id=trace.id,
                 action="knowledge_trace.update",
                 detail=f"updated_by={updated_by}",
                 commit=False)
    db.commit()
    db.refresh(trace)
    return trace


# ----------------------------------------------------------------------
# 人工门禁：approve / reject
# ----------------------------------------------------------------------

def approve_knowledge_trace(
    db: Session,
    tenant_id: int,
    trace_id: int,
    *,
    reviewer: str,
    review_id: Optional[int] = None,
) -> KnowledgeTrace:
    """人工 Accept：将状态置为 ACCEPTED / APPROVED。

    - 可选关联人工确认记录 review_id（只读引用校验）。
    - 审计：action='knowledge_trace.approve'。
    """
    trace = _get_owned_trace(db, tenant_id, trace_id)
    if review_id is not None and review_id != trace.review_id:
        _resolve_reference(db, tenant_id,
                           source_execution_id=None,
                           review_id=review_id,
                           knowledge_document_id=None)
        trace.review_id = review_id

    trace.human_approval_state = "ACCEPTED"
    trace.review_status = "APPROVED"
    trace.version = trace.version + 1
    trace.updated_at = _now()
    # 审计与业务同一次提交（理由见 create_knowledge_trace 内注释）。
    record_audit(db, tenant_id, user_id=None,
                 entity_type="knowledge_trace", entity_id=trace.id,
                 action="knowledge_trace.approve",
                 detail=f"reviewer={reviewer} review_id={trace.review_id}",
                 commit=False)
    db.commit()
    db.refresh(trace)
    return trace


def reject_knowledge_trace(
    db: Session,
    tenant_id: int,
    trace_id: int,
    *,
    reviewer: str,
    reason: Optional[str] = None,
) -> KnowledgeTrace:
    """人工 Reject：将状态置为 REJECTED / REJECTED（门禁关闭，不可 link KB）。

    审计：action='knowledge_trace.reject'。
    """
    trace = _get_owned_trace(db, tenant_id, trace_id)
    trace.human_approval_state = "REJECTED"
    trace.review_status = "REJECTED"
    trace.version = trace.version + 1
    trace.updated_at = _now()

    detail = f"reviewer={reviewer}"
    if reason:
        detail += f" reason={reason[:400]}"
    # 审计与业务同一次提交（理由见 create_knowledge_trace 内注释）。
    record_audit(db, tenant_id, user_id=None,
                 entity_type="knowledge_trace", entity_id=trace.id,
                 action="knowledge_trace.reject",
                 detail=detail,
                 commit=False)
    db.commit()
    db.refresh(trace)
    return trace


# ----------------------------------------------------------------------
# 门禁后 link 知识库（只读引用，非复制）
# ----------------------------------------------------------------------

def link_knowledge_document(
    db: Session,
    tenant_id: int,
    trace_id: int,
    *,
    knowledge_document_id: int,
    operator: Optional[str] = None,
) -> KnowledgeTrace:
    """将已 ACCEPTED 的溯源记录关联到企业知识库文档（只读引用）。

    【人工门禁】human_approval_state 必须为 ACCEPTED，否则抛
    KnowledgeGateError（类比 flywheel.deposit_knowledge 门禁）。
    只读引用校验：knowledge_document_id 必须存在且归属本租户。
    审计：action='knowledge_trace.link'。
    """
    trace = _get_owned_trace(db, tenant_id, trace_id)
    if trace.human_approval_state != "ACCEPTED":
        raise KnowledgeGateError(
            f"溯源记录 {trace_id} 未经人工 ACCEPT（当前"
            f"{trace.human_approval_state}），禁止关联到知识库")

    _resolve_reference(db, tenant_id,
                       source_execution_id=None,
                       review_id=None,
                       knowledge_document_id=knowledge_document_id)
    trace.knowledge_document_id = knowledge_document_id
    trace.updated_at = _now()
    # 审计与业务同一次提交（理由见 create_knowledge_trace 内注释）。
    record_audit(db, tenant_id, user_id=None,
                 entity_type="knowledge_trace", entity_id=trace.id,
                 action="knowledge_trace.link",
                 detail=f"knowledge_document_id={knowledge_document_id} "
                        f"operator={operator}",
                 commit=False)
    db.commit()
    db.refresh(trace)
    return trace


# ----------------------------------------------------------------------
# 血缘 / 审计查询
# ----------------------------------------------------------------------

def get_knowledge_lineage(db: Session, tenant_id: int, trace_id: int) -> dict[str, Any]:
    """返回溯源记录的血缘结构（解析 knowledge_lineage JSON）。

    用于 lineage tracking 测试与飞轮回溯。
    """
    trace = _get_owned_trace(db, tenant_id, trace_id)
    lineage = trace.knowledge_lineage
    return json.loads(lineage) if lineage else {}


def list_trace_audits(db: Session, tenant_id: int, trace_id: int) -> list[AuditLog]:
    """列出本租户某溯源记录的全部审计事件（按时间升序）。"""
    _ensure_tenant_scope(db, tenant_id)
    return db.query(AuditLog).filter(
        AuditLog.tenant_id == tenant_id,
        AuditLog.entity_type == "knowledge_trace",
        AuditLog.entity_id == trace_id,
    ).order_by(AuditLog.id).all()
