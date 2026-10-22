from fastapi import APIRouter, Depends, HTTPException
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from canonical_project import resolve_biz_project_for_user
import rbac as rbac_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """列出当前服务端解析出的授权租户下的项目。

    安全模型（对齐 legacy tenant auth + canconical 语义）：
    - 授权租户由 ``require_legacy_tenant`` 服务端解析（X-Tenant-ID 仅为选择项，
      且必须经 ``LegacyUserMembership`` 成员关系校验，绝不允许客户端自由声明）。
    - 列表严格按 ``Project.tenant_id == session_tenant`` 过滤，杜绝跨租户泄露。
    - 普通租户用户永远只看到自己被授权的那个租户的项目。
    """
    projects = (db.query(Project)
                .filter(Project.tenant_id == session_tenant)
                .order_by(Project.days_left).all())
    return [serialize(p) for p in projects]


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: int,
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """项目作战看板（读视图）。完整授权链（PROJECT LOOKUP ORDER, 见安全审计）：

    已认证 User
    → 定位目标 **canonical BizProject**（资源存在性不泄露；绝不查 legacy Project）
    → 取资源的权威 tenant_id（**绝不**信任客户端 tenant 选择）
    → 校验 User 确实是该租户成员（fail closed）
    → 身份桥解析 TenantUser/principal
    → RBAC project.read
    → 返回看板

    跨租户 / 未绑定 / 无权限一律 404/403，不暴露资源存在性。

    权威收敛（§6）：项目唯一业务权威 = BizProject / biz_projects。legacy 集合
    （scores / products / tasks / inquiries / schemes / cost / result）尚未迁移到
    canonical 项目，返回空集合 + canonical_note，绝不伪造行。
    """
    p = resolve_biz_project_for_user(db, user, project_id)

    # 权威租户取自资源本身（非客户端声明）。
    tenant_id = p.tenant_id
    # 校验当前用户确为该资源租户的成员（fail closed，不泄露跨租户存在性）。
    resolve_tenant_for_user(db, user.id, tenant_id)
    # 身份桥解析主体（仅证明身份对应关系，不等于授权）。
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    # RBAC 最小权限校验。
    if not rbac_service.has_permission(db, tenant_id, principal.id, "project.read"):
        raise HTTPException(status_code=403, detail="缺少 project.read 权限")

    # canonical 权威收敛（§6）：项目身份取自 BizProject。legacy 集合（scores /
    # products / tasks / inquiries / schemes / cost / result）尚未随 canonical
    # 项目迁移，此处返回**空集合并显式标注**，绝不伪造行、绝不 resurrect legacy
    # Project 作为业务权威。
    return {
        "project": {
            "id": p.id,
            "tenant_id": p.tenant_id,
            "code": p.code,
            "name": p.name,
            "description": p.description,
            "status": p.status,
            "created_at": p.created_at,
            "source": "canonical:biz_projects",
        },
        "scores": [],
        "products": [],
        "tasks": [],
        "inquiries": [],
        "schemes": [],
        "cost": None,
        "result": None,
        "canonical_note": (
            "项目基础信息来自平台权威项目库；各项业务明细（评分/产品/任务等）"
            "正在向新数据体系迁移，迁移完成前此处显示为空，绝不虚构数据。"
            "项目的整体作战视图请前往「作战指挥台」查看。"
        ),
    }

class ParseBasicInfoRequest(BaseModel):
    """待解析的自由文本（招标文件/公告中的零散信息）。"""

    text: str = Field(..., description="粘贴的原文文本")


@router.post("/parse-basic-info")
def parse_basic_info(payload: ParseBasicInfoRequest) -> dict:
    """从粘贴文本中抽取项目基础信息（确定性解析，不推测、不臆造）。

    用于「粘贴一段招标公告 → 自动回填项目表单」的场景：
    平台只抽取文本中**真实出现**的内容，并附原文证据供人工核对；
    抽不到的字段如实列入 missing，由人工补充。
    纯规则实现，不调用任何 AI，结果稳定可复现、离线可用。
    """
    from project_basic_parser import parse_project_basic_info

    result = parse_project_basic_info(payload.text or "")
    if not result.get("ok"):
        # 解析不出内容属输入问题，如实返回 200 + 空结果，由前端提示用户补充
        return result
    return result

# ---------------------------------------------------------------------------
# 开标结果登记（竞争单位分析的数据源）
# ---------------------------------------------------------------------------


class OpeningRecordIn(BaseModel):
    competitor_name: str = Field(..., description="投标单位名称")
    quote_amount: Optional[float] = Field(None, description="投标报价（万元）")
    ranking: Optional[int] = Field(None, description="开标名次（1 为第一）")
    is_self: bool = Field(False, description="是否本单位")
    remark: str = Field("", description="备注")
    tender_id: Optional[int] = Field(None, description="关联招标（可选）")


def _opening_rows(db, tenant_id, project_id, tender_id=None):
    from models import BidOpeningRecord

    q = db.query(BidOpeningRecord).filter(
        BidOpeningRecord.tenant_id == tenant_id,
        BidOpeningRecord.project_id == project_id)
    if tender_id:
        q = q.filter(BidOpeningRecord.tender_id == tender_id)
    return q.order_by(BidOpeningRecord.ranking.is_(None),
                      BidOpeningRecord.ranking,
                      BidOpeningRecord.id).all()


def _opening_stats(rows):
    """真实统计：无报价数据时不产出任何数字。"""
    quotes = [r.quote_amount for r in rows if r.quote_amount is not None]
    self_row = next((r for r in rows if r.is_self), None)
    return {
        "count": len(rows),
        "quote_count": len(quotes),
        "min_quote": min(quotes) if quotes else None,
        "max_quote": max(quotes) if quotes else None,
        "avg_quote": round(sum(quotes) / len(quotes), 4) if quotes else None,
        "self_ranking": self_row.ranking if self_row else None,
        "self_quote": self_row.quote_amount if self_row else None,
    }


@router.get("/{project_id}/opening-records")
def list_opening_records(
    project_id: int,
    tender_id: Optional[int] = None,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """列出项目开标结果（含真实统计）。"""
    from database import serialize

    rows = _opening_rows(db, tenant_id, project_id, tender_id)
    return {"records": [serialize(r) for r in rows],
            "stats": _opening_stats(rows)}


@router.post("/{project_id}/opening-records")
def create_opening_record(
    project_id: int,
    payload: OpeningRecordIn,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """登记一条开标结果（人工录入，不推测）。"""
    from database import serialize
    from models import BidOpeningRecord

    name = (payload.competitor_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="投标单位名称不能为空")

    row = BidOpeningRecord(
        tenant_id=tenant_id,
        project_id=project_id,
        tender_id=payload.tender_id,
        competitor_name=name,
        quote_amount=payload.quote_amount,
        ranking=payload.ranking,
        is_self=bool(payload.is_self),
        remark=(payload.remark or "").strip() or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    rows = _opening_rows(db, tenant_id, project_id, payload.tender_id)
    return {"record": serialize(row), "stats": _opening_stats(rows)}


@router.delete("/{project_id}/opening-records/{record_id}")
def delete_opening_record(
    project_id: int,
    record_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """删除一条开标结果（租户隔离强制）。"""
    from models import BidOpeningRecord

    row = db.query(BidOpeningRecord).filter(
        BidOpeningRecord.id == record_id,
        BidOpeningRecord.tenant_id == tenant_id,
        BidOpeningRecord.project_id == project_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在或不属于当前租户")
    db.delete(row)
    db.commit()
    return {"success": True, "record_id": record_id}
