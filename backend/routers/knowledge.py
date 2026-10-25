"""产品/指标知识库：跨项目检索产品与技术/功能/性能指标。"""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from auth import require_password_current, require_write
from legacy_tenant_http import require_legacy_tenant
from models import CanonicalProduct, CanonicalProductSpec
from legacy_rag import sync_legacy_sources
from rag import RagError

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get("/products")
def products(q: str = "",
             session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    """产品/指标知识库检索（canonical 收敛 + 租户隔离）。

    - canonical 权威收敛（§6）：产品主数据读 ``CanonicalProduct``，指标读
      ``CanonicalProductSpec``；legacy ``Product`` 在 canonical 部署中为空且
      已不是业务权威，继续读它会让本页永远空白。
    - **租户隔离**：此前实现为 ``db.query(Product).all()``（无任何租户过滤，
      跨租户全量泄露）。现严格按服务端解析出的 ``session_tenant`` 过滤。
    - 缺失字段诚实降级：canonical 产品无 project/quantity 语义 → 置空，
      绝不伪造。
    """
    rows = []
    for pr in (db.query(CanonicalProduct)
               .filter(CanonicalProduct.tenant_id == session_tenant)
               .order_by(CanonicalProduct.id).all()):
        d = serialize(pr)
        d["project_name"] = ""  # canonical 产品不挂 legacy 项目（不伪造）
        d["quantity"] = None
        d["source"] = "canonical:canonical_products"
        d["specs"] = [
            serialize(s) for s in db.query(CanonicalProductSpec)
            .filter(CanonicalProductSpec.tenant_id == session_tenant,
                    CanonicalProductSpec.product_id == pr.id)
            .all()
        ]
        rows.append(d)

    q = (q or "").strip().lower()
    if q:
        rows = [r for r in rows if q in (str(r.get("name") or "") + str(r.get("brand") or "") + str(r.get("model") or "") + str(r.get("category") or "") + str(r.get("manufacturer") or "")).lower()
                or any(q in (str(s.get("spec_name") or "") + str(s.get("requirement_value") or "") + str(s.get("our_value") or "")).lower() for s in r["specs"])]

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
        result = sync_legacy_sources(
            db,
            tenant_id,
            source_types=options.get("source_types"),
            chunk_size=int(options.get("chunk_size", 600)),
            overlap=int(options.get("overlap", 80)),
        )
        # Phase 46：RAG 同步会真实写入向量/文档记录 → 审计（只记统计，不记语料内容）
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="rag_sync", action="sync",
                    principal=principal_of(db, tenant_id, _user),
                    detail=f"keys={','.join(sorted(result.keys()))[:200]}")
        return result
    except (RagError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
