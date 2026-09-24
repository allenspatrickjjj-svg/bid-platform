"""通用写操作（增删改）+ 业务联动计算 + CSV 导入 + 解析结果落库。

设计：
- /api/crud/{entity}         POST   新建
- /api/crud/{entity}/{id}    PATCH  局部更新
- /api/crud/{entity}/{id}    DELETE 删除

entity 取值：project / score / product / spec / task / inquiry / scheme

写入后自动触发业务联动重算：
- 评分点变动 → 项目预计总分
- 产品变动   → 成本合计 / 报价合计 / 毛利 / 毛利率
- 任务变动   → 项目完成度
"""
import csv
import io
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import require_write
from canonical_cutover import require_legacy_write_for_entity
from database import get_db, serialize
from legacy_tenant_http import require_legacy_tenant
from models import (
    Project, ScoreItem, Product, ProductSpec, BidTask, Inquiry,
    SchemeModule, CostQuote, BidResult,
)

router = APIRouter(prefix="/api", tags=["crud"])

MODELS = {
    "project": Project,
    "score": ScoreItem,
    "product": Product,
    "spec": ProductSpec,
    "task": BidTask,
    "inquiry": Inquiry,
    "scheme": SchemeModule,
}

# 外键 -> 所属项目字段名
PARENT_KEY = {
    "score": "project_id",
    "product": "project_id",
    "task": "project_id",
    "inquiry": "project_id",
    "scheme": "project_id",
}


# ---------------------------------------------------------------- 业务联动重算

def _recalc_scores(project):
    project.estimated_score = round(sum(s.current_score or 0 for s in project.scores), 2)


def _recalc_cost(db, project):
    cost = round(sum((p.cost_price or 0) * (p.quantity or 1) for p in project.products), 2)
    quote = round(sum((p.bid_price or 0) * (p.quantity or 1) for p in project.products), 2)
    c = project.cost
    if not c:
        c = CostQuote(project_id=project.id)
        db.add(c)
        project.cost = c
    c.estimated_cost = cost
    c.current_quote = quote
    c.gross_profit = round(quote - cost, 2)
    c.gross_margin = round((quote - cost) / quote * 100, 2) if quote else 0.0


def _recalc_completion(project):
    if project.tasks:
        done = sum(1 for t in project.tasks if t.status == "已完成")
        project.completion = int(done / len(project.tasks) * 100)


def _get_project(db, entity, obj):
    """根据实体对象找到所属项目（用于触发联动重算）。"""
    if entity == "project":
        return obj
    key = PARENT_KEY.get(entity)
    if not key:
        return None
    pid = getattr(obj, key, None)
    return db.query(Project).filter(Project.id == pid).first() if pid else None


def _sync_project(db, entity, obj):
    """写入后重算项目上的派生字段。"""
    p = _get_project(db, entity, obj)
    if not p:
        return
    if entity in ("score",):
        _recalc_scores(p)
    if entity in ("product", "spec"):
        _recalc_cost(db, p)
        if entity == "product":
            _recalc_scores(p)
    if entity == "task":
        _recalc_completion(p)
    db.flush()


def _days_left(deadline):
    if not deadline:
        return 0
    try:
        d = datetime.strptime(str(deadline)[:10], "%Y-%m-%d")
        return (d - datetime.now()).days
    except Exception:
        return 0


# ---------------------------------------------------------------- 通用 CRUD

def _resolve(entity):
    model = MODELS.get(entity)
    if not model:
        raise HTTPException(status_code=404, detail=f"未知实体: {entity}")
    return model


def _apply(model, obj, payload, allow_id=False):
    cols = {c.name for c in model.__table__.columns}
    for k, v in (payload or {}).items():
        if k == "id" and not allow_id:
            continue
        if k in cols:
            setattr(obj, k, v)


@router.post("/crud/{entity}")
def create_entity(entity: str, payload: dict = Body(...), db: Session = Depends(get_db),
                  user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    model = _resolve(entity)
    # Phase 32：该域已切到 canonical 写权威 → 409 LEGACY_WRITE_DISABLED（可逆）。
    require_legacy_write_for_entity(db, session_tenant, entity)
    obj = model()
    _apply(model, obj, payload)

    if entity == "project":
        if not obj.name:
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        obj.status = obj.status or "进行中"
        obj.stage = obj.stage or "获取招标文件"
        obj.completion = obj.completion or 0
        obj.risk_level = obj.risk_level or "低"
        obj.days_left = _days_left(obj.deadline)
    if entity == "score":
        obj.max_score = obj.max_score or 0
        obj.target_score = obj.target_score if obj.target_score is not None else obj.max_score
        obj.current_score = obj.current_score or 0
        obj.status = obj.status or "未开始"
    if entity == "product":
        obj.quantity = obj.quantity or 1
        obj.sourcing_status = obj.sourcing_status or "待寻源"

    db.add(obj)
    db.commit()
    db.refresh(obj)
    _sync_project(db, entity, obj)
    db.commit()
    return serialize(obj)


@router.patch("/crud/{entity}/{obj_id}")
def update_entity(entity: str, obj_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                  session_tenant: int = Depends(require_legacy_tenant)):
    model = _resolve(entity)
    require_legacy_write_for_entity(db, session_tenant, entity)
    obj = db.query(model).filter(model.id == obj_id).first()
    if not obj:
        raise HTTPException(status_code=404, detail="记录不存在")
    _apply(model, obj, payload)

    if entity == "project" and "deadline" in (payload or {}):
        obj.days_left = _days_left(obj.deadline)

    db.commit()
    db.refresh(obj)
    _sync_project(db, entity, obj)
    db.commit()
    return serialize(obj)


@router.delete("/crud/{entity}/{obj_id}")
def delete_entity(entity: str, obj_id: int, db: Session = Depends(get_db), user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    model = _resolve(entity)
    require_legacy_write_for_entity(db, session_tenant, entity)
    obj = db.query(model).filter(model.id == obj_id).first()
    if not obj:
        raise HTTPException(status_code=404, detail="记录不存在")

    project = _get_project(db, entity, obj)
    db.delete(obj)
    db.commit()

    if entity == "project":
        return {"ok": True}
    if project:
        _recalc_scores(project)
        _recalc_cost(db, project)
        _recalc_completion(project)
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 项目级写入

@router.put("/projects/{project_id}/cost")
def upsert_cost(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write)):
    """手动保存成本报价（覆盖自动汇总值）。"""
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")
    _recalc_cost(db, p)
    c = p.cost
    for k in ("estimated_cost", "current_quote", "gross_profit", "gross_margin"):
        if k in payload:
            setattr(c, k, payload[k])
    db.commit()
    db.refresh(c)
    return serialize(c)


@router.put("/projects/{project_id}/result")
def upsert_result(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    """录入 / 更新中标结果，并同步项目状态。"""
    require_legacy_write_for_entity(db, session_tenant, "result")
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")
    r = p.result
    if not r:
        r = BidResult(project_id=project_id)
        db.add(r)
        p.result = r
    for k in ("result", "rank", "bid_amount", "purchase_unit", "agency", "score", "reason"):
        if k in payload:
            setattr(r, k, payload[k])
    if r.result in ("中标", "未中标", "流标"):
        p.status = r.result
    db.commit()
    db.refresh(r)
    return serialize(r)


# ---------------------------------------------------------------- CSV 导入

HEADER_ALIAS = {
    "产品名称": "name", "产品": "name", "名称": "name", "设备名称": "name",
    "类别": "category", "产品类别": "category",
    "品牌": "brand",
    "型号": "model", "规格型号": "model",
    "厂家": "manufacturer", "生产厂家": "manufacturer", "制造商": "manufacturer",
    "数量": "quantity",
    "成本单价": "cost_price", "成本单价(万)": "cost_price", "成本单价（万元）": "cost_price",
    "投标单价": "bid_price", "投标单价(万)": "bid_price", "投标单价（万元）": "bid_price",
    "寻源状态": "sourcing_status",
}


def _to_num(v):
    if v is None:
        return 0.0
    s = str(v).strip().replace(",", "").replace("，", "").replace("万", "").replace("¥", "").replace("元", "")
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _to_int(v, default=1):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


@router.post("/projects/{project_id}/products/import")
def import_products(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write)):
    """按标准表格模板导入产品清单（CSV 文本）。"""
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")

    text = payload.get("csv") or ""
    mode = payload.get("mode") or "append"      # append | replace
    if not text.strip():
        raise HTTPException(status_code=400, detail="导入内容为空")

    if mode == "replace":
        for old in list(p.products):
            db.delete(old)
        db.flush()

    reader = csv.DictReader(io.StringIO(text.strip()))
    created = 0
    for row in reader:
        data = {}
        for raw_key, val in row.items():
            if raw_key is None:
                continue
            key = HEADER_ALIAS.get(str(raw_key).strip())
            if key:
                data[key] = val
        if not data.get("name"):
            continue
        prod = Product(
            project_id=project_id,
            name=str(data.get("name")).strip(),
            category=(data.get("category") or "未分类").strip() or "未分类",
            brand=(data.get("brand") or "").strip(),
            model=(data.get("model") or "").strip(),
            manufacturer=(data.get("manufacturer") or "").strip(),
            quantity=_to_int(data.get("quantity"), 1),
            cost_price=_to_num(data.get("cost_price")),
            bid_price=_to_num(data.get("bid_price")),
            sourcing_status=(data.get("sourcing_status") or "待寻源").strip() or "待寻源",
            compared_count=0,
        )
        db.add(prod)
        created += 1

    db.commit()
    _recalc_cost(db, p)
    db.commit()
    return {"ok": True, "created": created, "mode": mode}


@router.get("/projects/{project_id}/products/export")
def export_products(project_id: int, db: Session = Depends(get_db)):
    """导出当前项目的产品清单为 CSV 文本（可直接作为导入模板）。"""
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["产品名称", "类别", "品牌", "型号", "厂家", "数量", "成本单价", "投标单价", "寻源状态"])
    for pr in p.products:
        writer.writerow([
            pr.name, pr.category or "", pr.brand or "", pr.model or "",
            pr.manufacturer or "", pr.quantity or 1,
            pr.cost_price or 0, pr.bid_price or 0, pr.sourcing_status or "待寻源",
        ])
    return {"csv": buf.getvalue(), "filename": f"{p.name}_产品清单.csv"}


# ---------------------------------------------------------------- 解析结果落库

@router.post("/biddoc/apply")
def apply_analysis(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write)):
    """把招标文件解析结果（评分项 + 任务清单）一次性写入项目。"""
    pid = payload.get("project_id")
    p = db.query(Project).filter(Project.id == pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")

    created_scores, created_tasks = 0, 0
    only_new = payload.get("only_new", True)

    existing_score_names = {s.name for s in p.scores} if only_new else set()
    for it in payload.get("score_items") or []:
        name = it.get("name")
        if not name or name in existing_score_names:
            continue
        mx = float(it.get("max") or 0)
        db.add(ScoreItem(
            project_id=pid,
            category=it.get("category") or "技术",
            name=name,
            requirement=it.get("requirement") or "",
            max_score=mx,
            target_score=round(mx * 0.9, 1),
            current_score=0,
            strategy="",
            status="未开始",
        ))
        existing_score_names.add(name)
        created_scores += 1

    existing_task_names = {t.name for t in p.tasks} if only_new else set()
    for t in payload.get("tasks") or []:
        name = t.get("name")
        if not name or name in existing_task_names:
            continue
        db.add(BidTask(
            project_id=pid,
            name=name,
            assignee=t.get("assignee") or "",
            deadline=t.get("deadline") or "",
            status=t.get("status") or "未开始",
        ))
        existing_task_names.add(name)
        created_tasks += 1

    db.commit()
    _recalc_scores(p)
    _recalc_completion(p)
    db.commit()
    return {"ok": True, "created_scores": created_scores, "created_tasks": created_tasks}


@router.post("/projects/{project_id}/tasks/batch")
def batch_add_tasks(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write)):
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")
    names = [n.strip() for n in (payload.get("names") or []) if n and n.strip()]
    for n in names:
        db.add(BidTask(project_id=project_id, name=n,
                       assignee=payload.get("assignee") or "",
                       deadline=payload.get("deadline") or "",
                       status="未开始"))
    db.commit()
    _recalc_completion(p)
    db.commit()
    return {"ok": True, "created": len(names)}
