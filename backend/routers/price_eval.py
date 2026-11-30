"""价格评分模拟 API（PRICE_EVALUATION_01）。

本期只做「按给定规则算分」，不写库、不改报价：
输入最高限价/成本/拟报价/竞争报价/规则 → 输出基准价、偏差率、得分、毛利、敏感度。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import price_evaluation as pe
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/price-eval", tags=["price-eval"])


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")


@router.get("/methods")
def methods_api(tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    return {
        "methods": [
            {"code": "lowest", "name": "最低有效报价为基准", "note": "得分=满分×基准价/报价"},
            {"code": "average", "name": "有效报价算术平均为基准", "note": "按偏差率扣分"},
            {"code": "trimmed_average", "name": "去极值平均（≥3 家）", "note": "去掉最高最低后平均"},
            {"code": "deduction", "name": "自定义扣分公式", "note": "每偏离 1% 扣指定分，可设上下限"},
        ],
        "notice": "所有方法均按输入规则计算；未给竞争报价时结果为情景模拟。",
    }


@router.post("/simulate")
def simulate_api(payload: dict = Body(default=None),
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    try:
        return pe.simulate(payload or {})
    except pe.PriceRuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
