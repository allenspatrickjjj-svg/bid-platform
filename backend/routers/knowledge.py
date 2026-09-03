"""产品/指标知识库：跨项目检索产品与技术/功能/性能指标。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Product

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
