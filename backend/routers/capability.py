"""Phase 12.4 — Capability Matching REST 面（企业能力 → 策略）。

端点：
    GET    /api/tenants/{tid}/capabilities                 能力列表（?enterprise_id=&evidence_type=）
    POST   /api/tenants/{tid}/capabilities                 登记能力
    POST   /api/strategies/{sid}/swot/from-capabilities    由**已核实事实能力**生成优势

安全与语义：
- 挂在 main.py 认证保护之下（全部要求登录）。
- 租户隔离沿用服务层 CrossTenantError：跨租户一律 404（不暴露存在性）。
- **AI 推断 ≠ 企业事实**：`evidence_type=ai_inference` 可被登记（记录推断本身），
  但从能力生成策略时一律跳过，绝不作为企业事实进入策略。
- 事实能力（`human_fact`）必须携带核实人，缺失 → 400。
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth import get_optional_current_user
from database import get_db, serialize
from enterprise import CrossTenantError, EnterpriseNotFoundError
from strategy import StrategyError, StrategyNotFoundError
from capability import (
    CapabilityError,
    create_capability,
    generate_strengths_from_capabilities,
    list_capabilities,
)

def _audit(db: Session, tenant_id: int, user, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 47：能力库写入审计（detail 只记名称/坐标）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(prefix="/api", tags=["bidops-capability"])

_NOT_FOUND = (EnterpriseNotFoundError, StrategyNotFoundError)


def _err(e: Exception) -> HTTPException:
    """能力域错误 → HTTP 映射（跨租户/不存在 → 404 不暴露存在性）。"""
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, _NOT_FOUND):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, (CapabilityError, StrategyError)):
        return HTTPException(status_code=400, detail=str(e))
    return HTTPException(status_code=500, detail=str(e))


@router.get("/tenants/{tenant_id}/capabilities")
def list_capability_api(tenant_id: int,
                        enterprise_id: int | None = Query(None),
                        evidence_type: str | None = Query(None),
                        db: Session = Depends(get_db)):
    try:
        return [serialize(c) for c in
                list_capabilities(db, tenant_id, enterprise_id=enterprise_id,
                                  evidence_type=evidence_type)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/capabilities")
def create_capability_api(tenant_id: int, payload: dict = Body(...),
                          user=Depends(get_optional_current_user),
                          db: Session = Depends(get_db)):
    try:
        c = create_capability(
            db, tenant_id,
            enterprise_id=payload.get("enterprise_id"),
            name=payload.get("name", ""),
            category=payload.get("category", "qualification"),
            level=payload.get("level", ""),
            valid_until=payload.get("valid_until", ""),
            evidence_ref=payload.get("evidence_ref", ""),
            evidence_type=payload.get("evidence_type", "human_fact"),
            verified_by=payload.get("verified_by", ""),
        )
        _audit(db, tenant_id, user, entity_type="capability", action="create",
               entity_id=getattr(c, "id", None),
               detail=f"name={payload.get('name', '')}")
        return serialize(c)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/swot/from-capabilities")
def generate_from_capabilities_api(strategy_id: int, payload: dict = Body(...),
                                   user=Depends(get_optional_current_user),
                                   db: Session = Depends(get_db)):
    try:
        out = generate_strengths_from_capabilities(
            db, payload.get("tenant_id"), strategy_id,
            enterprise_id=payload.get("enterprise_id"),
            created_by=payload.get("created_by", ""),
        )
        # 由能力库生成 SWOT 会写入策略优势条目 → 审计
        _audit(db, payload.get("tenant_id"), user, entity_type="strategy_swot",
               action="generate_from_capabilities",
               detail=f"strategy={strategy_id} enterprise={payload.get('enterprise_id')}")
        return out
    except Exception as e:
        raise _err(e)
