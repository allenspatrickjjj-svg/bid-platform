from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from models import KnowledgeTrace, KnowledgeDocument, KnowledgeChunk, Tenant, external_execution_attempts
from knowledge_traceability import _ensure_tenant_scope, _get_owned_trace, KnowledgeTraceReferenceError

class KnowledgeQualityEvaluation:
    """W2-C02 Knowledge Quality Evaluation Runtime (Citation Traceability, RAG Retrieval Enhancement)
    Charter: RAG retrieval enhancement + citation traceability (use existing canonical authority, no second knowledge authority)
    """

    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id
        _ensure_tenant_scope(db, tenant_id)

    def get_citation_trace(self, trace_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve citation trace for a KnowledgeTrace entry: maps to source_document + source_chunk + execution.
        This is the core citation traceability for RAG evaluation.
        """
        trace = _get_owned_trace(self.db, self.tenant_id, trace_id)
        if not trace:
            return None

        # Resolve canonical references (never copy knowledge data, use foreign keys)
        doc = None
        if trace.knowledge_document_id:
            doc = self.db.query(KnowledgeDocument).filter_by(id=trace.knowledge_document_id, tenant_id=self.tenant_id).first()
        
        execution = None
        if trace.source_execution_id:
            execution = self.db.query(external_execution_attempts).filter_by(id=trace.source_execution_id, tenant_id=self.tenant_id).first()

        return {
            "trace_id": trace.id,
            "source_type": trace.capability,
            "source_execution_id": trace.source_execution_id,
            "execution_status": execution.status if execution else None,
            "knowledge_document_id": trace.knowledge_document_id,
            "document_title": doc.title if doc else None,
            "human_approval_state": trace.human_approval_state,
            "knowledge_lineage": trace.knowledge_lineage,
            "created_at": trace.created_at
        }

    def evaluate_retrieval_quality(self, source_execution_id: int, retrieved_chunk_ids: List[int], expected_chunk_ids: List[int] = None) -> Dict[str, Any]:
        """Evaluate RAG retrieval quality based on cited chunks from an execution.
        Use canonical chunks (never create new retrieval authority, only reference existing knowledge chunks)
        """
        # Verify all chunks belong to tenant + are known canonical chunks
        self._verify_chunk_tenancy(retrieved_chunk_ids)
        if expected_chunk_ids:
            # Verify expected chunks also belong to tenant
            for exp_id in expected_chunk_ids:
                exp_chunk = self.db.query(KnowledgeChunk).filter_by(id=exp_id, tenant_id=self.tenant_id).first()
                if not exp_chunk:
                    raise KnowledgeTraceReferenceError(f"Expected chunk {exp_id} not found in tenant {self.tenant_id}")
        
        # Calculate quality metrics: precision@k, recall, f1 (C02 core quality evaluation)
        retrieved_set = set(retrieved_chunk_ids)
        expected_set = set(expected_chunk_ids) if expected_chunk_ids else set()
        intersection = len(retrieved_set & expected_set)
        precision = intersection / len(retrieved_set) if retrieved_set else 0.0
        recall = intersection / len(expected_set) if expected_set else 0.0
        f1_score = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
        
        return {
            "source_execution_id": source_execution_id,
            "retrieved_chunk_count": len(retrieved_chunk_ids),
            "expected_chunk_count": len(expected_chunk_ids) if expected_chunk_ids else None,
            "intersection_count": intersection,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1_score": round(f1_score, 4),
            "evaluation_status": "completed" if expected_chunk_ids else "pending"
        }

    def _verify_chunk_tenancy(self, chunk_ids: List[int]) -> None:
        """Fail closed: ensure all retrieved chunks belong to this tenant, no cross-tenant leakage"""
        from models import KnowledgeChunk  # 避免模型元数据重复定义冲突
        for chunk_id in chunk_ids:
            chunk = self.db.query(KnowledgeChunk).filter_by(id=chunk_id, tenant_id=self.tenant_id).first()
            if not chunk:
                raise KnowledgeTraceReferenceError(f"Chunk {chunk_id} not found in tenant {self.tenant_id}, retrieval fail-closed")
