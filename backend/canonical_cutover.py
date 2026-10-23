"""Phase 32 — canonical 写切换开关（按租户 × 域，可逆）。

AM-3：cutover 后 legacy 写端点返回 **HTTP 409 + LEGACY_WRITE_DISABLED**
（不是 410：409 表达「可恢复的资源状态冲突」，开关 OFF 即恢复，无需迁移）。

架构红线：
- 开关只控制「谁有写权威」，**不删端点、不删表、不删数据**；
- **NO dual-write**：任一时刻只有一个写侧可用（ON=canonical，OFF=legacy）；
- 回退 = 开关 OFF，不需要任何数据修复。
"""
from __future__ import annotations

import datetime

from sqlalchemy.orm import Session

from models import BizProject, CanonicalCutoverFlag, Project


LEGACY_WRITE_DISABLED = "LEGACY_WRITE_DISABLED"
LEGACY_PROJECT_CANONICAL = "LEGACY_PROJECT_CANONICAL"

DOMAINS = (
    "biz_project",   # 项目壳（legacy: crud/project）
    "tender",        # 招标（legacy: crud/project 的招标字段；bid_document 传入胶片）
    "result",        # 结果（legacy: crud/* 结果写 / legacy bid_result）
    "score_card",    # 评分（Phase 33 起）
    "solution",      # 方案（Phase 33 起）
    "product",       # 产品主数据（C2）
    "bid_task",      # 投标任务（C3）
    "inquiry",       # 问询（C3）
    # Phase 34 — 报价：**唯一**的定价/成本写切换权威（D4）。
    # legacy 成本（cost_quotes / PUT /projects/{id}/cost）一律引用本域，
    # 不设独立的 cost 写开关（no independent cost/quote write flags）。
    "quote",
    # Phase 35 — 选型：canonical 选型域直接 canonical 写（无 legacy selection 写可切），
    # 保留 DOMAINS 登记以备未来 legacy 化（defense-in-depth）。
    "selection",
)

# legacy crud entity → 所属 cutover 域（None = 不参与本 Phase 切换）
CRUD_ENTITY_DOMAIN = {
    "project": "biz_project",
    "product": "product",
    "spec": "product",
    "task": "bid_task",
    "inquiry": "inquiry",
    "score": "score_card",
    "scheme": "solution",
    # 项目级写端点（/api/projects/{id}/result|cost）使用的域标记。
    "result": "result",
    # Phase 34（D4）：legacy 成本写引用 **quote** 域开关（无独立 cost 域）。
    "cost": "quote",
}


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


class LegacyWriteDisabled(Exception):
    """该域已切到 canonical 写权威，legacy 写被拒绝（HTTP 409）。"""

    def __init__(self, domain: str):
        super().__init__(f"域 {domain} 已切换至 canonical 写权威")
        self.domain = domain
        self.error_code = LEGACY_WRITE_DISABLED


class LegacyProjectCanonical(Exception):
    """legacy 集合写靶项目是 canonical BizProject（集合表外键锁死 ``projects.id``）。

    交付态 legacy 项目实体已收敛（列表/详情走 canonical BizProject 投影），
    而 legacy 集合表（score_items / products / bid_tasks / inquiries /
    scheme_modules）外键仍引用 ``projects.id``：SQLite ``PRAGMA foreign_keys=ON``
    下 canonical id 无法作为集合父键，直写只会得到 FK IntegrityError → 静默 500
    （前端无 toast、表格空、KPI 全零）。本闸把静默失败换成 409 + canonical 指引。

    开闸条件（缺一不可，避免误伤 id 数字碰撞场景）：
    ``project_id`` 在 ``biz_projects`` 存在 **且** 在 legacy ``projects`` 不存在。
    """

    def __init__(self, project_id: int):
        super().__init__(f"项目 {project_id} 是 canonical BizProject，legacy 集合不可作为其子键")
        self.project_id = project_id
        self.error_code = LEGACY_PROJECT_CANONICAL


def is_enabled(db: Session, tenant_id: int, domain: str) -> bool:
    """该租户该域是否已切到 canonical 写权威（无记录 = OFF，fail safe）。"""
    if domain not in DOMAINS:
        return False
    flag = (db.query(CanonicalCutoverFlag)
            .filter(CanonicalCutoverFlag.tenant_id == tenant_id,
                    CanonicalCutoverFlag.domain == domain)
            .first())
    return bool(flag and flag.enabled)


def set_enabled(db: Session, tenant_id: int, domain: str, enabled: bool,
                updated_by: str) -> bool:
    """设置开关（幂等）。domain 必须在 DOMAINS 白名单内。"""
    if domain not in DOMAINS:
        raise ValueError(f"未登记的 cutover 域: {domain}")
    flag = (db.query(CanonicalCutoverFlag)
            .filter(CanonicalCutoverFlag.tenant_id == tenant_id,
                    CanonicalCutoverFlag.domain == domain)
            .first())
    if flag is None:
        flag = CanonicalCutoverFlag(tenant_id=tenant_id, domain=domain)
        db.add(flag)
    # ORM 对象赋值（不得使用 Core update：租户 scoped 会话禁止 Core 写）。
    flag.enabled = bool(enabled)
    flag.updated_by = updated_by
    flag.updated_at = _now()
    db.commit()
    db.refresh(flag)
    return flag.enabled


def require_legacy_write(db: Session, tenant_id: int, domain: str) -> None:
    """legacy 写闸：该域已切到 canonical 写权威则抛 ``LegacyWriteDisabled`` → 409。"""
    if is_enabled(db, tenant_id, domain):
        raise LegacyWriteDisabled(domain)


def require_legacy_write_for_entity(db: Session, tenant_id: int, entity: str) -> None:
    """按 legacy crud entity 名取域并校验；未登记域直接放行。"""
    domain = CRUD_ENTITY_DOMAIN.get(entity)
    if domain is None:
        return
    require_legacy_write(db, tenant_id, domain)


def require_legacy_project_target(db: Session, project_id) -> None:
    """集合写靶项目必须是 legacy ``Project``；canonical-only id 抛闸（409）。

    判定不按租户过滤：legacy 集合表外键直接引用 ``projects.id`` 主键，
    任何租户的 canonical-only id 作为父键都会触发 FK IntegrityError，
    因此闸按「id 在 biz_projects 存在且 projects 不存在」全局判定。

    id 两表都存在（序列碰撞）时放行——FK 指向 projects.id，legacy 写本就成功，
    开闸反而会误伤合法写入。
    """
    if project_id is None:
        return
    try:
        pid = int(project_id)
    except (TypeError, ValueError):
        return
    if db.query(Project).filter(Project.id == pid).first() is not None:
        return
    if db.query(BizProject).filter(BizProject.id == pid).first() is not None:
        raise LegacyProjectCanonical(pid)


def flags_for_tenant(db: Session, tenant_id: int) -> dict[str, bool]:
    """返回该租户全部域的开关状态（缺省 OFF）。"""
    rows = (db.query(CanonicalCutoverFlag)
            .filter(CanonicalCutoverFlag.tenant_id == tenant_id)
            .all())
    state = {row.domain: bool(row.enabled) for row in rows}
    return {domain: state.get(domain, False) for domain in DOMAINS}
