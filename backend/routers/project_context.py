"""UNIFIED_PROJECT_PLATFORM_01 — 统一项目上下文端点。

设计目标
--------
全平台所有模块围绕同一个 ``project_id`` 协同。此端点提供**唯一可信的项目上下文**：

    GET /api/projects/{project_id}/context

返回：项目元信息 + 各业务域计数 + 模块可达性，供前端顶部项目选择器与工作台使用。

安全边界（与既有规范一致）
--------------------------
- 租户由服务端会话 ``require_legacy_tenant`` 解析，``X-Tenant-ID`` 仅作选择项；
- 项目必须属于该租户，否则 **404**（不泄露存在性）；
- 已绑定身份主体 → 校验 ``project.read``；未绑定 → 仅 legacy admin/manager 回退
  （与 ``rbac.has_review_permission`` / 制品下载 同规则）；
- 只读端点，不写库、不落审计事件（读不产生审计噪音）。

为什么不复用既有端点
--------------------
现有 project 相关端点分散在 canonical / bidops / workbench / quality 各处，
字段与口径不一；本端点只做**聚合读**，不替代任何模块自身的专业接口。
"""
from __future__ import annotations

import json

import rbac as rbac_service
from auth import require_password_current
from sqlalchemy import func
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException, Query

from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from models import (
    AiAuthoringRequest,
    AnalysisItem,
    AuditLog,
    BidArtifact,
    BidAssemblyVersion,
    BidAssembly,
    BidDocument,
    ClaimAudit,
    DeliveryPackage,
    QualitySnapshot,
    WorkbenchTask,
    ScoreCard,
    Solution,
    TenderAnalysis,
    TenderAnalysisVersion,
    Tender,
    WorkbenchTask,
    BizProject,
)

router = APIRouter(prefix="/api/projects", tags=["project-context"])

_LEGACY_READ_ROLES = frozenset({"admin", "manager"})


def _authorize(db: Session, user, tenant_id: int) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is not None:
        if not rbac_service.has_permission(db, tenant_id, principal.id, "project.read"):
            raise HTTPException(403, "缺少 project.read 权限")
        return
    if getattr(user, "role", None) in _LEGACY_READ_ROLES:
        return
    raise HTTPException(403, "缺少 project.read 权限或未绑定身份主体")


def _count(db: Session, model, **filters) -> int:
    q = db.query(func.count()).select_from(model)
    for k, v in filters.items():
        q = q.filter(getattr(model, k) == v)
    return int(q.scalar() or 0)


def _require_project(db: Session, tenant_id: int, project_id: int) -> BizProject:
    """项目必须属于当前租户，否则 404（与"不存在"同形，不泄露存在性）。"""
    row = (db.query(BizProject)
           .filter(BizProject.id == project_id, BizProject.tenant_id == tenant_id)
           .first())
    if row is None:
        raise HTTPException(404, "项目不存在或不属于当前租户")
    return row


@router.get("/{project_id}/context")
def project_context(project_id: int,
                    tenant_id: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    _authorize(db, user, tenant_id)

    row = _require_project(db, tenant_id, project_id)

    # 制品经由 组装版本 → 组装 → 招标(biz_project_id) 归属项目
    artifact_count = int(
        db.query(func.count(BidArtifact.id))
        .join(BidAssemblyVersion, BidAssemblyVersion.id == BidArtifact.assembly_version_id)
        .join(BidAssembly, BidAssembly.id == BidAssemblyVersion.bid_assembly_id)
        .join(Tender, Tender.id == BidAssembly.tender_id)
        .filter(BidArtifact.tenant_id == tenant_id, Tender.biz_project_id == project_id)
        .scalar() or 0
    )

    modules = {
        "tenders": _count(db, Tender, tenant_id=tenant_id, biz_project_id=project_id),
        "bid_documents": _count(db, BidDocument, tenant_id=tenant_id, project_id=project_id),
        "workbench_tasks": _count(db, WorkbenchTask, tenant_id=tenant_id, biz_project_id=project_id),
        "quality_snapshots": _count(db, QualitySnapshot, tenant_id=tenant_id, project_id=project_id),
        "claim_audits": _count(db, ClaimAudit, tenant_id=tenant_id, project_id=project_id),
        "ai_authoring": _count(db, AiAuthoringRequest, tenant_id=tenant_id, project_id=project_id),
        "delivery_packages": _count(db, DeliveryPackage, tenant_id=tenant_id, biz_project_id=project_id),
        "artifacts": artifact_count,
    }

    return {
        "tenant_id": tenant_id,
        "project": {
            "project_id": row.id,
            "project_name": row.name,
            "project_code": row.code,
            "project_status": row.status,
            "project_created_at": row.created_at,
            # 现有模型无 owner 字段：不伪造，返回 None 并标注来源缺失
            "project_owner": None,
            "project_version": None,
        },
        "modules": modules,
        "context": {
            # 前端用它做"当前项目"持久化与跨模块同步；服务端不持有会话级项目状态
            "selected_project_context": {"tenant_id": tenant_id, "project_id": row.id},
            "resolved_from": "server",
        },
    }

@router.get("/{project_id}/score-cards")
def project_score_cards(project_id: int,
                        tenant_id: int = Depends(require_legacy_tenant),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    """项目级评分要求。

    与租户级 ``/api/tenants/{tid}/score-cards`` 的区别：**必须**指定项目，
    并在服务端 JOIN 到 ``tenders.biz_project_id`` 过滤；不存在"未给项目 → 返回全部"的分支。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    rows = (db.query(ScoreCard)
            .join(Tender, Tender.id == ScoreCard.tender_id)
            .filter(ScoreCard.tenant_id == tenant_id,
                    Tender.biz_project_id == project_id)
            .order_by(ScoreCard.id).all())
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "count": len(rows),
        "items": [
            {
                "id": c.id,
                "tender_id": c.tender_id,
                "name": c.name,
                "description": c.description,
                "total_score": c.total_score,
                "status": c.status,
            }
            for c in rows
        ],
    }

@router.get("/{project_id}/audits")
def project_audits(project_id: int,
                   limit: int = Query(default=50, ge=1, le=200),
                   offset: int = Query(default=0, ge=0),
                   action: str | None = Query(default=None),
                   entity_type: str | None = Query(default=None),
                   since: str | None = Query(default=None, description="created_at >= since（字符串比较，格式 YYYY-MM-DD）"),
                   tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """项目级审计记录。

    只返回 ``audit_logs.project_id == project_id`` 且同租户的记录；
    不改变既有写入机制，也不影响租户级审计接口。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    q = (db.query(AuditLog)
         .filter(AuditLog.tenant_id == tenant_id,
                 AuditLog.project_id == project_id))
    if action:
        q = q.filter(AuditLog.action == action)
    if entity_type:
        q = q.filter(AuditLog.entity_type == entity_type)
    if since:
        q = q.filter(AuditLog.created_at >= since)

    total = int(q.count())
    rows = q.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "action": a.action,
                "detail": a.detail,
                "created_at": a.created_at,
            }
            for a in rows
        ],
    }

@router.get("/{project_id}/assemblies")
def project_assemblies(project_id: int,
                       tender_id: int | None = Query(default=None),
                       limit: int = Query(default=50, ge=1, le=200),
                       offset: int = Query(default=0, ge=0),
                       tenant_id: int = Depends(require_legacy_tenant),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    """项目级组装单列表。

    **真实关系**：``bid_assemblies.tender_id`` → ``tenders.biz_project_id``。
    组装单没有 ``task_id``，与任务不是父子关系（任务挂在 ``wb_tasks.score_item_id`` 上）。
    因此本端点按项目（可选再按招标）过滤，不支持按 task_id 过滤——那会伪造关系。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    q = (db.query(BidAssembly)
         .join(Tender, Tender.id == BidAssembly.tender_id)
         .filter(BidAssembly.tenant_id == tenant_id,
                 Tender.biz_project_id == project_id))
    if tender_id is not None:
        q = q.filter(BidAssembly.tender_id == tender_id)

    total = int(q.count())
    rows = q.order_by(BidAssembly.id.desc()).offset(offset).limit(limit).all()
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": a.id,
                "tender_id": a.tender_id,
                "name": a.name,
                "created_by": a.created_by,
                "created_at": a.created_at,
            }
            for a in rows
        ],
    }

@router.get("/{project_id}/artifacts")
def project_artifacts(project_id: int,
                      limit: int = Query(default=50, ge=1, le=200),
                      offset: int = Query(default=0, ge=0),
                      tenant_id: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    """项目级成果制品列表（复用既有归属链路：artifact→版本→组装→招标→项目）。"""
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    q = (db.query(BidArtifact)
         .join(BidAssemblyVersion, BidAssemblyVersion.id == BidArtifact.assembly_version_id)
         .join(BidAssembly, BidAssembly.id == BidAssemblyVersion.bid_assembly_id)
         .join(Tender, Tender.id == BidAssembly.tender_id)
         .filter(BidArtifact.tenant_id == tenant_id,
                 Tender.biz_project_id == project_id))
    total = int(q.count())
    rows = q.order_by(BidArtifact.id.desc()).offset(offset).limit(limit).all()
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "total": total,
        "items": [
            {
                "id": a.id,
                "assembly_version_id": a.assembly_version_id,
                "artifact_type": a.artifact_type,
                "file_name": a.file_name,
                "media_type": a.media_type,
                "size_bytes": a.size_bytes,
                "sha256": a.sha256,
                "created_by": a.created_by,
                "created_at": a.created_at,
                "download_endpoint": f"/api/bid-artifacts/{a.id}/download",
            }
            for a in rows
        ],
    }

@router.get("/{project_id}/tasks/{task_id}/coverage")
def task_coverage(project_id: int, task_id: int,
                  tenant_id: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """任务级覆盖分析聚合。

    数据来源与口径（**不新建规则，全部复用现有九维评价**）：
      - 维度列表与得分取自 ``quality_snapshots.dimensions_json``（由 ``quality_analysis.evaluate`` 产出）；
      - 一个维度 ``score > 0`` 视为已覆盖，``score == 0`` 视为未覆盖（含 kind=内容缺失）；
      - 覆盖率 = Σscore / Σmax（与快照总分同源，不另算一套）；
      - ``has_snapshot = false`` 时返回零值并标注原因，不把"没评过"当成"覆盖 0%"。
    仅两次查询（任务 + 最新快照），无 N+1。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id,
                    WorkbenchTask.biz_project_id == project_id)
            .first())
    if task is None:
        raise HTTPException(404, "任务不存在或不属于当前项目")

    snap = (db.query(QualitySnapshot)
            .filter(QualitySnapshot.tenant_id == tenant_id,
                    QualitySnapshot.project_id == project_id,
                    QualitySnapshot.task_id == task_id)
            .order_by(QualitySnapshot.task_version.desc(), QualitySnapshot.id.desc())
            .first())

    dims = []
    if snap is not None:
        try:
            raw = json.loads(snap.dimensions_json or "[]")
            dims = raw if isinstance(raw, list) else []
        except (ValueError, TypeError):
            dims = []

    covered = [d for d in dims if float(d.get("score") or 0) > 0]
    uncovered = [d for d in dims if float(d.get("score") or 0) <= 0]
    total_score = sum(float(d.get("score") or 0) for d in dims)
    total_max = sum(float(d.get("max") or 0) for d in dims)

    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "task_id": task_id,
        "score_item_id": task.score_item_id,
        "task_status": task.status,
        "pending_review": task.status == "pending_review",
        "has_snapshot": snap is not None,
        "snapshot": None if snap is None else {
            "id": snap.id,
            "task_version": snap.task_version,
            "score": snap.score,
            "grade": snap.grade,
            "rules_version": snap.rules_version,
            "created_at": snap.created_at,
        },
        "dimensions": [
            {
                "name": d.get("name"),
                "score": d.get("score"),
                "max": d.get("max"),
                "kind": d.get("kind") or "",
                "reason": d.get("reason") or "",
                "covered": float(d.get("score") or 0) > 0,
            }
            for d in dims
        ],
        "covered_count": len(covered),
        "uncovered_count": len(uncovered),
        "dimension_total": len(dims),
        "score_rate_pct": round(total_score / total_max * 100, 1) if total_max else None,
        # 注意：这是九维「得分率」，不是「评分条款覆盖率」。条款覆盖率只在
        # "评分要求覆盖" 维度内，且由 evaluate() 的 reason 文本给出，不在此重复计算。
        "coverage_dimension_pct": next(
            (round(float(d.get("score") or 0) / float(d["max"]) * 100, 1)
             for d in dims if d.get("name") == "评分要求覆盖" and float(d.get("max") or 0)), None),
        "source": "quality_snapshots.dimensions_json（quality_analysis.evaluate）",
    }

@router.get("/{project_id}/analysis-items")
def project_analysis_items(project_id: int,
                           domain: str | None = Query(default=None),
                           limit: int = Query(default=100, ge=1, le=500),
                           tenant_id: int = Depends(require_legacy_tenant),
                           user=Depends(require_password_current),
                           db: Session = Depends(get_db)):
    """项目级技术/商务/价格分析条目。

    真实链路：``analysis_items.analysis_version_id → tender_analysis_versions.tender_id
    → tenders.biz_project_id``（**不新增冗余列**，纯 JOIN 过滤）。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    q = (db.query(AnalysisItem)
         .join(TenderAnalysisVersion,
               TenderAnalysisVersion.id == AnalysisItem.analysis_version_id)
         .join(TenderAnalysis, TenderAnalysis.id == TenderAnalysisVersion.tender_analysis_id)
         .join(Tender, Tender.id == TenderAnalysis.tender_id)
         .filter(AnalysisItem.tenant_id == tenant_id,
                 Tender.biz_project_id == project_id))
    if domain:
        q = q.filter(AnalysisItem.domain == domain)
    rows = q.order_by(AnalysisItem.id.desc()).limit(limit).all()
    return {
        "tenant_id": tenant_id, "project_id": project_id, "count": len(rows),
        "items": [{"id": a.id, "domain": a.domain, "requirement": a.requirement,
                   "mandatory": a.mandatory, "risk": a.risk,
                   "response_strategy": a.response_strategy} for a in rows],
    }


@router.get("/{project_id}/solutions")
def project_solutions(project_id: int,
                      limit: int = Query(default=50, ge=1, le=200),
                      tenant_id: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    """项目级方案列表。

    真实链路：``solutions.tender_id → tenders.biz_project_id``（JOIN 过滤，不新增列）。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    rows = (db.query(Solution)
            .join(Tender, Tender.id == Solution.tender_id)
            .filter(Solution.tenant_id == tenant_id,
                    Tender.biz_project_id == project_id)
            .order_by(Solution.id.desc()).limit(limit).all())
    return {
        "tenant_id": tenant_id, "project_id": project_id, "count": len(rows),
        "items": [{"id": x.id, "tender_id": x.tender_id, "name": x.name} for x in rows],
    }


@router.get("/{project_id}/solutions/{solution_id}")
def project_solution_detail(project_id: int,
                            solution_id: int,
                            tenant_id: int = Depends(require_legacy_tenant),
                            user=Depends(require_password_current),
                            db: Session = Depends(get_db)):
    """项目级方案详情（列表与详情同一过滤口径）。

    既有 ``GET /api/solutions/{id}`` 只校验租户：同租户内换一个 project_id
    的 URL 仍能读到别的项目的方案。这里用与列表**完全相同**的
    ``solutions.tender_id → tenders.biz_project_id`` JOIN 过滤，
    不属于本项目一律 404，不泄露方案是否存在。
    """
    _authorize(db, user, tenant_id)
    _require_project(db, tenant_id, project_id)

    row = (db.query(Solution)
           .join(Tender, Tender.id == Solution.tender_id)
           .filter(Solution.id == solution_id,
                   Solution.tenant_id == tenant_id,
                   Tender.biz_project_id == project_id)
           .first())
    if row is None:
        raise HTTPException(404, "方案不存在或不属于当前项目")
    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "item": {"id": row.id, "tender_id": row.tender_id, "name": row.name},
    }
