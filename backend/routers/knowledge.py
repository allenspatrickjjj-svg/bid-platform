"""产品/指标知识库：跨项目检索产品与技术/功能/性能指标。"""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from auth import require_write
from legacy_tenant_http import require_legacy_tenant
from models import Product
from legacy_rag import sync_legacy_sources
from rag import RagError

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get("/products")
def products(q: str = "", db: Session = Depends(get_db)):
    rows = []
    for pr in db.query(Product).all():
        d = serialize(pr)
        d["project_name"] = pr.project.name if pr.project else ""
        d["specs"] = [serialize(s) for s in pr.specs]
        rows.append(d)

    q = (q or "").strip().lower()
    if q:
        rows = [r for r in rows if q in (r["name"] + r["brand"] + r["model"] + r["category"] + r["project_name"]).lower()
                or any(q in (s["spec_name"] + s["requirement_value"] + s["our_value"]).lower() for s in r["specs"])]

    return rows


@router.post("/rag/sync")
def sync_rag_sources(
    payload: dict | None = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    _user=Depends(require_write),
    db: Session = Depends(get_db),
):
    """Reconcile this tenant's legacy sources into the existing RAG store."""
    options = payload or {}
    try:
        return sync_legacy_sources(
            db,
            tenant_id,
            source_types=options.get("source_types"),
            chunk_size=int(options.get("chunk_size", 600)),
            overlap=int(options.get("overlap", 80)),
        )
    except (RagError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
