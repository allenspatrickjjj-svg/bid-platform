"""项目列表 + 项目驾驶舱聚合接口。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(db: Session = Depends(get_db)):
    projects = db.query(Project).order_by(Project.days_left).all()
    return [serialize(p) for p in projects]


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: int, db: Session = Depends(get_db)):
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")

    return {
        "project": serialize(p),
        "scores": [serialize(s) for s in p.scores],
        "products": [
            {**serialize(pr), "specs": [serialize(sp) for sp in pr.specs]}
            for pr in p.products
        ],
        "tasks": [serialize(t) for t in p.tasks],
        "inquiries": [serialize(i) for i in p.inquiries],
        "schemes": [serialize(s) for s in p.schemes],
        "cost": serialize(p.cost) if p.cost else None,
        "result": serialize(p.result) if p.result else None,
    }
