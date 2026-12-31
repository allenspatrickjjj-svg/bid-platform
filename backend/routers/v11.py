"""V1.1 bid execution foundation: artifacts, decisions, evidence and snapshots.

Phase 40 横切治理收口（本文件）：
- **身份服务端派生**：``created_by`` / ``decided_by`` / ``submitted_by`` /
  ``recorded_by`` 一律由会话身份派生；请求体中的同名字段被**忽略**（不再必填），
  杜绝「谁都能以他人名义决策/提交/登记结果」。
- **权限断言**：决策 ``bid.decision``、提交 ``bid.submit``、结果 ``bid.result``，
  必须已绑定 Identity Bridge 主体且持有对应权限（fail closed → 403）。
- **全量留痕**：五个写端点全部 ``record_audit``（decision/submit/result 属关键动作）。
- 租户解析沿用 ``resolve_tenant_for_user``（请求体 tenant_id 仅作选择项）。
"""
import hashlib
import json

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from auth import require_password_current
from canonical_project import require_biz_project
from database import get_db, serialize
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
from safe_errors import internal_error
from models import (
    BidDecision, BidDocumentArtifact, ProductQuoteSnapshot, SubmissionEvidence,
    SubmissionSnapshot, User,
)
import rbac as rbac_service

router = APIRouter(prefix="/api/v11", tags=["v1.1-bid-execution"])


def _tenant(db, user, requested):
    """把「客户端提交的 tenant_id」校验为「会话用户确实所属的租户」(fail closed)。"""
    return resolve_tenant_for_user(db, user.id, requested)


def _project(db, tenant_id, project_id):
    # canonical 权威收敛（§7）：以 BizProject / biz_projects 为唯一项目权威。
    return require_biz_project(db, tenant_id, project_id)


def _operator(db: Session, user) -> str:
    """服务端身份（外侧）：优先 username，缺失回退 user:<id>。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _require_perm(db: Session, tenant_id: int, user, permission: str):
    """身份桥 + RBAC 断言（fail closed）：无主体或无权限 → 403。"""
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")
    return principal


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           project_id: int, entity_type: str, entity_id: int | None,
           detail: str = "", commit: bool = True):
    """写审计。

    ``commit=False``（REPAIR-47A-26）：审计行只加入当前事务，由端点与业务写入在
    同一次 ``db.commit()`` 里提交。审计失败时业务一并回滚、接口返回 500 是真失败
    （重试安全）；不再留下「业务已落库、审计缺失」的孤儿行导致重试重复写入。
    ``commit=True`` 为既有缺省行为（供无显式提交点的调用方使用）。
    """
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        project_id=project_id,
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail, commit=commit)


@router.get("/projects/{project_id}/artifacts")
def list_artifacts(project_id: int, tenant_id: int = Query(default=None),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid = _tenant(db, user, tenant_id)
    _project(db, tid, project_id)
    return [serialize(x) for x in db.query(BidDocumentArtifact)
            .filter_by(project_id=project_id, tenant_id=tid)
            .order_by(BidDocumentArtifact.id).all()]


@router.post("/projects/{project_id}/artifacts")
def create_artifact(project_id: int, payload: dict = Body(...),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.submit")
    if not payload.get("title") or not payload.get("kind"):
        raise HTTPException(400, "title/kind 必填")
    x = BidDocumentArtifact(
        tenant_id=tid, project_id=project_id,
        solution_id=payload.get("solution_id"), kind=payload["kind"],
        title=payload["title"], content_ref=payload.get("content_ref"),
        source_ref=payload.get("source_ref"),
        created_by=_operator(db, user),   # 服务端身份（忽略请求体）
    )
    db.add(x)
    # REPAIR-47A-26（D5）：只 flush 取 id，审计以 commit=False 加入同一 Session，
    # 末尾唯一一次 db.commit() 把业务行与审计一起兑现（审计失败 → 业务回滚）。
    db.flush()
    _audit(db, tid, action="create", principal=principal, project_id=project_id,
           entity_type="bid_document_artifact", entity_id=x.id,
           detail=f"kind={x.kind}", commit=False)
    db.commit()
    db.refresh(x)
    return serialize(x)


@router.post("/projects/{project_id}/decision/suggestion")
def decision_suggestion(project_id: int, payload: dict = Body(default=None),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    """D-03：生成一条 **AI 投标与否建议**（建议 ≠ 决策）。

    约束：① 建议必带来源（capability / job / 时间 / 依据字段）；
    ③ 本端点**不写 BidDecision、不派发、不写 Final**——决策只能由
    ``POST /projects/{id}/decision`` 产生。
    """
    opts = payload if isinstance(payload, dict) else {}
    tid = _tenant(db, user, opts.get("tenant_id"))
    project = _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.decision")

    from decision_advisor import AdvisorError, generate_suggestion
    try:
        out = generate_suggestion(db, tid, project, user)
    except AdvisorError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    _audit(db, tid, action="ai_suggestion", principal=principal,
           project_id=project_id, entity_type="ai_job", entity_id=out["job_id"],
           detail=f"capability={out['source']['capability']} "
                  f"suggestion={out.get('suggestion')} "
                  f"parse={out.get('parse_state')}")
    return out


@router.post("/projects/{project_id}/decision")
def decide(project_id: int, payload: dict = Body(...),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.decision")
    if payload.get("decision") not in ("bid", "no_bid") or not payload.get("reason"):
        raise HTTPException(400, "decision/reason 必填")
    prev = (db.query(BidDecision)
            .filter_by(project_id=project_id, tenant_id=tid)
            .order_by(BidDecision.id.desc()).first())
    x = BidDecision(
        tenant_id=tid, project_id=project_id,
        decision=payload["decision"], reason=payload["reason"],
        decided_by=_operator(db, user),   # 服务端身份（忽略请求体）
        supersedes_id=prev.id if prev else None,
    )
    # D-03 约束②：人工结论与 AI 建议不一致 → 记 veto_ai_suggestion（可追溯分歧）
    # REPAIR-47A-26（D5）：建议校验先于写入（非法 suggestion → 404 且不落决策），
    # 业务行 flush 取 id 后，veto（条件）与 decide 两条审计均以 commit=False 加入
    # 同一事务，末尾单次 db.commit() 一起提交。
    suggestion_id = payload.get("ai_suggestion_id")
    suggestion = None
    veto = False
    if suggestion_id is not None:
        from decision_advisor import AdvisorError, is_veto, load_suggestion
        try:
            suggestion = load_suggestion(db, tid, int(suggestion_id))
        except (AdvisorError, TypeError, ValueError) as exc:
            raise HTTPException(404, str(exc)) from exc
        veto = is_veto(x.decision, suggestion)
    agreed = None if suggestion_id is None else (not veto)

    db.add(x)
    db.flush()
    if suggestion_id is not None and veto:
        _audit(db, tid, action="veto_ai_suggestion", principal=principal,
               project_id=project_id, entity_type="bid_decision",
               entity_id=x.id,
               detail=f"ai={suggestion.get('suggestion')} "
                      f"human={x.decision} suggestion_job={suggestion_id}",
               commit=False)

    detail = f"decision={x.decision} by={x.decided_by}"
    if suggestion_id is not None:
        detail += f" ai_suggestion={suggestion_id} agreed={agreed}"
    _audit(db, tid, action="decide", principal=principal, project_id=project_id,
           entity_type="bid_decision", entity_id=x.id, detail=detail,
           commit=False)
    db.commit()
    db.refresh(x)
    out = serialize(x)
    if suggestion_id is not None:
        out["ai_suggestion_id"] = int(suggestion_id)
        out["ai_agreed"] = agreed
    return out


@router.get("/projects/{project_id}/decision")
def current_decision(project_id: int, tenant_id: int = Query(default=None),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid = _tenant(db, user, tenant_id)
    _project(db, tid, project_id)
    x = (db.query(BidDecision)
         .filter_by(project_id=project_id, tenant_id=tid)
         .order_by(BidDecision.id.desc()).first())
    return serialize(x) if x else None


@router.get("/decision-veto-report")
def decision_veto_report(tenant_id: int = Query(default=None),
                         project_id: int | None = Query(default=None),
                         user=Depends(require_password_current),
                         db: Session = Depends(get_db)):
    """D-03（Phase 54）：AI 建议 vs 人工决策的**分歧率报表**（只读）。

    纯审计聚合（``ai_suggestion`` / ``decide(ai_suggestion=)`` /
    ``veto_ai_suggestion``），不产生任何状态。要求 ``bid.decision`` 主体；
    指定 project_id 时校验项目归属（跨租户 → 404）。
    """
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    from observability import ai_decision_veto_report
    tid = _tenant(db, user, tenant_id)
    _require_perm(db, tid, user, "bid.decision")
    if project_id is not None:
        _project(db, tid, project_id)
    return ai_decision_veto_report(db, tid, project_id=project_id)


@router.post("/projects/{project_id}/submit")
def submit(project_id: int, payload: dict = Body(...),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.submit")
    if not db.query(BidDecision).filter_by(
            project_id=project_id, tenant_id=tid, decision="bid").first():
        raise HTTPException(400, "正式提交前必须存在 bid 决策")
    artifact_ids = payload.get("artifact_ids") or []
    artifacts = db.query(BidDocumentArtifact).filter(
        BidDocumentArtifact.id.in_(artifact_ids),
        BidDocumentArtifact.project_id == project_id,
        BidDocumentArtifact.tenant_id == tid).all() if artifact_ids else []
    if len(artifacts) != len(set(artifact_ids)):
        raise HTTPException(400, "artifact_ids 必须属于当前项目")
    quote_ids = payload.get("product_snapshot_ids") or []
    quotes = db.query(ProductQuoteSnapshot).filter(
        ProductQuoteSnapshot.id.in_(quote_ids),
        ProductQuoteSnapshot.project_id == project_id,
        ProductQuoteSnapshot.tenant_id == tid).all() if quote_ids else []
    if len(quotes) != len(set(quote_ids)):
        raise HTTPException(400, "product_snapshot_ids 必须属于当前项目")
    products = [serialize(q) for q in quotes] if quote_ids else (payload.get("products") or [])
    body = {
        "artifacts": [serialize(a) for a in artifacts],
        "solution_id": payload.get("solution_id"),
        "products": products,
        "bid_amount": payload.get("bid_amount"),
    }
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    n = db.query(SubmissionSnapshot).filter_by(
        project_id=project_id, tenant_id=tid).count() + 1
    x = SubmissionSnapshot(
        tenant_id=tid, project_id=project_id,
        solution_id=payload.get("solution_id"), snapshot_no=n,
        payload_json=raw, digest=hashlib.sha256(raw.encode()).hexdigest(),
        submitted_by=_operator(db, user),   # 服务端身份（忽略请求体）
    )
    db.add(x)
    db.flush()
    _audit(db, tid, action="submit", principal=principal, project_id=project_id,
           entity_type="submission_snapshot", entity_id=x.id,
           detail=f"snapshot_no={x.snapshot_no} digest={x.digest[:12]}",
           commit=False)
    db.commit()
    db.refresh(x)
    return serialize(x)


@router.get("/projects/{project_id}/snapshots")
def snapshots(project_id: int, tenant_id: int = Query(default=None),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid = _tenant(db, user, tenant_id)
    _project(db, tid, project_id)
    return [serialize(x) for x in db.query(SubmissionSnapshot)
            .filter_by(project_id=project_id, tenant_id=tid)
            .order_by(SubmissionSnapshot.snapshot_no).all()]


@router.post("/projects/{project_id}/result")
def result(project_id: int, payload: dict = Body(...),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.result")
    if payload.get("result") not in ("won", "lost"):
        raise HTTPException(400, "result 必填且必须为 won/lost")
    x = SubmissionEvidence(
        tenant_id=tid, project_id=project_id,
        snapshot_id=payload.get("snapshot_id"), evidence_type="result",
        result=payload["result"], rank=payload.get("rank"),
        bid_amount=payload.get("bid_amount"),
        award_amount=payload.get("award_amount"),
        procuring_unit=payload.get("procuring_unit"),
        agency_unit=payload.get("agency_unit"),
        reference=payload.get("reference"),
        recorded_by=_operator(db, user),   # 服务端身份（忽略请求体）
    )
    db.add(x)
    db.flush()
    _audit(db, tid, action="result", principal=principal, project_id=project_id,
           entity_type="submission_evidence", entity_id=x.id,
           detail=f"result={x.result} by={x.recorded_by}", commit=False)
    db.commit()
    db.refresh(x)
    return serialize(x)


@router.get("/projects/{project_id}/results")
def results(project_id: int, tenant_id: int = Query(default=None),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid = _tenant(db, user, tenant_id)
    _project(db, tid, project_id)
    return [serialize(x) for x in db.query(SubmissionEvidence)
            .filter_by(project_id=project_id, tenant_id=tid)
            .order_by(SubmissionEvidence.id).all()]


@router.post("/projects/{project_id}/quote-snapshots")
def create_quote_snapshot(project_id: int, payload: dict = Body(...),
                          user=Depends(require_password_current),
                          db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id"))
    _project(db, tid, project_id)
    principal = _require_perm(db, tid, user, "bid.submit")
    if not payload.get("product_name"):
        raise HTTPException(400, "product_name 必填")
    x = ProductQuoteSnapshot(
        tenant_id=tid, project_id=project_id,
        product_id=payload.get("product_id"),
        product_name=payload["product_name"], brand=payload.get("brand"),
        model=payload.get("model"), manufacturer=payload.get("manufacturer"),
        cost=payload.get("cost"), quote=payload.get("quote"),
        specs_json=json.dumps(payload.get("specs") or {}, ensure_ascii=False,
                              sort_keys=True))
    db.add(x)
    db.flush()
    _audit(db, tid, action="create", principal=principal, project_id=project_id,
           entity_type="product_quote_snapshot", entity_id=x.id,
           detail=f"product={x.product_name}", commit=False)
    db.commit()
    db.refresh(x)
    return serialize(x)


@router.get("/projects/{project_id}/quote-snapshots")
def list_quote_snapshots(project_id: int, tenant_id: int = Query(default=None),
                         user=Depends(require_password_current),
                         db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid = _tenant(db, user, tenant_id)
    _project(db, tid, project_id)
    return [serialize(x) for x in db.query(ProductQuoteSnapshot)
            .filter_by(project_id=project_id, tenant_id=tid)
            .order_by(ProductQuoteSnapshot.id).all()]


# ----------------------------------------------------------------------
# Phase 55 — 招标文件解析结果「一键分发自动填充」
# ----------------------------------------------------------------------

@router.post("/doc-autofill")
def doc_autofill(payload: dict = Body(...),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """把一次招标文件解析的结构化结果，按人工勾选区段分发到 canonical 表单。

    请求体：
    - ``sections``：必填，区段子集 basic/score/abolishments/tasks/inquiries/letters/milestones（人工确认）；
    - ``document_id`` 或 ``parsed``：解析来源（已持久化的 BidDocument 或直接传结果）；
    - ``project_id`` / ``tender_id``：可选，写入既有目标；缺省时按解析名称新建/复用；
    - ``allow_simulated``：必须显式为 true 才允许 simulated 示例落库（默认拒绝，409）；
    - ``replan_milestones``：里程碑是否重排（默认不覆盖人工调整）。

    按域 RBAC 预检（任一勾选区段缺权 → 403，整体 fail-closed，不部分越权）；
    跨租户项目/招标 → 404；关键动作全量审计。
    """
    import doc_autofill as autofill

    tid = _tenant(db, user, payload.get("tenant_id"))
    sections = payload.get("sections")
    try:
        chosen = autofill._coerce_sections(sections)
    except autofill.DocAutofillError as exc:
        raise HTTPException(400, str(exc)) from exc

    # 按域权限预检：任一勾选区段缺权即整体拒绝（不发生部分写入）
    principal = None
    for section in chosen:
        principal = _require_perm(
            db, tid, user, autofill.SECTION_PERMISSIONS[section])

    target_project = payload.get("project_id")
    if target_project is not None:
        try:
            int(target_project)
        except (TypeError, ValueError):
            raise HTTPException(400, "project_id 非法") from None
        _project(db, tid, int(target_project))   # 跨租户 → 404
    target_tender = payload.get("tender_id")
    if target_tender is not None:
        from tender import get_tender as _get_tender
        from tender import TenderNotFoundError as _TenderNotFound
        try:
            t = _get_tender(db, int(target_tender))
        except (TypeError, ValueError):
            raise HTTPException(400, "tender_id 非法") from None
        except _TenderNotFound as exc:  # 不存在 → 404（原有语义）
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            # REPAIR-47A-18：原为 `except Exception -> 404 str(exc)`，把数据库/
            # 编程缺陷也报成"不存在"，并回显内部原文。未知异常改脱敏 500。
            raise internal_error(exc, event="v11.doc_autofill.tender") from exc
        if t.tenant_id != tid:
            raise HTTPException(404, "招标不存在")

    parsed_arg = payload.get("parsed")
    if parsed_arg is not None and not isinstance(parsed_arg, dict):
        raise HTTPException(400, "parsed 必须是解析结果对象")

    document_id = payload.get("document_id")
    if document_id is not None:
        try:
            document_id = int(document_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "document_id 非法") from None

    try:
        out = autofill.distribute(
            db, tid, actor=_operator(db, user), sections=chosen,
            document_id=document_id,
            parsed=parsed_arg,
            project_id=(int(target_project) if target_project is not None else None),
            tender_id=(int(target_tender) if target_tender is not None else None),
            score_card_name=payload.get("score_card_name") or "",
            allow_simulated=bool(payload.get("allow_simulated")),
            replan_milestones=bool(payload.get("replan_milestones")))
    except autofill.SimulatedParseError as exc:
        # 顶层 error_code + 字符串 detail：契合前端 request() 的错误面（V1.0-42），
        # 前端可据 err.errorCode 弹出「确认使用模拟样例」二次确认，而非裸 409。
        return JSONResponse(status_code=409, content={
            "error_code": "SIMULATED_PARSE_REQUIRES_CONFIRM",
            "detail": str(exc)})
    except autofill.DocAutofillError as exc:
        raise HTTPException(400, str(exc)) from exc

    _audit(db, tid, action="doc_autofill", principal=principal,
           project_id=out.get("project_id"),
           entity_type="doc_autofill", entity_id=out.get("tender_id"),
           detail=(f"engine={out['engine']} sections={','.join(chosen)} "
                   f"errors={len(out.get('errors', []))} "
                   f"simulated_allowed={bool(payload.get('allow_simulated'))}"))
    return out
