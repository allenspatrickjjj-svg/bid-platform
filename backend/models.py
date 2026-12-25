"""核心数据模型：用户 / 会话 / 项目 / 招标文件 / 评分点 / 产品 / 指标 / 任务 / 问询函 / 方案模块 / 成本报价 / 中标结果。

TASK-007 新增租户域模型（Tenant / Organization / TenantUser / Membership），
为多租户数据隔离提供基础设施。历史业务表（users / projects / ...）保持不动，
租户归属通过独立的 resource_ownership 关联表表达（见 tenant.py）。
"""
import datetime

from sqlalchemy import (
    Table,
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)  # 登录名
    name = Column(String)                                   # 显示名
    role = Column(String, default="member")                 # admin / manager / member
    password_hash = Column(String, nullable=False)          # pbkdf2:salt$hash
    title = Column(String)                                  # 岗位（如：投标项目经理）
    # V1.0-35：是否要求下次登录先改密（首登强制 / admin 重置他人密码后置 True；自助改密成功置 False）
    must_change_password = Column(Boolean, nullable=False, default=False, server_default="0")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # 本表有两条到 users 的外键路径（user_id 与 bridge_bound_by），父侧同样必须
    # 显式指定关系所用的列，否则关系初始化时无法确定 join 条件。
    legacy_memberships = relationship(
        "LegacyUserMembership", back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="LegacyUserMembership.user_id")



class LegacyUserMembership(Base):
    """Existing User-to-Tenant membership and explicit identity bridge.

    ``tenant_user_id`` is server-owned and proves identity correspondence only.
    It never grants a tenant role, system role, or tool authorization.
    """
    __tablename__ = "legacy_user_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "tenant_id", name="uq_legacy_user_tenant"),
        UniqueConstraint("tenant_user_id", name="uq_legacy_membership_tenant_user"),
        ForeignKeyConstraint(
            ["tenant_user_id", "tenant_id"],
            ["tenant_users.id", "tenant_users.tenant_id"],
            name="fk_legacy_membership_tenant_user_tenant",
        ),
        CheckConstraint("role_code = 'member'", name="ck_legacy_membership_no_admin"),
        Index("ix_legacy_membership_tenant", "tenant_id"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tenant_user_id = Column(Integer, nullable=True)
    role_code = Column(String, nullable=False, default="member", server_default="member")
    # 本表有两条到 users 的外键路径（user_id 与 bridge_bound_by），必须显式
    # 指定关系所用的列，否则 SQLAlchemy 无法确定 join 条件。
    user = relationship("User", back_populates="legacy_memberships",
                        foreign_keys=[user_id])
    tenant_user = relationship("TenantUser")
    # 当前绑定的签发溯源（撤销时清空；完整历史在 identity_binding_events）。
    bridge_bound_at = Column(String)
    bridge_bound_by = Column(Integer, ForeignKey("users.id"), nullable=True)


class IdentityBindingEvent(Base):
    """身份绑定审计事件（append-only）。

    只记录「谁在何时把哪个 User+租户 绑/解绑到哪个 TenantUser」。
    事件行永不更新、永不删除——撤销以新增 revoke 事件表达，
    不使用 DELETE 或覆盖历史。
    """

    __tablename__ = "identity_binding_events"
    __table_args__ = (
        CheckConstraint("action IN ('bind', 'revoke')", name="ck_identity_binding_action"),
        Index("ix_identity_binding_scope", "user_id", "tenant_id"),
    )

    id = Column(Integer, primary_key=True)
    membership_id = Column(
        Integer, ForeignKey("legacy_user_memberships.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, nullable=False)
    tenant_id = Column(Integer, nullable=False)
    # 不设外键：审计行必须能存活于 TenantUser 被删除之后。
    tenant_user_id = Column(Integer, nullable=False)
    action = Column(String, nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reason = Column(Text)
    created_at = Column(String, nullable=False)


class AgentConfirmation(Base):
    """Phase 9.4 — 写工具的可信人工确认凭据（状态表）。

    生命周期：``issued`` →（服务端执行成功或失败都算已消费）``consumed``；
    过期判定按 ``expires_at`` 与服务端当前时间比较，过期行状态置 ``expired``。
    单次使用以条件 UPDATE（``status='issued'`` 才允许置 ``consumed``）保证并发安全。
    ``arguments_json`` 是**签发时刻的参数快照**：执行时只能用快照，
    客户端在执行阶段不能新增或改写任何参数。
    """

    __tablename__ = "agent_confirmations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('issued', 'consumed', 'expired', 'rejected')",
            name="ck_agent_confirmation_status"),
        Index("ix_agent_confirmation_principal", "tenant_id", "principal_id"),
    )

    id = Column(Integer, primary_key=True)
    confirmation_id = Column(String, unique=True, nullable=False)  # 对外凭据 id（uuid hex）
    tenant_id = Column(Integer, nullable=False)
    # TenantUser 主体 id；不设外键（与审计表同理：主体删除不影响凭据历史语义）。
    principal_id = Column(Integer, nullable=False)
    agent_id = Column(String, nullable=False)
    tool_name = Column(String, nullable=False)
    task_id = Column(String, nullable=False)
    arguments_json = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="issued")
    issued_at = Column(String, nullable=False)
    expires_at = Column(String, nullable=False)
    consumed_at = Column(String)
    request_id = Column(String)
    # Phase 10.4-G2 — 工作流绑定字段（ADR 决策2，可空；普通确认三列为 NULL，历史不回填）。
    # 使确认凭据绑定到「哪个 workflow 定义 / 哪次运行 / 哪个节点」，防凭据被挂到
    # 被改动的 DAG / 节点（与 principal/tenant/agent/tool/task_id/参数快照同源校验）。
    workflow_definition_hash = Column(String)
    workflow_run_id = Column(String)
    workflow_node_id = Column(String)


class AgentConfirmationEvent(Base):
    """Phase 9.4 — 确认凭据审计事件（append-only）。

    只记录「谁在何时为哪个 Agent/工具签发 / 消费 / 拒绝了哪个确认凭据」。
    事件行永不更新、永不删除——拒绝以新增 ``reject`` 事件表达。
    """

    __tablename__ = "agent_confirmation_events"
    __table_args__ = (
        CheckConstraint(
            "action IN ('issue', 'consume', 'reject')",
            name="ck_agent_confirmation_event_action"),
        Index("ix_agent_confirmation_event_scope",
              "tenant_id", "principal_id"),
    )

    id = Column(Integer, primary_key=True)
    confirmation_id = Column(String, nullable=False)
    tenant_id = Column(Integer, nullable=False)
    principal_id = Column(Integer, nullable=False)
    agent_id = Column(String, nullable=False)
    tool_name = Column(String, nullable=False)
    action = Column(String, nullable=False)
    detail = Column(Text)
    created_at = Column(String, nullable=False)


class SessionToken(Base):
    __tablename__ = "session_tokens"

    token = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # V1.0-36 会话生命周期：ISO 字符串（与 created_at 同为文本列，避免方言差异）。
    # expires_at 为空 = 该会话不强制过期（TTL=0 模式，或历史会话走 created_at 兜底）。
    expires_at = Column(String)
    last_seen_at = Column(String)                        # 最近一次成功认证时间（滑动续期基准）


class LegacyTenantOwned:
    """Legacy business ownership. Existing owner/assignee fields remain descriptive."""
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)


class Project(LegacyTenantOwned, Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    project_code = Column(String)
    tenderer = Column(String)          # 招标单位
    agency = Column(String)            # 代理机构
    budget = Column(Float)             # 项目预算（万元）
    bid_ceiling = Column(Float)        # 拦标价 / 最高限价（万元；与预算不同，是报价上限）
    deadline = Column(String)          # 投标截止时间
    open_time = Column(String)         # 开标时间
    stage = Column(String)             # 当前阶段
    status = Column(String)            # 项目状态
    risk_level = Column(String)        # 风险等级
    owner = Column(String)             # 负责人
    completion = Column(Integer, default=0)     # 完成度 %
    estimated_score = Column(Float, default=0)  # 预计得分
    description = Column(Text)         # 建设内容概况
    scale = Column(String)             # 建设规模
    days_left = Column(Integer, default=0)

    scores = relationship("ScoreItem", back_populates="project", cascade="all, delete-orphan")
    products = relationship("Product", back_populates="project", cascade="all, delete-orphan")
    tasks = relationship("BidTask", back_populates="project", cascade="all, delete-orphan")
    inquiries = relationship("Inquiry", back_populates="project", cascade="all, delete-orphan")
    schemes = relationship("SchemeModule", back_populates="project", cascade="all, delete-orphan")
    result = relationship("BidResult", back_populates="project", uselist=False, cascade="all, delete-orphan")
    cost = relationship("CostQuote", back_populates="project", uselist=False, cascade="all, delete-orphan")


class ScoreItem(LegacyTenantOwned, Base):
    __tablename__ = "score_items"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    category = Column(String)          # 技术 / 商务 / 价格
    name = Column(String)              # 评分点名称
    requirement = Column(Text)         # 评审要求
    max_score = Column(Float)
    target_score = Column(Float)
    current_score = Column(Float)
    strategy = Column(Text)            # 响应策略
    status = Column(String)            # 完成度状态
    # APPLY-01C：业务记录版本，用于 apply 乐观锁（与 review.version 无关）
    version = Column(Integer, nullable=False, default=0, server_default="0")

    project = relationship("Project", back_populates="scores")


class Product(LegacyTenantOwned, Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    name = Column(String)
    category = Column(String)
    brand = Column(String)
    model = Column(String)
    manufacturer = Column(String)
    quantity = Column(Integer, default=1)
    cost_price = Column(Float)         # 成本单价
    bid_price = Column(Float)          # 投标单价
    sourcing_status = Column(String)   # 寻源状态
    compared_count = Column(Integer, default=0)  # 已对比品牌数

    project = relationship("Project", back_populates="products")
    specs = relationship("ProductSpec", back_populates="product", cascade="all, delete-orphan")


class ProductSpec(LegacyTenantOwned, Base):
    __tablename__ = "product_specs"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"))
    spec_type = Column(String)         # 技术 / 功能 / 性能
    spec_name = Column(String)
    requirement_value = Column(String)  # 招标要求
    our_value = Column(String)          # 我方产品参数
    match_status = Column(String)       # 满足/优于/需确认/偏差/不满足/暂无

    product = relationship("Product", back_populates="specs")


class BidTask(LegacyTenantOwned, Base):
    __tablename__ = "bid_tasks"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    name = Column(String)
    assignee = Column(String)
    deadline = Column(String)
    status = Column(String)            # 未开始 / 进行中 / 已完成

    project = relationship("Project", back_populates="tasks")


class Inquiry(LegacyTenantOwned, Base):
    __tablename__ = "inquiries"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    source = Column(Text)              # 原文依据
    question = Column(Text)            # 问题
    understanding = Column(Text)       # 我方理解
    suggested = Column(Text)           # 建议询问内容
    status = Column(String)            # 待发函 / 待确认 / 已解决

    project = relationship("Project", back_populates="inquiries")


# TP-03：迁移归属记录（非业务模型，仅供 144010 判定列归属；随迁移创建/删除）
schema_column_provenance = Table(
    "schema_column_provenance", Base.metadata,
    Column("revision", String(32), primary_key=True),
    Column("object_type", String(32), primary_key=True),
    Column("object_name", String(160), primary_key=True),
    Column("created_at", String(32)),
)


class SchemeModule(LegacyTenantOwned, Base):
    __tablename__ = "scheme_modules"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    name = Column(String)              # 技术方案 / 技术指标 / 自主可控 ...
    category = Column(String)          # 技术 / 商务
    progress = Column(Integer, default=0)
    # TP-01：章节正文与业务版本（防并发静默覆盖）
    content = Column(Text)
    version = Column(Integer, default=0, nullable=False, server_default="0")
    updated_at = Column(String)
    applied_at = Column(String)

    project = relationship("Project", back_populates="schemes")


class CostQuote(LegacyTenantOwned, Base):
    __tablename__ = "cost_quotes"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    estimated_cost = Column(Float)
    current_quote = Column(Float)
    gross_profit = Column(Float)
    gross_margin = Column(Float)

    project = relationship("Project", back_populates="cost")


class BidResult(LegacyTenantOwned, Base):
    __tablename__ = "bid_results"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"))
    result = Column(String)            # 中标 / 未中标 / 流标 ...
    rank = Column(Integer)
    bid_amount = Column(Float)         # 中标金额（万元）
    purchase_unit = Column(String)
    agency = Column(String)
    score = Column(Float)
    reason = Column(Text)

    project = relationship("Project", back_populates="result")


class BidDocument(LegacyTenantOwned, Base):
    __tablename__ = "bid_documents"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    filename = Column(String)
    file_type = Column(String)
    status = Column(String)            # 待解析 / 已解析 / 解析失败
    uploaded_at = Column(String)
    engine = Column(String)            # llm / simulated
    content = Column(Text)             # 提取出的原始文本（截断保存）
    parsed_json = Column(Text)         # 解析结果 JSON


# =====================================================================
# TASK-007 — 租户域模型（Tenant / Organization / TenantUser / Membership）
# =====================================================================
# 说明：
# - 历史 `users` 表（admin/manager/member）为 V0.1 遗留单租户认证，冻结不改。
# - 本 TASK 新增独立的多租户域模型，与历史认证并行存在，互不侵入。
# - Tenant 数据隔离：所有租户资源通过 tenant_scope 解析 + resource_ownership
#   归属关联表表达，跨租户访问默认拒绝（见 backend/tenant.py）。
# - 资源归属：ResourceOwnership 用 (resource_type, resource_id, tenant_id)
#   三元组把任意业务资源挂到某个租户下，无需给每张历史表加列。


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False)     # 租户唯一编码
    name = Column(String, nullable=False)                  # 租户显示名
    description = Column(Text)
    status = Column(String, default="active")              # active / disabled
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    organizations = relationship("Organization", back_populates="tenant",
                                 cascade="all, delete-orphan")


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    code = Column(String, unique=True, nullable=False)     # 组织唯一编码
    name = Column(String, nullable=False)                  # 组织显示名
    description = Column(Text)
    status = Column(String, default="active")              # active / disabled
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    tenant = relationship("Tenant", back_populates="organizations")
    memberships = relationship("Membership", back_populates="organization",
                               cascade="all, delete-orphan")


class TenantUser(Base):
    """多租户用户实体（与历史 users 表并行，独立体系）。"""
    __tablename__ = "tenant_users"
    __table_args__ = (
        # Composite identity target lets the bridge enforce same-tenant linkage
        # in both SQLite and PostgreSQL. ``id`` remains the primary key.
        UniqueConstraint("id", "tenant_id", name="uq_tenant_user_id_tenant"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    username = Column(String, unique=True, nullable=False)  # 全局唯一登录名
    name = Column(String)
    password_hash = Column(String, nullable=False)          # pbkdf2:salt$hash（复用 auth.hash_password）
    title = Column(String)                                  # 岗位
    email = Column(String)
    status = Column(String, default="active")               # active / disabled
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    tenant = relationship("Tenant")
    memberships = relationship("Membership", back_populates="user",
                               cascade="all, delete-orphan")


class Membership(Base):
    """用户在某组织内的成员身份（归属该组织所属租户）。"""
    __tablename__ = "memberships"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("tenant_users.id"), nullable=False)
    role_code = Column(String, default="member")           # 组织内角色（TASK-008 扩展为 RBAC）
    joined_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    organization = relationship("Organization", back_populates="memberships")
    user = relationship("TenantUser", back_populates="memberships")


class ResourceOwnership(Base):
    """资源归属表：把任意业务资源挂到租户下，实现 Tenant Data Isolation。

    resource_type + resource_id 唯一标识一种资源；
    同一租户下不可重复绑定同一资源。
    """
    __tablename__ = "resource_ownership"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    resource_type = Column(String, nullable=False)          # 如 project / document
    resource_id = Column(Integer, nullable=False)           # 对应业务表主键
    owner_user_id = Column(Integer, ForeignKey("tenant_users.id"), nullable=True)  # 资源所有者
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# TASK-008 — RBAC / Authorization（Role / Permission / role_permissions）
# =====================================================================
# 说明：
# - Role 分为「系统级角色」（is_system=True，如 platform_admin）与
#   「租户自定义角色」（is_system=False）。
# - 【隔离红线】租户自定义角色即使 code/name 与 platform_admin 相同，
#   因其 is_system=False，也不得获得系统级权限（见 backend/rbac.py）。
# - Permission 为权限点；role_permissions 把权限绑定到角色。
# - 资源授权基于 Membership.role_code → Role(code) → Permission 判定，
#   且必须携带 tenant_id，跨租户默认拒绝。


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True)
    code = Column(String, nullable=False)                   # 角色编码（如 platform_admin / member）
    name = Column(String)                                   # 角色显示名
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True)  # 仅租户自定义角色有值
    is_system = Column(Boolean, default=False)              # True=系统级角色（全局），False=租户自定义
    description = Column(Text)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    permissions = relationship("Permission", secondary="role_permissions",
                               back_populates="roles")


class Permission(Base):
    __tablename__ = "permissions"

    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False)      # 权限点编码（如 project.create）
    name = Column(String)                                   # 权限点名称
    description = Column(Text)

    roles = relationship("Role", secondary="role_permissions",
                         back_populates="permissions")


class RolePermission(Base):
    """角色-权限关联表。"""
    __tablename__ = "role_permissions"

    id = Column(Integer, primary_key=True)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    permission_id = Column(Integer, ForeignKey("permissions.id"), nullable=False)


class SystemRoleAssignment(Base):
    """Server-owned assignment of an existing system Role to a legacy User."""
    __tablename__ = "system_role_assignments"
    __table_args__ = (UniqueConstraint("user_id", "role_id", name="uq_system_role_assignment"),
                      UniqueConstraint("role_id", name="uq_initial_system_role_owner"))
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    created_at = Column(String, nullable=False)


class TenantGovernanceGrant(Base):
    """Explicit tenant administration; independent of business RBAC roles."""
    __tablename__ = "tenant_governance_grants"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_tenant_governor"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)


class GovernanceEvent(Base):
    """Append-only security event; never contains passwords or bootstrap tokens."""
    __tablename__ = "governance_events"
    id = Column(Integer, primary_key=True)
    action = Column(String, nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True)
    target_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    target_id = Column(Integer, nullable=True)
    reason = Column(Text)
    created_at = Column(String, nullable=False)


# =====================================================================
# TASK-011 — RAG Foundation（KnowledgeBase / Document / Chunk）
# =====================================================================
# 说明：
# - 建立 知识库 → 文档 → 分块 → 嵌入 → 检索 → 权限过滤 → 上下文 链路。
# - Embedding 采用可注入的 provider 抽象（不硬编码具体模型，遵守架构红线）。
# - 【权限红线】检索结果必须经 Permission Filter 才进入 Context：
#   只允许检索「用户/任务被授权访问的文档」（配合 TASK-007 ResourceOwnership
#   与 TASK-010 KnowledgeContext.allowed_document_ids），不能让 AI 自行决定访问权。
# - 本阶段不实现 Workflow（TASK-012）。


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    # REPAIR-47A-08：知识库编码的唯一性必须限定在租户内。
    # 原实现为全局 unique，导致第二个租户永远无法创建同名默认库
    # （"知识库编码已存在: bid-experience" → 500），与 legacy_rag 的
    # 按租户编码约定（legacy-sources-{tenant_id}）语义冲突。
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_knowledge_base_tenant_code"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    code = Column(String, nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text)
    status = Column(String, default="active")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    documents = relationship("KnowledgeDocument", back_populates="knowledge_base",
                             cascade="all, delete-orphan")


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_type", "source_id",
                         name="uq_knowledge_document_legacy_source"),
        Index("ix_knowledge_document_legacy_source",
              "tenant_id", "source_type", "source_id"),
        # Phase 28 去重/幂等硬保证：同一 (tenant, solution, accepted final version)
        # 只沉淀一次。历史文档该组为 NULL，唯一约束对 NULL 不冲突。
        UniqueConstraint("tenant_id", "solution_id", "final_version",
                         name="uq_kb_accepted_final"),
    )

    id = Column(Integer, primary_key=True)
    knowledge_base_id = Column(Integer, ForeignKey("knowledge_bases.id"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    title = Column(String, nullable=False)
    source = Column(String)          # 来源（如上传文件 / 链接）
    source_type = Column(String)     # legacy source type; NULL for ordinary documents
    source_id = Column(Integer)      # legacy source primary key; NULL for ordinary documents
    content_hash = Column(String)    # stable fingerprint for idempotent re-indexing
    status = Column(String, default="active")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    # ---- Phase 28 — 已确认终稿沉淀溯源（Knowledge Deposit provenance） ----
    solution_id = Column(Integer, nullable=True)        # 来源方案
    final_version = Column(Integer, nullable=True)      # 被人工确认的终稿版本号
    originating_job_id = Column(Integer, nullable=True) # 来源 AI Job（外部执行）
    accepted_by = Column(String, nullable=True)         # 人工确认者（服务端推导身份）
    source_digest = Column(String, nullable=True)       # 权威结果 digest（ReviewResult）
    provenance = Column(Text, nullable=True)            # JSON：完整溯源链

    knowledge_base = relationship("KnowledgeBase", back_populates="documents")
    chunks = relationship("KnowledgeChunk", back_populates="document",
                          cascade="all, delete-orphan")


class KnowledgeChunk(Base):
    """文档分块，附带嵌入向量（由 EmbeddingProvider 生成）。

    embedding 以 JSON 数组文本存储（跨 SQLite/PostgreSQL 的精确检索基线）。
    """
    __tablename__ = "knowledge_chunks"

    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("knowledge_documents.id"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    chunk_index = Column(Integer, default=0)
    content = Column(Text, nullable=False)
    embedding = Column(Text)         # JSON 数组文本，如 "[0.1,0.2,...]"
    metadata_json = Column(Text)     # 分块元信息（可选）

    document = relationship("KnowledgeDocument", back_populates="chunks")


# =====================================================================
# W2-C01 — Knowledge Traceability（AI 知识飞轮溯源追踪层）
# =====================================================================
# 定位与设计红线：
# - 本实体是【溯源追踪层】，而非第二知识权威。既有 KnowledgeBase /
#   KnowledgeDocument / KnowledgeChunk 仍是唯一知识权威。
# - 本表以【只读外键】引用 canonical 业务实体
#   （ExternalExecutionAttempt / ResultReview / KnowledgeDocument /
#   业务上下文引用 JSON），【不复制业务数据】，绝不构成第二业务数据源。
# - 【人工门禁】human_approval_state 未经 ACCEPTED 前，knowledge_document_id
#   （最终沉淀到企业知识库的引用）必须保持 NULL；只有经人工 Accept 后才可
#   建立 link（类比 flywheel.deposit_knowledge(confirmed=True) 门禁）。
# - 【租户隔离】tenant_id NOT NULL + FK，跨租户默认拒绝（fail closed）。
# - 【审计集成】create / update / approve / reject / link 每一次状态变迁
#   都由服务层写 AuditLog（见 backend/knowledge_traceability.py）。
# - 【去重/幂等】同一租户内同一 source_execution_id 只许一条溯源记录。

class KnowledgeTrace(Base):
    """AI 执行结果 → 人工确认 → 业务结果 → 知识溯源追踪。

    字段对应 C01 六项能力：
    1. 溯源模型：source_execution_id / provider / model / capability /
       human_approval_state / business_context_reference / knowledge_lineage
    2. 溯源链：created_at / version / review_status
    3. 租户隔离：tenant_id（NOT NULL + FK）
    4. 人工门禁：human_approval_state（PENDING → ACCEPTED | REJECTED）
    5. 审计集成：由服务层记录 AuditLog
    6. 只读权威：source_execution_id / review_id / knowledge_document_id
       均为只读外键引用，业务上下文以 JSON 引用而非复制。
    """
    __tablename__ = "knowledge_traces"
    __table_args__ = (
        # 去重/幂等：同一租户内，同一个 AI 执行结果只允许一条溯源追踪。
        UniqueConstraint("tenant_id", "source_execution_id",
                         name="uq_knowledge_trace_execution"),
        Index("ix_knowledge_trace_tenant_exec", "tenant_id", "source_execution_id"),
        Index("ix_knowledge_trace_tenant_state", "tenant_id", "human_approval_state"),
        CheckConstraint(
            "human_approval_state IN ('PENDING', 'ACCEPTED', 'REJECTED')",
            name="ck_knowledge_trace_approval_state"),
        CheckConstraint(
            "review_status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_knowledge_trace_review_status"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)

    # ---- 只读溯源引用（canonical authority，不复制业务数据） ----
    source_execution_id = Column(
        Integer, ForeignKey("external_execution_attempts.id"), nullable=False)
    review_id = Column(
        Integer, ForeignKey("result_reviews.id"), nullable=True)  # 人工确认记录（只读）
    knowledge_document_id = Column(
        Integer, ForeignKey("knowledge_documents.id"), nullable=True)  # 沉淀产物（门禁后）

    # ---- Provenance 描述子（创建时捕获一次，非第二数据源） ----
    provider = Column(String, nullable=True)
    model = Column(String, nullable=True)
    capability = Column(String, nullable=True)

    # ---- 人工门禁状态 ----
    human_approval_state = Column(String, nullable=False, default="PENDING")

    # ---- 业务上下文只读引用（JSON：solution_id/tender_id/project_id 等引用） ----
    business_context_reference = Column(Text, nullable=True)

    # ---- 知识血缘（JSON：lineage 图；上游来源 / 版本关系） ----
    knowledge_lineage = Column(Text, nullable=True)

    # ---- 版本 / 审核状态 ----
    version = Column(Integer, nullable=False, default=1)
    review_status = Column(String, nullable=False, default="PENDING")

    # ---- 审计锚点 ----
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    created_by = Column(String, nullable=True)   # 操作者标识（服务端推导）
    updated_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    # ---- W2-C02: Retrieval Snapshot（Citation Traceability for RAG） ----
    # 存储 RAG 检索时的分块 ID 列表 + 得分，用于引用溯源与质量评估（JSON 数组文本）
    source_snapshot = Column(Text, nullable=True, comment="RAG retrieval snapshot: list of chunk IDs + scores")


# =====================================================================
# TASK-012 — Workflow / AI Job Core（AIJob）
# =====================================================================
# 说明：
# - 建立统一的 AI Job：一次可追踪的 AI 执行任务单元。
# - 状态机：pending → running → completed | failed | cancelled | awaiting_review。
# - 【AI 输出安全】Job 结果 result_json 为 AI Recommendation（推荐），
#   不等于最终业务版本；人工确认在后续 TASK-024 落地，本阶段仅暂存结果。
# - tenant_id 归属 + 状态迁移校验在 backend/job.py。
# - 本阶段只建 Job 核心，不实现具体业务工作流（TASK-013+ 业务域）。


class AIJob(Base):
    __tablename__ = "ai_jobs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    job_type = Column(String, nullable=False)      # 任务类型（如 tender_analysis / ai_review）
    capability = Column(String)                    # 关联的 AI 能力 id
    status = Column(String, default="pending")     # pending/running/completed/failed/cancelled/awaiting_review
    priority = Column(Integer, default=0)
    input_json = Column(Text)                      # 任务输入（结构化）
    result_json = Column(Text)                     # AI 结果（Recommendation，非最终版本）
    error_message = Column(Text)                   # 失败原因（白名单化，不含敏感信息）
    idempotency_key = Column(String)                # 幂等键（由 launcher 提供，用于 database-level 唯一约束）
    # REPAIR-28 / ADR-F：项目归属（nullable；无法确定时留空，绝不猜测）
    biz_project_id = Column(Integer)
    tender_id = Column(Integer)
    source = Column(String)
    created_by = Column(String)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    started_at = Column(String)
    finished_at = Column(String)


# =====================================================================
# TASK-013 — Enterprise / Project Domain（多租户业务域）
# =====================================================================
# 说明：
# - 建立 企业(Enterprise) → 组织(Organization) → 项目(Project) → 项目成员(ProjectMember)
#   的多租户业务域模型。
# - 与 legacy `projects` 表（V0.1 单体业务）**并存但不混用**：本模型是
#   多租户业务域的基础（TASK-013），供 TASK-014+（Tender/Document 等）演进。
# - 所有业务实体携带 tenant_id，跨租户默认拒绝（见 backend/enterprise.py）。
# - 项目资源可通过 TASK-007 ResourceOwnership 显式挂到租户下。


class Enterprise(Base):
    """企业（业务域顶层实体，隶属于某租户）。"""
    __tablename__ = "enterprises"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    code = Column(String, unique=True, nullable=False)   # 企业唯一编码
    name = Column(String, nullable=False)                # 企业名称
    industry = Column(String)                            # 所属行业
    scale = Column(String)                               # 规模
    description = Column(Text)
    status = Column(String, default="active")            # active / disabled
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class BizProject(Base):
    """多租户业务项目（与 legacy projects 表并存，互不冲突）。

    类名用 BizProject 避免与 legacy `Project`（V0.1 单体业务）重名冲突。
    """
    __tablename__ = "biz_projects"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    enterprise_id = Column(Integer, ForeignKey("enterprises.id"), nullable=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=True)
    code = Column(String)                                # 项目编码（租户内建议唯一）
    name = Column(String, nullable=False)                # 项目名称
    description = Column(Text)
    status = Column(String, default="active")            # active / archived / closed
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    members = relationship("ProjectMember", back_populates="project",
                           cascade="all, delete-orphan")


class ProjectMember(Base):
    """项目成员：把多租户用户(TenantUser)加入项目。"""
    __tablename__ = "project_members"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("tenant_users.id"), nullable=False)
    role_code = Column(String, default="member")         # 项目内角色（TASK-008 RBAC 关联）
    joined_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    project = relationship("BizProject", back_populates="members")


# =====================================================================
# TASK-014 — Tender / Document Domain（招标业务域）
# =====================================================================
# 说明：
# - 建立 Tender → TenderDocument → TenderSection → Requirement 的招标业务域，
#   关联 TASK-013 的 BizProject（多租户）。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/tender.py）。
# - Deadline 作为 Tender 的属性字段（bid_deadline / open_time）。


class Tender(Base):
    """招标项目（多租户业务域，关联 BizProject）。"""
    __tablename__ = "tenders"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)
    code = Column(String)                                # 招标编号
    title = Column(String, nullable=False)               # 招标名称
    tenderer = Column(String)                            # 招标单位
    agency = Column(String)                              # 代理机构
    budget = Column(Float)                               # 预算（万元）
    bid_deadline = Column(String)                        # 投标截止时间（Deadline）
    open_time = Column(String)                           # 开标时间
    description = Column(Text)
    status = Column(String, default="draft")             # draft/analyzing/active/closed
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    documents = relationship("TenderDocument", back_populates="tender",
                             cascade="all, delete-orphan")


class TenderDocument(Base):
    """招标文件文档。"""
    __tablename__ = "tender_documents"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    title = Column(String, nullable=False)
    file_type = Column(String)                           # 招标文件/澄清/补遗...
    status = Column(String, default="pending")           # pending/parsing/parsed/failed
    content = Column(Text)                               # 提取文本（截断保存）
    uploaded_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    tender = relationship("Tender", back_populates="documents")
    sections = relationship("TenderSection", back_populates="document",
                            cascade="all, delete-orphan")


class TenderSection(Base):
    """招标文件章节。"""
    __tablename__ = "tender_sections"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    document_id = Column(Integer, ForeignKey("tender_documents.id"), nullable=True)
    title = Column(String, nullable=False)               # 章节标题
    order_index = Column(Integer, default=0)
    content = Column(Text)

    document = relationship("TenderDocument", back_populates="sections")
    requirements = relationship("Requirement", back_populates="section",
                                cascade="all, delete-orphan")


class Requirement(Base):
    """招标要求（从章节中提取的评审/资格/技术/商务要求）。"""
    __tablename__ = "requirements"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    section_id = Column(Integer, ForeignKey("tender_sections.id"), nullable=True)
    category = Column(String, default="technical")       # technical/business/qualification/disqualification
    name = Column(String, nullable=False)                # 要求名称
    content = Column(Text)                               # 要求内容
    requirement_type = Column(String, default="must")    # must/should/optional
    source_ref = Column(String)                          # 原文位置引用；disqualification=废标/否决条款自查项（Phase 56）
    # Phase 59：废标自查项人工核对闭环。仅 category=disqualification 行可写，
    # 且只能由人工经 PATCH 端点设置；解析/simulated 落库路径绝不写这三列。
    # check_status: unchecked（未核）/ satisfied（满足）/ unsatisfied（不满足）。
    check_status = Column(String, default="unchecked", nullable=False, server_default="unchecked")
    checked_by = Column(String, nullable=True)           # 核对人（服务端由身份主体派生，禁客户端传入）
    checked_at = Column(String, nullable=True)           # 最近一次核对时间（服务端生成）

    section = relationship("TenderSection", back_populates="requirements")


# =====================================================================
# TASK-015 — Scoring System（评分系统）
# =====================================================================
# 说明：
# - 建立 招标文件 → 评分卡(ScoreCard) → 评分项(ScoreItem，含 Weight 权重)
#   → 得分条件(关联 Requirement) → 证明材料(Evidence)。
# - ScoreCard 关联 Tender；ScoreItem 关联 ScoreCard，weight 为权重，
#   max_score/current_score/target_score 为评分值。
# - Evidence 关联 ScoreItem（证明材料）。
# - 【AI 输出安全】current_score/预估得分为 AI 评估推荐，不等于人工最终确认
#   （人工确认在 TASK-024）。权重校验与加权得分计算在 backend/scoring.py。
# - 全部携带 tenant_id，跨租户默认拒绝。


class ScoreCard(Base):
    """评分卡（关联招标 Tender）。"""
    __tablename__ = "score_cards"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    name = Column(String, nullable=False)                # 评分卡名称
    description = Column(Text)
    total_score = Column(Float, default=100.0)           # 总分
    status = Column(String, default="draft")             # draft/active/archived
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    items = relationship("BizScoreItem", back_populates="score_card",
                         cascade="all, delete-orphan")


class BizScoreItem(Base):
    """评分项：含权重(weight)、得分条件(关联 Requirement)、分值。

    类名用 BizScoreItem 避免与 legacy `ScoreItem`（tablename=score_items）重名冲突。
    """
    __tablename__ = "score_items_v2"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    score_card_id = Column(Integer, ForeignKey("score_cards.id"), nullable=False)
    requirement_id = Column(Integer, ForeignKey("requirements.id"), nullable=True)  # 得分条件来源
    category = Column(String, default="technical")       # technical/business/price
    name = Column(String, nullable=False)                # 评分项名称
    weight = Column(Float, default=0.0)                  # 权重（Weight）
    max_score = Column(Float, default=0.0)               # 满分
    target_score = Column(Float)                         # 目标分
    current_score = Column(Float, default=0.0)           # 当前/预估分（AI 推荐）
    status = Column(String, default="pending")           # pending/draft/scored
    evidence_note = Column(Text)                         # 得分依据说明

    score_card = relationship("ScoreCard", back_populates="items")
    evidences = relationship("Evidence", back_populates="score_item",
                             cascade="all, delete-orphan")


class Evidence(Base):
    """证明材料：支撑评分项的得分依据。"""
    __tablename__ = "evidences"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=False)
    title = Column(String, nullable=False)               # 证据标题
    content = Column(Text)                               # 证据内容/说明
    source = Column(String)                              # 来源（文档/链接/上传）
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    score_item = relationship("BizScoreItem", back_populates="evidences")


# =====================================================================
# TASK-016 — Tender Strategy（投标策略）
# =====================================================================
# 说明：
# - 建立 Opportunity / Risk / Strength / Weakness（SWOT）+ Strategy +
#   Competitive Strategy 的投标策略域。
# - 承接 TASK-014 Tender（策略归属招标）与 TASK-015 Scoring
#   （策略可针对具体评分项 BizScoreItem 给出响应方向）。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/strategy.py）。
# - 【边界】不实现 TASK-017 Solution Workspace（Chapter/Section/
#   Requirement Mapping/AI Draft/Human Edit/Version 均属后续）。


class TenderStrategy(Base):
    """投标策略：针对某招标的综合投标策略。"""
    __tablename__ = "tender_strategies"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    name = Column(String, nullable=False)                # 策略名称
    summary = Column(Text)                               # 策略概述
    competitive_strategy = Column(String, default="balanced")  # 竞争策略（Competitive Strategy）
    status = Column(String, default="draft")             # draft/active/archived
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 12.2 — Strategy Provenance（来源追溯）
    source_type = Column(String, nullable=False, default="human", server_default="human")
    source_ref = Column(String)                          # 来源引用说明（可空）
    created_by = Column(String)                          # 创建者标识（可空）

    opportunities = relationship("Opportunity", back_populates="strategy",
                                 cascade="all, delete-orphan")
    risks = relationship("Risk", back_populates="strategy",
                         cascade="all, delete-orphan")
    strengths = relationship("Strength", back_populates="strategy",
                             cascade="all, delete-orphan")
    weaknesses = relationship("Weakness", back_populates="strategy",
                              cascade="all, delete-orphan")


class Opportunity(Base):
    """机会点（SWOT 之 O）。"""
    __tablename__ = "opportunities"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    content = Column(Text, nullable=False)               # 机会描述
    source = Column(String)                              # 来源（如评分项/市场）
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)  # 承接 TASK-015
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 12.2 — Strategy Provenance（来源追溯）
    source_type = Column(String, nullable=False, default="human", server_default="human")
    source_ref = Column(String)                          # 来源引用说明（可空）
    created_by = Column(String)                          # 创建者标识（可空）

    strategy = relationship("TenderStrategy", back_populates="opportunities")


class Risk(Base):
    """风险点（SWOT 之 R，含威胁）。"""
    __tablename__ = "risks"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    content = Column(Text, nullable=False)               # 风险描述
    level = Column(String, default="medium")             # high/medium/low
    mitigation = Column(Text)                            # 应对措施
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 12.2 — Strategy Provenance（来源追溯）
    source_type = Column(String, nullable=False, default="human", server_default="human")
    source_ref = Column(String)                          # 来源引用说明（可空）
    created_by = Column(String)                          # 创建者标识（可空）

    strategy = relationship("TenderStrategy", back_populates="risks")


class Strength(Base):
    """优势（SWOT 之 S）。"""
    __tablename__ = "strengths"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    content = Column(Text, nullable=False)               # 优势描述
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 12.2 — Strategy Provenance（来源追溯）
    source_type = Column(String, nullable=False, default="human", server_default="human")
    source_ref = Column(String)                          # 来源引用说明（可空）
    created_by = Column(String)                          # 创建者标识（可空）

    strategy = relationship("TenderStrategy", back_populates="strengths")


class Weakness(Base):
    """劣势（SWOT 之 W）。"""
    __tablename__ = "weaknesses"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    content = Column(Text, nullable=False)               # 劣势描述
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 12.2 — Strategy Provenance（来源追溯）
    source_type = Column(String, nullable=False, default="human", server_default="human")
    source_ref = Column(String)                          # 来源引用说明（可空）
    created_by = Column(String)                          # 创建者标识（可空）

    strategy = relationship("TenderStrategy", back_populates="weaknesses")


# =====================================================================
# Phase 12.4 — Capability Matching（企业能力 → 策略）
# =====================================================================
# 设计红线：**事实能力 ≠ AI 推断**。
# - ``evidence_type=human_fact``   企业事实（须有核实人 verified_by），可被策略消费；
# - ``evidence_type=ai_inference`` AI 推断，**永远不得作为企业事实进入策略**。


class EnterpriseCapability(Base):
    """企业能力（资质 / 业绩 / 技术 / 服务 / 人力 / 财务）。

    Phase 12.4：作为「企业能力 → 策略」的可信输入源；策略侧只允许消费
    ``evidence_type=human_fact`` 且已核实的能力行。
    """
    __tablename__ = "enterprise_capabilities"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    enterprise_id = Column(Integer, ForeignKey("enterprises.id"), nullable=False)
    category = Column(String, default="qualification")   # qualification/performance/technical/service/manpower/financial
    name = Column(String, nullable=False)                # 能力名称
    level = Column(String)                               # 等级 / 规模描述
    valid_until = Column(String)                         # 有效期（ISO 日期，可空）
    evidence_ref = Column(String)                        # 证据引用（证书编号 / 知识库文档）
    evidence_type = Column(String, nullable=False, default="human_fact",
                            server_default="human_fact")  # human_fact / ai_inference
    verified_by = Column(String)                         # 核实人（human_fact 必填）
    verified_at = Column(String)                         # 核实时刻
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class TenderStrategyVersion(Base):
    """策略版本快照（Phase 12.5a）：**append-only，永不覆盖**。

    语义对齐 SolutionVersion（方案域既有版本化范式）：每次策略进入新状态
    （提交 / 批准）生成一个快照版本，正文与 SWOT 一并固化，供后续
    Strategy→Solution/Agent 消费时明确「消费的是哪一版策略」。

    红线：AI Recommendation ≠ Approved Strategy
    ——只有显式人工批准（`approve`）才产生 ``status=approved`` 的快照。
    """
    __tablename__ = "tender_strategy_versions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    version_no = Column(Integer, nullable=False)          # 递增版本号
    status = Column(String, nullable=False)               # 快照时刻的策略状态（submitted/approved）
    payload_json = Column(Text, nullable=False)           # 策略字段 + SWOT 全景快照
    note = Column(String)                                 # 版本说明（如 "提交评审" / "人工批准"）
    created_by = Column(String)                           # 操作者标识
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# TASK-017 — Solution Workspace（方案工作区）
# =====================================================================
# 说明：
# - 建立  Solution → Chapter → Section → Requirement Mapping
#        → AI Draft / Human Edit → Version  的方案工作区。
# - 【Requirement Mapping】真正关联 TASK-014 `Requirement`（requirement_id FK），
#   不复制出另一套 Requirement。
# - 【边界】Solution 继承 Tenant / Tender 边界（Tender 关联 BizProject）；
#   Solution 可只读引用 TASK-015 BizScoreItem / TASK-016 TenderStrategy，
#   但不反向修改评分规则或策略。
# - 【AI Draft ≠ Human Edit ≠ Final】正文由 SolutionContent 承载，
#   content_type 区分 ai_draft / human_edit / final；版本由 SolutionVersion 表达演进，
#   不简单覆盖正文；人工修改（human_edit）不被后续 AI 操作无条件覆盖。
# - 类名用 Solution* 前缀，独立表名，与 legacy `SchemeModule`（V0.1 方案模块）
#   及 TASK-014 `TenderSection` 互不冲突。
# - 【边界】不实现 TASK-018 完整 Tender Operations Loop / TASK-019 AI Review /
#   TASK-020 Score Simulation；不触碰 MCP / WorkBuddy / External AI Execution。


class Solution(Base):
    """投标技术方案（多租户业务域，关联 Tender）。"""
    __tablename__ = "solutions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=True)  # 只读引用 TASK-016
    name = Column(String, nullable=False)                # 方案名称
    description = Column(Text)
    status = Column(String, default="draft")             # draft/in_progress/under_review/finalized
    current_version = Column(Integer, default=0)         # 当前版本号
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    chapters = relationship("SolutionChapter", back_populates="solution",
                            cascade="all, delete-orphan")
    versions = relationship("SolutionVersion", back_populates="solution",
                            cascade="all, delete-orphan")


class SolutionChapter(Base):
    """方案章节。"""
    __tablename__ = "solution_chapters"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=False)
    title = Column(String, nullable=False)
    order_index = Column(Integer, default=0)

    solution = relationship("Solution", back_populates="chapters")
    sections = relationship("SolutionSection", back_populates="chapter",
                            cascade="all, delete-orphan")


class SolutionSection(Base):
    """方案小节，承载版本化正文。"""
    __tablename__ = "solution_sections"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    chapter_id = Column(Integer, ForeignKey("solution_chapters.id"), nullable=False)
    title = Column(String, nullable=False)
    order_index = Column(Integer, default=0)

    chapter = relationship("SolutionChapter", back_populates="sections")
    mappings = relationship("SolutionRequirementMapping", back_populates="section",
                            cascade="all, delete-orphan")
    contents = relationship("SolutionContent", back_populates="section",
                            cascade="all, delete-orphan")


class SolutionRequirementMapping(Base):
    """需求映射：把方案小节映射到 TASK-014 的真实 Requirement（requirement_id FK）。

    绝不复制 Requirement 内容，只保存引用。
    """
    __tablename__ = "solution_requirement_mappings"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=False)
    section_id = Column(Integer, ForeignKey("solution_sections.id"), nullable=False)
    requirement_id = Column(Integer, ForeignKey("requirements.id"), nullable=False)  # 真实关联 TASK-014
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)  # 只读引用 TASK-015
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    section = relationship("SolutionSection", back_populates="mappings")


class SolutionContent(Base):
    """版本化正文（AI Draft / Human Edit / Final 由 content_type 区分）。

    - ai_draft：AI 生成的草稿。
    - human_edit：人工修改的正文。
    - final：经人工确认的最终版本。
    【保护】human_edit 状态的内容不会被后续 AI 操作无条件覆盖；
    新 AI Draft 必须作为新版本，不覆盖既有 human_edit。
    """
    __tablename__ = "solution_contents"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    section_id = Column(Integer, ForeignKey("solution_sections.id"), nullable=False)
    content_type = Column(String, nullable=False)        # ai_draft / human_edit / final
    content = Column(Text, nullable=False)               # 正文
    version_no = Column(Integer, default=0)              # 版本号
    source = Column(String, default="ai")                # ai / human
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    section = relationship("SolutionSection", back_populates="contents")


class SolutionVersion(Base):
    """方案版本演进记录：每次内容变更生成一个新版本快照，不覆盖正文。"""
    __tablename__ = "solution_versions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=False)
    version_no = Column(Integer, nullable=False)         # 递增版本号
    content_type = Column(String, default="ai_draft")    # 本版本的类型
    note = Column(String)                                # 版本说明（如 "AI 草稿 v1" / "人工修订"）
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    solution = relationship("Solution", back_populates="versions")


# =====================================================================
# TASK-019 — AI Review（AI 评审）
# =====================================================================
# 说明：
# - 建立版本化、结构化、可定位、可持久化的 AI Review。
# - ReviewResult 绑定 tenant / tender / solution / solution_version，
#   ReviewIssue 记录单条问题（severity/category/location/requirement/
#   evidence/suggestion/status）。
# - Review 是 Recommendation，不等于最终人工决定；不自动写入 Final Solution。
# - 至少覆盖：招标要求覆盖率 / 评分项覆盖率 / 技术参数符合度 / 方案完整性 /
#   前后矛盾 / 缺项 / 风险 / 禁限项 / 格式要求 / 商务要求。
# - 【边界】不实现 TASK-020 评分模拟（无 expected_score/score_range/loss）。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/review.py）。


class ReviewResult(Base):
    """一次 AI 评审结果（绑定方案 + 方案版本）。"""
    __tablename__ = "review_results"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=False)
    solution_version = Column(Integer, default=0)        # 评审针对的方案版本
    summary = Column(Text)                               # 评审总结
    source_job_id = Column(Integer, nullable=True)        # server-validated AIJob.id
    source_result_digest = Column(String, nullable=True)  # 外部结果 canonical JSON SHA-256
    execution_mode = Column(String, default="simulated") # ai / simulated
    status = Column(String, default="open")              # open / resolved（Recommendation）
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    issues = relationship("ReviewIssue", back_populates="review_result",
                          cascade="all, delete-orphan")


class ReviewIssue(Base):
    """单条评审问题。"""
    __tablename__ = "review_issues"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    review_id = Column(Integer, ForeignKey("review_results.id"), nullable=False)
    severity = Column(String, default="medium")          # critical / high / medium / low
    category = Column(String, nullable=False)            # requirement_coverage/parameter/consistency/missing/risk/prohibited/format/business...
    location = Column(String)                            # 定位（章节/小节）
    requirement_id = Column(Integer, ForeignKey("requirements.id"), nullable=True)  # 关联 TASK-014
    evidence = Column(Text)                              # 依据
    suggestion = Column(Text)                            # 建议
    status = Column(String, default="open")              # open / resolved（Recommendation）
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    review_result = relationship("ReviewResult", back_populates="issues")


# =====================================================================
# TASK-020 — Score Simulation（评分模拟）
# =====================================================================
# 说明：
# - 建立 ScoreSimulation：基于 方案(Solution) + 评分项(ScoreItems) + 评审(ReviewResult)
#   → 评分模拟。
# - 输出：预计得分(expected_score)、得分区间(score_range)、失分项(loss_items)、
#   高风险项(risk_items)、提升建议(improvements)。
# - 链路：方案 → AI Score → Loss Items → Risk Items → Improvement → Re-score。
# - ScoreSimulation 绑定 tenant / tender / solution / solution_version；
#   Re-score 生成新 Simulation（version 递增），不覆盖历史。
# - 预计得分是 AI 预估 Recommendation，不等于最终中标；不写 Final Solution。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/simulation.py）。


class ScoreSimulation(Base):
    """一次评分模拟结果。"""
    __tablename__ = "score_simulations"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=False)
    solution_version = Column(Integer, default=0)        # 模拟针对的方案版本
    review_id = Column(Integer, ForeignKey("review_results.id"), nullable=True)  # 关联 TASK-019
    expected_score = Column(Float, default=0.0)          # 预计得分
    score_range_min = Column(Float, default=0.0)         # 得分区间下限
    score_range_max = Column(Float, default=0.0)         # 得分区间上限
    loss_items = Column(Text)                            # 失分项 JSON 列表
    risk_items = Column(Text)                            # 高风险项 JSON 列表
    improvements = Column(Text)                          # 提升建议 JSON 列表
    strategy_impact = Column(Text)                       # Phase 12.6 策略执行前/后预估 JSON（只读消费已批准策略快照）
    execution_mode = Column(String, default="simulated") # ai / simulated
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# TASK-024 — External Result Pipeline（外部结果人工确认）
# =====================================================================
# 说明：
# - 建立 ResultReview：记录对 AI 外部执行结果的【人工确认】决策。
# - 链路：WorkBuddy submit_result → AI Job → Result → AI Review →
#   Score Simulation → Human Review → Accept / Reject / Revise。
# - 【AI Recommendation ≠ Final Version】AI 结果是 Recommendation；
#   只有人工 accept 后才生成 Final Version（写 Solution final 内容，
#   经 TASK-017 write_content 的人工确认机制）。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/result_pipeline.py）。


class ResultReview(Base):
    """人工对 AI 执行结果的确认记录。"""
    __tablename__ = "result_reviews"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    job_id = Column(Integer, ForeignKey("ai_jobs.id"), nullable=False)      # 关联 AIJob
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=True)  # 关联方案（可选）
    decision = Column(String, nullable=False)          # accept / reject / revise
    note = Column(Text)                                # 人工意见
    final_version = Column(Integer)                    # accept 后生成的 final 版本号
    reviewed_by = Column(String)                       # 人工确认者标识
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# TASK-021 — AI Task Package（Phase E：External AI Execution）
# =====================================================================
# 说明：
# - 建立 AI Task Package：把一次外部 AI 任务的【授权上下文】打包为自包含包。
# - 核心字段：task_id / tenant_id / project_id / agent / objective /
#   allowed_context / input / constraints / output_schema。
# - 【最小权限】Task Package 不是数据库 dump，只能包含该 AI Task 被授权
#   使用的上下文（引用授权 solution/tender/score/strategy/knowledge，
#   不 dump 全库，不包含敏感字段）。
# - allowed_context 以 JSON 存储授权上下文快照（引用授权文档 id 等）。
# - 【边界】TASK-021 只建 Task Package；TASK-022 前不实现 MCP Server，
#   TASK-023 前不实现 WorkBuddy Executor。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/task_package.py）。


class AITaskPackage(Base):
    """外部 AI 任务包（授权上下文快照）。"""
    __tablename__ = "ai_task_packages"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)   # 关联 TASK-013
    task_id = Column(String, unique=True, nullable=False)   # 任务唯一 id
    agent = Column(String)                                  # 目标 Agent
    objective = Column(Text)                                # 任务目标
    allowed_context = Column(Text)                          # 授权上下文 JSON（最小权限）
    input_json = Column(Text)                               # 任务输入
    constraints = Column(Text)                              # 约束条件
    output_schema = Column(Text)                            # 输出结构
    status = Column(String, default="created")              # created/claimed/completed/failed
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# TASK-026 — Observability / Audit / Cost（生产可观测性，Phase G）
# =====================================================================
# 说明：
# - 建立 AITrace（AI 调用追踪）+ AuditLog（人工审计）记录。
# - AITrace 记录：request_id / trace_id / agent / project_id / provider /
#   model / token_usage / cost / latency_ms / failure / result_summary /
#   user_id —— 追溯"谁→什么项目→哪个 Agent→哪个 Model/Provider→什么 AI 结果"。
# - AuditLog 记录人工操作：谁修改、谁最终确认（decision 等）。
# - 【边界】可观测层是记录层，不侵入 AI 主链（Gateway/Router/Adapter）；
#   Provider/Model 通过可注入 provider 解析函数获取，不硬编码。
# - 全部携带 tenant_id，跨租户默认拒绝（见 backend/observability.py）。


class AITrace(Base):
    """AI 调用追踪记录。"""
    __tablename__ = "ai_traces"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    request_id = Column(String)                              # 请求 id
    trace_id = Column(String)                                # 追踪 id
    agent = Column(String)                                   # Agent 名称
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)  # 项目
    capability = Column(String)                              # AI 能力 id
    provider = Column(String)                                # Provider（可注入解析）
    model = Column(String)                                   # Model（可注入解析）
    execution_mode = Column(String, default="simulated")     # ai / simulated
    token_usage = Column(Integer, default=0)                 # token 用量
    cost = Column(Float, default=0.0)                        # 成本（元）
    latency_ms = Column(Integer, default=0)                  # 延迟（毫秒）
    failure = Column(Text)                                   # 失败信息（白名单化）
    result_summary = Column(Text)                            # AI 结果摘要
    user_id = Column(Integer, ForeignKey("tenant_users.id"), nullable=True)  # 谁发起
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class AuditLog(Base):
    """人工操作审计记录（谁修改 / 谁最终确认）。"""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("tenant_users.id"), nullable=True)  # 谁操作
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)  # 什么项目
    entity_type = Column(String)                             # 实体类型（solution/result_review...）
    entity_id = Column(Integer)                              # 实体 id
    action = Column(String)                                  # 操作（create/modify/accept/reject/revise）
    detail = Column(Text)                                    # 操作详情
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# V1.1 — Bid execution evidence and immutable submission snapshots.
class BidDocumentArtifact(Base):
    __tablename__ = "bid_document_artifacts"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=True)
    kind = Column(String, nullable=False)  # source/work/solution/commercial/quote/final
    title = Column(String, nullable=False)
    status = Column(String, default="draft")
    version_no = Column(Integer, default=1)
    content_ref = Column(String)
    source_ref = Column(String)
    created_by = Column(String, nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class BidDecision(Base):
    __tablename__ = "bid_decisions"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    decision = Column(String, nullable=False)  # bid / no_bid
    reason = Column(Text, nullable=False)
    decided_by = Column(String, nullable=False)
    decided_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    supersedes_id = Column(Integer, ForeignKey("bid_decisions.id"), nullable=True)


class SubmissionEvidence(Base):
    __tablename__ = "submission_evidence"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # canonical 权威：project_id 引用 BizProject.id（V11 经 require_biz_project 解析）。
    # 真实 DB（迁移 128001）该列为裸 Integer、无 FK 约束；此处不再声明指向 legacy
    # projects.id 的 FK，使模型声明与 canonical authority + 实际 schema 保持一致。
    project_id = Column(Integer, nullable=False)
    snapshot_id = Column(Integer, nullable=True)
    evidence_type = Column(String, nullable=False)  # submission/result
    result = Column(String)
    rank = Column(Integer)
    bid_amount = Column(Float)
    award_amount = Column(Float)
    procuring_unit = Column(String)
    agency_unit = Column(String)
    reference = Column(String)
    recorded_by = Column(String, nullable=False)
    recorded_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class SubmissionSnapshot(Base):
    __tablename__ = "submission_snapshots"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # Phase 34.8：解绑 legacy Project 强制依赖（报价快照可按 tenant+quote_version 归属）
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=True)
    snapshot_no = Column(Integer, nullable=False)
    status = Column(String, default="submitted")
    payload_json = Column(Text, nullable=False)
    digest = Column(String, nullable=False)
    submitted_by = Column(String, nullable=False)
    submitted_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 34.4 additive：提交价格证据关联锁定报价版本（可空 → 存量行有效）
    quote_version_id = Column(Integer, ForeignKey("quote_versions.id"), nullable=True)


class ProductQuoteSnapshot(Base):
    __tablename__ = "product_quote_snapshots"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # Phase 34.8：解绑 legacy Project 强制依赖（报价快照可按 tenant+quote_version 归属）
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    snapshot_id = Column(Integer, ForeignKey("submission_snapshots.id"), nullable=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String, nullable=False)
    brand = Column(String)
    model = Column(String)
    manufacturer = Column(String)
    cost = Column(Float)
    quote = Column(Float)
    specs_json = Column(Text)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    # Phase 34.4 additive：升级为版本链的价格事实（可空 → 存量行有效）。
    # 既有 cost/quote 为历史 Float 契约，**不重写历史数据**（DESTROY=0）。
    quote_version_id = Column(Integer, ForeignKey("quote_versions.id"), nullable=True)
    quantity = Column(Numeric(18, 6))
    unit = Column(String)
    tax_rate = Column(Numeric(18, 6))
    tax_amount = Column(Numeric(18, 6))
    discount_amount = Column(Numeric(18, 6))

class ExternalDispatch(Base):
    __tablename__ = "external_dispatches"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    task_id = Column(String, ForeignKey("ai_task_packages.task_id"), nullable=False)
    status = Column(String, nullable=False, default="READY")
    requested_by = Column(String, nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

class ExternalExecutionAttempt(Base):
    __tablename__ = "external_execution_attempts"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    dispatch_id = Column(Integer, ForeignKey("external_dispatches.id"), nullable=False)
    attempt_no = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="READY")
    executor = Column(String)
    # D-01（Phase 49）：执行者类型。external=外部执行器回传；platform=平台内置执行器产出。
    # 禁止把平台执行伪装成外部回传（审计 action 亦区分 execute_internal / submit）。
    executor_kind = Column(String, nullable=False, default="external",
                           server_default="external")
    lease_expires_at = Column(String)
    heartbeat_at = Column(String)
    idempotency_key = Column(String, nullable=False)
    submission_digest = Column(String)
    failure = Column(Text)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    updated_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

# Install legacy-only session guards after model registration (no AI/MCP changes).
from legacy_tenant_access import install_guards
install_guards()


# =====================================================================
# Phase 32 — Canonical Business Domain Convergence
# =====================================================================
# 说明：
# - `canonical_entity_links`：legacy ↔ canonical 的**唯一显式映射表**。
#   架构冻结红线：NO guessed mapping / NO ID-equality inference / NO dual-write。
#   `tenant_id` 参与唯一约束（AM-1），保证租户内一条 legacy 行对一类 canonical
#   只有一条权威链；`link_source` 取值受 CK 限制（proven/derived/manual），
#   'guessed' 及其余取值一律拒绝（AM-2）。
# - `canonical_cutover_flags`：按租户 × 域的写切换开关。ON 时该域 legacy 写被
#   拦截为 HTTP 409 LEGACY_WRITE_DISABLED（AM-3，可逆，端点不删）。
# - C2/C3 新建的轻量 canonical 域（产品 / 投标任务 / 问询）只承载主数据与状态，
#   匹配评分选型（Phase 35）与工作流深度（Phase 38/39）不在本 Phase。

LINK_SOURCES = ("proven", "derived", "manual")


class CanonicalEntityLink(Base):
    """Legacy ↔ canonical 显式映射（写入即证据；撤销为 append-only 软失效）。"""

    __tablename__ = "canonical_entity_links"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "legacy_type", "legacy_id", "canonical_type",
            name="uq_canonical_link_scope",
        ),
        CheckConstraint(
            "link_source IN ('proven', 'derived', 'manual')",
            name="ck_canonical_link_source",
        ),
        CheckConstraint(
            "link_source <> 'derived' OR "
            "(link_source_ref IS NOT NULL AND evidence IS NOT NULL)",
            name="ck_canonical_link_derived_evidence",
        ),
        Index("ix_canonical_link_legacy", "tenant_id", "legacy_type", "legacy_id"),
        Index("ix_canonical_link_canonical", "tenant_id", "canonical_type", "canonical_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    legacy_type = Column(String, nullable=False)
    legacy_id = Column(Integer, nullable=False)
    canonical_type = Column(String, nullable=False)
    canonical_id = Column(Integer, nullable=False)
    link_source = Column(String, nullable=False)
    link_source_ref = Column(String)      # derived: 服务侧注册规则 ID；manual/proven: 凭据/证据引用
    evidence = Column(Text)               # 建立依据（derived 必填且可复算）
    created_by = Column(String, nullable=False)   # 服务端身份，绝不取请求体
    created_at = Column(String, nullable=False)
    # 撤销为**软失效**（保留历史）：撤销后置值，行本身永不删除（除因数取消 SERV）。
    voided_at = Column(String)
    voided_by = Column(String)


class CanonicalCutoverFlag(Base):
    """按租户 × 域的 canonical 写切换开关（ON=canonical 为唯一写权威）。"""

    __tablename__ = "canonical_cutover_flags"
    __table_args__ = (
        UniqueConstraint("tenant_id", "domain", name="uq_canonical_cutover_domain"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    domain = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=False, server_default="0")
    updated_by = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class CanonicalProduct(Base):
    """C2 — 轻量 canonical 产品主数据（匹配/评分/选型智能归 Phase 35）。"""

    __tablename__ = "canonical_products"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String, nullable=False)
    category = Column(String)
    brand = Column(String)
    model = Column(String)
    manufacturer = Column(String)
    status = Column(String, default="active")       # active / archived
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)

    specs = relationship("CanonicalProductSpec", back_populates="product",
                         cascade="all, delete-orphan")


class CanonicalProductSpec(Base):
    """C2 — canonical 产品规格；``requirement_id`` 为 Phase 35 预留的显式关联点。"""

    __tablename__ = "canonical_product_specs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("canonical_products.id"), nullable=False)
    requirement_id = Column(Integer, ForeignKey("requirements.id"), nullable=True)
    spec_type = Column(String)
    spec_name = Column(String)
    requirement_value = Column(String)
    our_value = Column(String)
    match_status = Column(String)                    # 未评估 / 满足 / 偏差 ...

    product = relationship("CanonicalProduct", back_populates="specs")


class CanonicalBidTask(Base):
    """C3 — 轻量 canonical 投标任务（工作流深度归 Phase 38）。"""

    __tablename__ = "canonical_bid_tasks"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True)
    name = Column(String, nullable=False)
    assignee = Column(String)
    deadline = Column(String)
    status = Column(String, default="未开始")
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class CanonicalInquiry(Base):
    """C3 — 轻量 canonical 问询（工作流深度归 Phase 39）。"""

    __tablename__ = "canonical_inquiries"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True)
    source = Column(Text)
    question = Column(Text, nullable=False)
    understanding = Column(Text)
    suggested = Column(Text)
    status = Column(String, default="待发函")
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


# =====================================================================
# Phase 33 — Structured Tender Analysis（结构化招标分析）持久化基础 33.1
# =====================================================================
# 说明（与 docs/phase-33-structured-tender-analysis-spec.md 一致）：
# - Tender → 一个逻辑 TenderAnalysis；TenderAnalysis → append-only 版本；
#   版本 → AnalysisItem → AnalysisEvidence。
# - 不删除任何 legacy 表；不引入第三评分模型（链接到既有 canonical
#   score_items_v2 / tender_strategies，而非新建评分/策略模型）。
# - CONFIRMED 版本不可原地修改；重新分析/修改创建新版本（生命周期服务侧
#   强约束在 33.3 服务层落地，此处仅落 schema + 数据库级 CHECK/唯一约束）。
# - 全部携带 tenant_id，跨租户默认拒绝；证据仅记录解析器真实提供的
#   页码/位置（parser 不提供时保持 NULL，绝不编造）。

# REPAIR-47A-11：补入 REJECTED。``reject_version()`` 一直写这个值、
# ``confirm_version()`` 也专门拒绝它，但枚举与 CHECK 都漏了它，
# 导致 ``POST /api/analysis-versions/{id}/reject`` 每次必然 500
# （IntegrityError: CHECK constraint failed: ck_analysis_version_status）。
ANALYSIS_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW", "CONFIRMED",
                            "SUPERSEDED", "REJECTED")
ANALYSIS_ITEM_DOMAINS = ("BUSINESS", "TECHNICAL", "PRICE")
ANALYSIS_ITEM_STATUSES = ("PENDING_REVIEW", "CONFIRMED", "REJECTED")
ANALYSIS_EXTRACTION_SOURCES = ("HUMAN", "AI", "RULE")


class TenderAnalysis(Base):
    """结构化招标分析的逻辑聚合：一个 (tenant_id, tender_id) 仅一个逻辑分析。"""

    __tablename__ = "tender_analyses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_id", name="uq_tender_analysis_scope"),
        Index("ix_tender_analysis_tender", "tenant_id", "tender_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    versions = relationship("TenderAnalysisVersion", back_populates="analysis",
                            cascade="all, delete-orphan")


class TenderAnalysisVersion(Base):
    """分析版本：append-only；CONFIRMED 不可原地修改，supersede 生成新版本。"""

    __tablename__ = "tender_analysis_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_analysis_id", "version_no",
                         name="uq_analysis_version_no"),
        CheckConstraint("version_no > 0", name="ck_analysis_version_no_pos"),
        CheckConstraint("status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', "
                        "'SUPERSEDED', 'REJECTED')",
                        name="ck_analysis_version_status"),
        Index("ix_analysis_version_analysis", "tenant_id", "tender_analysis_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_analysis_id = Column(Integer, ForeignKey("tender_analyses.id"), nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="DRAFT")
    source_document_digest = Column(String)
    source_document_version = Column(String)
    created_by = Column(String, nullable=False)   # 服务端身份，绝不取请求体
    confirmed_by = Column(String)                 # 服务端身份
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    confirmed_at = Column(String)
    superseded_at = Column(String)

    analysis = relationship("TenderAnalysis", back_populates="versions")
    items = relationship("AnalysisItem", back_populates="version",
                         cascade="all, delete-orphan")


class AnalysisItem(Base):
    """分析条目：归属一个版本；domain ∈ BUSINESS/TECHNICAL/PRICE。"""

    __tablename__ = "analysis_items"
    __table_args__ = (
        CheckConstraint("domain IN ('BUSINESS', 'TECHNICAL', 'PRICE')",
                        name="ck_analysis_item_domain"),
        CheckConstraint("status IN ('PENDING_REVIEW', 'CONFIRMED', 'REJECTED')",
                        name="ck_analysis_item_status"),
        CheckConstraint("extraction_source IN ('HUMAN', 'AI', 'RULE')",
                        name="ck_analysis_item_extraction_source"),
        Index("ix_analysis_item_version", "tenant_id", "analysis_version_id"),
        Index("ix_analysis_item_domain", "tenant_id", "analysis_version_id", "domain"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    analysis_version_id = Column(Integer, ForeignKey("tender_analysis_versions.id"), nullable=False)
    domain = Column(String, nullable=False)              # BUSINESS / TECHNICAL / PRICE
    requirement = Column(Text, nullable=False)           # 归一化要求
    mandatory = Column(Boolean, nullable=False, default=False)
    risk = Column(Text)                                  # 风险陈述
    response_strategy = Column(Text)                     # 建议/草稿响应
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    status = Column(String, nullable=False, default="PENDING_REVIEW")
    confirmed_by = Column(String)                        # 服务端身份
    confirmed_at = Column(String)
    extraction_source = Column(String, nullable=False, default="HUMAN")
    source_job_id = Column(String)                       # AI 结果血缘（可空）
    source_result_digest = Column(String)

    version = relationship("TenderAnalysisVersion", back_populates="items")
    evidences = relationship("AnalysisEvidence", back_populates="item",
                             cascade="all, delete-orphan")


class AnalysisEvidence(Base):
    """一等证据/来源：绑定到精确源文档/版本/digest 与（可得时的）位置。

    唯一证据身份 = digest + 位置（非单一来源字符串）；允许多条证据。
    parser 不提供 page/location 时保持 NULL，绝不编造。
    """

    __tablename__ = "analysis_evidences"
    __table_args__ = (
        CheckConstraint("extraction_source IN ('HUMAN', 'AI', 'RULE')",
                        name="ck_analysis_evidence_extraction_source"),
        Index("ix_analysis_evidence_item", "tenant_id", "analysis_item_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"), nullable=False)
    document_id = Column(Integer, ForeignKey("tender_documents.id"), nullable=True)
    section_id = Column(Integer, ForeignKey("tender_sections.id"), nullable=True)
    page_ref = Column(String)                            # 仅 parser 真实提供时填写
    location_ref = Column(String)                        # 仅 parser 真实提供时填写
    excerpt = Column(Text)                               # 原文摘录
    source_digest = Column(String)                       # 源快照 digest
    source_version = Column(String)
    extraction_source = Column(String, nullable=False, default="HUMAN")
    source_job_id = Column(String)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    item = relationship("AnalysisItem", back_populates="evidences")


class AnalysisItemScoreLink(Base):
    """分析条目 ↔ canonical 评分项（score_items_v2）显式链接。

    unique pair (tenant 内唯一)；tenant-safe FK 一致性由服务层强约束。
    """

    __tablename__ = "analysis_item_score_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "analysis_item_id", "score_item_id",
                         name="uq_analysis_item_score_pair"),
        Index("ix_analysis_item_score_item", "tenant_id", "analysis_item_id"),
        Index("ix_analysis_score_score_item", "tenant_id", "score_item_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"), nullable=False)
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=False)
    relation_type = Column(String, nullable=False, default="supports")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class AnalysisItemStrategyLink(Base):
    """分析条目 ↔ canonical 投标策略（tender_strategies）显式链接。

    unique pair (tenant 内唯一)；tenant-safe FK 一致性由服务层强约束。
    """

    __tablename__ = "analysis_item_strategies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "analysis_item_id", "strategy_id",
                         name="uq_analysis_item_strategy_pair"),
        Index("ix_analysis_item_strategy_item", "tenant_id", "analysis_item_id"),
        Index("ix_analysis_strategy_strategy", "tenant_id", "strategy_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"), nullable=False)
    strategy_id = Column(Integer, ForeignKey("tender_strategies.id"), nullable=False)
    relation_type = Column(String, nullable=False, default="supports")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
# =====================================================================
# Phase 34 — Pricing & Quote Engine（定价/报价引擎）
# =====================================================================
# 说明：
# - 不新建 Project / Tender / Product 聚合：Quote 归属既有 canonical Tender；
#   成本基准只读引用 legacy Product（CanonicalProduct 现无成本字段，不复制第二套）。
# - QuoteVersion 为 append-only：DRAFT → PENDING_REVIEW → LOCKED；
#   LOCKED 不可原地修改，改价必须 supersede 出新版本并重新锁定。
# - 金额/比率一律 Numeric + Decimal 运算（ROUND_HALF_UP），算术权威在
#   pricing_service，AI 工具与工作流只做委托，AI 不得充当算术权威。
# - tax_mode ∈ UNSET/EXCLUSIVE/INCLUSIVE/EXEMPT：UNSET 允许草稿，锁定禁止
#   （SILENT_TAX_DEFAULT=0 —— 绝不静默假定税率）。

QUOTE_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW", "LOCKED", "REJECTED", "SUPERSEDED")
QUOTE_TAX_MODES = ("UNSET", "EXCLUSIVE", "INCLUSIVE", "EXEMPT")
QUOTE_PRICING_MODES = ("MANUAL", "TARGET_MARGIN", "MARKUP")
QUOTE_COST_BASIS_SOURCES = ("PRODUCT", "MANUAL", "SNAPSHOT")
QUOTE_CEILING_SOURCES = ("NONE", "INTERNAL_BUDGET", "TENDER_MANDATORY")


class Quote(Base):
    """报价聚合：一个 (tenant_id, tender_id) 仅一个逻辑报价。"""

    __tablename__ = "quotes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_id", name="uq_quote_scope"),
        Index("ix_quote_tender", "tenant_id", "tender_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    currency = Column(String, nullable=False, default="CNY")
    created_by = Column(String, nullable=False)          # 服务端身份
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    versions = relationship("QuoteVersion", back_populates="quote",
                            cascade="all, delete-orphan")


class QuoteVersion(Base):
    """报价版本（append-only）：LOCKED 后不可原地修改。"""

    __tablename__ = "quote_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "quote_id", "version_no", name="uq_quote_version_no"),
        CheckConstraint("version_no > 0", name="ck_quote_version_no_pos"),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'LOCKED', 'REJECTED', 'SUPERSEDED')",
            name="ck_quote_version_status"),
        CheckConstraint(
            "tax_mode IN ('UNSET', 'EXCLUSIVE', 'INCLUSIVE', 'EXEMPT')",
            name="ck_quote_version_tax_mode"),
        CheckConstraint(
            "ceiling_source IN ('NONE', 'INTERNAL_BUDGET', 'TENDER_MANDATORY')",
            name="ck_quote_version_ceiling_source"),
        Index("ix_quote_version_quote", "tenant_id", "quote_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    quote_id = Column(Integer, ForeignKey("quotes.id"), nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="DRAFT")
    currency = Column(String, nullable=False, default="CNY")
    tax_mode = Column(String, nullable=False, default="UNSET")   # UNSET 禁止锁定
    default_tax_rate = Column(Numeric(18, 6), nullable=False, default=0)

    # 价格天花板（D3）：INTERNAL_BUDGET=内部预算→仅告警；
    # TENDER_MANDATORY=招标强制限价→锁定阻断器，须由 CONFIRMED 强制 PRICE 条目背书。
    ceiling_source = Column(String, nullable=False, default="NONE")
    ceiling_amount = Column(Numeric(18, 6))
    ceiling_analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"), nullable=True)
    min_margin_pct = Column(Numeric(18, 6))                # 内部最低毛利率 → 仅告警

    # Phase 33 provenance：仅 CONFIRMED PRICE 分析版本可成为正式定价输入
    source_analysis_version_id = Column(Integer, ForeignKey("tender_analysis_versions.id"), nullable=True)
    source_analysis_status_snapshot = Column(String)
    analysis_superseded = Column(Boolean, nullable=False, default=False)

    # 计算结果（服务端确定性引擎产出并冻结）
    calculation_result_json = Column(Text)
    # 144015：人工选定的报价单（PR-02）；锁定后仍保留依据
    # 不加 FK：会与 quote_items.quote_version_id 形成二义 join；归属由 choose 接口校验
    chosen_item_id = Column(Integer, nullable=True)
    chosen_reason = Column(Text)
    chosen_by = Column(String)
    chosen_at = Column(String)
    calculation_digest = Column(String)
    calculation_rule_version = Column(String)

    created_by = Column(String, nullable=False)            # 服务端派生
    reviewed_by = Column(String)                           # 服务端派生
    locked_by = Column(String)                             # 服务端派生
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    reviewed_at = Column(String)
    locked_at = Column(String)
    superseded_at = Column(String)
    note = Column(String)

    quote = relationship("Quote", back_populates="versions")
    items = relationship("QuoteItem", back_populates="version",
                         cascade="all, delete-orphan")


class QuoteItem(Base):
    """报价分项（BOQ）：金额/比率一律 Numeric，语义由 pricing_service 仲裁。"""

    __tablename__ = "quote_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_quote_item_quantity_pos"),
        CheckConstraint("unit_cost >= 0", name="ck_quote_item_unit_cost_nonneg"),
        CheckConstraint(
            "cost_basis_source IN ('PRODUCT', 'MANUAL', 'SNAPSHOT')",
            name="ck_quote_item_cost_basis_source"),
        CheckConstraint(
            "pricing_mode IN ('MANUAL', 'TARGET_MARGIN', 'MARKUP')",
            name="ck_quote_item_pricing_mode"),
        Index("ix_quote_item_version", "tenant_id", "quote_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    quote_version_id = Column(Integer, ForeignKey("quote_versions.id"), nullable=False)
    line_no = Column(Integer, nullable=False, default=1)
    name = Column(String, nullable=False)
    unit = Column(String, nullable=False, default="项")
    quantity = Column(Numeric(18, 6), nullable=False, default=1)

    # 成本基准（只读引用 legacy Product，不复制产品成本所有权）
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    # Phase 35 — 历史产品选型依据：引用 SelectedProductSnapshot（可空 → 存量行有效）。
    # 报价复现的正式产品证据 = 快照，而非 live CanonicalProduct（QUOTE_PRICING_AUTHORITY_DUPLICATED=0）。
    selected_product_snapshot_id = Column(
        Integer, ForeignKey("selected_product_snapshots.id"), nullable=True)
    cost_basis_source = Column(String, nullable=False, default="MANUAL")
    unit_cost = Column(Numeric(18, 6), nullable=False, default=0)   # 创建时刻捕获并冻结
    cost_basis_digest = Column(String)

    tax_rate = Column(Numeric(18, 6))                      # 为空继承版本 default_tax_rate
    discount_rate = Column(Numeric(18, 6), nullable=False, default=0)
    discount_amount = Column(Numeric(18, 6), nullable=False, default=0)
    adjustment_reason = Column(String)

    pricing_mode = Column(String, nullable=False, default="MANUAL")
    # 144014：供应商报价维度（PR-01），为空表示人工录入成本
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True)
    lead_time_days = Column(Integer)
    quote_valid_until = Column(String)
    supplier_quote_ref = Column(String)
    unit_bid_price = Column(Numeric(18, 6))                # MANUAL 输入 / 其余模式引擎算出
    target_margin_pct = Column(Numeric(18, 6))             # 毛利率（on price）
    markup_pct = Column(Numeric(18, 6))                    # 加成率（on cost）

    # 引擎输出（冻结，供快照与复算）
    line_cost_excl_tax = Column(Numeric(18, 6))
    line_total_excl_tax = Column(Numeric(18, 6))
    line_discount_amount = Column(Numeric(18, 6))
    line_net_excl_tax = Column(Numeric(18, 6))
    line_tax_amount = Column(Numeric(18, 6))
    line_net_incl_tax = Column(Numeric(18, 6))

    created_by = Column(String, nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    version = relationship("QuoteVersion", back_populates="items")
    analysis_links = relationship("QuoteItemAnalysisLink", back_populates="item",
                                  cascade="all, delete-orphan")


class QuoteItemAnalysisLink(Base):
    """报价分项 ↔ PRICE 分析条目的显式溯源链接（对齐 Phase 33 链接范式）。"""

    __tablename__ = "quote_item_analysis_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", "quote_item_id", "analysis_item_id",
                         name="uq_quote_item_analysis_pair"),
        Index("ix_quote_item_analysis_item", "tenant_id", "quote_item_id"),
        Index("ix_quote_analysis_analysis_item", "tenant_id", "analysis_item_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    quote_item_id = Column(Integer, ForeignKey("quote_items.id"), nullable=False)
    analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"), nullable=False)
    relation_type = Column(String, nullable=False, default="prices")
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    item = relationship("QuoteItem", back_populates="analysis_links")


# =====================================================================
# Phase 35 — Product Selection & Indicator Matching（选型与指标匹配）
# =====================================================================
# 设计（与 docs/phase-35-product-selection-indicator-matching-spec.md FROZEN 一致）：
# - 选型聚合所有权 = 新建 canonical ``Selection`` 域，全部租户拥有，不继承 legacy 写；
# - 上游 AnalysisItem 不可变（Correction A）：SelectionRequirement 用
#   ``source_analysis_item_id`` 引用，绝不反向修改 Phase 33 AnalysisItem；
# - 匹配/合规只落在独立 ``ProductRequirementMatch``，绝不写回 Product master
#   （Correction B / PRODUCT_MASTER_PROJECT_MATCH_COUPLING=0）；
# - 权威选型 = 当前 CONFIRMED 版本（绝不取 latest，AUTHORITATIVE_SELECTION_GAP=0）；
# - SelectedProductSnapshot 独立不可变（UPDATE/DELETE=deny，SELECTED_PRODUCT_SNAPSHOT_MUTATION=0）。

SELECTION_VERSION_STATUSES = ("DRAFT", "REVIEWING", "CONFIRMED", "SUPERSEDED")
SELECTION_COMPLIANCE_STATUSES = (
    "UNKNOWN", "COMPLIANT", "PARTIAL", "DEVIATION", "NOT_COMPLIANT")
SELECTION_ENFORCEMENT = ("HARD", "WARNING")
SELECTION_CANDIDATE_SOURCES = ("sourcing", "manual", "ai_recommendation")


class ProductSelection(Base):
    """逻辑选型工作区：一个 (tenant_id, tender_id) 仅一个逻辑选型。"""

    __tablename__ = "product_selections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_id", name="uq_product_selection_scope"),
        Index("ix_product_selection_tender", "tenant_id", "tender_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    name = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    versions = relationship("ProductSelectionVersion", back_populates="selection",
                            cascade="all, delete-orphan")


class ProductSelectionVersion(Base):
    """选型版本：append-only；CONFIRMED 不可原地修改，supersede 生成新版本。"""

    __tablename__ = "product_selection_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "product_selection_id", "version_no",
                         name="uq_selection_version_no"),
        CheckConstraint("version_no > 0", name="ck_selection_version_no_pos"),
        CheckConstraint(
            "status IN ('DRAFT', 'REVIEWING', 'CONFIRMED', 'SUPERSEDED')",
            name="ck_selection_version_status"),
        Index("ix_selection_version_selection", "tenant_id", "product_selection_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    product_selection_id = Column(Integer, ForeignKey("product_selections.id"),
                                 nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="DRAFT")
    source_analysis_version_id = Column(
        Integer, ForeignKey("tender_analysis_versions.id"), nullable=True)
    created_by = Column(String, nullable=False)
    confirmed_by = Column(String)                       # 服务端身份，绝不取请求体
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    confirmed_at = Column(String)
    superseded_at = Column(String)
    decision_rationale = Column(Text)
    digest = Column(String)
    note = Column(String)

    selection = relationship("ProductSelection", back_populates="versions")


class SelectionRequirement(Base):
    """选型需求：引用上游 AnalysisItem（Correction A），不反向修改上游表。"""

    __tablename__ = "selection_requirements"
    __table_args__ = (
        Index("ix_selection_requirement_version", "tenant_id", "selection_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    selection_version_id = Column(Integer,
                                 ForeignKey("product_selection_versions.id"),
                                 nullable=False)
    source_analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"),
                                    nullable=True)
    tender_requirement_id = Column(Integer, ForeignKey("requirements.id"),
                                  nullable=True)
    normalized_requirement = Column(Text)
    required_value = Column(String)
    unit = Column(String)
    operator = Column(String)
    enforcement = Column(String)                        # HARD / WARNING
    category = Column(String)
    provenance = Column(Text)
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class SelectionCandidate(Base):
    """候选产品：引用 canonical_products 并冻结品牌/型号/制造商快照。"""

    __tablename__ = "selection_candidates"
    __table_args__ = (
        Index("ix_selection_candidate_version", "tenant_id", "selection_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    selection_version_id = Column(Integer,
                                 ForeignKey("product_selection_versions.id"),
                                 nullable=False)
    canonical_product_id = Column(Integer, ForeignKey("canonical_products.id"),
                                 nullable=False)
    source = Column(String)                             # sourcing/manual/ai_recommendation
    product_name = Column(String)
    brand = Column(String)
    model = Column(String)
    manufacturer = Column(String)
    created_by = Column(String, nullable=False)
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class ProductRequirementMatch(Base):
    """独立匹配/合规实体（N:M，不写回 Product master，Correction B）。"""

    __tablename__ = "product_requirement_matches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "requirement_id", "candidate_id",
                         name="uq_selection_match_pair"),
        CheckConstraint(
            "compliance_status IN "
            "('UNKNOWN', 'COMPLIANT', 'PARTIAL', 'DEVIATION', 'NOT_COMPLIANT')",
            name="ck_selection_match_compliance"),
        Index("ix_selection_match_version", "tenant_id", "selection_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    selection_version_id = Column(Integer,
                                 ForeignKey("product_selection_versions.id"),
                                 nullable=False)
    requirement_id = Column(Integer, ForeignKey("selection_requirements.id"),
                           nullable=False)
    candidate_id = Column(Integer, ForeignKey("selection_candidates.id"),
                          nullable=False)
    product_spec_id = Column(Integer, ForeignKey("canonical_product_specs.id"),
                            nullable=True)
    source_analysis_item_id = Column(Integer, ForeignKey("analysis_items.id"),
                                    nullable=True)
    required_value = Column(String)
    actual_value = Column(String)
    unit = Column(String)
    comparison_operator = Column(String)                # >=/<=/=/in/range
    compliance_status = Column(String)
    deviation = Column(Text)
    risk = Column(Text)
    evidence_ref = Column(Text)                          # source_digest/page/location
    evaluation_method = Column(String)                  # deterministic/ai-assisted
    ai_suggestion = Column(Text)                         # 建议（≠ 事实）
    human_decision = Column(Text)                        # 人工判定（server-derived）
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class SelectionDecision(Base):
    """正式选型决策（server-derived selected_by；AI 不等于 Human Selection）。"""

    __tablename__ = "selection_decisions"
    __table_args__ = (
        Index("ix_selection_decision_version", "tenant_id", "selection_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    selection_version_id = Column(Integer,
                                 ForeignKey("product_selection_versions.id"),
                                 nullable=False)
    candidate_id = Column(Integer, ForeignKey("selection_candidates.id"),
                          nullable=False)
    selected_by = Column(String, nullable=False)         # 服务端身份
    selected_at = Column(String)
    rationale = Column(Text)
    snapshot_id = Column(Integer, ForeignKey("selected_product_snapshots.id"),
                        nullable=True)
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class SelectedProductSnapshot(Base):
    """独立不可变选型证据（UPDATE/DELETE=deny）。"""

    __tablename__ = "selected_product_snapshots"
    __table_args__ = (
        Index("ix_selected_snapshot_version", "tenant_id", "selection_version_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    snapshot_no = Column(Integer, nullable=False)
    selection_version_id = Column(Integer,
                                 ForeignKey("product_selection_versions.id"),
                                 nullable=False)
    candidate_id = Column(Integer, ForeignKey("selection_candidates.id"),
                          nullable=False)
    canonical_product_id = Column(Integer, ForeignKey("canonical_products.id"),
                                 nullable=True)
    product_name = Column(String)
    brand = Column(String)
    model = Column(String)
    manufacturer = Column(String)
    relevant_specifications = Column(Text)
    confirmed_matches = Column(Text)
    compliance_state = Column(Text)
    evidence_provenance = Column(Text)
    source_digests = Column(Text)
    selected_by = Column(String, nullable=False)         # 服务端身份
    selected_at = Column(String)
    snapshot_digest = Column(String)
    created_at = Column(String,
                       default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# Phase 36 — Bid Document Assembly
# =====================================================================

class BidAssembly(Base):
    __tablename__ = "bid_assemblies"
    __table_args__ = (UniqueConstraint("tenant_id", "tender_id", name="uq_bid_assembly_scope"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    name = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class BidAssemblyVersion(Base):
    __tablename__ = "bid_assembly_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bid_assembly_id", "version_no", name="uq_bid_assembly_version_no"),
        CheckConstraint("status IN ('DRAFT','REVIEWING','FROZEN','SUPERSEDED')", name="ck_bid_assembly_version_status"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    bid_assembly_id = Column(Integer, ForeignKey("bid_assemblies.id"), nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="DRAFT")
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)
    frozen_by = Column(String)
    frozen_at = Column(String)
    superseded_at = Column(String)
    note = Column(Text)


class BidManifestItem(Base):
    __tablename__ = "bid_manifest_items"
    __table_args__ = (UniqueConstraint("tenant_id", "assembly_version_id", "item_key", name="uq_bid_manifest_item_key"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    assembly_version_id = Column(Integer, ForeignKey("bid_assembly_versions.id"), nullable=False)
    item_key = Column(String, nullable=False)
    title = Column(String, nullable=False)
    category = Column(String, nullable=False)
    sequence_no = Column(Integer, nullable=False)
    required = Column(Boolean, nullable=False, default=True)
    manual_content = Column(Text)
    created_at = Column(String, nullable=False)


class BidSectionSourceBinding(Base):
    __tablename__ = "bid_section_source_bindings"
    __table_args__ = (UniqueConstraint("tenant_id", "manifest_item_id", "source_type", "source_id", name="uq_bid_section_source"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    manifest_item_id = Column(Integer, ForeignKey("bid_manifest_items.id"), nullable=False)
    source_type = Column(String, nullable=False)
    source_id = Column(Integer, nullable=False)
    source_version = Column(String, nullable=False)
    source_digest = Column(String, nullable=False)
    resolved_payload_json = Column(Text, nullable=False)
    resolved_at = Column(String, nullable=False)


class BidArtifact(Base):
    __tablename__ = "bid_artifacts"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    assembly_version_id = Column(Integer, ForeignKey("bid_assembly_versions.id"), nullable=False)
    artifact_type = Column(String, nullable=False)
    file_name = Column(String, nullable=False)
    storage_key = Column(String, nullable=False, unique=True)
    media_type = Column(String, nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class BidPackageSnapshot(Base):
    __tablename__ = "bid_package_snapshots"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    assembly_version_id = Column(Integer, ForeignKey("bid_assembly_versions.id"), nullable=False, unique=True)
    manifest_json = Column(Text, nullable=False)
    sources_json = Column(Text, nullable=False)
    snapshot_digest = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class BidPackageArtifact(Base):
    __tablename__ = "bid_package_artifacts"
    __table_args__ = (UniqueConstraint("tenant_id", "package_snapshot_id", "artifact_id", name="uq_bid_package_artifact"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    package_snapshot_id = Column(Integer, ForeignKey("bid_package_snapshots.id"), nullable=False)
    artifact_id = Column(Integer, ForeignKey("bid_artifacts.id"), nullable=False)


class BidValidationRun(Base):
    __tablename__ = "bid_validation_runs"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    assembly_version_id = Column(Integer, ForeignKey("bid_assembly_versions.id"), nullable=False)
    status = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class BidValidationFinding(Base):
    __tablename__ = "bid_validation_findings"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    validation_run_id = Column(Integer, ForeignKey("bid_validation_runs.id"), nullable=False)
    severity = Column(String, nullable=False)
    code = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    manifest_item_id = Column(Integer, ForeignKey("bid_manifest_items.id"))
    acknowledged_by = Column(String)
    acknowledged_reason = Column(Text)
    acknowledged_at = Column(String)


class BidAssemblyReview(Base):
    __tablename__ = "bid_assembly_reviews"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    assembly_version_id = Column(Integer, ForeignKey("bid_assembly_versions.id"), nullable=False)
    decision = Column(String, nullable=False)
    reviewed_by = Column(String, nullable=False)
    reason = Column(Text)
    reviewed_at = Column(String, nullable=False)


# =====================================================================
# Phase 37 — Commercial Terms（最小 canonical 商务域，per tender 唯一）
# =====================================================================

class CommercialTerm(Base):
    """投标商务条款（最小 canonical 商务域，per tender 一个逻辑商务条款）。

    承载投标商务核心条款：付款 / 交付 / 质保 / 风险 / 说明。状态机
    ``DRAFT → SUBMITTED → APPROVED``；APPROVED 后任何内容变更 DENIED
    （``COMMERCIAL_APPROVED_MUTATION=0``）。

    ``approved_by`` / ``approved_at`` 由服务端身份派生（AI 不得直接批准）；
    ``digest`` 为条款内容锁定摘要（APPROVED 后不可变）。复用既有
    tenants / tenders / BizProject / RBAC / Identity Bridge，不新增第二项目
    权威、新租户 IAM、新 AI 权威、新 Human-Accept 权威。
    """
    __tablename__ = "commercial_terms"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_id", name="uq_commercial_term_scope"),
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'APPROVED')",
            name="ck_commercial_term_status"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    name = Column(String)
    status = Column(String, nullable=False, default="DRAFT")
    payment = Column(Text)
    delivery = Column(Text)
    warranty = Column(Text)
    risk = Column(Text)
    note = Column(Text)
    created_by = Column(String, nullable=False)
    approved_by = Column(String)
    created_at = Column(String)
    approved_at = Column(String)
    digest = Column(String)


# =====================================================================
# Phase B: WAVE2 AI 基础设施数据库模型（Phase 2）
# =====================================================================

class AIModelConfig(Base):
    """AI 模型配置（租户级）—— 存储 AI Provider 配置、模型映射、API 密钥引用。

    设计约束：
    - 无明文 API 密钥：api_key_ref 为环境变量引用（如 "${OPENAI_API_KEY}"）；
    - 租户隔离：所有数据按 tenant_id 隔离，无法绕过；
    - 启用状态：disabled 配置不会被 Router/Provider 加载；
    - 元数据：存储 Provider 特定的连接信息（base_url, 版本等）。
    """
    __tablename__ = "ai_model_configs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "model_id", name="uq_ai_model_config_tenant_model"),
        Index("ix_ai_model_config_tenant", "tenant_id"),
        Index("ix_ai_model_config_provider", "provider_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    model_id = Column(String, nullable=False)  # 如 "gpt-4o", "deepseek-chat", "doubao-lite-32k"
    provider_id = Column(String, nullable=False)  # 对应 providers 中的 provider_id: "openai", "deepseek", "volc", "anthropic", "mock"
    display_name = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    api_key_ref = Column(String)  # 环境变量引用，如 "${OPENAI_API_KEY}"，不存明文
    base_url = Column(String)  # Provider API 基础 URL（可选，默认官方地址）
    model_version = Column(String)  # Provider 模型版本（可选）
    capabilities = Column(String)  # 逗号分隔的能力：analysis,generation,embedding
    input_cost_per_1k = Column(Float)  # 单价：CNY / 1K tokens（Mock 用）
    output_cost_per_1k = Column(Float)
    context_window = Column(Integer)  # 上下文窗口大小（tokens）
    max_output = Column(Integer)  # 最大输出 tokens
    meta = Column(String)  # JSON 额外配置（如 temperature, top_p 默认值）
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class AIExecution(Base):
    """AI 执行记录（租户级）—— 完整的 AI 调用追溯与审计。

    设计约束：
    - 完整溯源：request_id / trace_id / tenant_id 全部留存；
    - 无 prompt 日志：仅存摘要，不存完整输入/输出内容（安全要求）；
    - 关联 token 使用：关联 AIExecutionTokenUsage 记录；
    - 幂等：idempotency_key 支持重试幂等。
    """
    __tablename__ = "ai_executions"
    __table_args__ = (
        Index("ix_ai_execution_tenant", "tenant_id"),
        Index("ix_ai_execution_request", "request_id"),
        Index("ix_ai_execution_time", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    request_id = Column(String, nullable=False, unique=True)  # UUID 唯一标识本次请求
    trace_id = Column(String)  # 分布式追踪 ID
    # 执行上下文信息（安全隔离）
    model_id = Column(String, nullable=False)
    provider_id = Column(String, nullable=False)
    task_type = Column(String, nullable=False)
    idempotency_key = Column(String)  # 幂等键，用于防止重复执行
    # 执行结果摘要
    status = Column(String, nullable=False)  # success / error / timeout / cancelled
    finish_reason = Column(String)  # stop / length / content_filter / ...
    # 安全审计字段（无敏感内容）
    input_digest = Column(String)  # 输入内容 SHA-1 摘要（不可反推）
    output_digest = Column(String)  # 输出内容 SHA-1 摘要（不可反推）
    # 性能与计时
    started_at = Column(String, nullable=False)
    completed_at = Column(String)
    duration_ms = Column(Integer)  # 执行耗时（毫秒）
    # 关联使用量
    total_input_tokens = Column(Integer, default=0)
    total_output_tokens = Column(Integer, default=0)
    # Wave2 C-5.4（D-12）补列：input+output 合计。Phase B 起
    # ai_infra/services.py 即意图读写该列（complete_execution 赋值 +
    # get_execution_stats_by_tenant 聚合），但列从未落地——赋值静默
    # 丢失、聚合必 AttributeError（GET /api/ai/executions 恒 500）。
    # 迁移 144001 补列并回填既有行；新写入由 ORM 保证非空派生值。
    total_tokens = Column(Integer, default=0)
    estimated_cost = Column(Float, default=0.0)  # 预估成本（CNY）
    # Wave2 C-5.5（D-13 scope ④）加列：failover 回退轨迹——
    # JSON 序列化的 attempt 失败/跳过记录（provider_id / model_id /
    # outcome / error_code）；**NULL = 无回退**（单 attempt 直接成功
    # 零行为变化，迁移 144002 加列、无回填）。响应侧
    # metadata["failover_attempts"] 与列同源。
    failover_trail = Column(Text)
    # 错误信息（仅在失败时）
    error_code = Column(String)
    error_message = Column(Text)
    created_at = Column(String, nullable=False)


class AIExecutionReviewRecord(Base):
    """AI 人工审批状态。执行元数据仍以 ``AIExecution`` 为唯一权威。"""

    __tablename__ = "ai_execution_reviews"
    __table_args__ = (
        UniqueConstraint("execution_id", name="uq_ai_execution_review_execution"),
        CheckConstraint(
            "state IN ('WAITING_HUMAN', 'APPROVED', 'REJECTED', 'APPLIED')",
            name="ck_ai_execution_review_state",
        ),
        Index("ix_ai_execution_review_tenant_state", "tenant_id", "state"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    execution_id = Column(Integer, ForeignKey("ai_executions.id"), nullable=False)
    request_id = Column(String, nullable=False)
    output_type = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    # APPLY-01A：AI 最终产出的规范化 JSON（历史行可为 NULL）
    content_json = Column(Text)
    state = Column(String, nullable=False, default="WAITING_HUMAN")
    version = Column(Integer, nullable=False, default=1)
    reviewer = Column(String)
    reviewed_at = Column(String)
    comments = Column(Text)
    applied_at = Column(String)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class AIExecutionEvent(Base):
    """执行链 append-only 事件；仅保存经过白名单处理的元数据。"""

    __tablename__ = "ai_execution_events"
    __table_args__ = (
        Index("ix_ai_execution_event_execution", "execution_id", "id"),
        Index("ix_ai_execution_event_tenant", "tenant_id", "id"),
    )

    id = Column(Integer, primary_key=True)
    event_id = Column(String, nullable=False, unique=True)
    execution_id = Column(String, nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    event_type = Column(String, nullable=False)
    timestamp = Column(String, nullable=False)
    actor = Column(String, nullable=False, default="system")
    details_json = Column(Text, nullable=False, default="{}")
    integrity_hash = Column(String, nullable=False)


class AIExecutionTokenUsage(Base):
    """AI 执行 Token 使用记录——精确的 Token 记账与成本计算。

    设计约束：
    - 逐执行记账：每一次 AI 执行对应唯一的 Token 记录；
    - 租户隔离：所有记录按 tenant_id 隔离；
    - 成本明细：按 input / output 分别计数，关联单价计算；
    - 可审计：完整记录 Provider 与模型信息，支持费用对账。
    """
    __tablename__ = "ai_execution_token_usage"
    __table_args__ = (
        Index("ix_ai_token_usage_execution", "execution_id"),
        Index("ix_ai_token_usage_tenant", "tenant_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    execution_id = Column(Integer, ForeignKey("ai_executions.id"), nullable=False)
    request_id = Column(String, nullable=False)  # 与 AIExecution.request_id 同步
    provider_id = Column(String, nullable=False)
    model_id = Column(String, nullable=False)
    # Token 使用量（精确值，来自 Provider 响应）
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    total_tokens = Column(Integer, nullable=False, default=0)
    # 成本计算（按租户/模型/Provider 配置的单价）
    input_cost = Column(Float, nullable=False, default=0.0)
    output_cost = Column(Float, nullable=False, default=0.0)
    total_cost = Column(Float, nullable=False, default=0.0)
    # 定价来源（关联 AIModelConfig）
    input_cost_per_1k = Column(Float, nullable=False)  # 本次使用的单价
    output_cost_per_1k = Column(Float, nullable=False)
    # 时间戳
    created_at = Column(String, nullable=False)


class AITenantBudget(Base):
    """租户月度 Token 预算（Wave2 C-5.4，D-12 裁决）。

    设计约束：
    - 一租户一行（tenant_id UNIQUE）：预算为租户级治理配置；
    - ``monthly_token_limit`` nullable 语义 = **无限制**（显式不限流）；
    - ``enabled`` = 停用开关：暂停强制而不丢失限额配置；
    - 未配置行 / enabled=False / limit=None → 不强制（向后兼容：
      未配置租户的 AI 执行行为不变）；
    - **用量不落本表**：由 ``ai_executions`` 按日历月聚合派生
      （禁第二权威）；阻断时 provider 从未调用，无 token 发生。
    """
    __tablename__ = "ai_tenant_budgets"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_ai_tenant_budget_tenant"),
        Index("ix_ai_tenant_budget_tenant", "tenant_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    monthly_token_limit = Column(Integer)  # nullable = 无限制
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class BidOpeningRecord(Base):
    """开标结果记录（投标结束后登记各投标单位的报价与名次）。

    用于竞争情报：后续可分析「哪些对手常参与、报价区间、我方名次分布」。
    只承载人工录入的真实开标结果；绝不推测未登记的对手或报价。
    """

    __tablename__ = "bid_opening_records"
    __table_args__ = (
        Index("ix_bid_opening_tenant_project", "tenant_id", "project_id"),
        Index("ix_bid_opening_tenant_tender", "tenant_id", "tender_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True,
                        comment="所属项目（legacy 项目域）")
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True,
                       comment="所属招标（可空：仅有项目时登记）")
    competitor_name = Column(String, nullable=False, comment="投标单位名称")
    quote_amount = Column(Float, nullable=True, comment="投标报价（万元）")
    ranking = Column(Integer, nullable=True, comment="本项目开标名次（1 为第一）")
    is_self = Column(Boolean, nullable=False, default=False,
                     comment="是否本单位（用于区分我方与对手）")
    remark = Column(String, comment="备注（如废标原因、联合体等）")
    recorded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    recorded_at = Column(String, default=lambda: datetime.datetime.now().strftime(
        "%Y-%m-%d %H:%M"))

    tenant = relationship("Tenant")
    recorder = relationship("User", foreign_keys=[recorded_by])


# =====================================================================
# Phase 38 — 项目时间控制 + 提醒/通知基础设施（P1）
# =====================================================================
# 支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 38
#   Goal：建立 ProjectMilestone + Reminder，覆盖投标全过程时间节点与主动提醒；
#   Acceptance：可由 bid_deadline 倒排各里程碑并主动提醒；计划 vs 实际可视。
#
# 设计约束（与全库既有范式对齐）：
# - 时间列一律文本 "%Y-%m-%d %H:%M"（与 Tender.bid_deadline / created_at 一致，
#   避免方言差异；倒排解析在服务层集中处理，模型层不做隐式转换）。
# - 全部携带 tenant_id（FK tenants.id），跨租户默认拒绝（服务层 tenant guard）。
# - 类型/状态枚举用 CheckConstraint 在库层兜底 fail closed，服务层仍做前置校验。
# - spec 要求的 metadata[地点/交通/住宿/CA-UKey] 落为四个显式列而非 JSON blob：
#   可检索、可约束、可审计，且与既有 BidOpeningRecord 的列式风格一致。
# - Reminder 的 channel 仅允许 in_app（spec Non-goals：不接外部邮件/短信硬件），
#   CheckConstraint 固化该边界，新增外部通道必须走新迁移而非数据写入。

MILESTONE_TYPES = ("finalize", "print", "package", "depart", "arrive", "upload", "submit")
MILESTONE_STATUSES = ("pending", "done", "missed", "cancelled")
REMINDER_STATUSES = ("pending", "sent", "cancelled", "dismissed")
REMINDER_CHANNELS = ("in_app",)


class ProjectMilestone(Base):
    """投标全过程时间节点（倒排计划的最小单元；planned vs actual）。

    七类节点按投标实际作业顺序固定：定稿 → 打印 → 封装 → 出发 → 到达 → 上传 → 递交。
    ``buffer_minutes`` 是该节点相对其**后继节点**需要预留的提前量（分钟）；
    倒排服务从 ``Tender.bid_deadline`` 出发，沿链路逐级回退得到 ``planned_at``。
    人工可覆盖 ``planned_at``（真实排程优先），倒排仅在缺失或显式 replan 时写入。
    """

    __tablename__ = "project_milestones"
    __table_args__ = (
        CheckConstraint(
            "milestone_type IN ('finalize', 'print', 'package', "
            "'depart', 'arrive', 'upload', 'submit')",
            name="ck_project_milestone_type"),
        CheckConstraint(
            "status IN ('pending', 'done', 'missed', 'cancelled')",
            name="ck_project_milestone_status"),
        CheckConstraint(
            "buffer_minutes IS NULL OR buffer_minutes >= 0",
            name="ck_project_milestone_buffer_non_negative"),
        Index("ix_project_milestone_tenant_tender", "tenant_id", "tender_id"),
        Index("ix_project_milestone_tenant_project", "tenant_id", "biz_project_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # 靶关联二选一（通常二者皆有；仅登记项目时可无 tender）。
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True)
    milestone_type = Column(String, nullable=False)      # 七类枚举（库层 CheckConstraint）
    title = Column(String, nullable=False)               # 展示名（默认按类型取中文名，可人工改）
    planned_at = Column(String)                          # 计划时间（倒排生成 or 人工设定）
    actual_at = Column(String)                            # 实际完成时间（complete 端点回填）
    buffer_minutes = Column(Integer, default=0)           # 相对后继节点的预留提前量（分钟）
    # spec 显式要求的随行元信息（递交/出发场景承载真实作业安排）
    location = Column(String)                             # 地点（递交地点 / 集合点等）
    transport = Column(String)                            # 交通安排
    lodging = Column(String)                              # 住宿安排
    ca_ukey = Column(String)                              # CA / UKey 安排
    status = Column(String, nullable=False, default="pending",
                    server_default="pending")             # pending/done/missed/cancelled
    created_by = Column(String, nullable=False)           # 服务端身份，绝不取请求体
    created_at = Column(String, nullable=False,
                        default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    updated_at = Column(String)


class Reminder(Base):
    """主动提醒（站内通知；由定时扫描 job 触发，pending → sent 幂等只发一次）。

    - ``remind_at`` 为**绝对触发时间**（由 lead_minutes 相对 milestone.planned_at 折算后落库），
      扫描 job 只比较该列，不重复做时间折算——口径单一、可复算。
    - ``channel`` 仅 ``in_app``（spec Non-goals：不接外部邮件/短信）。
    - ``status`` 取值 pending / sent / cancelled / dismissed；扫描只推进 pending → sent，
      其余状态仅由人工取消/忽略驱动（不提供回退，避免重复打扰）。
    """

    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("channel IN ('in_app')", name="ck_reminder_channel"),
        CheckConstraint(
            "status IN ('pending', 'sent', 'cancelled', 'dismissed')",
            name="ck_reminder_status"),
        CheckConstraint(
            "lead_minutes IS NULL OR lead_minutes >= 0",
            name="ck_reminder_lead_non_negative"),
        Index("ix_reminder_tenant_due", "tenant_id", "status", "remind_at"),
        Index("ix_reminder_milestone", "tenant_id", "milestone_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    milestone_id = Column(Integer, ForeignKey("project_milestones.id"), nullable=False)
    remind_at = Column(String, nullable=False)            # 绝对触发时间（扫描依据）
    lead_minutes = Column(Integer, default=0)              # 相对 planned_at 的提前量（分钟）
    channel = Column(String, nullable=False, default="in_app",
                     server_default="in_app")              # 仅 in_app
    status = Column(String, nullable=False, default="pending",
                    server_default="pending")              # pending/sent/cancelled/dismissed
    message = Column(String)                               # 通知文案（含里程碑与时间）
    sent_at = Column(String)                               # 实际发送时间（scan 回填）
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False,
                        default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


# =====================================================================
# Phase 39.1 — 递交/封装/开标物流留痕（Submission Logistics）
# =====================================================================
# 支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
#   "递交/封装/开标物流记录（复用里程碑域）；电子投标上传回执/最终递交确认"
#   Acceptance："递交全过程留痕"。
#
# 设计约束：
# - 复用 Phase 38 里程碑域：``milestone_id`` 可选关联（depart/arrive/upload/submit 节点），
#   物流记录承载"实际发生了什么"（承运、单号、回执、经办人），里程碑承载"计划何时"。
# - 记录类型固定四类：封装（package）/ 电子上传回执（upload_receipt）/
#   最终递交（final_submit）/ 开标（opening）。
# - ``status`` planned → done（确认留痕）→ 不可回退；planned → cancelled。
# - ``confirmed_by`` / ``confirmed_at`` 由服务端身份与时间写入，绝不取请求体
#   （spec：发函/递交确认带身份+审计）。
# - 库层 CheckConstraint 兜底枚举，服务层另做序列校验（见 submission_service）。

LOGISTICS_RECORD_TYPES = ("package", "upload_receipt", "final_submit", "opening")
LOGISTICS_STATUSES = ("planned", "done", "cancelled")
LOGISTICS_CHANNELS = ("electronic", "onsite", "courier")


class SubmissionLogistics(Base):
    """递交/封装/开标物流留痕（一次实际发生 = 一行，append 语义）。"""

    __tablename__ = "submission_logistics"
    __table_args__ = (
        CheckConstraint(
            "record_type IN ('package', 'upload_receipt', 'final_submit', 'opening')",
            name="ck_submission_logistics_type"),
        CheckConstraint(
            "status IN ('planned', 'done', 'cancelled')",
            name="ck_submission_logistics_status"),
        CheckConstraint(
            "receipt_channel IS NULL OR receipt_channel IN "
            "('electronic', 'onsite', 'courier')",
            name="ck_submission_logistics_channel"),
        Index("ix_submission_logistics_tenant_tender", "tenant_id", "tender_id"),
        Index("ix_submission_logistics_tenant_milestone",
              "tenant_id", "milestone_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True)
    milestone_id = Column(Integer, ForeignKey("project_milestones.id"),
                          nullable=True)
    record_type = Column(String, nullable=False)     # package/upload_receipt/final_submit/opening
    status = Column(String, nullable=False, default="planned",
                    server_default="planned")        # planned/done/cancelled
    occurred_at = Column(String)                     # 实际发生时间（确认时必填或服务端补）
    carrier = Column(String)                         # 承运方（封装/寄送场景）
    tracking_no = Column(String)                     # 物流单号
    receipt_no = Column(String)                      # 回执编号（电子上传/递交/开标回执）
    receipt_channel = Column(String)                 # electronic/onsite/courier
    location = Column(String)                        # 地点（递交/开标地点）
    handler = Column(String)                         # 现场经办人（人工填写，区别于 created_by）
    note = Column(String)                            # 备注（异常/补正等）
    confirmed_by = Column(String)                    # 服务端身份（绝不取请求体）
    confirmed_at = Column(String)
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False,
                        default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    updated_at = Column(String)


# =====================================================================
# Phase 39.2 — 问询函（澄清函）canonical 域：InquiryLetter
# =====================================================================
# 支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
#   "问询函 AI 起草+落库+发函/回函跟踪"；Acceptance："问询函落库可跟踪"。
#
# 与 legacy `inquiries` 的关系（并存，不删不改）：
#   legacy `inquiries` 为 V0.1 单体域（挂 legacy projects，无路由/AI，前端占位）；
#   本表为 canonical 域（挂 tenders，承载 AI 起草 → 发函 → 回函 → 关闭的可跟踪
#   生命周期）。legacy 读兼容，不做隐式双向同步（NO dual-write 红线）。
#
# 生命周期：DRAFT → SENT → REPLIED → CLOSED；DRAFT → CANCELLED；SENT → CLOSED。
# - ``draft_body`` 只由人工编辑或 AI 起草（advisory）写入，**绝不自动发函**；
# - ``sent_by`` / ``sent_at`` 服务端身份与时间；``reply_*`` 记录对方回函。

INQUIRY_LETTER_STATUSES = ("DRAFT", "SENT", "REPLIED", "CLOSED", "CANCELLED")
INQUIRY_CHANNELS = ("email", "platform", "onsite", "other")


class InquiryLetter(Base):
    """问询函（澄清函）：AI 起草 → 人工发函 → 回函登记 → 关闭。"""

    __tablename__ = "inquiry_letters"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'SENT', 'REPLIED', 'CLOSED', 'CANCELLED')",
            name="ck_inquiry_letter_status"),
        CheckConstraint(
            "sent_channel IS NULL OR sent_channel IN "
            "('email', 'platform', 'onsite', 'other')",
            name="ck_inquiry_letter_channel"),
        CheckConstraint(
            "status <> 'SENT' OR (draft_body IS NOT NULL AND "
            "TRIM(draft_body) <> '')",
            name="ck_inquiry_letter_sent_needs_body"),
        Index("ix_inquiry_letter_tenant_tender", "tenant_id", "tender_id"),
        Index("ix_inquiry_letter_tenant_status", "tenant_id", "status"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=True)
    # legacy 项目域兼容列（可空；不做双写，仅供历史看板对齐）
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    reference_no = Column(String)                    # 函件编号（我方编号）
    topic = Column(String, nullable=False)            # 主题（一句话）
    source_ref = Column(String)                       # 原文依据（章节/页码）
    question = Column(Text, nullable=False)           # 待澄清问题
    draft_body = Column(Text)                         # 函件正文（AI 起草 / 人工编辑）
    ai_engine = Column(String)                        # llm / simulated / None
    ai_note = Column(String)                          # AI 归因说明（诚实标注）
    status = Column(String, nullable=False, default="DRAFT",
                    server_default="DRAFT")
    sent_at = Column(String)
    sent_by = Column(String)                          # 服务端身份
    sent_channel = Column(String)                     # email/platform/onsite/other
    reply_body = Column(Text)                         # 对方回函内容
    replied_at = Column(String)
    reply_ref = Column(String)                        # 回函文号/来源
    created_by = Column(String, nullable=False)
    created_at = Column(String, nullable=False,
                        default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    updated_at = Column(String)


class ClarificationLetter(Base):
    """澄清问询函（编制与确认）；发出/回复跟踪见 InquiryLetter。"""
    __tablename__ = "clarification_letters"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'CONFIRMED')",
                        name="ck_clarification_letter_status"),
        Index("ix_clarification_letter_tenant", "tenant_id", "project_id"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # 144012：project_id 指向 canonical biz_projects 或 legacy projects（双平面，
    # 故不再加 FK；归属由 routers/clarification._project 校验）
    project_id = Column(Integer, nullable=True)
    document_id = Column(Integer, ForeignKey("bid_documents.id"), nullable=True)
    title = Column(String, nullable=False)
    reference_no = Column(String)
    status = Column(String, nullable=False, default="DRAFT")
    version = Column(Integer, nullable=False, default=0, server_default="0")
    created_by = Column(String, nullable=False)
    confirmed_by = Column(String)
    confirmed_at = Column(String)
    created_at = Column(String)
    updated_at = Column(String)


class ClarificationItem(Base):
    __tablename__ = "clarification_items"
    __table_args__ = (Index("ix_clarification_item_letter", "letter_id", "item_order"),)
    id = Column(Integer, primary_key=True)
    letter_id = Column(Integer, ForeignKey("clarification_letters.id"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    item_order = Column(Integer, nullable=False, default=0, server_default="0")
    title = Column(String, nullable=False)
    question_type = Column(String)
    source_quote = Column(Text)
    source_locator = Column(String)
    question = Column(Text, nullable=False)
    suggestion = Column(Text)
    severity = Column(String)
    included = Column(Boolean, nullable=False, default=True, server_default="1")
    created_at = Column(String)


class Supplier(Base):
    """产品寻源供应商（BS-01）；与产品多对多，价格/交期记录在关联上。"""
    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','INACTIVE')", name="ck_supplier_status"),
        Index("ix_supplier_tenant", "tenant_id", "name"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String, nullable=False)
    contact = Column(String)
    phone = Column(String)
    note = Column(Text)
    status = Column(String, nullable=False, default="ACTIVE")
    created_by = Column(String, nullable=False)
    created_at = Column(String)


class ProductSupplier(Base):
    __tablename__ = "product_suppliers"
    __table_args__ = (UniqueConstraint("product_id", "supplier_id",
                                       name="uq_product_supplier"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    unit_price = Column(Float)
    lead_time_days = Column(Integer)
    source_ref = Column(String)
    created_at = Column(String)


class DeliveryPackage(Base):
    """投标成果交付包（DL-01）：冻结后内容不可变，变更须派生新版本。"""
    __tablename__ = "delivery_packages"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT','FROZEN')", name="ck_delivery_status"),
        UniqueConstraint("tenant_id", "biz_project_id", "title", "version_no",
                         name="uq_delivery_pkg"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    title = Column(String, nullable=False)
    version_no = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False, default="DRAFT")
    excluded_json = Column(Text)
    created_by = Column(String, nullable=False)
    confirmed_by = Column(String)
    created_at = Column(String)
    confirmed_at = Column(String)
    export_digest = Column(String)
    exported_at = Column(String)


class DeliveryPackageItem(Base):
    __tablename__ = "delivery_package_items"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    package_id = Column(Integer, ForeignKey("delivery_packages.id"), nullable=False)
    section_key = Column(String, nullable=False)
    source_type = Column(String, nullable=False)
    source_id = Column(Integer)
    source_label = Column(String)
    order_no = Column(Integer, nullable=False, default=0)
    content_text = Column(Text)          # 冻结时刻渲染正文；导出只读这里
    content_digest = Column(String)      # sha256(content_text)
    included = Column(Boolean, nullable=False, default=True)
    excluded_reason = Column(String)


class ImportSession(Base):
    """招标资料导入会话（PROJECT_INTELLIGENCE_01）。

    只承载「解析中/待确认」的临时状态；提交后被 committed_project_id 指回正式项目。
    文件正文不入本表，落 BID_ARTIFACT_ROOT 下的持久目录（见 import_intel_service）。
    """
    __tablename__ = "import_sessions"
    __table_args__ = (
        CheckConstraint("status IN ('draft','parsed','committed','failed')",
                        name="ck_import_session_status"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    status = Column(String, nullable=False, default="draft")
    note = Column(Text)
    committed_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=True)
    committed_at = Column(String)
    created_by = Column(String, nullable=False)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class ImportSource(Base):
    """导入会话里的单个来源（文件或粘贴文本）。"""
    __tablename__ = "import_sources"
    __table_args__ = (
        UniqueConstraint("session_id", "sha256", name="uq_import_source_sha"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("import_sessions.id", ondelete="CASCADE"),
                        nullable=False)
    filename = Column(String, nullable=False)
    kind = Column(String, nullable=False)          # docx/xlsx/pdf/txt/text
    sha256 = Column(String, nullable=False)
    size = Column(Integer, default=0)
    text_len = Column(Integer, default=0)
    stored_path = Column(String)                   # 持久化相对路径（可为空：纯文本）
    raw_text = Column(Text)                        # 提取文本（截断由服务层控制）
    stats_json = Column(Text)                      # 行数/★▲计数/表结构等
    # MODULE_01C：结构化块（含页码/章节/表格行列/工作表/单元格），用于字段级追溯。
    # 解析失败或历史记录为 NULL 时回退到 raw_text，不伪造位置。
    blocks_json = Column(Text)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


class ImportField(Base):
    """识别出的单个字段，保留来源与定位，支持冲突与人工确认。"""
    __tablename__ = "import_fields"
    __table_args__ = (
        UniqueConstraint("session_id", "field", "source_id", name="uq_import_field"),
        CheckConstraint("status IN ('auto','manual','conflict','missing')",
                        name="ck_import_field_status"),
    )
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("import_sessions.id", ondelete="CASCADE"),
                        nullable=False)
    field = Column(String, nullable=False)
    value = Column(Text)
    source_id = Column(Integer, ForeignKey("import_sources.id", ondelete="SET NULL"))
    locator = Column(String)                       # 段落/工作表!单元格
    confidence = Column(Float, default=0.0)
    status = Column(String, nullable=False, default="auto")
    updated_at = Column(String)
    # MODULE_01A 来源追溯（全部 nullable：历史记录为 NULL 表示"未记录来源"，不伪造位置）
    page_no = Column(Integer)          # PDF/Word 页码（1 起）
    section_title = Column(String)     # 所属章节标题
    table_index = Column(Integer)      # 同文档内第几张表（0 起）
    row_index = Column(Integer)        # 表内行号（0 起，含表头）
    col_index = Column(Integer)        # 表内列号（0 起）
    sheet_name = Column(String)        # Excel 工作表名
    cell_range = Column(String)        # Excel 单元格/区域，如 B2:D2
    # MODULE_01C：命中的原始文本片段（不存模型总结），供核验时"查看出处"。
    raw_excerpt = Column(Text)


class WorkbenchSummary(Base):
    """项目建设内容总结（纯文本，可人工编辑并保存）。"""

    __tablename__ = "wb_summaries"
    __table_args__ = (UniqueConstraint("tenant_id", "biz_project_id",
                                       name="uq_wb_summary_project"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    content = Column(Text)
    source = Column(String, default="generated")     # generated/manual
    updated_by = Column(String)
    updated_at = Column(String)


class WorkbenchChapter(Base):
    """技术/商务标书框架章节。"""

    __tablename__ = "wb_chapters"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    name = Column(String, nullable=False)
    order_no = Column(Integer, default=0)
    category = Column(String, default="technical")     # technical/commercial
    objective = Column(Text)
    focus = Column(Text)
    details = Column(Text)
    materials = Column(Text)
    status = Column(String, default="planned")          # planned/writing/review/approved
    created_at = Column(String)


class WorkbenchChapterScore(Base):
    """章节 ↔ 评分项 多对多。"""

    __tablename__ = "wb_chapter_scores"
    __table_args__ = (UniqueConstraint("chapter_id", "score_item_id",
                                       name="uq_wb_chapter_score"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    chapter_id = Column(Integer, ForeignKey("wb_chapters.id", ondelete="CASCADE"),
                        nullable=False)
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=False)


class WorkbenchTask(Base):
    """方案编写任务（一个评分点/章节一份），保存正文与审核状态。"""

    __tablename__ = "wb_tasks"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    score_item_id = Column(Integer, ForeignKey("score_items_v2.id"), nullable=True)
    chapter_id = Column(Integer, ForeignKey("wb_chapters.id", ondelete="SET NULL"),
                        nullable=True)
    title = Column(String, nullable=False)
    content = Column(Text)
    status = Column(String, default="draft")
    version = Column(Integer, default=1)
    assignee = Column(String)
    review_note = Column(Text)
    created_at = Column(String)
    updated_at = Column(String)


class WorkbenchTaskVersion(Base):
    """任务版本快照（每次保存/审核留档）。"""

    __tablename__ = "wb_task_versions"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    task_id = Column(Integer, ForeignKey("wb_tasks.id", ondelete="CASCADE"), nullable=False)
    version = Column(Integer, nullable=False)
    content = Column(Text)
    status = Column(String)
    saved_by = Column(String)
    saved_at = Column(String)


class DocTemplate(Base):
    """历史方案模板（用户上传，区别于 solution_templates 的内置模板）。"""

    __tablename__ = "doc_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "sha256", name="uq_doc_template_sha"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String, nullable=False)
    kind = Column(String, nullable=False)          # technical/after_sales/implementation/...
    scenario = Column(String)                      # 适用场景说明
    original_project = Column(String)              # 原项目名称（仅留档，不用于新项目事实）
    filename = Column(String)
    sha256 = Column(String, nullable=False)
    size = Column(Integer, default=0)
    stored_path = Column(String)
    status = Column(String, default="parsed")      # parsed/failed
    confirmed = Column(Integer, default=0)         # 人工确认（0/1）
    uploaded_by = Column(String)
    uploaded_at = Column(String)


class DocTemplateSection(Base):
    """模板章节：保留原文，并标注是否属于旧项目专有数据。"""

    __tablename__ = "doc_template_sections"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    template_id = Column(Integer, ForeignKey("doc_templates.id", ondelete="CASCADE"),
                         nullable=False)
    level = Column(Integer, default=1)
    order_no = Column(Integer, default=0)
    title = Column(String)
    body = Column(Text)
    generic = Column(Integer, default=1)           # 1=可参考框架，0=旧项目专有
    kind = Column(String, default="heading")       # heading/table/sheet/body
    meta_json = Column(Text)                       # 表格/工作表结构（行列表头合并等）


class AiAuthoringProvider(Base):
    """方案编写用的第三方 AI Provider（密钥加密存放，不回显）。"""

    __tablename__ = "ai_authoring_providers"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_ai_provider_name"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String, nullable=False)
    base_url = Column(String, nullable=False)      # 需通过 SSRF 校验
    model = Column(String, nullable=False)
    api_key_enc = Column(Text)                     # Fernet 密文
    timeout_s = Column(Integer, default=60)
    enabled = Column(Integer, default=1)
    note = Column(String)
    created_by = Column(String)
    created_at = Column(String)
    last_test_at = Column(String)
    last_test_ok = Column(Integer)
    last_test_error = Column(String)


class AiAuthoringRequest(Base):
    """发送授权凭证：预览时落库，确认时校验内容未被篡改。"""

    __tablename__ = "ai_authoring_requests"
    id = Column(Integer, primary_key=True)
    request_id = Column(String, nullable=False, unique=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, nullable=False)
    score_item_id = Column(Integer, nullable=False)
    template_id = Column(Integer, nullable=True)
    provider_id = Column(Integer, nullable=False)
    model = Column(String)
    payload = Column(Text)                         # 实际将发送的文本
    payload_hash = Column(String, nullable=False)
    status = Column(String, default="pending")     # pending/confirmed/sent/failed/cancelled
    error = Column(Text)
    created_by = Column(String)
    created_at = Column(String)
    expires_at = Column(String)
    result_chars = Column(Integer, default=0)


class DocTemplateMerge(Base):
    """跨页表格合并候选与人工决定（PDF_TABLE_CONTINUATION_02）。"""

    __tablename__ = "doc_template_merges"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    template_id = Column(Integer, ForeignKey("doc_templates.id", ondelete="CASCADE"),
                         nullable=False)
    prev_section_id = Column(Integer, nullable=False)
    next_section_id = Column(Integer, nullable=False)
    prev_page = Column(Integer)
    next_page = Column(Integer)
    status = Column(String, default="pending")   # pending/merged/kept
    mode = Column(String, default="possible")    # auto/possible/manual
    evidence = Column(Text)                      # 判定依据（表头/列数/位置）
    decided_by = Column(String)
    decided_at = Column(String)
    note = Column(String)


class ClaimAudit(Base):
    """方案中的事实/承诺逐条核验状态（AI_AUTHORING_QUALITY_01 · 第 2 项）。"""

    __tablename__ = "claim_audits"
    __table_args__ = (UniqueConstraint("tenant_id", "task_id", "claim_hash",
                                       name="uq_claim_audit"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, nullable=False)
    task_id = Column(Integer, nullable=False)
    claim_hash = Column(String, nullable=False)
    claim_text = Column(Text)
    category = Column(String)
    status = Column(String, default="pending")   # pending/verified/removed
    note = Column(String)
    decided_by = Column(String)
    decided_at = Column(String)


class QualitySnapshot(Base):
    """一次质量评分结果（可追溯：版本/规则/时间/问题清单）。"""

    __tablename__ = "quality_snapshots"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, nullable=False)
    task_id = Column(Integer, nullable=False)
    task_version = Column(Integer, default=0)
    content_hash = Column(String)
    score = Column(Float, default=0.0)
    grade = Column(String)
    rules_version = Column(String)
    dimensions_json = Column(Text)
    issues_json = Column(Text)
    created_by = Column(String)
    created_at = Column(String)


class QualityOverride(Base):
    """低于阈值时的人工放行记录（必须带理由）。"""

    __tablename__ = "quality_overrides"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, nullable=False)
    task_id = Column(Integer, nullable=False)
    task_version = Column(Integer, default=0)
    score = Column(Float)
    reason = Column(Text, nullable=False)
    approved_by = Column(String)
    approved_at = Column(String)


class RemediationTask(Base):
    """质量整改任务（AI_QUALITY_DASHBOARD_02）。

    alert_key = 任务 + 维度 + 问题文本 的稳定哈希，用于跨次评分把同一问题关联起来。
    """

    __tablename__ = "remediation_tasks"
    __table_args__ = (UniqueConstraint("tenant_id", "task_id", "alert_key",
                                       name="uq_remediation_alert"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    project_id = Column(Integer, nullable=False)
    task_id = Column(Integer, nullable=False)
    alert_key = Column(String, nullable=False)
    category = Column(String)          # 质量等级/技术风险/商务风险/真实性风险
    level = Column(String)             # high/medium
    title = Column(String)
    detail = Column(Text)
    suggestion = Column(Text)
    status = Column(String, default="pending")   # pending/in_progress/done
    note = Column(Text)
    assignee = Column(String)
    created_by = Column(String)
    created_at = Column(String)
    updated_at = Column(String)


# =====================================================================
# REPAIR-24 — 飞轮复盘（Retrospective）
#
# 与既有对象的关系：
#   - tender / biz_project：唯一来源（复盘必须挂在真实招标与项目上）
#   - knowledge_documents：回流目标（source_type='retrospective', source_id=复盘 id）
#   - bid_results：结果事实来源之一（产线仍以 tender 聚合）
#
# 设计红线：
#   * 同一 (tenant, tender) 只允许一份复盘（唯一约束 uq_retrospective_tender）
#   * 只有 CONFIRMED 状态才可沉淀知识；AI 输出不得直接置为 CONFIRMED
#   * 证据以 evidence_kind/evidence_id 指向真实对象，不存自由文本来源
# =====================================================================


class Retrospective(Base):
    """一次投标的事后复盘（中标/未中标/废标）。"""

    __tablename__ = "retrospectives"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tender_id", name="uq_retrospective_tender"),
        Index("ix_retrospective_project", "tenant_id", "biz_project_id"),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', 'REJECTED')",
            name="ck_retrospective_status"),
        CheckConstraint(
            "outcome IN ('won', 'lost', 'invalid', 'abandoned', 'unknown')",
            name="ck_retrospective_outcome"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    biz_project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    tender_id = Column(Integer, ForeignKey("tenders.id"), nullable=False)
    outcome = Column(String, nullable=False, default="unknown")
    status = Column(String, nullable=False, default="DRAFT")
    summary = Column(Text)
    created_by = Column(String)
    submitted_by = Column(String)
    submitted_at = Column(String)
    confirmed_by = Column(String)
    confirmed_at = Column(String)
    rejected_reason = Column(Text)
    knowledge_status = Column(String, default="NONE")   # NONE / DEPOSITED
    knowledge_document_id = Column(Integer)
    deposited_at = Column(String)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    updated_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    tender = relationship("Tender", lazy="joined")
    findings = relationship("RetrospectiveFinding", back_populates="retrospective",
                            cascade="all, delete-orphan",
                            order_by="RetrospectiveFinding.order_no")


class RetrospectiveFinding(Base):
    """复盘条目：成功经验 / 失败原因 / 风险 / 改进措施。"""

    __tablename__ = "retrospective_findings"
    __table_args__ = (
        Index("ix_retrospective_finding_parent", "tenant_id", "retrospective_id"),
        CheckConstraint(
            "kind IN ('success', 'failure', 'risk', 'improvement')",
            name="ck_retrospective_finding_kind"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    retrospective_id = Column(Integer, ForeignKey("retrospectives.id", ondelete="CASCADE"),
                              nullable=False)
    kind = Column(String, nullable=False)
    title = Column(String)
    content = Column(Text, nullable=False)
    # 证据：指向真实对象（bid_result / score_item / analysis_item / document / chat）
    evidence_kind = Column(String)
    evidence_id = Column(Integer)
    evidence_note = Column(Text)
    order_no = Column(Integer, default=0)
    created_at = Column(String, default=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    retrospective = relationship("Retrospective", back_populates="findings")

# =====================================================================
# REPAIR-47A-35 — 执行检查点持久化（execution_checkpoints）
# =====================================================================
class ExecutionCheckpointRow(Base):
    """执行检查点（一次执行可保存多个）。

    设计约束：
    - ``checkpoint_id`` 全局唯一：业务主键，同时是审计事件 ``event_id`` 的前缀；
    - 同一 ``execution_id`` 允许多条（崩溃恢复需要历史序列），「最新」按 ``id`` 倒序；
    - ``tenant_id`` 非空且建索引，所有读写必须带租户过滤；
    - 节点集合以 JSON **文本** 存储（``*_json``），不依赖方言 JSON 类型的差异；
    - 物理删除：检查点是运行态数据，不是合规审计。审计留痕在
      ``ai_execution_events`` 的 ``CHECKPOINT_SAVED`` 事件里，删行不会抹掉
      「曾经保存过」的证据。
    """

    __tablename__ = "execution_checkpoints"
    __table_args__ = (
        Index("ix_execution_checkpoint_execution", "execution_id", "id"),
        Index("ix_execution_checkpoint_tenant", "tenant_id", "id"),
    )

    id = Column(Integer, primary_key=True)
    checkpoint_id = Column(String, nullable=False, unique=True)
    execution_id = Column(String, nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    graph_id = Column(String, nullable=False)
    completed_nodes_json = Column(Text, nullable=False, default="[]")
    pending_nodes_json = Column(Text, nullable=False, default="[]")
    failed_nodes_json = Column(Text, nullable=False, default="{}")
    context_snapshot_id = Column(String)
    status = Column(String, nullable=False, default="saved")
    created_at = Column(String, nullable=False)
