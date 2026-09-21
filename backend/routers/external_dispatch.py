import hashlib, json
from datetime import datetime, timedelta
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import AITaskPackage, ExternalDispatch, ExternalExecutionAttempt

router = APIRouter(prefix="/api/external-dispatch", tags=["external-dispatch"])
STATUSES = {"READY", "DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED", "FAILED", "EXPIRED", "CANCELLED"}

# Phase 28 — lease TTL（claim/heartbeat 续约窗口）。WorkBuddy 经 MCP 接入时
# 必须周期性 heartbeat 续约，否则 lease 过期触发 recovery（重新 claim）。
LEASE_TTL_MINUTES = 10

def _attempt(db, tenant_id, attempt_id):
    x = db.query(ExternalExecutionAttempt).filter_by(id=attempt_id, tenant_id=tenant_id).first()
    if not x: raise HTTPException(404, "attempt 不存在或无权访问")
    return x

def _attempt_context(db, attempt):
    dispatch = db.query(ExternalDispatch).filter_by(id=attempt.dispatch_id, tenant_id=attempt.tenant_id).first()
    if not dispatch: raise HTTPException(404, "dispatch 不存在或无权访问")
    package = db.query(AITaskPackage).filter_by(task_id=dispatch.task_id, tenant_id=attempt.tenant_id).first()
    if not package: raise HTTPException(404, "Task Scope 不存在或未授权")
    try: task_input = json.loads(package.input_json or "{}")
    except Exception: task_input = {}
    return dispatch, package, task_input

@router.post("")
def create_dispatch(payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); task_id = payload.get("task_id"); requested_by = payload.get("requested_by")
    pkg = db.query(AITaskPackage).filter_by(task_id=task_id, tenant_id=tenant_id).first()
    if not pkg or not requested_by: raise HTTPException(400, "有效 task_id 和 requested_by 必填")
    d = ExternalDispatch(tenant_id=tenant_id, task_id=task_id, requested_by=requested_by, status="READY"); db.add(d); db.flush()
    # attempt 初始状态 DISPATCHED：表示已发布到外部执行器可领取队列
    # （生命周期：DISPATCHED → CLAIMED → RUNNING → SUBMITTED）。
    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=d.id, attempt_no=1, idempotency_key=payload.get("idempotency_key") or f"dispatch-{d.id}-1", status="DISPATCHED"); db.add(a); db.commit(); db.refresh(a)
    return {"dispatch": serialize(d), "attempt": serialize(a)}

@router.get("")
def list_dispatches(tenant_id: int = 1, db: Session = Depends(get_db)):
    rows = db.query(ExternalDispatch).filter_by(tenant_id=tenant_id).order_by(ExternalDispatch.id.desc()).all()
    out = []
    for dispatch in rows:
        attempts = db.query(ExternalExecutionAttempt).filter_by(tenant_id=tenant_id, dispatch_id=dispatch.id).order_by(ExternalExecutionAttempt.attempt_no).all()
        item = serialize(dispatch); item["attempts"] = [serialize(x) for x in attempts]; out.append(item)
    return out

@router.post("/{dispatch_id}/claim")
def claim(dispatch_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); executor = payload.get("executor")
    a = db.query(ExternalExecutionAttempt).filter_by(dispatch_id=dispatch_id, tenant_id=tenant_id).order_by(ExternalExecutionAttempt.attempt_no.desc()).first()
    if not a or not executor: raise HTTPException(400, "可领取 attempt 或 executor 不存在")
    now = datetime.now()
    lease_active = bool(a.lease_expires_at) and a.lease_expires_at > now.isoformat()
    if a.status == "SUBMITTED":
        raise HTTPException(409, "attempt 已提交，不可重复领取")
    if a.status == "FAILED":
        raise HTTPException(409, "attempt 已失败，请使用 retry 创建新 attempt")
    # 已 CLAIMED/RUNNING 且 lease 未过期 → 拒绝（防止双执行）
    if a.status in ("CLAIMED", "RUNNING") and lease_active:
        raise HTTPException(409, "attempt 正在执行，lease 未过期")
    # 可领取：DISPATCHED/READY，或 lease 已过期的 CLAIMED/RUNNING（recovery 重新认领）
    a.status = "CLAIMED"; a.executor = executor
    a.lease_expires_at = (now + timedelta(minutes=LEASE_TTL_MINUTES)).isoformat()
    a.heartbeat_at = None
    db.commit(); return serialize(a)

@router.post("/attempts/{attempt_id}/heartbeat")
def heartbeat(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    """lease 续约 + 首次心跳将 CLAIMED 推进到 RUNNING（生命周期 RUNNING 态）。"""
    tenant_id = payload.get("tenant_id", 1); a = _attempt(db, tenant_id, attempt_id)
    if not payload.get("executor") or payload.get("executor") != a.executor: raise HTTPException(403, "executor 与 lease 不匹配")
    if a.status not in ("CLAIMED", "RUNNING"): raise HTTPException(409, "attempt 未被合法 claim")
    now = datetime.now()
    if a.lease_expires_at and a.lease_expires_at < now.isoformat(): raise HTTPException(409, "lease 已过期，请重新 claim")
    a.heartbeat_at = now.isoformat()
    if a.status == "CLAIMED": a.status = "RUNNING"
    a.lease_expires_at = (now + timedelta(minutes=LEASE_TTL_MINUTES)).isoformat()
    db.commit(); return serialize(a)

@router.post("/attempts/{attempt_id}/submit")
def submit(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); a = _attempt(db, tenant_id, attempt_id)
    if not payload.get("executor") or payload.get("executor") != a.executor: raise HTTPException(403, "executor 与 lease 不匹配")
    raw = json.dumps(payload.get("result") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")); digest = hashlib.sha256(raw.encode()).hexdigest()
    if a.status == "SUBMITTED":
        if a.submission_digest == digest: return serialize(a)
        raise HTTPException(409, "同一 attempt 重复提交内容冲突")
    if a.status not in ("CLAIMED", "RUNNING") or not a.executor: raise HTTPException(409, "attempt 未被合法 claim")
    _, _, task_input = _attempt_context(db, a)
    job_id = task_input.get("job_id")
    if job_id is not None:
        from job import get_job, transition_job, set_job_result, PENDING, RUNNING, AWAITING_REVIEW
        job = get_job(db, int(job_id))
        if job.tenant_id != tenant_id: raise HTTPException(404, "Job 不存在或无权访问")
        if job.status == PENDING: transition_job(db, job.id, RUNNING)
        if get_job(db, job.id).status == RUNNING: transition_job(db, job.id, AWAITING_REVIEW)
        if get_job(db, job.id).status != AWAITING_REVIEW: raise HTTPException(409, "Job 状态不可接收 external result")
        set_job_result(db, job.id, payload.get("result") or {})
    a.status="SUBMITTED"; a.submission_digest=digest; a.updated_at=datetime.now().isoformat(); db.commit()
    out = serialize(a); out["job_id"] = job_id; out["external_result_is_final"] = False; return out

@router.post("/attempts/{attempt_id}/process")
def process_submitted(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); a = _attempt(db, tenant_id, attempt_id)
    if a.status != "SUBMITTED": raise HTTPException(409, "仅 SUBMITTED attempt 可进入评审")
    _, _, task_input = _attempt_context(db, a); job_id = task_input.get("job_id")
    if not job_id: raise HTTPException(400, "Task Package 未绑定 AIJob")
    import result_pipeline
    try: result = result_pipeline.process_result(db, tenant_id, int(job_id))
    except Exception as exc: raise HTTPException(400, str(exc)) from exc
    result["human_accept_required"] = True
    result["final_created"] = False
    return result

@router.post("/attempts/{attempt_id}/deposit-knowledge")
def deposit_accepted(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); a = _attempt(db, tenant_id, attempt_id)
    if a.status != "SUBMITTED": raise HTTPException(409, "仅已提交结果可沉淀")
    _, _, task_input = _attempt_context(db, a); job_id = task_input.get("job_id")
    from models import ResultReview, Solution, KnowledgeDocument
    accepted = db.query(ResultReview).filter_by(tenant_id=tenant_id, job_id=job_id, decision="accept").order_by(ResultReview.id.desc()).first()
    if not accepted or not accepted.final_version: raise HTTPException(409, "Knowledge Gate: 必须先 Human Accept 并产生 Final")
    solution = db.query(Solution).filter_by(id=accepted.solution_id, tenant_id=tenant_id).first()
    if not solution: raise HTTPException(404, "Final 方案不存在或无权访问")
    existing = db.query(KnowledgeDocument).filter_by(tenant_id=tenant_id, source_type="external_attempt", source_id=a.id).first()
    if existing: return {"deposited": True, "knowledge_document_ids": [existing.id], "idempotent": True}
    import flywheel
    ids = flywheel.build_flywheel().deposit_knowledge(db, tenant_id, solution.tender_id, project_id=task_input.get("project_id"), review_id=payload.get("review_id"), simulation_id=payload.get("simulation_id"), confirmed=True)
    for doc in db.query(KnowledgeDocument).filter(KnowledgeDocument.id.in_(ids)).all():
        doc.source = "external-final-retrospective"; doc.source_type = "external_attempt"; doc.source_id = a.id; doc.content_hash = a.submission_digest
    db.commit()
    return {"deposited": bool(ids), "knowledge_document_ids": ids, "source_attempt_id": a.id, "final_version": accepted.final_version}

@router.post("/attempts/{attempt_id}/retry")
def retry(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    tenant_id = payload.get("tenant_id", 1); old = _attempt(db, tenant_id, attempt_id)
    if old.status not in ("FAILED", "EXPIRED"): raise HTTPException(409, "仅失败或过期 attempt 可重试")
    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=old.dispatch_id, attempt_no=old.attempt_no+1, idempotency_key=payload.get("idempotency_key") or f"retry-{old.dispatch_id}-{old.attempt_no+1}", status="READY"); db.add(a); db.commit(); db.refresh(a); return serialize(a)
