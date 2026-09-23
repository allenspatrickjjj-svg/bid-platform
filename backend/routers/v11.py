"""V1.1 bid execution foundation: artifacts, decisions, evidence and snapshots."""
import hashlib, json
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project, BidDocumentArtifact, BidDecision, SubmissionSnapshot, SubmissionEvidence, ProductQuoteSnapshot
from auth import require_password_current
from legacy_tenant_http import resolve_tenant_for_user

router = APIRouter(prefix="/api/v11", tags=["v1.1-bid-execution"])

def _tenant(db, user, requested):
    """把「客户端提交的 tenant_id」校验为「会话用户确实所属的租户」(fail closed)。

    Phase 29 安全加固：tenant_id 一律由服务端会话 + 成员关系推导，
    请求体/查询参数的 tenant_id 仅作「选择项」，绝不作为「身份证明」。
    """
    return resolve_tenant_for_user(db, user.id, requested)

def _project(db, tenant_id, project_id):
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p: raise HTTPException(404, "项目不存在或无权访问")
    owner = getattr(p, "tenant_id", None)
    if owner is not None and owner != tenant_id: raise HTTPException(404, "项目不存在或无权访问")
    return p

@router.get("/projects/{project_id}/artifacts")
def list_artifacts(project_id: int, tenant_id: int = Query(default=None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, tenant_id); _project(db, tid, project_id)
    return [serialize(x) for x in db.query(BidDocumentArtifact).filter_by(project_id=project_id, tenant_id=tid).order_by(BidDocumentArtifact.id).all()]

@router.post("/projects/{project_id}/artifacts")
def create_artifact(project_id: int, payload: dict = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id")); _project(db, tid, project_id)
    if not payload.get("title") or not payload.get("kind") or not payload.get("created_by"): raise HTTPException(400, "title/kind/created_by 必填")
    x = BidDocumentArtifact(tenant_id=tid, project_id=project_id, solution_id=payload.get("solution_id"), kind=payload["kind"], title=payload["title"], content_ref=payload.get("content_ref"), source_ref=payload.get("source_ref"), created_by=payload["created_by"])
    db.add(x); db.commit(); db.refresh(x); return serialize(x)

@router.post("/projects/{project_id}/decision")
def decide(project_id: int, payload: dict = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id")); _project(db, tid, project_id)
    if payload.get("decision") not in ("bid", "no_bid") or not payload.get("reason") or not payload.get("decided_by"): raise HTTPException(400, "decision/reason/decided_by 必填")
    prev = db.query(BidDecision).filter_by(project_id=project_id, tenant_id=tid).order_by(BidDecision.id.desc()).first()
    x = BidDecision(tenant_id=tid, project_id=project_id, decision=payload["decision"], reason=payload["reason"], decided_by=payload["decided_by"], supersedes_id=prev.id if prev else None)
    db.add(x); db.commit(); db.refresh(x); return serialize(x)

@router.get("/projects/{project_id}/decision")
def current_decision(project_id: int, tenant_id: int = Query(default=None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, tenant_id); _project(db, tid, project_id); x = db.query(BidDecision).filter_by(project_id=project_id, tenant_id=tid).order_by(BidDecision.id.desc()).first(); return serialize(x) if x else None

@router.post("/projects/{project_id}/submit")
def submit(project_id: int, payload: dict = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id")); _project(db, tid, project_id)
    if not db.query(BidDecision).filter_by(project_id=project_id, tenant_id=tid, decision="bid").first(): raise HTTPException(400, "正式提交前必须存在 bid 决策")
    if not payload.get("submitted_by"): raise HTTPException(400, "submitted_by 必填")
    artifact_ids = payload.get("artifact_ids") or []
    artifacts = db.query(BidDocumentArtifact).filter(BidDocumentArtifact.id.in_(artifact_ids), BidDocumentArtifact.project_id == project_id, BidDocumentArtifact.tenant_id == tid).all() if artifact_ids else []
    if len(artifacts) != len(set(artifact_ids)): raise HTTPException(400, "artifact_ids 必须属于当前项目")
    quote_ids = payload.get("product_snapshot_ids") or []
    quotes = db.query(ProductQuoteSnapshot).filter(ProductQuoteSnapshot.id.in_(quote_ids), ProductQuoteSnapshot.project_id == project_id, ProductQuoteSnapshot.tenant_id == tid).all() if quote_ids else []
    if len(quotes) != len(set(quote_ids)): raise HTTPException(400, "product_snapshot_ids 必须属于当前项目")
    products = [serialize(q) for q in quotes] if quote_ids else (payload.get("products") or [])
    body = {"artifacts": [serialize(a) for a in artifacts], "solution_id": payload.get("solution_id"), "products": products, "bid_amount": payload.get("bid_amount")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")); n = db.query(SubmissionSnapshot).filter_by(project_id=project_id, tenant_id=tid).count() + 1
    x = SubmissionSnapshot(tenant_id=tid, project_id=project_id, solution_id=payload.get("solution_id"), snapshot_no=n, payload_json=raw, digest=hashlib.sha256(raw.encode()).hexdigest(), submitted_by=payload["submitted_by"])
    db.add(x); db.commit(); db.refresh(x); return serialize(x)

@router.get("/projects/{project_id}/snapshots")
def snapshots(project_id: int, tenant_id: int = Query(default=None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, tenant_id); _project(db, tid, project_id); return [serialize(x) for x in db.query(SubmissionSnapshot).filter_by(project_id=project_id, tenant_id=tid).order_by(SubmissionSnapshot.snapshot_no).all()]

@router.post("/projects/{project_id}/result")
def result(project_id: int, payload: dict = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id")); _project(db, tid, project_id)
    if payload.get("result") not in ("won", "lost") or not payload.get("recorded_by"): raise HTTPException(400, "result/recorded_by 必填")
    x = SubmissionEvidence(tenant_id=tid, project_id=project_id, snapshot_id=payload.get("snapshot_id"), evidence_type="result", result=payload["result"], rank=payload.get("rank"), bid_amount=payload.get("bid_amount"), award_amount=payload.get("award_amount"), procuring_unit=payload.get("procuring_unit"), agency_unit=payload.get("agency_unit"), reference=payload.get("reference"), recorded_by=payload["recorded_by"])
    db.add(x); db.commit(); db.refresh(x); return serialize(x)

@router.get("/projects/{project_id}/results")
def results(project_id: int, tenant_id: int = Query(default=None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, tenant_id); _project(db, tid, project_id); return [serialize(x) for x in db.query(SubmissionEvidence).filter_by(project_id=project_id, tenant_id=tid).order_by(SubmissionEvidence.id).all()]

@router.post("/projects/{project_id}/quote-snapshots")
def create_quote_snapshot(project_id: int, payload: dict = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, payload.get("tenant_id")); _project(db, tid, project_id)
    if not payload.get("product_name"): raise HTTPException(400, "product_name 必填")
    x = ProductQuoteSnapshot(tenant_id=tid, project_id=project_id, product_id=payload.get("product_id"), product_name=payload["product_name"], brand=payload.get("brand"), model=payload.get("model"), manufacturer=payload.get("manufacturer"), cost=payload.get("cost"), quote=payload.get("quote"), specs_json=json.dumps(payload.get("specs") or {}, ensure_ascii=False, sort_keys=True))
    db.add(x); db.commit(); db.refresh(x); return serialize(x)

@router.get("/projects/{project_id}/quote-snapshots")
def list_quote_snapshots(project_id: int, tenant_id: int = Query(default=None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(db, user, tenant_id); _project(db, tid, project_id)
    return [serialize(x) for x in db.query(ProductQuoteSnapshot).filter_by(project_id=project_id, tenant_id=tid).order_by(ProductQuoteSnapshot.id).all()]
