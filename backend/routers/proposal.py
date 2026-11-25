"""TP-01 — 技术方案章节编辑与 AI 草稿生成。

复用既有 AI 执行/审批/HumanGate：生成只产出 review（WAITING_HUMAN），
正文写入正式表必须经 `/api/ai/reviews/{id}/apply` 且目标由服务端盖章。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import Project, SchemeModule, ScoreItem
from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant
from identity_bridge import resolve_principal
from ai.service import get_service, AIServiceError
from routers.ai import (REWRITE_SYSTEM, REWRITE_TEMPLATE, _production_execution,
                        _persist_generated_review, _fail_production_execution,
                        load_config, chat_json)

router = APIRouter(prefix="/api/proposal", tags=["proposal"])


def _module(db: Session, tenant_id: int, module_id: int) -> SchemeModule:
    row = db.query(SchemeModule).filter(
        SchemeModule.id == module_id, SchemeModule.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    return row


@router.get("/projects/{project_id}/modules")
def list_modules(project_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    p = db.query(Project).filter(Project.id == project_id,
                                 Project.tenant_id == tenant_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    rows = (db.query(SchemeModule)
            .filter(SchemeModule.tenant_id == tenant_id,
                    SchemeModule.project_id == project_id)
            .order_by(SchemeModule.id).all())
    return {"project_id": p.id, "modules": [
        {"id": r.id, "name": r.name, "category": r.category,
         "progress": r.progress, "version": int(r.version or 0),
         "content": r.content, "updated_at": r.updated_at}
        for r in rows]}


@router.put("/modules/{module_id}")
def save_content(module_id: int, payload: dict = Body(...),
                 tenant_id: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """人工编辑保存：显式版本校验，冲突返回 409，绝不静默覆盖。"""
    row = _module(db, tenant_id, module_id)
    expected = payload.get("expected_version")
    content = payload.get("content")
    if not isinstance(content, str):
        raise HTTPException(status_code=400, detail="content 必填")
    current = int(row.version or 0)
    if expected is not None and int(expected) != current:
        raise HTTPException(status_code=409, detail={
            "code": "VERSION_CONFLICT", "expected": expected, "actual": current})
    row.content = content
    row.version = current + 1
    row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    db.commit()
    return {"module_id": row.id, "version": row.version}


@router.post("/modules/{module_id}/generate")
def generate_draft(module_id: int, payload: dict = Body(default={}),
                   tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """生成 AI 草稿：只创建 review；`_target` 由服务端盖章。"""
    row = _module(db, tenant_id, module_id)
    p = db.query(Project).filter(Project.id == row.project_id,
                                 Project.tenant_id == tenant_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="章节所属项目不存在")

    category = row.category or "技术"
    scores = (db.query(ScoreItem)
              .filter(ScoreItem.tenant_id == tenant_id,
                      ScoreItem.project_id == row.project_id,
                      ScoreItem.category == category)
              .all())
    score_text = "\n".join(
        f"- {s.name}（{s.max_score} 分）：{s.requirement or ''}" for s in scores
    ) or "（该项目暂无该类别评分点）"
    prompt = REWRITE_TEMPLATE.format(
        name=p.name, tenderer=p.tenderer or "—",
        budget=f"{p.budget} 万元" if p.budget else "—",
        description=p.description or "—", scale=p.scale or "—",
        module=row.name, category=category, scores=score_text,
    )

    cfg = load_config()
    service = get_service()
    if not service.is_available("module_rewrite") and not (
        cfg.get("enabled") and (cfg.get("api_key") or "").strip()
        and (cfg.get("base_url") or "").strip()
    ):
        raise HTTPException(status_code=503, detail="AI_PROVIDER_UNAVAILABLE")

    persistence, gate = _production_execution(db, "module_rewrite", cfg)
    execution_id = persistence._session.info["request_id"]
    metadata = {}
    try:
        raw = service.generate_with_fallback(
            "module_rewrite", system_prompt=REWRITE_SYSTEM, user_prompt=prompt,
            max_tokens=3000, legacy_chat_json=chat_json,
            request_id=execution_id, execution_metadata=metadata)
        if not isinstance(raw, dict) or not raw.get("content"):
            raise AIServiceError("model response is missing required content")
        data = {
            "_target": {"type": "scheme_module", "id": row.id,
                        "project_id": row.project_id,
                        "version": int(row.version or 0)},
            "result": {
                "title": str(raw.get("title") or row.name),
                "content": str(raw.get("content") or ""),
                "outline": [str(x) for x in (raw.get("outline") or [])],
                "key_points": [str(x) for x in (raw.get("key_points") or [])],
                "materials_needed": [str(x) for x in (raw.get("materials_needed") or [])],
            },
        }
    except HTTPException:
        raise  # 认证/授权/校验类 4xx 原样上抛，不得被改写成 502
    except Exception:  # 含 LLMError：统一转 502，不在此导入 llm 模块
        _fail_production_execution(persistence, execution_id,
                                   execution_metadata=metadata)
        raise HTTPException(status_code=502, detail="AI_EXECUTION_FAILED") from exc

    review = _persist_generated_review(persistence, gate, execution_id,
                                       "module_rewrite", data, metadata)
    return {"execution_id": execution_id, "review_state": review.state.value,
            "target": {"module_id": row.id, "version": int(row.version or 0)},
            "draft": data}
