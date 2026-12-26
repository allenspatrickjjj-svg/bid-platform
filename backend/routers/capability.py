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

from legacy_tenant_http import resolve_tenant_for_user
from auth import get_optional_current_user, require_password_current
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
    from safe_errors import internal_error
    """能力域错误 → HTTP 映射（跨租户/不存在 → 404 不暴露存在性）。"""
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, _NOT_FOUND):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, (CapabilityError, StrategyError)):
        return HTTPException(status_code=400, detail=str(e))
    return internal_error(e)


@router.get("/tenants/{tenant_id}/capabilities")
def list_capability_api(tenant_id: int,
                        enterprise_id: int | None = Query(None),
                        evidence_type: str | None = Query(None),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    # BP-SEC-FIX-09：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(c) for c in
                list_capabilities(db, tenant_id, enterprise_id=enterprise_id,
                                  evidence_type=evidence_type)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/capabilities")
def create_capability_api(tenant_id: int, payload: dict = Body(...),
                          user=Depends(require_password_current),
                          db: Session = Depends(get_db)):
    # BP-SEC-F2-05（F-06-02）：能力记录属租户域写操作。
    # 1) 必须有已认证身份；2) 必须属于路径指定租户（非成员 404）；
    # 3) enterprise_id 必须属于同一租户，禁止跨租户企业ID替换。
    from legacy_tenant_http import resolve_tenant_for_user
    from models import Enterprise

    if user is None:
        raise HTTPException(status_code=401, detail="需要登录后再登记企业能力")
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)

    enterprise_id = payload.get("enterprise_id")
    if enterprise_id is None:
        raise HTTPException(status_code=400, detail="enterprise_id 必填")
    ent = db.query(Enterprise).filter(Enterprise.id == enterprise_id).first()
    if ent is None or ent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="企业不存在或不属于该租户")
    try:
        c = create_capability(
            db, tenant_id,
            enterprise_id=enterprise_id,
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
                                   user=Depends(require_password_current),
                                   db: Session = Depends(get_db)):
    # BP-SEC-POLICY-09（D4）：SWOT 生成属策略域写操作。
    # 租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；需 strategy.write。
    from routers.bidops import _require_project_permission
    from legacy_tenant_http import resolve_tenant_for_user

    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "strategy.write")
    try:
        out = generate_strengths_from_capabilities(
            db, tenant_id, strategy_id,
            enterprise_id=payload.get("enterprise_id"),
            created_by=payload.get("created_by", ""),
        )
        # 由能力库生成 SWOT 会写入策略优势条目 → 审计
        _audit(db, tenant_id, user, entity_type="strategy_swot",
               action="generate_from_capabilities",
               detail=f"strategy={strategy_id} enterprise={payload.get('enterprise_id')}")
        return out
    except Exception as e:
        raise _err(e)
