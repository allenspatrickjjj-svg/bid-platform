import hashlib, json
from datetime import datetime, timedelta
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import AITaskPackage, ExternalDispatch, ExternalExecutionAttempt

router = APIRouter(prefix="/api/external-dispatch", tags=["external-dispatch"])
STATUSES = {"READY", "DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED", "FAILED", "EXPIRED", "CANCELLED"}

def _attempt(db, tenant_id, attempt_id):
    x = db.query(ExternalExecutionAttempt).filter_by(id=attempt_id, tenant_id=tenant_id).first()
    if not x: raise HTTPException(404, "attempt 不存在或无权访问")
    return x

@router.post("")
def create_dispatch(payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); task_id = payload.get("task_id"); requested_by = payload.get("requested_by")
    pkg = db.query(AITaskPackage).filter_by(task_id=task_id, tenant_id=tenant_id).first()
    if not pkg or not requested_by: raise HTTPException(400, "有效 task_id 和 requested_by 必填")
    d = ExternalDispatch(tenant_id=tenant_id, task_id=task_id, requested_by=requested_by, status="READY"); db.add(d); db.flush()
    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=d.id, attempt_no=1, idempotency_key=payload.get("idempotency_key") or f"dispatch-{d.id}-1", status="READY"); db.add(a); db.commit(); db.refresh(a)
    return {"dispatch": serialize(d), "attempt": serialize(a)}

@router.post("/{dispatch_id}/claim")
def claim(dispatch_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); executor = payload.get("executor")
    a = db.query(ExternalExecutionAttempt).filter_by(dispatch_id=dispatch_id, tenant_id=tenant_id).order_by(ExternalExecutionAttempt.attempt_no.desc()).first()
    if not a or not executor: raise HTTPException(400, "可领取 attempt 或 executor 不存在")
    if a.status not in ("READY", "DISPATCHED") or (a.lease_expires_at and a.lease_expires_at > datetime.now().isoformat()): raise HTTPException(409, "attempt 不可领取")
    a.status="CLAIMED"; a.executor=executor; a.lease_expires_at=(datetime.now()+timedelta(minutes=10)).isoformat(); db.commit(); return serialize(a)

@router.post("/attempts/{attempt_id}/submit")
def submit(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); a = _attempt(db, tenant_id, attempt_id)
    raw = json.dumps(payload.get("result") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")); digest = hashlib.sha256(raw.encode()).hexdigest()
    if a.status == "SUBMITTED":
        if a.submission_digest == digest: return serialize(a)
        raise HTTPException(409, "同一 attempt 重复提交内容冲突")
    if a.status not in ("CLAIMED", "RUNNING") or not a.executor: raise HTTPException(409, "attempt 未被合法 claim")
    a.status="SUBMITTED"; a.submission_digest=digest; a.updated_at=datetime.now().isoformat(); db.commit(); return serialize(a)

@router.post("/attempts/{attempt_id}/retry")
def retry(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); old = _attempt(db, tenant_id, attempt_id)
    if old.status not in ("FAILED", "EXPIRED"): raise HTTPException(409, "仅失败或过期 attempt 可重试")
    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=old.dispatch_id, attempt_no=old.attempt_no+1, idempotency_key=payload.get("idempotency_key") or f"retry-{old.dispatch_id}-{old.attempt_no+1}", status="READY"); db.add(a); db.commit(); db.refresh(a); return serialize(a)
