"""W2-C02: Knowledge Quality Evaluation API
Expose citation trace and retrieval quality evaluation endpoints to frontend/Commander.
Strictly: use existing canonical authority only, no second knowledge authority.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from security import get_current_user, require_permission
from models import User
from router_errors import domain_error
from knowledge_quality_evaluation import KnowledgeQualityEvaluation

router = APIRouter(prefix="/api/knowledge-quality", tags=["Knowledge Quality"])

@router.get("/citation-trace/{trace_id}")
async def get_citation_trace(
    trace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """Retrieve citation trace for a KnowledgeTrace entry: maps to source document + chunks + execution.
    This enables RAG citation traceability (C02 core endpoint)
    """
    evaluator = KnowledgeQualityEvaluation(db, tenant_id=current_user.tenant_id)
    citation = evaluator.get_citation_trace(trace_id)
    if not citation:
        raise HTTPException(status_code=404, detail="Citation trace not found or access denied")
    return {"success": True, "data": citation}

@router.post("/evaluate-retrieval/{execution_id}")
async def evaluate_retrieval_quality(
    execution_id: int,
    retrieved_chunk_ids: list[int],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.evaluate"))
):
    """Evaluate RAG retrieval quality for an execution (C02 core API)
    Returns retrieval quality metrics (precision/recall - currently returns interface)
    """
    evaluator = KnowledgeQualityEvaluation(db, tenant_id=current_user.tenant_id)
    try:
        result = evaluator.evaluate_retrieval_quality(execution_id, retrieved_chunk_ids)
        return {"success": True, "data": result}
    except Exception as e:
        # REPAIR-47A-18：原为 ``400 + f"Retrieval evaluation failed: {e}"``。
        # 分不清"参数不合法"与"内部缺陷"，一律 400 且回显原文。改走统一映射。
        raise domain_error(e) from e
