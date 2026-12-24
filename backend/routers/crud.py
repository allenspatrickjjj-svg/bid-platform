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
from canonical_cutover import (is_enabled as cutover_enabled,
                               require_legacy_project_target,
                               require_legacy_write_for_entity)
from database import get_db, serialize
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
import rbac as rbac_service
from models import (
    Project, ScoreItem, Product, ProductSpec, BidTask, Inquiry,
    SchemeModule, CostQuote, BidResult, Tender, User,
)
import analysis_service
import scoring as scoring_service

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

# Phase 40 — 横切治理：legacy 业务写的权限点、服务端身份与审计。
# - product/spec（寻源域）写需 sourcing.write；
# - inquiry（问询函）已由 canonical /api/inquiry-letters 承载 → legacy 写一律 409
#   指引（不双写；legacy 数据保持只读可查）；
# - 其余实体写仍受 require_write 保护，但补齐审计留痕。
_ENTITY_PERMISSION = {"product": "sourcing.write", "spec": "sourcing.write"}
_CANONICAL_WRITE_GONE = {
    "inquiry": ("LEGACY_INQUIRY_WRITE_DISABLED",
                "问询函已收敛至 canonical 域，请改用 /api/inquiry-letters"
                "（AI 起草 → 发函 → 回函 → 关闭）；legacy 记录仅只读。"),
}


def _operator(user) -> str:
    username = getattr(user, "username", None)
    return username or f"user:{getattr(user, 'id', None)}"


def _require_entity_permission(db: Session, tenant_id: int, user,
                               entity: str) -> None:
    permission = _ENTITY_PERMISSION.get(entity)
    if not permission:
        return
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")


def _require_permission(db: Session, tenant_id: int, user,
                        permission: str) -> None:
    """通用权限断言（跨实体场景，如 legacy 结果写需 bid.result）。"""
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")


def _deny_canonical_write(entity: str) -> None:
    gone = _CANONICAL_WRITE_GONE.get(entity)
    if gone:
        code, detail = gone
        raise HTTPException(status_code=409,
                            detail=f"{code}：{detail}")


def _audit_write(db: Session, tenant_id: int, *, action: str, entity: str,
                 entity_id, user, detail: str = "",
                 commit: bool = True) -> None:
    from observability import record_audit
    principal = resolve_principal(db, user.id, tenant_id) if user else None
    record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=f"legacy_{entity}", entity_id=entity_id,
        action=action, detail=f"{detail} by={_operator(user)}",
        commit=commit)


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
    # Phase 40：先做「路由可用性」判断（canonical 已迁走 / 靶不可用 → 409 指引），
    # 再做权限断言（403）——409 只表达「该改走另一端」，不泄露数据、也不该被 403 掩盖。
    _deny_canonical_write(entity)
    # Phase 32：该域已切到 canonical 写权威 → 409 LEGACY_WRITE_DISABLED（可逆）。
    require_legacy_write_for_entity(db, session_tenant, entity)
    # 交付态收敛：集合表外键锁死 projects.id，canonical 项目 id 作父键只会
    # FK IntegrityError → 静默 500；开闸返回 409 + canonical 指引。
    if entity in PARENT_KEY:
        require_legacy_project_target(db, (payload or {}).get("project_id"))
    _require_entity_permission(db, session_tenant, user, entity)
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
    db.flush()
    _sync_project(db, entity, obj)
    _audit_write(db, session_tenant, action="create", entity=entity,
                 entity_id=obj.id, user=user, commit=False)
    db.commit()
    db.refresh(obj)
    return serialize(obj)


@router.patch("/crud/{entity}/{obj_id}")
def update_entity(entity: str, obj_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                  user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    model = _resolve(entity)
    _deny_canonical_write(entity)
    require_legacy_write_for_entity(db, session_tenant, entity)
    # 同 create_entity：改父键指向 canonical 项目同样开闸（409 指引，替代 500）。
    if entity in PARENT_KEY:
        require_legacy_project_target(db, (payload or {}).get("project_id"))
    _require_entity_permission(db, session_tenant, user, entity)
    obj = db.query(model).filter(model.id == obj_id).first()
    if not obj:
        raise HTTPException(status_code=404, detail="记录不存在")
    _apply(model, obj, payload)

    if entity == "project" and "deadline" in (payload or {}):
        obj.days_left = _days_left(obj.deadline)

    db.flush()
    _sync_project(db, entity, obj)
    _audit_write(db, session_tenant, action="update", entity=entity,
                 entity_id=obj.id, user=user,
                 detail=",".join(sorted((payload or {}).keys()))[:120],
                 commit=False)
    db.commit()
    db.refresh(obj)
    return serialize(obj)


@router.delete("/crud/{entity}/{obj_id}")
def delete_entity(entity: str, obj_id: int, db: Session = Depends(get_db), user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    model = _resolve(entity)
    _deny_canonical_write(entity)
    require_legacy_write_for_entity(db, session_tenant, entity)
    obj = db.query(model).filter(model.id == obj_id).first()
    if not obj:
        raise HTTPException(status_code=404, detail="记录不存在")
    _require_entity_permission(db, session_tenant, user, entity)

    project = _get_project(db, entity, obj)
    deleted_id = obj.id
    db.delete(obj)
    db.flush()
    _audit_write(db, session_tenant, action="delete", entity=entity,
                 entity_id=deleted_id, user=user, commit=False)

    if entity != "project" and project:
        db.expire(project)
        _recalc_scores(project)
        _recalc_cost(db, project)
        _recalc_completion(project)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 项目级写入

@router.put("/projects/{project_id}/cost")
def upsert_cost(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                user=Depends(require_write),
                session_tenant: int = Depends(require_legacy_tenant)):
    """手动保存成本报价（覆盖自动汇总值）。

    Phase 34.5 兼容/切换契约（docs/phase-34-pricing-quote-engine-spec.md §16.3）：

    - **写闸**：``quote`` 域已切换（canonical 报价写权威）时，legacy 成本写一律
      返回 **409 LEGACY_WRITE_DISABLED**（``QUOTE_DUAL_WRITE=0``）。
    - **租户守卫**：此前本端点缺少 ``require_legacy_tenant`` 与租户过滤，任意已认证
      写用户可改任意项目成本；现按会话租户过滤，跨租户一律 404。
    - 未切换时保持 legacy 兼容行为（自动汇总后允许人工覆盖）。
    """
    # 单一写切换权威：legacy 成本写引用 quote 域（D4，不设独立 cost 开关）。
    require_legacy_write_for_entity(db, session_tenant, "cost")
    p = (db.query(Project)
         .filter(Project.id == project_id, Project.tenant_id == session_tenant)
         .first())
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在或不属于当前租户")
    _recalc_cost(db, p)
    c = p.cost
    for k in ("estimated_cost", "current_quote", "gross_profit", "gross_margin"):
        if k in payload:
            setattr(c, k, payload[k])
    db.flush()
    _audit_write(db, session_tenant, action="upsert", entity="cost",
                 entity_id=c.id, user=user, commit=False)
    db.commit()
    db.refresh(c)
    return serialize(c)


@router.put("/projects/{project_id}/result")
def upsert_result(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_write),
                  session_tenant: int = Depends(require_legacy_tenant)):
    """录入 / 更新中标结果，并同步项目状态。

    Phase 40：本端点属「结果」关键动作 → 需 bid.result 权限 + 审计留痕。
    正式结果口径以 canonical ``/api/v11/projects/{id}/result`` 为权威；
    本端点仅保留 legacy 兼容（未建桥行不计入单一口径统计，见 result_metrics）。
    """
    require_legacy_write_for_entity(db, session_tenant, "result")
    # §4 遗留结果安全审计：显式归属校验（fail-closed）。
    # 即便 result 域未切到 canonical，写也必须限定在当前会话租户的项目，杜绝跨租户写结果。
    p = db.query(Project).filter(Project.id == project_id, Project.tenant_id == session_tenant).first()
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在或不属于当前租户")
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
    db.flush()
    _audit_write(db, session_tenant, action="upsert", entity="bid_result",
                 entity_id=r.id, user=user,
                 detail=f"result={r.result}", commit=False)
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
def import_products(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                    user=Depends(require_write),
                    session_tenant: int = Depends(require_legacy_tenant)):
    """按标准表格模板导入产品清单（CSV 文本）。"""
    p = (db.query(Project)
         .filter(Project.id == project_id, Project.tenant_id == session_tenant)
         .first())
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

    db.flush()
    db.expire(p)
    _recalc_cost(db, p)
    _audit_write(db, session_tenant, action="import", entity="product",
                 entity_id=project_id, user=user,
                 detail=f"created={created} mode={mode}", commit=False)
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

def _apply_operator(db: Session, user) -> str:
    """服务端身份标签（外侧身份），不取请求体中的任何姓名字段。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


@router.post("/biddoc/apply")
def apply_analysis(payload: dict = Body(...), db: Session = Depends(get_db),
                   user=Depends(require_write),
                   session_tenant: int = Depends(require_legacy_tenant)):
    """把招标文件解析结果一次性写入项目（评分项 + 任务清单）。

    Phase 33.5 兼容/切换契约（docs/phase-33-structured-tender-analysis-spec.md §5）：

    - **未切换（score_card 域 OFF）**：保持 legacy 行为——写 legacy ``score_items``（兼容读）。
    - **已切换（score_card 域 ON）**：
        * 解析 → draft/pending-review 结构化分析（``tender_analysis_versions``），
          **绝不直接 CONFIRMED**（AI_CONFIRMED_FACT=0；actor 服务端派生）；
        * 评分项投影到 canonical ``score_items_v2``（单一写侧，SCORE_DUAL_WRITE=0），
          **不再写 legacy ``score_items``**（LEGACY_SCORE_NEW_WRITES=0）；
        * 任务仍写 legacy ``bid_tasks``（该实体在本 Phase 不参与 score 切换）。
    项目归属校验：project.tenant_id 必须等于会话租户，跨租户一律 404。
    """
    pid = payload.get("project_id")
    p = (db.query(Project)
         .filter(Project.id == pid, Project.tenant_id == session_tenant)
         .first())
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在或不属于当前租户")

    created_scores, created_tasks = 0, 0
    created_canonical_scores = 0
    analysis_version_id = None
    only_new = payload.get("only_new", True)
    score_cutover = cutover_enabled(db, session_tenant, "score_card")

    # ---- 评分项 ----
    score_items = payload.get("score_items") or []
    if score_cutover:
        # 单写侧：投影到 canonical score_items_v2，绝不写 legacy score_items。
        tender_id = payload.get("tender_id")
        if not tender_id:
            # 尽力由 project 反查一个 canonical Tender（同名/最近），否则 400。
            t = (db.query(Tender)
                 .filter(Tender.tenant_id == session_tenant,
                         Tender.title == p.name)
                 .order_by(Tender.id.desc()).first())
            if t is None:
                raise HTTPException(
                    status_code=400,
                    detail="score_card 域已切换：投影 canonical 需要 tender_id（或同名 canonical Tender）")
            tender_id = t.id
        else:
            t = (db.query(Tender)
                 .filter(Tender.id == tender_id, Tender.tenant_id == session_tenant)
                 .first())
            if t is None:
                raise HTTPException(status_code=404, detail="招标不存在或不属于当前租户")
        # 复用/创建一张 canonical 评分卡承载投影（幂等：按 tender 首张 active 卡）。
        card = (db.query(scoring_service.ScoreCard)
                .filter(scoring_service.ScoreCard.tenant_id == session_tenant,
                        scoring_service.ScoreCard.tender_id == tender_id,
                        scoring_service.ScoreCard.status == "active")
                .order_by(scoring_service.ScoreCard.id.asc()).first())
        if card is None:
            card = scoring_service.create_score_card(
                db, session_tenant, tender_id, name=f"{t.title} 评分卡",
                total_score=100.0)
        existing_names = {it.name for it in scoring_service.list_score_items(
            db, session_tenant, card.id)} if only_new else set()
        cat_map = {"技术": "technical", "商务": "business", "价格": "price"}
        for it in score_items:
            name = (it.get("name") or "").strip()
            if not name or name in existing_names:
                continue
            mx = float(it.get("max") or 0)
            scoring_service.add_score_item(
                db, session_tenant, card.id, name=name,
                category=cat_map.get(it.get("category") or "技术", "technical"),
                weight=0.0, max_score=mx, target_score=round(mx * 0.9, 1))
            existing_names.add(name)
            created_canonical_scores += 1

        # 解析 → draft 结构化分析（extraction_source=AI；actor 服务端派生）。
        analysis_items = [{
            "domain": cat_map.get(it.get("category") or "技术", "technical").upper(),
            "requirement": (it.get("requirement") or it.get("name") or "").strip() or "（未命名要求）",
            "mandatory": False,
            "extraction_source": "AI",
        } for it in score_items if (it.get("name") or "").strip()]
        version = analysis_service.create_draft_version(
            db, session_tenant, tender_id,
            created_by=_apply_operator(db, user),
            items=analysis_items,
            source_document_digest=payload.get("source_document_digest"),
            source_document_version=payload.get("source_document_version"),
            initial_status="PENDING_REVIEW")
        analysis_version_id = version.id
    else:
        # legacy 兼容路径（写闸保护：score_card 域 ON 时此处不可达）。
        require_legacy_write_for_entity(db, session_tenant, "score")
        existing_score_names = {s.name for s in p.scores} if only_new else set()
        for it in score_items:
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

    # ---- 任务清单（legacy bid_tasks，本 Phase 不随 score 切换） ----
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

    db.flush()
    db.expire(p)
    if not score_cutover:
        _recalc_scores(p)
    _recalc_completion(p)
    _audit_write(db, session_tenant, action="apply", entity="biddoc",
                 entity_id=pid, user=user,
                 detail=f"scores={created_scores} tasks={created_tasks}",
                 commit=False)
    db.commit()
    return {
        "ok": True,
        "created_scores": created_scores,
        "created_tasks": created_tasks,
        "score_cutover": bool(score_cutover),
        "created_canonical_scores": created_canonical_scores,
        "analysis_version_id": analysis_version_id,
    }


@router.post("/projects/{project_id}/tasks/batch")
def batch_add_tasks(project_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                    user=Depends(require_write),
                    session_tenant: int = Depends(require_legacy_tenant)):
    p = (db.query(Project)
         .filter(Project.id == project_id, Project.tenant_id == session_tenant)
         .first())
    if not p:
        raise HTTPException(status_code=404, detail="项目不存在")
    names = [n.strip() for n in (payload.get("names") or []) if n and n.strip()]
    for n in names:
        db.add(BidTask(project_id=project_id, name=n,
                       assignee=payload.get("assignee") or "",
                       deadline=payload.get("deadline") or "",
                       status="未开始"))
    db.flush()
    db.expire(p)
    _recalc_completion(p)
    _audit_write(db, session_tenant, action="batch_create", entity="task",
                 entity_id=project_id, user=user,
                 detail=f"created={len(names)}", commit=False)
    db.commit()
    return {"ok": True, "created": len(names)}
