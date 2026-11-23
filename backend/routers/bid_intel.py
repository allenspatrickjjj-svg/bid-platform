"""BID-INTEL-01 — 招标文件解读 API（提取建议 → 人工确认 → 写评分项）。"""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import BidDocument, ScoreItem
from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant
import bid_intel
from routers.biddoc import require_write

router = APIRouter(prefix="/api/bid-intel", tags=["bid-intel"])


def _doc(db: Session, tenant_id: int, doc_id: int) -> BidDocument:
    doc = db.query(BidDocument).filter(
        BidDocument.id == doc_id, BidDocument.tenant_id == tenant_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return doc


def _store(doc: BidDocument, payload: dict) -> None:
    try:
        data = json.loads(doc.parsed_json or "{}")
    except Exception:
        data = {}
    data["_intel"] = payload
    doc.parsed_json = json.dumps(data, ensure_ascii=False)


@router.get("/documents")
def list_documents(project_id: int,
                   tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """当前项目下的招标文件（含解读状态）。"""
    rows = (db.query(BidDocument)
            .filter(BidDocument.tenant_id == tenant_id,
                    BidDocument.project_id == project_id)
            .order_by(BidDocument.id.desc()).all())
    out = []
    for d in rows:
        try:
            intel = (json.loads(d.parsed_json or "{}") or {}).get("_intel") or {}
        except Exception:
            intel = {}
        out.append({"id": d.id, "filename": d.filename, "status": d.status,
                    "uploaded_at": d.uploaded_at,
                    "extracted": intel.get("status") == "extracted",
                    "confirmed": bool(intel.get("confirmed")),
                    "scoring_count": len(intel.get("scoring") or [])})
    return {"documents": out}


@router.post("/documents/{doc_id}/extract")
def extract(doc_id: int,
            tenant_id: int = Depends(require_legacy_tenant),
            user=Depends(require_write),
            db: Session = Depends(get_db)):
    """对已上传文档做结构化提取，结果仅为建议（proposed），不写评分表。"""
    doc = _doc(db, tenant_id, doc_id)
    result = bid_intel.extract(doc.content or "")
    result["document_id"] = doc.id
    result["project_id"] = doc.project_id
    result["confirmed"] = False
    _store(doc, result)
    doc.status = "已解析" if result["stats"]["lines"] else "无可提取文本"
    db.commit()
    return result


@router.get("/documents/{doc_id}")
def get_result(doc_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    doc = _doc(db, tenant_id, doc_id)
    data = json.loads(doc.parsed_json or "{}")
    return {"document_id": doc.id, "project_id": doc.project_id,
            "status": doc.status, "intel": data.get("_intel")}


@router.post("/documents/{doc_id}/confirm")
def confirm(doc_id: int, payload: dict = Body(...),
            tenant_id: int = Depends(require_legacy_tenant),
            user=Depends(require_write),
            db: Session = Depends(get_db)):
    """人工确认评分项后写入 score_items。

    安全约束（BID-INTEL-01 修订）：
    * 客户端**只提交提取项标识**（``item_ids`` / ``items[].id``），
      分值、名称、原文一律由服务端从已保存的提取结果重新读取 ——
      杜绝伪造评分内容与来源。
    * 幂等：同一 ``source_key`` 已确认则跳过，不重复创建。
    * 冲突：同名但分类/分值不同 → 409，要求人工处理，不静默覆盖或丢弃。
    """
    doc = _doc(db, tenant_id, doc_id)
    if not doc.project_id:
        raise HTTPException(status_code=409, detail="文档未关联项目，无法写入评分项")

    data = json.loads(doc.parsed_json or "{}")
    intel = data.get("_intel") or {}
    if intel.get("status") != "extracted":
        raise HTTPException(status_code=409, detail="文档尚无有效提取结果，请先执行解读")
    catalog = {item["id"]: item for item in (intel.get("scoring") or [])}

    raw_ids = payload.get("item_ids")
    if raw_ids is None:
        raw_ids = [i.get("id") for i in (payload.get("items") or []) if isinstance(i, dict)]
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(status_code=400, detail="请至少确认一条评分项")

    unknown = [i for i in raw_ids if i not in catalog]
    if unknown:
        raise HTTPException(status_code=400, detail=f"提取项不存在: {unknown[:3]}")

    confirmed_keys = set(intel.get("confirmed_keys") or [])
    created, skipped, conflicts = [], [], []
    for item_id in dict.fromkeys(raw_ids):
        item = catalog[item_id]
        key = f"{doc.id}:{item['source_key']}"
        if key in confirmed_keys:
            skipped.append({"id": item_id, "reason": "该提取项已确认过"})
            continue
        name = item["name"]; category = item["category"]
        max_score = float(item["max_score"])
        same_name = (db.query(ScoreItem)
                     .filter(ScoreItem.tenant_id == tenant_id,
                             ScoreItem.project_id == doc.project_id,
                             ScoreItem.name == name).all())
        if same_name:
            identical = [r for r in same_name
                         if r.category == category and float(r.max_score or 0) == max_score]
            if identical:
                skipped.append({"id": item_id, "reason": "同名同分类同分值已存在，视为已确认"})
                confirmed_keys.add(key)
                continue
            conflicts.append({"id": item_id, "name": name,
                              "reason": "同名评分项已存在但分类或分值不同，需人工处理"})
            continue
        row = ScoreItem(
            tenant_id=tenant_id, project_id=doc.project_id, category=category,
            name=name, requirement=(item.get("requirement") or item.get("quote") or "")[:1000],
            max_score=max_score, target_score=0, current_score=0,
            strategy=None, version=0,
        )
        db.add(row); db.flush()
        created.append({"id": row.id, "name": name, "source_key": item["source_key"]})
        confirmed_keys.add(key)

    if conflicts and not created:
        db.rollback()
        raise HTTPException(status_code=409, detail={"created": [], "skipped": skipped,
                                                     "conflicts": conflicts})
    if not created and not skipped:
        db.rollback()
        raise HTTPException(status_code=409, detail="没有可写入的评分项")

    intel["confirmed"] = True
    intel["confirmed_by"] = f"user:{user.id}"
    intel["confirmed_keys"] = sorted(confirmed_keys)
    intel["confirmed_names"] = sorted({c["name"] for c in created} | set(intel.get("confirmed_names") or []))
    data["_intel"] = intel
    doc.parsed_json = json.dumps(data, ensure_ascii=False)
    db.commit()
    return {"created": created, "skipped": skipped, "conflicts": conflicts}
