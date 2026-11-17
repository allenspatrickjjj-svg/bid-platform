"""TASK-008 — RBAC / Authorization 服务层（Role / Permission / Resource Authorization）。

设计（与 docs/task-roadmap.md TASK-008 对齐）：
- Role 分两类：
  * 系统级角色（is_system=True）：platform_admin，全局唯一，拥有系统级权限。
  * 租户自定义角色（is_system=False）：隶属于某 tenant，仅拥有绑定到它的权限。
- 【隔离红线】租户自定义角色即使 code/name 与 platform_admin 相同，
  因其 is_system=False，绝不获得系统级权限。
- Permission 为权限点；role_permissions 绑定权限到角色。
- 资源授权：通过 Membership.role_code → Role(code) → 聚合权限 判定，
  且必须携带 tenant_id，跨租户默认拒绝（TenantIsolationError）。
- 不修改历史 auth.py（legacy admin/manager/member 体系冻结）；本模块为
  独立的多租户 RBAC 体系，供 TASK-009+ 业务域使用。
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    LegacyUserMembership,
    Membership,
    Permission,
    Role,
    RolePermission,
    TenantUser,
    User,
)
from tenant import get_tenant


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class RbacError(Exception):
    """RBAC 基础错误。"""


class RoleNotFoundError(RbacError):
    """角色不存在。"""


class PermissionNotFoundError(RbacError):
    """权限点不存在。"""


class DuplicateRoleError(RbacError):
    """角色编码冲突。"""


class PermissionDeniedError(RbacError):
    """权限不足（授权失败）。"""


# ----------------------------------------------------------------------
# 系统级角色常量
# ----------------------------------------------------------------------

PLATFORM_ADMIN = "platform_admin"

# 预置权限点（可按业务域扩展）
SYSTEM_PERMISSIONS = {
    "tenant.manage": "管理租户",
    "ai.generate": "调用 AI 生成（有成本，独立于只读权限）",
    "rbac.manage": "管理角色与权限",
    "project.read": "查看项目",
    "project.write": "创建/编辑项目",
    "project.delete": "删除项目",
    "tender.read": "查看招标文件",
    "tender.write": "编辑招标文件",
    "strategy.write": "编辑投标策略",
    "solution.write": "编辑技术方案",
    "review.accept": "人工确认/接受 AI 结果（Human Accept）",
    "knowledge.deposit": "沉淀已确认终稿到企业知识库（Knowledge Deposit，须经人工 Accept）",
    # 知识资产中心（bid-knowledge）：此前模块要求 knowledge.read/write/approve，
    # 但权限表从未播种这三点 → 端点恒 403（且被宽泛 except 吞成 500）。
    "knowledge.read": "查看投标知识资产（案例/模板/失败案例/产品质量）",
    "knowledge.write": "创建/编辑投标知识资产",
    "knowledge.approve": "人工审核通过知识资产（Human Accept，AI 不得自行通过）",
    # Phase 32 — canonical 域收敛：桥管理与三个新建 canonical 轻量域写权限。
    "bridge.manage": "建立/撤销 legacy↔canonical 显式映射桥（敏感写，须已绑定身份主体）",
    "product.write": "canonical 产品主数据写",
    "task.write": "canonical 投标任务写",
    "inquiry.write": "canonical 问询写",
    # Phase 33 — Structured Tender Analysis：分析域五个独立权限点（最小授权）。
    # platform_admin 为系统级、不自动获得租户 analysis.confirm（见 SPEC §6）。
    "analysis.read": "查看结构化招标分析（版本/条目/证据/链接）",
    "analysis.edit": "编辑草稿/待评审分析条目与证据",
    "analysis.confirm": "人工确认分析版本（服务端身份，AI 不得直接确认）",
    "analysis.link_score": "链接分析条目到 canonical 评分项",
    "analysis.link_strategy": "链接分析条目到 canonical 投标策略",
    # Phase 34 — Pricing & Quote Engine：报价域五个独立权限点（最小授权）。
    # platform_admin 为系统级、不自动获得租户 quote.lock（同 analysis.confirm）。
    "quote.read": "查看报价版本/分项/计算结果/快照",
    "quote.write": "建版本、增删改分项、绑定 PRICE 分析、算价、提交评审、生成新版本",
    "quote.review": "报价评审通过 / 驳回",
    "quote.lock": "锁定报价版本（服务端身份，AI 不得直接锁定）",
    "quote.snapshot": "生成提交价格快照",
    # Phase 35 — Product Selection & Indicator Matching：选型域五个独立权限点（最小授权）。
    # platform_admin 为系统级、不自动获得租户 selection.confirm（同 quote.lock）。
    "product.read": "查看 canonical 产品主数据（列表/规格）",
    "selection.read": "查看选型工作区/版本/需求/候选/匹配/快照",
    "selection.write": "建选型工作区/版本、加候选、建/更新匹配、提交评审",
    "selection.review": "选型单条匹配人工复核（LEVEL1）",
    "selection.confirm": "确认选型版本为正式选用（LEVEL2，服务端身份）",
    "bid_assembly.read": "查看投标文件组装工作区与制品",
    "bid_assembly.write": "编辑投标文件清单与权威来源绑定",
    "bid_assembly.review": "复核投标文件包与确认警告",
    "bid_assembly.freeze": "人工冻结投标文件包并生成正式制品",
    # Phase 37 — Commercial Terms：最小 canonical 商务域（per tender 唯一）。
    "commercial.read": "查看投标商务条款（付款/交付/质保/风险/说明）",
    "commercial.write": "保存/提交/批准投标商务条款（批准服务端身份派生，AI 不得直接批准）",
    # Phase 38 — 项目时间控制 + 提醒/通知基础设施：四个独立权限点（最小授权）。
    # milestone.write 覆盖节点建改、完成回填（actual_at 仅服务端身份写入）与重算倒排；
    # reminder.write 覆盖建/取消提醒与触发到期扫描（不提供直接改 status 的通道）。
    "milestone.read": "查看项目里程碑与倒排计划（计划 vs 实际）",
    "milestone.write": "创建/编辑项目里程碑、回填实际完成时间、重算倒排计划",
    "reminder.read": "查看提醒与站内通知",
    "reminder.write": "创建/取消提醒、触发到期提醒扫描",
    # Phase 39 — 递交/封装/开标物流 + 问询函（minimum canonical 域）。
    # logistics.write 覆盖建记录与确认留痕（confirmed_by 服务端身份）；
    # inquiry.read/write 覆盖问询函起草（AI advisory）与发函/回函跟踪。
    "logistics.read": "查看递交/封装/开标物流留痕",
    "logistics.write": "登记物流记录、确认上传回执与最终递交（服务端身份留痕）",
    "inquiry.read": "查看问询函（起草/发函/回函记录）",
    "inquiry.write": "起草/编辑/发函/登记回函并关闭问询函",
    # Phase 40 — 横切治理收口：决策/提交/结果三个关键动作的独立权限点
    # （原先 v11 端点只校验租户、不校验权限，且 decided_by/submitted_by/
    #  recorded_by 直接取请求体 → 身份可伪造；本组权限点用于服务端断言）。
    "bid.decision": "做出投标/不投标决策（decided_by 服务端身份）",
    "bid.submit": "正式提交投标快照（submitted_by 服务端身份）",
    "bid.result": "登记开标/中标结果（recorded_by 服务端身份）",
    "sourcing.write": "维护寻源产品与指标规格（legacy 寻源域写）",
    # TASK-AI-BID-005 — External Agent Collaboration：外部 Agent 协同域六个独立
    # 权限点（最小授权）。Gate A（approve）与 Gate B（review）职责分离、相互独立；
    # platform_admin 为系统级、不自动获得租户 agent 权限（同 analysis.confirm）。
    "bid.agent.create": "创建外部 Agent 协同任务与上下文包",
    "bid.agent.approve": "Human Gate A：批准外部 Agent 任务外发（职责分离）",
    "bid.agent.dispatch": "派发/取消/重试外部 Agent 任务",
    "bid.agent.review": "Human Gate B：评审外部 Agent 返回结果（职责分离）",
    "bid.agent.import_draft": "把 Gate B 已接受结果导入为持久化 Draft",
    "bid.agent.read": "读取外部 Agent 任务/结果/上下文包/Provider",
    # TASK-AI-BID-006 — Proposal Generation Engine：方案生成编排域七个独立
    # 权限点（最小授权）。review（章节人工审核）与 execute（执行）职责分离；
    # platform_admin 为系统级、不自动获得租户 proposal_generation 权限。
    "bid.proposal_generation.read": "查看方案生成计划/章节任务/质量结果",
    "bid.proposal_generation.create": "创建方案生成计划与章节任务",
    "bid.proposal_generation.execute": "执行/调度/重试/取消章节生成任务",
    "bid.proposal_generation.review": "章节生成结果人工审核（接受/拒绝，职责分离）",
    "bid.proposal_generation.assemble": "组装已人工接受的章节为草稿方案",
    "bid.proposal_generation.quality": "运行方案质量门禁检查",
    "bid.proposal_generation.admin": "方案生成编排域管理（治理配置）",
    # Wave2 C-5.1（D-09）— MCP Tool Ecosystem：两个独立权限点（最小授权）。
    # mcp.read 覆盖工具目录/marketplace/版本历史/执行审计与工具调用；
    # mcp.manage 覆盖版本登记/弃用等工具定义写操作（治理面）。
    # platform_admin 为系统级、不自动获得租户 mcp 权限（同 analysis.confirm）。
    "mcp.read": "查看 MCP 工具目录/市场/版本历史与执行审计，并调用 MCP 工具",
    "mcp.manage": "登记/弃用 MCP 工具版本（工具定义写，治理面）",
    # Wave2 C-5.4（D-12）— Tenant Token Budget：租户月度 Token 预算治理面
    # （GET/PUT /api/ai/budget）。预算面为治理面，最小暴露——配置即支出
    # 管控，不设只读独立点；platform_admin 不自动获得租户 ai.budget 权限
    # （同 analysis.confirm 范式）。
    "ai.budget.manage": "管理租户月度 Token 预算（查看用量/配置限额，治理面）",
    # Wave2 C-5.6（D-14）— Context Intelligence 缓存失效：POST
    # /api/context/cache/invalidate 写端点。缓存读（GET /api/context/cache）
    # 不设权限点（只读 + 诚实空态，零敏感暴露）；失效操作为写治理面，
    # 最小暴露（镜像 ai.budget.manage 范式，platform_admin 不自动获得）。
    "context.cache.manage": "失效 Context Intelligence 项目上下文缓存（缓存写操作，治理面）",
    # C-5.7 存量缺口补齐 — Agent 执行 Human Gate：单条/批量 approve/reject 的
    # 独立权限点（最小授权）。AI 不得自行通过；与 quote.review / selection.review
    # 范式一致（单点覆盖 approve + reject 两类人工决策）。platform_admin 为
    # 系统级、不自动获得租户 agent.review（同 analysis.confirm）。
    "agent.review": "人工审核通过/驳回 Agent 执行结果（Human Gate，AI 不得自行通过）",
}

# 系统级独占权限点：只能由系统级角色（is_system=True）持有，
# 租户自定义角色【永远】不能获得（防 Self-Escalation 红线）。
SYSTEM_ONLY_PERMISSIONS = frozenset({"tenant.manage", "rbac.manage"})

# 系统级 platform_admin 默认拥有全部系统权限
PLATFORM_ADMIN_PERMISSIONS = frozenset(SYSTEM_PERMISSIONS)


# ----------------------------------------------------------------------
# 序列化助手
# ----------------------------------------------------------------------

def _role_dict(r: Role) -> dict:
    return {
        "id": r.id, "code": r.code, "name": r.name,
        "tenant_id": r.tenant_id, "is_system": r.is_system,
        "description": r.description, "created_at": r.created_at,
    }


def _permission_dict(p: Permission) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "description": p.description}


# ----------------------------------------------------------------------
# 初始化：确保系统级角色 / 权限存在（幂等，main 启动时调用）
# ----------------------------------------------------------------------

def ensure_system_rbac(db: Session) -> None:
    """确保 platform_admin 系统角色与全部系统权限存在。重复调用安全。"""
    # 权限点
    existing_perms = {p.code: p for p in db.query(Permission).all()}
    for code, name in SYSTEM_PERMISSIONS.items():
        if code not in existing_perms:
            p = Permission(code=code, name=name)
            db.add(p)
            existing_perms[code] = p
    db.flush()

    # 系统级 platform_admin 角色（全局唯一，is_system=True, tenant_id=None）
    sys_role = (db.query(Role)
                .filter(Role.is_system.is_(True), Role.code == PLATFORM_ADMIN)
                .first())
    if not sys_role:
        sys_role = Role(code=PLATFORM_ADMIN, name="平台管理员",
                        is_system=True, description="系统级角色：管理租户、RBAC 与全部业务")
        db.add(sys_role)
        db.flush()

    # 绑定全部系统权限到 platform_admin
    bound = {rp.permission_id for rp in db.query(RolePermission)
             .filter(RolePermission.role_id == sys_role.id).all()}
    for perm in db.query(Permission).all():
        if perm.id not in bound:
            db.add(RolePermission(role_id=sys_role.id, permission_id=perm.id))
    db.commit()


# ----------------------------------------------------------------------
# 租户自定义角色
# ----------------------------------------------------------------------

def create_role(db: Session, tenant_id: int, code: str, name: str,
                description: str = "") -> Role:
    """创建租户自定义角色（is_system=False）。

    唯一性：同租户内 code 唯一；允许与系统级角色同名（如 platform_admin），
    因为系统级角色 is_system=True 独立命名空间，租户自定义角色不共享系统角色权限。
    """
    code = (code or "").strip()
    name = (name or "").strip()
    if not code or not name:
        raise RbacError("角色编码与名称不能为空")
    get_tenant(db, tenant_id)
    # 同租户内 code 唯一（自定义角色之间不可重名）
    dup = (db.query(Role)
           .filter(Role.is_system.is_(False),
                   Role.tenant_id == tenant_id,
                   Role.code == code)
           .first())
    if dup:
        raise DuplicateRoleError(f"角色编码已存在: {code}")
    r = Role(code=code, name=name, tenant_id=tenant_id,
             is_system=False, description=description)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def get_role(db: Session, role_id: int) -> Role:
    r = db.query(Role).filter(Role.id == role_id).first()
    if not r:
        raise RoleNotFoundError(f"角色不存在: {role_id}")
    return r


def get_role_by_code(db: Session, code: str) -> Role | None:
    return db.query(Role).filter(Role.code == code).first()


def list_tenant_roles(db: Session, tenant_id: int) -> list[Role]:
    """列出某租户的自定义角色（不含系统级角色，除非显式单独查）。"""
    return (db.query(Role)
            .filter(Role.is_system.is_(False), Role.tenant_id == tenant_id)
            .order_by(Role.id).all())


def delete_role(db: Session, role_id: int) -> None:
    r = get_role(db, role_id)
    if r.is_system:
        raise RbacError("系统级角色不可删除")
    db.query(RolePermission).filter(RolePermission.role_id == r.id).delete()
    db.delete(r)
    db.commit()


# ----------------------------------------------------------------------
# 角色-权限绑定
# ----------------------------------------------------------------------

def assign_permission_to_role(db: Session, role_id: int, permission_code: str) -> None:
    r = get_role(db, role_id)
    if r.is_system:
        raise RbacError("系统级角色权限由系统预置，不可手动变更")
    # 【Self-Escalation 红线】系统独占权限点（tenant.manage / rbac.manage）
    # 不能授予租户自定义角色，防止普通租户用户自我提权。
    if permission_code in SYSTEM_ONLY_PERMISSIONS:
        raise RbacError(f"权限点 {permission_code} 为系统独占，不能授予租户自定义角色")
    p = db.query(Permission).filter(Permission.code == permission_code).first()
    if not p:
        raise PermissionNotFoundError(f"权限点不存在: {permission_code}")
    dup = (db.query(RolePermission)
           .filter(RolePermission.role_id == r.id,
                   RolePermission.permission_id == p.id)
           .first())
    if dup:
        raise RbacError("该角色已拥有此权限")
    db.add(RolePermission(role_id=r.id, permission_id=p.id))
    db.commit()


def revoke_permission_from_role(db: Session, role_id: int, permission_code: str) -> None:
    r = get_role(db, role_id)
    if r.is_system:
        raise RbacError("系统级角色权限由系统预置，不可手动变更")
    p = db.query(Permission).filter(Permission.code == permission_code).first()
    if not p:
        raise PermissionNotFoundError(f"权限点不存在: {permission_code}")
    db.query(RolePermission).filter(
        RolePermission.role_id == r.id,
        RolePermission.permission_id == p.id,
    ).delete()
    db.commit()


def role_permission_codes(db: Session, role_id: int) -> set[str]:
    """返回某角色拥有的全部权限点编码。"""
    r = get_role(db, role_id)
    if r.is_system and r.code == PLATFORM_ADMIN:
        return set(PLATFORM_ADMIN_PERMISSIONS)
    perms = (db.query(Permission)
             .join(RolePermission, RolePermission.permission_id == Permission.id)
             .filter(RolePermission.role_id == r.id)
             .all())
    return {p.code for p in perms}


# ----------------------------------------------------------------------
# 授权判定（Resource Authorization + Tenant Isolation）
# ----------------------------------------------------------------------

def _tenant_role_by_code(db: Session, tenant_id: int, code: str) -> Role | None:
    """在租户作用域内按 code 查找角色。

    安全语义：只匹配该租户的【自定义角色】（is_system=False）。
    系统级角色（如 platform_admin）永不通过 Membership 的 role_code 被解析，
    从而杜绝「租户用户用 role_code=platform_admin 获得系统级权限」。
    返回 None 表示该租户下不存在此角色。
    """
    return (db.query(Role)
            .filter(Role.is_system.is_(False),
                    Role.tenant_id == tenant_id,
                    Role.code == code)
            .first())


def permissions_of_user(db: Session, tenant_id: int, user_id: int) -> set[str]:
    """返回某用户在某租户下聚合的全部权限点（跨租户用户自动返回空集）。

    【隔离红线】系统级角色不参与租户用户授权；租户自定义角色即使
    code 与 platform_admin 相同，也只获得显式绑定的权限。
    """
    u = db.query(TenantUser).filter(TenantUser.id == user_id).first()
    if not u or u.tenant_id != tenant_id:
        return set()  # 用户不属于该租户 → 无权（Tenant Isolation）
    perms: set[str] = set()
    memberships = (db.query(Membership)
                   .filter(Membership.tenant_id == tenant_id,
                           Membership.user_id == user_id)
                   .all())
    for m in memberships:
        role = _tenant_role_by_code(db, tenant_id, m.role_code)
        if not role:
            continue
        perms |= role_permission_codes(db, role.id)
    return perms


def has_permission(db: Session, tenant_id: int, user_id: int,
                   permission_code: str) -> bool:
    """判断用户在某租户下是否拥有某权限（跨租户一律 False）。"""
    return permission_code in permissions_of_user(db, tenant_id, user_id)


def has_review_permission(db: Session, tenant_id: int, user) -> bool:
    """Human Gate 审批权限（``agent.review``）统一判定策略。

    已绑定 TenantUser 时只看真实 RBAC；纯 legacy 会话仅回退 admin/manager。
    成员关系由调用方预先验证，不能把一个伪造 User 对象当作已认证身份。
    """
    from identity_bridge import principal_id

    user_id = getattr(user, "id", None)
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return False
    tenant_user_id = principal_id(db, user_id, tenant_id)
    if tenant_user_id is not None:
        return has_permission(db, tenant_id, tenant_user_id, "agent.review")
    return getattr(user, "role", None) in ("admin", "manager")


@dataclass(frozen=True)
class ReviewContext:
    """审批操作的服务端授权结果，不接受客户端 actor/principal。"""

    tenant_id: int
    user: User
    principal: Optional[TenantUser]

    @property
    def actor(self) -> str:
        return self.user.username


def require_review_context(db: Session, tenant_id: Any, user: Any) -> ReviewContext:
    """验证真实用户、租户成员关系和审批权限，返回可信审批上下文。

    直接服务调用与 HTTP 入口使用同一条链路，没有自动/批量/管理员豁免。
    """
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise PermissionDeniedError("权限不足: 无效的审批租户")
    user_id = getattr(user, "id", None)
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise PermissionDeniedError("权限不足: 审批人不是已认证用户")
    persisted = db.get(User, user_id)
    membership = db.query(LegacyUserMembership).filter_by(
        user_id=user_id, tenant_id=tenant_id
    ).first()
    if persisted is None or membership is None:
        raise PermissionDeniedError("权限不足: 审批人不属于目标租户")
    from identity_bridge import resolve_principal

    principal = resolve_principal(db, persisted.id, tenant_id)
    if not has_review_permission(db, tenant_id, persisted):
        raise PermissionDeniedError("权限不足: 缺少 agent.review")
    return ReviewContext(tenant_id=tenant_id, user=persisted, principal=principal)


def assert_permission(db: Session, tenant_id: int, user_id: int,
                      permission_code: str) -> None:
    """授权判定：无权限则抛 PermissionDeniedError（Tenant Isolation 红线下默认拒绝）。"""
    if not has_permission(db, tenant_id, user_id, permission_code):
        raise PermissionDeniedError(
            f"权限不足: 用户 {user_id} 在租户 {tenant_id} 下缺少权限 {permission_code}")


def is_platform_admin(db: Session, user_id: int) -> bool:
    """判断用户是否为系统级 platform_admin。

    当前模型下，系统级角色不通过租户 Membership 分配，因此租户用户
    永远不是平台管理员；本函数仅在未来引入独立系统级成员机制时扩展。
    只要返回 True，必须确证该绑定指向 is_system=True 的系统角色。
    """
    from models import SystemRoleAssignment
    return db.query(SystemRoleAssignment.id).join(
        Role, SystemRoleAssignment.role_id == Role.id
    ).filter(SystemRoleAssignment.user_id == user_id,
             Role.is_system.is_(True), Role.tenant_id.is_(None),
             Role.code == PLATFORM_ADMIN).first() is not None


# ----------------------------------------------------------------------
# Wave-1 本地交付：租户业务管理员（biz_admin）最小授权（幂等、可复现、零迁移）
# ----------------------------------------------------------------------

# 租户业务管理员最小授权集：覆盖 canonical 核心投标旅程所需的全部租户作用域权限点。
# 不含任何系统独占权限点（tenant.manage / rbac.manage），杜绝自我提权。
BIZ_ADMIN_PERMISSIONS = frozenset({
    "project.read",
    "analysis.read",
    "selection.read", "selection.write", "selection.review", "selection.confirm",
    "quote.read", "quote.write", "quote.review", "quote.lock", "quote.snapshot",
    "bid_assembly.read", "bid_assembly.write", "bid_assembly.review", "bid_assembly.freeze",
    "commercial.read", "commercial.write",
    # Phase 38 — 项目时间控制 + 提醒/通知（防漏节点、防错过 deadline 的核心能力）。
    "milestone.read", "milestone.write", "reminder.read", "reminder.write",
    # Phase 39 — 递交物流 + 问询函（闭环阶段 20 与澄清沟通的产品承载）。
    "logistics.read", "logistics.write", "inquiry.read", "inquiry.write",
    # Phase 40 — 决策/提交/结果 与 legacy 寻源写（最小授权，服务端身份绑定）。
    "bid.decision", "bid.submit", "bid.result", "sourcing.write",
    # 知识资产中心（bid-knowledge）：知识资产查看/维护/人工审核。
    # review.accept 保留为「AI 结果人工接受」的既有语义；knowledge.approve 为
    # 知识资产终审（Human Accept：AI 不得自行通过）。
    "knowledge.read", "knowledge.write", "knowledge.approve",
    # Wave2 C-5.4（D-12）— Tenant Token Budget：预算治理面随租户业务管理员
    # 最小授权（启动期 provision 自动授予，根治 C-5.1 起手动授权不随新卷
    # 重建存活的缺口）。
    "ai.budget.manage",
    # Wave2 C-5.1（D-09）附带修复（D-12 ⑥实证）：mcp.read 补入 biz_admin
    # 最小授权集——local-prod 冒烟实证 biz_admin 调 /api/mcp/compositions
    # 403（C-5.1 起运行态缺口）；只读发现/调用面，不含 mcp.manage（治理写
    # 不随业务管理员自动授予）。
    "mcp.read",
    # Wave2 C-5.6（D-14）— Context Intelligence 缓存失效写端点随租户业务
    # 管理员最小授权（启动期 provision 自动授予）；缓存读端点无权限点
    # （只读诚实空态），invalidate 的 context.cache.manage 与 ai.budget.manage
    # 同为治理写面。
    "context.cache.manage",
    # Wave2 C-5.7（存量缺口补齐）— Agent 执行 Human Gate：单条/批量 approve/
    # reject 的独立权限点（最小授权，与 quote.review / selection.review 范式
    # 一致：单点覆盖 approve + reject 两类人工决策）。AI 不得自行通过；biz_admin
    # 作为租户业务管理员在启动期 provision 自动获得，确保存量租户审批链路不回归 403。
    "agent.review",
    # BP-SEC-POLICY-08（D1）：AI 生成是**有成本**的写动作，独立授权点；
    "ai.generate",
})


def provision_tenant_business_admin(
    db: Session,
    tenant_id: int,
    role_id: int,
    extra_permissions: Iterable[str] | None = None,
) -> dict:
    """幂等、可复现为某租户既有业务管理员角色授予最小 canonical 业务权限。

    不创建新角色 / 新权限点 / 新迁移；仅对缺失的权限点调用既有
    ``assign_permission_to_role``（内部、无 governor 口令要求，启动期适用）。

    - 角色必须为该租户的自定义角色（is_system=False），否则 fail closed。
    - 已绑定的权限点自动跳过（幂等）。

    ``extra_permissions``（租户级持久补授，2026-11-02 裁决）：
    为**指定租户**额外补授的权限点编码，用于满足「某租户业务管理员需要某项
    治理写权限，但不宜全局放开」的诉求——**不修改全局 ``BIZ_ADMIN_PERMISSIONS``**
    （那会影响所有租户），从而不推翻既有最小授权裁定（如 C-5.1 的
    「治理写不随业务管理员自动授予」）。补授在启动期随 provision 重放，
    因此能扛住卷重建（手工授权则不随重建存活）。

    安全约束（配置驱动的补授不得成为提权通道）：
      - 编码必须已存在于 Permission 表（未知编码拒绝，不中断整体 provision）；
      - 不得为系统独占权限点（``SYSTEM_ONLY_PERMISSIONS``），杜绝经配置自我提权。
      - 被拒绝的编码如实回传 ``rejected``，交由调用方记录告警。

    返回 {role_id, tenant_id, granted, already, rejected}。
    """
    role = get_role(db, role_id)
    if role.is_system:
        raise RbacError("biz_admin 不能是系统级角色")
    if role.tenant_id != tenant_id:
        raise RbacError(f"角色 {role_id} 不属于租户 {tenant_id}")

    known = {p.code for p in db.query(Permission).all()}
    rejected: list[str] = []
    extras: set[str] = set()
    for raw in (extra_permissions or []):
        code = (raw or "").strip()
        if not code:
            continue
        # 系统独占（tenant.manage / rbac.manage）永不通过补授下放 → 防自我提权
        if code in SYSTEM_ONLY_PERMISSIONS or code not in known:
            rejected.append(code)
            continue
        extras.add(code)

    existing = role_permission_codes(db, role.id)
    granted: list[str] = []
    already: list[str] = []
    for code in sorted(set(BIZ_ADMIN_PERMISSIONS) | extras):
        if code in existing:
            already.append(code)
            continue
        assign_permission_to_role(db, role.id, code)
        granted.append(code)
    return {
        "role_id": role.id,
        "tenant_id": role.tenant_id,
        "granted": granted,
        "already": already,
        "rejected": rejected,
    }
