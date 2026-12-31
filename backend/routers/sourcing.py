"""产品寻源：供应商、候选产品关联、参数偏差汇总（BS-01）。

复用既有 products / product_specs / product_selections，不建第二套产品体系。
供应商为本次最小增量（144013）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import (BizProject, CanonicalEntityLink, CanonicalProduct, Product, ProductSpec,
                    ProductSupplier, Project, SelectionCandidate, Supplier)
from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/sourcing", tags=["sourcing"])

MATCH_STATES = ("满足", "优于", "偏差", "不满足", "未提供", "待确认")


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _project(db: Session, tenant_id: int, project_id: int):
    row = db.query(BizProject).filter(BizProject.id == project_id,
                                      BizProject.tenant_id == tenant_id).first()
    if row is not None:
        return row
    return db.query(Project).filter(Project.id == project_id,
                                    Project.tenant_id == tenant_id).first()


def _link(db: Session, tenant_id: int, canonical_id: int | None = None,
          legacy_id: int | None = None) -> CanonicalEntityLink | None:
    q = db.query(CanonicalEntityLink).filter(
        CanonicalEntityLink.tenant_id == tenant_id,
        CanonicalEntityLink.legacy_type == "project",
        CanonicalEntityLink.canonical_type == "biz_project",
    )
    if canonical_id is not None:
        q = q.filter(CanonicalEntityLink.canonical_id == canonical_id)
    if legacy_id is not None:
        q = q.filter(CanonicalEntityLink.legacy_id == legacy_id)
    if hasattr(CanonicalEntityLink, "voided_at"):
        q = q.filter(CanonicalEntityLink.voided_at.is_(None))
    return q.first()


def _legacy_project_id(db: Session, tenant_id: int, project_id: int) -> tuple[int, int]:
    """把前端传来的项目 id 解析为 (legacy_id, canonical_id)。

    只认**显式映射**：canonical → 映射到 legacy；已是 legacy → 反查 canonical
    （无映射时 canonical_id 返回 0）。绝不按名称或 id 相等猜测。
    """
    # 先看是否已有「以该 id 为 legacy 侧」的映射 —— 两张表 id 空间重叠，
    # 有映射时按 legacy 语义处理，避免把 legacy id 误判成同号的 canonical id。
    legacy_side = _link(db, tenant_id, legacy_id=project_id)
    if legacy_side is not None:
        return project_id, int(legacy_side.canonical_id)

    biz = db.query(BizProject).filter(BizProject.id == project_id,
                                      BizProject.tenant_id == tenant_id).first()
    if biz is not None:
        link = _link(db, tenant_id, canonical_id=biz.id)
        if link is None:
            raise HTTPException(status_code=409, detail={
                "code": "PROJECT_NOT_BRIDGED",
                "message": "该项目尚未建立 canonical↔legacy 映射，无法承载产品",
            })
        return int(link.legacy_id), int(biz.id)

    legacy = db.query(Project).filter(Project.id == project_id,
                                      Project.tenant_id == tenant_id).first()
    if legacy is not None:
        link = _link(db, tenant_id, legacy_id=legacy.id)
        return legacy.id, int(link.canonical_id) if link else 0

    raise HTTPException(status_code=404, detail="项目不存在")


def _product(db: Session, tenant_id: int, product_id: int) -> Product:
    row = db.query(Product).filter(Product.id == product_id,
                                   Product.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="产品不存在")
    return row


# ---------------------------------------------------------------- 供应商

@router.post("/suppliers")
def create_supplier(payload: dict = Body(...),
                    tenant_id: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="供应商名称必填")
    dup = db.query(Supplier).filter(Supplier.tenant_id == tenant_id,
                                    Supplier.name == name).first()
    if dup is not None:
        raise HTTPException(status_code=409, detail="同名供应商已存在")
    row = Supplier(tenant_id=tenant_id, name=name[:120],
                   contact=payload.get("contact"), phone=payload.get("phone"),
                   note=payload.get("note"), status="ACTIVE",
                   created_by=f"user:{user.id}", created_at=_now())
    db.add(row); db.commit()
    return {"id": row.id, "name": row.name, "status": row.status}


@router.get("/suppliers")
def list_suppliers(tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    rows = (db.query(Supplier).filter(Supplier.tenant_id == tenant_id)
            .order_by(Supplier.name).all())
    return {"suppliers": [{"id": r.id, "name": r.name, "contact": r.contact,
                           "phone": r.phone, "status": r.status} for r in rows]}


@router.post("/products/{product_id}/suppliers")
def link_supplier(product_id: int, payload: dict = Body(...),
                  tenant_id: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    product = _product(db, tenant_id, product_id)
    supplier_id = payload.get("supplier_id")
    supplier = db.query(Supplier).filter(Supplier.id == int(supplier_id or 0),
                                         Supplier.tenant_id == tenant_id).first()
    if supplier is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    exists = db.query(ProductSupplier).filter(
        ProductSupplier.product_id == product.id,
        ProductSupplier.supplier_id == supplier.id).first()
    if exists is not None:
        return {"id": exists.id, "idempotent": True}
    row = ProductSupplier(tenant_id=tenant_id, product_id=product.id,
                          supplier_id=supplier.id,
                          unit_price=payload.get("unit_price"),
                          lead_time_days=payload.get("lead_time_days"),
                          source_ref=payload.get("source_ref"), created_at=_now())
    db.add(row); db.commit()
    return {"id": row.id, "idempotent": False}


@router.get("/products/{product_id}/suppliers")
def product_suppliers(product_id: int,
                      tenant_id: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    product = _product(db, tenant_id, product_id)
    rows = (db.query(ProductSupplier, Supplier)
            .join(Supplier, Supplier.id == ProductSupplier.supplier_id)
            .filter(ProductSupplier.product_id == product.id,
                    ProductSupplier.tenant_id == tenant_id).all())
    return {"suppliers": [{"link_id": ps.id, "supplier_id": s.id, "name": s.name,
                           "unit_price": ps.unit_price,
                           "lead_time_days": ps.lead_time_days,
                           "source_ref": ps.source_ref} for ps, s in rows]}


# ---------------------------------------------------------------- 候选与偏差

@router.get("/projects/{project_id}/candidates")
def candidates(project_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    """项目下候选产品 + 参数偏差汇总（数据来自 products / product_specs）。"""
    if _project(db, tenant_id, project_id) is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    products = (db.query(Product)
                .filter(Product.tenant_id == tenant_id,
                        Product.project_id == project_id)
                .order_by(Product.id).all())
    out = []
    for p in products:
        specs = db.query(ProductSpec).filter(
            ProductSpec.product_id == p.id).all()
        counts = {}
        normalized = {}
        for spec in specs:
            key = spec.match_status or "待确认"
            if key not in MATCH_STATES:
                key = "待确认"          # 不认识的取值一律按待确认，不当作满足
            counts[key] = counts.get(key, 0) + 1
            normalized[spec.id] = key
        suppliers = db.query(func.count(ProductSupplier.id)).filter(
            ProductSupplier.product_id == p.id).scalar() or 0
        out.append({
            "id": p.id, "name": p.name, "brand": p.brand, "model": p.model,
            "sourcing_status": p.sourcing_status, "supplier_count": suppliers,
            "spec_count": len(specs), "match_counts": counts,
            "deviations": [{"spec_name": spec.spec_name,
                            "requirement_value": spec.requirement_value,
                            "our_value": spec.our_value,
                            "match_status": normalized[spec.id]} for spec in specs
                           if normalized[spec.id] in ("偏差", "不满足", "未提供", "待确认")],
        })
    return {"project_id": project_id, "candidates": out}


@router.put("/specs/{spec_id}")
def update_spec(spec_id: int, payload: dict = Body(...),
                tenant_id: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    """人工修订参数与结论；match_status 只接受白名单值。"""
    row = db.query(ProductSpec).filter(ProductSpec.id == spec_id,
                                       ProductSpec.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="参数不存在")
    status = payload.get("match_status")
    if status is not None and status not in MATCH_STATES:
        raise HTTPException(status_code=400, detail=f"非法匹配结论：{status}")
    for field in ("requirement_value", "our_value"):
        if payload.get(field) is not None:
            setattr(row, field, str(payload[field])[:500])
    if status is not None:
        row.match_status = status
    db.commit()
    return {"id": row.id, "match_status": row.match_status,
            "our_value": row.our_value}


# ---------------------------------------------------------------- 选型桥接

def _canonical_for(db: Session, tenant_id: int, product: Product,
                   explicit_id: int | None = None) -> CanonicalProduct:
    """legacy Product → canonical_products。

    身份判定顺序：
    1. 调用方显式指定 canonical_product_id（可信映射），仅在租户内校验；
    2. 否则按 (name, brand, model) **完全相等**匹配；
    3. 命中 0 条 → 新建；命中 >1 条 → 409 歧义，绝不"取第一条"静默合并。
    """
    if explicit_id is not None:
        row = db.query(CanonicalProduct).filter(
            CanonicalProduct.id == int(explicit_id),
            CanonicalProduct.tenant_id == tenant_id).first()
        if row is None:
            raise HTTPException(status_code=404, detail="指定的 canonical 产品不存在")
        return row

    rows = (db.query(CanonicalProduct)
            .filter(CanonicalProduct.tenant_id == tenant_id,
                    CanonicalProduct.name == (product.name or ""),
                    CanonicalProduct.brand == (product.brand or None),
                    CanonicalProduct.model == (product.model or None))
            .limit(2).all())
    if len(rows) > 1:
        raise HTTPException(status_code=409, detail={
            "code": "AMBIGUOUS_CANONICAL_PRODUCT",
            "message": "存在多个同名同品牌同型号的 canonical 产品，请显式指定 canonical_product_id",
            "candidates": [r.id for r in rows],
        })
    if rows:
        return rows[0]
    row = CanonicalProduct(
        tenant_id=tenant_id, name=product.name or f"product-{product.id}",
        category=product.category, brand=product.brand, model=product.model,
        manufacturer=product.manufacturer, status="active",
        created_by="system:sourcing", created_at=_now())
    db.add(row); db.flush()
    return row


@router.post("/projects/{project_id}/selection-bridge")
def add_to_selection(project_id: int, payload: dict = Body(...),
                     tenant_id: int = Depends(require_legacy_tenant),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """把寻源产品加入既有 Selection 版本（SelectionCandidate）。

    顺序：项目 → 产品归属 → 版本归属/可写 → 供应商关联（可选）→ canonical → 候选。
    目标版本由调用方显式给出，服务端只校验归属与可写性，不接受「按名字找版本」。
    """
    from routers.bidops import _require_project_permission
    from routers.selection import _audit, _operator
    from selection_service import add_candidate, SelectionError, get_version

    if _project(db, tenant_id, project_id) is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    _require_project_permission(db, user, tenant_id, "selection.write")

    product = _product(db, tenant_id, int(payload.get("product_id") or 0))
    if int(product.project_id or 0) != int(project_id):
        raise HTTPException(status_code=409, detail="产品不属于该项目")

    version_id = payload.get("selection_version_id")
    if version_id is None:
        raise HTTPException(status_code=400, detail="缺少 selection_version_id")
    try:
        version = get_version(db, tenant_id, int(version_id))
    except SelectionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if str(version.status) != "DRAFT":
        raise HTTPException(status_code=409, detail="当前版本不是草稿，不可追加候选")

    supplier_id = payload.get("supplier_id")
    if supplier_id is not None:
        supplier = db.query(Supplier).filter(
            Supplier.id == int(supplier_id),
            Supplier.tenant_id == tenant_id).first()
        if supplier is None:
            raise HTTPException(status_code=404, detail="供应商不存在")
        if str(supplier.status) != "ACTIVE":
            raise HTTPException(status_code=409, detail="供应商已停用")
        linked = db.query(ProductSupplier).filter(
            ProductSupplier.product_id == product.id,
            ProductSupplier.supplier_id == supplier.id).first()
        if linked is None:
            raise HTTPException(status_code=409, detail="该供应商未与此产品关联")

    canonical = _canonical_for(db, tenant_id, product,
                               payload.get("canonical_product_id"))
    dup = db.query(SelectionCandidate).filter(
        SelectionCandidate.tenant_id == tenant_id,
        SelectionCandidate.selection_version_id == version.id,
        SelectionCandidate.canonical_product_id == canonical.id).first()
    if dup is not None:
        # REPAIR-47A-24（D3）：幂等分支无业务写入（canonical 必为既有行——
        # 新建行的 id 不可能已被候选引用），不再提交；变更与审计由下方单次提交兑现。
        return {"candidate_id": dup.id, "idempotent": True,
                "selection_version_id": version.id, "canonical_product_id": canonical.id}

    try:
        cand = add_candidate(db, tenant_id, version.id, canonical.id,
                             created_by=_operator(db, user), source="sourcing")
        _audit(db, tenant_id, action="create", principal=_operator(db, user),
               entity_id=cand.id, entity_type="selection_candidate",
               detail=f"source=sourcing product#{product.id} version#{version.id}")
        db.commit()
    except SelectionError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"candidate_id": cand.id, "idempotent": False,
            "selection_version_id": version.id, "canonical_product_id": canonical.id}


@router.get("/products/{product_id}/deviation")
def product_deviation(product_id: int,
                      tenant_id: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    """技术响应偏差清单（只读）：未知状态一律归入「待确认」，不出具「满足」结论。"""
    product = _product(db, tenant_id, product_id)
    specs = (db.query(ProductSpec)
             .filter(ProductSpec.product_id == product.id)
             .order_by(ProductSpec.id).all())
    rows, counts = [], {}
    for spec in specs:
        status = spec.match_status or "待确认"
        if status not in MATCH_STATES:
            status = "待确认"
        counts[status] = counts.get(status, 0) + 1
        rows.append({
            "spec_id": spec.id, "spec_name": spec.spec_name,
            "spec_type": spec.spec_type,
            "requirement_value": spec.requirement_value,
            "our_value": spec.our_value, "match_status": status,
            "is_deviation": status in ("偏差", "不满足", "未提供", "待确认"),
        })
    return {
        "product": {"id": product.id, "name": product.name, "brand": product.brand,
                    "model": product.model},
        "items": rows, "match_counts": counts,
        "has_blocking": any(r["match_status"] in ("偏差", "不满足") for r in rows),
        "pending": sum(1 for r in rows if r["match_status"] in ("未提供", "待确认")),
    }


@router.post("/projects/{project_id}/products")
def create_candidate_product(project_id: int, payload: dict = Body(...),
                             tenant_id: int = Depends(require_legacy_tenant),
                             user=Depends(require_password_current),
                             db: Session = Depends(get_db)):
    """寻源侧建候选产品（挂 legacy 项目）。

    产品 CRUD 走 legacy manager 角色；寻源岗通常只有 RBAC 权限，故提供
    本端点：只校验项目归属 + sourcing.write，不触碰 legacy 角色体系。
    """
    from routers.bidops import _require_project_permission

    legacy_id, _canonical_id = _legacy_project_id(db, tenant_id, project_id)
    _require_project_permission(db, user, tenant_id, "sourcing.write")
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="产品名称必填")
    row = Product(tenant_id=tenant_id, project_id=legacy_id, name=name[:120],
                  category=payload.get("category"), brand=payload.get("brand"),
                  model=payload.get("model"),
                  manufacturer=payload.get("manufacturer"),
                  sourcing_status="待寻源")
    db.add(row); db.flush()
    spec_rows = []
    for raw in payload.get("specs") or []:
        if not isinstance(raw, dict) or not (raw.get("spec_name") or "").strip():
            continue
        spec = ProductSpec(tenant_id=tenant_id, product_id=row.id,
                           spec_type=raw.get("spec_type") or "技术",
                           spec_name=str(raw["spec_name"])[:120],
                           requirement_value=raw.get("requirement_value"),
                           our_value=raw.get("our_value"),
                           match_status=raw.get("match_status"))
        db.add(spec); spec_rows.append(spec)
    db.commit()
    return {"id": row.id, "name": row.name, "brand": row.brand, "model": row.model,
            "spec_count": len(spec_rows)}
