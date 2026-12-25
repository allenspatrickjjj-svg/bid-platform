"""TASK-025 — 投标作战飞轮 / 复盘知识回流 HTTP 面（V1.0-23）。

服务层 flywheel.py 此前只有编排能力、无 REST 访问面。本路由补齐：

    POST /api/tenants/{tenant_id}/flywheel/run
        执行一次飞轮编排（Ops Loop → AI Review → Score Simulation）。
        注意：run() 【不沉淀知识】——知识沉淀只能在人工 Accept 之后，
        由 deposit 端点显式触发（Knowledge Gate）。

    POST /api/tenants/{tenant_id}/tenders/{tender_id}/deposit-knowledge
        复盘 → 知识回流（写入 RAG 投标经验库）。
        【Knowledge Gate】请求体必须显式 confirmed=true（表示已人工 Accept）；
        confirmed 缺省 / false 一律 400 拒绝，绝不提前沉淀。

    GET  /api/tenants/{tenant_id}/knowledge/bases
        列出租户知识库（含文档数）。
    GET  /api/tenants/{tenant_id}/knowledge/bases/{kb_id}/documents
        列出知识库内复盘文档（跨租户 / 非本租户库 → 404）。

红线：
- 全部按路径 tenant_id 隔离，跨租户默认 404（不暴露存在性）。
- 知识沉淀走 RAG，不在本层直写库表。
- 绝不提供 AI → Knowledge 的无人工确认捷径。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db, serialize
from auth import get_optional_current_user, require_password_current
from legacy_tenant_http import resolve_tenant_for_user
from tenant import get_tenant
from tender import get_tender, CrossTenantError
import flywheel as fw_service
from models import KnowledgeBase, KnowledgeDocument

def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 47：业务写审计（detail 只记坐标/统计，不记正文与评语）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(tags=["flywheel"])


def _err(e: Exception) -> HTTPException:
    # REPAIR-47A-12：授权拒绝 / 身份未绑定必须是 403，不能落进末尾的
    # ``except Exception → 500 "飞轮操作失败"``。500 + retryable:true 会让
    # 调用方把"权限不足"误判为瞬时故障并反复重试，且掩盖了真实原因。
    # （实测：admin 会话 POST .../final/deposit-knowledge 无 knowledge.deposit
    #   权限时返回 500 INTERNAL_ERROR，应为 403。）
    from rbac import PermissionDeniedError
    from identity_bridge import IdentityNotBoundError
    if isinstance(e, (PermissionDeniedError, IdentityNotBoundError)):
        return HTTPException(status_code=403, detail=str(e))
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    # REPAIR-47A-08：知识库编码冲突是业务冲突，不是服务器故障（原先落到 500）。
    if e.__class__.__name__ == "DuplicateKnowledgeBaseError":
        return HTTPException(status_code=409, detail="知识库编码已存在")
    # 领域内的“找不到”统一 404，不区分存在性
    if e.__class__.__name__ in ("NotFoundError", "TenderNotFound",
                                "TenantNotFound", "SolutionNotFound"):
        return HTTPException(status_code=404, detail=str(e))
    msg = str(e)
    if "不存在" in msg or "不属于" in msg:
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if e.__class__.__name__ in ("FlywheelError", "ValueError",
                                "ResultNotReadyError", "DecisionError"):
        return HTTPException(status_code=400, detail=msg)
    return HTTPException(status_code=500, detail="飞轮操作失败")


def _member_tenant(db: Session, user, tenant_id: int) -> int:
    """REPAIR-47A-08：路径 tenant_id 必须经会话成员校验（fail closed → 404）。

    修复前 ``run`` / ``deposit-knowledge`` 仅用 ``get_optional_current_user``，
    任意已登录用户可对**任意租户**发起飞轮编排与知识沉淀（实测 tenant-1 用户在
    tenant 5 成功写入 ai_jobs#13）。与同文件读端点及 BP-SEC-FIX-09 保持一致。
    """
    if user is None:
        raise HTTPException(status_code=401, detail="未登录或缺少凭证")
    return resolve_tenant_for_user(db, user.id, tenant_id)


# ----------------------------------------------------------------------
# 飞轮编排
# ----------------------------------------------------------------------
@router.post("/api/tenants/{tenant_id}/flywheel/run")
def run_flywheel(
    tenant_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user=Depends(get_optional_current_user),
):
    """执行一次飞轮编排（阶段 1~3）。

    body: {tender_id, project_id?, solution_id?}
    返回各阶段产物 id（ops_loop / review_id / simulation_id）。
    【不沉淀知识】——knowledge_document_ids 恒为空，沉淀走 deposit 端点。
    """
    tender_id = payload.get("tender_id")
    if not tender_id:
        raise HTTPException(status_code=400, detail="tender_id 必填")
    tenant_id = _member_tenant(db, user, tenant_id)
    try:
        fw = fw_service.build_flywheel()
        result = fw.run(
            db, tenant_id, int(tender_id),
            project_id=payload.get("project_id"),
            solution_id=payload.get("solution_id"),
        )
        # Phase 47：飞轮运行会写知识资产/指标 → 审计（只记是否成功，不记语料）
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="flywheel_run", action="run",
                    principal=principal_of(db, tenant_id, user),
                    detail=f"keys={sorted(result)[:6] if isinstance(result, dict) else '-'}")
        return result
    except Exception as e:  # noqa: BLE001 — 统一映射
        raise _err(e)


# ----------------------------------------------------------------------
# 复盘 → 知识回流（Knowledge Gate）
# ----------------------------------------------------------------------
@router.post("/api/tenants/{tenant_id}/tenders/{tender_id}/deposit-knowledge")
def deposit_knowledge(
    tenant_id: int,
    tender_id: int,
    payload: dict = Body(default={}),
    db: Session = Depends(get_db),
    user=Depends(get_optional_current_user),
):
    """把复盘经验沉淀到企业投标经验库（RAG）。

    【Knowledge Gate】body 必须显式 {"confirmed": true}，表示该结果已经过
    人工 Accept。confirmed 缺省或为 false → 400，绝不提前沉淀。
    可选：project_id / review_id / simulation_id（用于复盘内容组装）。
    """
    confirmed = bool(payload.get("confirmed", False))
    if not confirmed:
        raise HTTPException(
            status_code=400,
            detail="知识沉淀必须在人工 Accept 之后：请求体需显式 confirmed=true",
        )
    tenant_id = _member_tenant(db, user, tenant_id)
    try:
        # 租户 / 招标归属校验（跨租户 404）
        get_tenant(db, tenant_id)
        t = get_tender(db, tender_id)
        if t.tenant_id != tenant_id:
            raise CrossTenantError("招标不属于该租户")

        fw = fw_service.build_flywheel()
        doc_ids = fw.deposit_knowledge(
            db, tenant_id, tender_id,
            project_id=payload.get("project_id"),
            review_id=payload.get("review_id"),
            simulation_id=payload.get("simulation_id"),
            confirmed=True,
        )
        # Phase 47：知识沉淀真实写库 → 审计
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="knowledge_deposit", action="deposit",
                    principal=principal_of(db, tenant_id, user),
                    detail=f"tender={tender_id}")
        return {
            "tender_id": tender_id,
            "knowledge_document_ids": doc_ids,
            "deposited": len(doc_ids) > 0,
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise _err(e)


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# Phase 28 — 正式 Knowledge Deposit（已确认终稿 → 企业知识库）
# ----------------------------------------------------------------------
@router.post("/api/tenants/{tenant_id}/solutions/{solution_id}/final/deposit-knowledge")
def deposit_accepted_final_api(
    tenant_id: int,
    solution_id: int,
    payload: dict = Body(default={}),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """把已确认终稿沉淀到企业知识库（Knowledge Deposit）。

    【Knowledge Gate — fail closed】
    - 身份/租户一律来自服务端会话（绝不取自请求体）；
    - 必须持有 ``knowledge.deposit`` 权限（已认证人类主体，AI/MCP/WorkBuddy 执行体不可绕过）；
    - 服务端严格校验「已确认终稿」完整链路（final/human + accept + completed job +
      权威 digest），任何缺失均拒绝；
    - 跨租户 → 404（不泄露存在性）；
    - 同一 (tenant, solution, accepted final version) 去重/幂等（重复重放返回既有）。
    """
    try:
        resolved_tenant = resolve_tenant_for_user(db, user.id, tenant_id)
        from identity_bridge import require_principal
        from rbac import assert_permission, PermissionDeniedError
        principal = require_principal(db, user.id, resolved_tenant)
        assert_permission(db, resolved_tenant, principal.id, "knowledge.deposit")
        final_version = int(payload.get("final_version", 1))
        if final_version <= 0:
            raise ValueError("final_version 必须为正整数")
        out = fw_service.deposit_accepted_final(
            db, resolved_tenant, solution_id, final_version,
            principal_user_id=user.id)
        # Phase 47：Final 方案知识沉淀 → 审计
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="knowledge_deposit", action="deposit_final",
                    principal=principal_of(db, tenant_id, user),
                    detail=f"solution={solution_id}")
        return out
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise _err(e)


# ----------------------------------------------------------------------
# 知识库 / 复盘文档读取
# ----------------------------------------------------------------------
@router.get("/api/tenants/{tenant_id}/knowledge/bases")
def list_knowledge_bases(tenant_id: int, db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    """列出租户知识库（含文档数与来源分布）。"""
    # BP-SEC-FIX-09：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        get_tenant(db, tenant_id)
    except Exception as e:  # noqa: BLE001
        raise _err(e)
    bases = (db.query(KnowledgeBase)
             .filter(KnowledgeBase.tenant_id == tenant_id)
             .order_by(KnowledgeBase.id).all())
    out = []
    for kb in bases:
        docs = (db.query(KnowledgeDocument)
                .filter(KnowledgeDocument.knowledge_base_id == kb.id).all())
        item = serialize(kb)
        item["document_count"] = len(docs)
        item["retrospective_count"] = sum(
            1 for d in docs if d.source == "flywheel-retrospective")
        out.append(item)
    return out


@router.get("/api/tenants/{tenant_id}/knowledge/bases/{kb_id}/documents")
def list_kb_documents(tenant_id: int, kb_id: int, db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """列出知识库内文档（跨租户 / 非本租户库 → 404）。"""
    # BP-SEC-FIX-09：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    kb = (db.query(KnowledgeBase)
          .filter(KnowledgeBase.id == kb_id,
                  KnowledgeBase.tenant_id == tenant_id).first())
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在或无权访问")
    docs = (db.query(KnowledgeDocument)
            .filter(KnowledgeDocument.knowledge_base_id == kb_id,
                    KnowledgeDocument.tenant_id == tenant_id)
            .order_by(KnowledgeDocument.id.desc()).all())
    return [serialize(d) for d in docs]
