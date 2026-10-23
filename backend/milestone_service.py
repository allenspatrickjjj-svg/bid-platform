"""Phase 38 — 项目时间控制（ProjectMilestone）服务层。

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 38
  Acceptance：可由 bid_deadline 倒排各里程碑并主动提醒；计划 vs 实际可视。

安全约束（与 commercial_service 同范式）：
- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID 一律
  ``MilestoneTenancyError`` → 路由层映射 404（不泄露跨租户存在性）。
- **身份在路由层**：本层接收已解析的 ``tenant_id`` 与 ``actor``（服务端身份）；
  ``created_by`` 绝不取请求体（``CLIENT_TRUSTED_MILESTONE_ACTOR=0``）。
- **实际时间只由服务端写入**：``complete_milestone`` 回填 ``actual_at``，
  不接受请求体伪造的"已完成"状态机跳转。
- **倒排确定性**：同一 ``bid_deadline`` + 同一 buffer 表 → 字节级相同的
  ``planned_at`` 链（纯函数式计算，不依赖当前时间）。

倒排语义（与模型 docstring 一致）：
  计划时间从锚点 ``bid_deadline`` 沿链路**逐级回退**：
      planned[submit] = bid_deadline
      planned[m_i]    = planned[m_{i+1}] - buffer_minutes[m_i]
  即 ``buffer_minutes[m_i]`` 表示「该节点必须比其后继节点提前多少分钟完成」。
  七类节点固定顺序：finalize → print → package → depart → arrive → upload → submit。
"""
from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy.orm import Session

from models import (
    MILESTONE_TYPES,
    BizProject,
    ProjectMilestone,
    Tender,
)


# ----------------------------------------------------------------------
# 常量：链路 / 展示名 / 默认余量
# ----------------------------------------------------------------------

# 投标作业的时间先后顺序（正序）；倒排时从末位 submit 向前回退。
BACKPLAN_CHAIN = ("finalize", "print", "package", "depart", "arrive", "upload", "submit")

MILESTONE_LABELS = {
    "finalize": "方案定稿",
    "print": "打印装订",
    "package": "封装盖章",
    "depart": "出发",
    "arrive": "到达现场",
    "upload": "电子上传",
    "submit": "递交投标文件",
}

# 默认余量（分钟）：该节点相对**后继节点**的提前量。
# 合计 3960 分钟（约 2.75 天）——真实投标中定稿通常提前 2~3 天，其余按
# 打印/封装/车程/到场缓冲/上传窗口逐级收敛。调用方可逐项覆盖。
DEFAULT_BUFFER_MINUTES = {
    "finalize": 2880,   # 定稿 → 打印：2 天
    "print": 480,       # 打印 → 封装：8 小时
    "package": 240,     # 封装 → 出发：4 小时
    "depart": 180,      # 出发 → 到达：3 小时（含车程）
    "arrive": 120,      # 到达 → 上传：2 小时
    "upload": 60,       # 上传 → 递交：1 小时
    "submit": 0,        # 锚点＝投标截止时间
}

# 允许的输入时间格式（全库时间列为文本，解析集中在本层）。
_DT_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
)

# 可被人工编辑/重排的状态（done 的 planned 是历史证据，不可改写）。
_EDITABLE_STATUSES = ("pending", "missed")


# ----------------------------------------------------------------------
# 异常（路由层按类型映射 HTTP 状态码）
# ----------------------------------------------------------------------

class MilestoneError(Exception):
    """时间控制域基础错误。"""


class MilestoneValidationError(MilestoneError):
    """输入校验失败（→ 400）。"""


class MilestoneNotFoundError(MilestoneError):
    """资源不存在（→ 404）。"""


class MilestoneTenancyError(MilestoneError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class MilestoneLifecycleError(MilestoneError):
    """状态机冲突（→ 409）。"""


# ----------------------------------------------------------------------
# 时间工具
# ----------------------------------------------------------------------

def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_dt(value: str, field: str = "时间") -> datetime.datetime:
    """把文本时间解析为 datetime；不接受空值或未知格式（fail closed）。"""
    if value is None or not str(value).strip():
        raise MilestoneValidationError(f"{field}不能为空")
    raw = str(value).strip()
    for fmt in _DT_FORMATS:
        try:
            return datetime.datetime.strptime(raw, fmt)
        except ValueError:
            continue
    raise MilestoneValidationError(
        f"{field}格式非法：{raw!r}（支持 YYYY-MM-DD、YYYY-MM-DD HH:MM[:SS]）")


def format_dt(value: datetime.datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M")


def _opt_dt(value: Optional[str], field: str) -> Optional[str]:
    """可选时间字段：None/空 → None；有值 → 规范化文本。"""
    if value is None or not str(value).strip():
        return None
    return format_dt(parse_dt(value, field))


# ----------------------------------------------------------------------
# tenant 守卫（读取）
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise MilestoneTenancyError("招标不存在或不属于当前租户")
    return t


def get_biz_project(db: Session, tenant_id: int, project_id: int) -> BizProject:
    p = (db.query(BizProject)
         .filter(BizProject.id == project_id,
                 BizProject.tenant_id == tenant_id)
         .first())
    if p is None:
        raise MilestoneTenancyError("项目不存在或不属于当前租户")
    return p


def get_milestone(db: Session, tenant_id: int, milestone_id: int) -> ProjectMilestone:
    m = (db.query(ProjectMilestone)
         .filter(ProjectMilestone.id == milestone_id,
                 ProjectMilestone.tenant_id == tenant_id)
         .first())
    if m is None:
        raise MilestoneTenancyError("里程碑不存在或不属于当前租户")
    return m


# ----------------------------------------------------------------------
# 读
# ----------------------------------------------------------------------

def _order_key(m: ProjectMilestone) -> tuple:
    """排序：有计划的按计划时间升序，无计划的按链路顺序兜底。"""
    try:
        return (0, parse_dt(m.planned_at), BACKPLAN_CHAIN.index(m.milestone_type))
    except (MilestoneValidationError, ValueError):
        idx = (BACKPLAN_CHAIN.index(m.milestone_type)
               if m.milestone_type in BACKPLAN_CHAIN else len(BACKPLAN_CHAIN))
        return (1, datetime.datetime.max, idx)


def list_milestones(db: Session, tenant_id: int, *,
                    tender_id: Optional[int] = None,
                    biz_project_id: Optional[int] = None) -> list[ProjectMilestone]:
    """按租户列举里程碑（可按招标/项目过滤）；不做跨租户推断。"""
    q = db.query(ProjectMilestone).filter(ProjectMilestone.tenant_id == tenant_id)
    if tender_id is not None:
        q = q.filter(ProjectMilestone.tender_id == tender_id)
    if biz_project_id is not None:
        q = q.filter(ProjectMilestone.biz_project_id == biz_project_id)
    return sorted(q.all(), key=_order_key)


def milestone_dict(m: ProjectMilestone) -> dict:
    return {
        "id": m.id,
        "tenant_id": m.tenant_id,
        "biz_project_id": m.biz_project_id,
        "tender_id": m.tender_id,
        "milestone_type": m.milestone_type,
        "title": m.title,
        "planned_at": m.planned_at,
        "actual_at": m.actual_at,
        "buffer_minutes": m.buffer_minutes,
        "location": m.location,
        "transport": m.transport,
        "lodging": m.lodging,
        "ca_ukey": m.ca_ukey,
        "status": m.status,
        "created_by": m.created_by,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }


# ----------------------------------------------------------------------
# 写：人工 CRUD
# ----------------------------------------------------------------------

def _validate_type(milestone_type: str) -> str:
    mt = (milestone_type or "").strip()
    if mt not in MILESTONE_TYPES:
        raise MilestoneValidationError(
            f"里程碑类型非法：{milestone_type!r}（允许 {list(MILESTONE_TYPES)}）")
    return mt


def _validate_buffer(buffer_minutes) -> int:
    if buffer_minutes is None:
        return 0
    try:
        v = int(buffer_minutes)
    except (TypeError, ValueError):
        raise MilestoneValidationError("buffer_minutes 必须为整数") from None
    if v < 0:
        raise MilestoneValidationError("buffer_minutes 不能为负")
    return v


def create_milestone(db: Session, tenant_id: int, *, actor: str,
                     milestone_type: str, title: Optional[str] = None,
                     planned_at: Optional[str] = None,
                     buffer_minutes=None,
                     biz_project_id: Optional[int] = None,
                     tender_id: Optional[int] = None,
                     location: Optional[str] = None,
                     transport: Optional[str] = None,
                     lodging: Optional[str] = None,
                     ca_ukey: Optional[str] = None) -> ProjectMilestone:
    """人工新增单个里程碑（tenant 守卫靶关联；actual_at 不可在创建时伪造）。"""
    mt = _validate_type(milestone_type)
    if tender_id is None and biz_project_id is None:
        raise MilestoneValidationError("里程碑必须关联招标或项目之一")

    tender = get_tender(db, tenant_id, tender_id) if tender_id is not None else None
    if biz_project_id is not None:
        get_biz_project(db, tenant_id, biz_project_id)
    elif tender is not None and tender.biz_project_id is not None:
        biz_project_id = tender.biz_project_id

    m = ProjectMilestone(
        tenant_id=tenant_id,
        biz_project_id=biz_project_id,
        tender_id=tender_id,
        milestone_type=mt,
        title=(title or "").strip() or MILESTONE_LABELS[mt],
        planned_at=_opt_dt(planned_at, "计划时间"),
        actual_at=None,
        buffer_minutes=_validate_buffer(buffer_minutes),
        location=location, transport=transport,
        lodging=lodging, ca_ukey=ca_ukey,
        status="pending",
        created_by=actor,
        created_at=_now(),
        updated_at=None,
    )
    db.add(m)
    db.flush()
    return m


def update_milestone(db: Session, tenant_id: int, milestone_id: int, *,
                     actor: str, **fields) -> ProjectMilestone:
    """编辑计划/随行信息（仅 pending/missed；done/cancelled 为历史证据不可改）。

    明确不接受 ``actual_at`` / ``status`` 直接写入——完成必须走
    ``complete_milestone``（服务端回填），取消必须走专用语义。
    """
    m = get_milestone(db, tenant_id, milestone_id)
    if m.status not in _EDITABLE_STATUSES:
        raise MilestoneLifecycleError(
            f"里程碑当前状态 {m.status} 不可编辑（仅 pending/missed 可改）")

    if "title" in fields and fields["title"] is not None:
        m.title = str(fields["title"]).strip() or m.title
    if "planned_at" in fields:
        m.planned_at = _opt_dt(fields["planned_at"], "计划时间")
    if "buffer_minutes" in fields and fields["buffer_minutes"] is not None:
        m.buffer_minutes = _validate_buffer(fields["buffer_minutes"])
    for key in ("location", "transport", "lodging", "ca_ukey"):
        if key in fields:
            m.__setattr__(key, fields[key])
    m.updated_at = _now()
    db.flush()
    return m


def complete_milestone(db: Session, tenant_id: int, milestone_id: int, *,
                       actor: str, actual_at: Optional[str] = None) -> ProjectMilestone:
    """回填实际完成时间（pending/missed → done）；服务端身份与时间。"""
    m = get_milestone(db, tenant_id, milestone_id)
    if m.status == "done":
        raise MilestoneLifecycleError("里程碑已完成，不可重复回填（如需修正请重新规划）")
    if m.status not in _EDITABLE_STATUSES:
        raise MilestoneLifecycleError(
            f"里程碑当前状态 {m.status} 不可完成（仅 pending/missed 可完成）")
    m.actual_at = _opt_dt(actual_at, "实际时间") or _now()
    m.status = "done"
    m.updated_at = _now()
    db.flush()
    return m


def cancel_milestone(db: Session, tenant_id: int, milestone_id: int, *,
                     actor: str) -> ProjectMilestone:
    """取消里程碑（pending/missed → cancelled）；done 不可取消（已有实际证据）。"""
    m = get_milestone(db, tenant_id, milestone_id)
    if m.status not in _EDITABLE_STATUSES:
        raise MilestoneLifecycleError(
            f"里程碑当前状态 {m.status} 不可取消（仅 pending/missed 可取消）")
    m.status = "cancelled"
    m.updated_at = _now()
    db.flush()
    return m


# ----------------------------------------------------------------------
# 写：倒排计划（Phase 38.2 核心）
# ----------------------------------------------------------------------

def compute_backplan(anchor: datetime.datetime,
                     buffers: dict[str, int]) -> dict[str, datetime.datetime]:
    """纯函数：由锚点（投标截止）与余量表算出七类节点的计划时间。

    从末位 ``submit`` 向前逐级回退 ``planned[m_i] = planned[m_{i+1}] - buffer[m_i]``。
    确定性：无随机、无当前时间依赖，同输入同输出。
    """
    planned: dict[str, datetime.datetime] = {"submit": anchor}
    # 逆序遍历：upload → arrive → depart → package → print → finalize
    for mtype in reversed(BACKPLAN_CHAIN[:-1]):
        later = BACKPLAN_CHAIN[BACKPLAN_CHAIN.index(mtype) + 1]
        planned[mtype] = planned[later] - datetime.timedelta(
            minutes=int(buffers.get(mtype, 0)))
    return planned


def _resolve_buffers(overrides: Optional[dict]) -> dict[str, int]:
    buffers = dict(DEFAULT_BUFFER_MINUTES)
    if not overrides:
        return buffers
    for key, value in overrides.items():
        if key not in MILESTONE_TYPES:
            raise MilestoneValidationError(
                f"未知的里程碑类型：{key!r}（允许 {list(MILESTONE_TYPES)}）")
        buffers[key] = _validate_buffer(value)
    return buffers


def backplan(db: Session, tenant_id: int, tender_id: int, *, actor: str,
             replan: bool = False,
             anchor: Optional[str] = None,
             buffer_overrides: Optional[dict] = None) -> dict:
    """由 ``Tender.bid_deadline`` 倒排七类里程碑（幂等、可显式 replan）。

    - 锚点优先取显式 ``anchor``，否则取 ``tender.bid_deadline``；两者皆无 → 400。
    - **默认不覆盖**：已存在里程碑时直接返回现有链（``created=0/updated=0``），
      避免定时任务或重复点击冲掉人工调整。
    - ``replan=True`` 只重排 pending/missed（done/cancelled 作为历史证据保持原样）。
    """
    tender = get_tender(db, tenant_id, tender_id)
    buffers = _resolve_buffers(buffer_overrides)

    raw_anchor = anchor if (anchor is not None and str(anchor).strip()) else tender.bid_deadline
    if raw_anchor is None or not str(raw_anchor).strip():
        raise MilestoneValidationError(
            "招标未设置投标截止时间（bid_deadline），无法倒排计划；请先补全或显式传入 anchor")
    anchor_dt = parse_dt(raw_anchor, "投标截止时间")
    planned = compute_backplan(anchor_dt, buffers)

    existing = {m.milestone_type: m for m in list_milestones(
        db, tenant_id, tender_id=tender_id)}
    if existing and not replan:
        return {
            "tender_id": tender_id,
            "anchor": format_dt(anchor_dt),
            "replanned": False,
            "created": 0,
            "updated": 0,
            "skipped": len(existing),
            "milestones": [milestone_dict(m) for m in
                           list_milestones(db, tenant_id, tender_id=tender_id)],
        }

    created = updated = skipped = 0
    for mtype in BACKPLAN_CHAIN:
        if mtype in existing:
            row = existing[mtype]
            if row.status not in _EDITABLE_STATUSES:
                skipped += 1        # done / cancelled：保留历史证据
                continue
            row.planned_at = format_dt(planned[mtype])
            row.buffer_minutes = buffers[mtype]
            row.updated_at = _now()
            updated += 1
            continue
        db.add(ProjectMilestone(
            tenant_id=tenant_id,
            biz_project_id=tender.biz_project_id,
            tender_id=tender_id,
            milestone_type=mtype,
            title=MILESTONE_LABELS[mtype],
            planned_at=format_dt(planned[mtype]),
            actual_at=None,
            buffer_minutes=buffers[mtype],
            status="pending",
            created_by=actor,
            created_at=_now(),
        ))
        created += 1

    db.flush()
    return {
        "tender_id": tender_id,
        "anchor": format_dt(anchor_dt),
        "replanned": True,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "milestones": [milestone_dict(m) for m in
                       list_milestones(db, tenant_id, tender_id=tender_id)],
    }
