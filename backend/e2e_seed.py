"""E2E 隔离种子：为默认租户种一个【测试治理主体】。

为何需要
--------
治理门禁（V1.0）下，正常租户治理端点（provision 租户身份 / 建角色 / 授权 /
授角色）都要求操作者是【该租户治理主体 + 租户成员】。而首个治理主体的建立
（一次性系统引导 → 孤儿租户治理）在 E2E 中被刻意保留为「不执行真实提升」的
红线：不把任何用户提升为 platform_admin、不自动把 platform_admin 加入租户。

但 dev 种子库中租户 1 已有成员（manager），并非孤儿，孤儿治理天然拒绝，
导致正常治理链路在 E2E 隔离库中无法启动。本模块在【仅 dev + 显式开启】下，
为默认租户种一个测试治理主体（manager），使正常治理端点可用；与生产的
「用户授权首个治理主体」流程互不冲突——生产绝不注入（双 env 门控）。

安全边界
--------
- 仅当 ``BID_E2E_SEED_GOVERNOR=1`` 且 ``APP_ENV`` 非 prod 时调用（main.py 门控）。
- 幂等：已存在治理主体则不重复创建。
- 只影响 E2E 隔离临时库；不写真实开发库、不进生产。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from models import (
    LegacyUserMembership,
    Tenant,
    TenantGovernanceGrant,
    User,
)


def _now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")


def ensure_e2e_governor(db: Session, *, tenant_id: int = 1,
                        username: str = "manager") -> None:
    """确保默认租户存在一个测试治理主体（manager）。重复调用安全。"""
    tenant = db.query(Tenant).filter_by(id=tenant_id).first()
    actor = db.query(User).filter_by(username=username).first()
    if tenant is None or actor is None:
        return  # 种子用户尚未就绪（如全新库未跑 ensure_default_users）

    # 治理主体必须是租户成员（require_governor 的硬约束）
    if db.query(LegacyUserMembership.id).filter_by(
            tenant_id=tenant_id, user_id=actor.id).first() is None:
        db.add(LegacyUserMembership(
            user_id=actor.id, tenant_id=tenant_id, role_code="member"))
        db.flush()

    # 治理主体授权（幂等）
    if db.query(TenantGovernanceGrant.id).filter_by(
            tenant_id=tenant_id, user_id=actor.id).first() is None:
        db.add(TenantGovernanceGrant(
            tenant_id=tenant_id, user_id=actor.id, created_at=_now_iso()))

    db.commit()
