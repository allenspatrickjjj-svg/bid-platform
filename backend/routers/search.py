"""全局跨项目检索：项目 / 产品 / 产品指标 / 评分点 / 问询函。

对应需求「每个项目的建设内容概况 + 产品技术/功能/性能指标全记录，可跨项目检索」。
"""
from sqlalchemy import or_
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends

from database import get_db
from models import Project, Product, ProductSpec, ScoreItem, Inquiry

router = APIRouter(prefix="/api/search", tags=["search"])

LIMIT = 8          # 每个分组最多返回条数


def _like(q: str) -> str:
    return f"%{q.strip()}%"


def _snippet(text, q, width=80):
    """截取命中位置附近的文本片段。"""
    t = (text or "").replace("\n", " ")
    if not t:
        return ""
    idx = t.find(q)
    if idx == -1:
        return t[:width] + ("…" if len(t) > width else "")
    start = max(0, idx - 20)
    seg = t[start:start + width]
    return ("…" if start > 0 else "") + seg + ("…" if start + width < len(t) else "")


@router.get("")
def search(q: str = "", db: Session = Depends(get_db)):
    kw = (q or "").strip()
    empty = {"q": kw, "total": 0, "projects": [], "products": [], "specs": [], "scores": [], "inquiries": []}
    if not kw:
        return empty
    like = _like(kw)

    # ---- 项目：名称 / 编号 / 单位 / 代理 / 负责人 / 建设内容 / 规模
    projects = db.query(Project).filter(or_(
        Project.name.like(like), Project.project_code.like(like),
        Project.tenderer.like(like), Project.agency.like(like),
        Project.owner.like(like), Project.description.like(like),
        Project.scale.like(like), Project.stage.like(like),
    )).limit(LIMIT).all()

    # ---- 产品：名称 / 类别 / 品牌 / 型号 / 厂家
    rows = db.query(Product, Project.name).join(Project, Product.project_id == Project.id).filter(or_(
        Product.name.like(like), Product.category.like(like), Product.brand.like(like),
        Product.model.like(like), Product.manufacturer.like(like),
    )).limit(LIMIT).all()

    # ---- 产品指标：指标名 / 招标要求 / 我方参数（跨项目检索技术指标参数的核心）
    spec_rows = (db.query(ProductSpec, Product.name, Project.id, Project.name)
                 .join(Product, ProductSpec.product_id == Product.id)
                 .join(Project, Product.project_id == Project.id)
                 .filter(or_(
                     ProductSpec.spec_name.like(like),
                     ProductSpec.requirement_value.like(like),
                     ProductSpec.our_value.like(like),
                     ProductSpec.spec_type.like(like),
                 )).limit(LIMIT).all())

    # ---- 评分点
    score_rows = (db.query(ScoreItem, Project.name)
                  .join(Project, ScoreItem.project_id == Project.id)
                  .filter(or_(
                      ScoreItem.name.like(like),
                      ScoreItem.requirement.like(like),
                      ScoreItem.strategy.like(like),
                  )).limit(LIMIT).all())

    # ---- 问询函
    inquiry_rows = (db.query(Inquiry, Project.name)
                    .join(Project, Inquiry.project_id == Project.id)
                    .filter(or_(
                        Inquiry.question.like(like),
                        Inquiry.source.like(like),
                        Inquiry.understanding.like(like),
                        Inquiry.suggested.like(like),
                    )).limit(LIMIT).all())

    products = [{
        "id": p.id, "project_id": p.project_id, "project_name": pname,
        "name": p.name, "category": p.category, "brand": p.brand,
        "model": p.model, "manufacturer": p.manufacturer,
        "cost_price": p.cost_price, "bid_price": p.bid_price,
    } for p, pname in rows]

    specs = [{
        "id": s.id, "project_id": pid, "project_name": pjname,
        "product_name": prodname, "spec_type": s.spec_type, "spec_name": s.spec_name,
        "requirement_value": s.requirement_value, "our_value": s.our_value,
        "match_status": s.match_status,
    } for s, prodname, pid, pjname in spec_rows]

    scores = [{
        "id": s.id, "project_id": s.project_id, "project_name": pname,
        "category": s.category, "name": s.name, "max_score": s.max_score,
        "requirement": s.requirement,
    } for s, pname in score_rows]

    inquiries = [{
        "id": i.id, "project_id": i.project_id, "project_name": pname,
        "question": i.question, "status": i.status, "source": i.source,
    } for i, pname in inquiry_rows]

    return {
        "q": kw,
        "total": len(projects) + len(products) + len(specs) + len(scores) + len(inquiries),
        "projects": [{
            "id": p.id, "name": p.name, "project_code": p.project_code,
            "tenderer": p.tenderer, "status": p.status, "stage": p.stage,
            "snippet": _snippet(p.description, kw),
        } for p in projects],
        "products": products,
        "specs": specs,
        "scores": scores,
        "inquiries": inquiries,
    }
