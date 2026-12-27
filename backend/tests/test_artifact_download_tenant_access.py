"""成果制品下载的租户解析与授权（TENANT_ARTIFACT_ACCESS_FIX_01）。

回归目标：``GET /api/bid-artifacts/{id}/download`` 在下列三种历史缺陷下都必须
给出确定语义：

1. 多租户用户未显式给租户 → 旧实现直接 403（"缺少唯一有效的租户成员关系"）。
   修复后按「制品自身租户」锚定，再用调用者的有效成员关系求交。
2. 租户已锚定但身份桥未绑定时，旧实现一律 403，导致租户内合法管理员取不到
   自己租户的制品。修复后按 rbac.has_review_permission 同规则做 legacy
   admin/manager 回退（**仅读**且仅限已确认成员关系的租户）。
3. 未显式给租户时，跨租户制品必须与「不存在」同形（404），不得泄露存在性。
"""
from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from artifact_store import LocalArtifactStore
from auth import hash_password
from database import Base, get_db
from models import (
    BidArtifact,
    BidAssembly,
    BidAssemblyVersion,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    Tender,
    TenantUser,
    User,
)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    monkeypatch.setattr(
        "artifact_store.get_settings",
        lambda: type("S", (), {"bid_artifact_root": str(tmp_path / "artifacts")})(),
    )
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db, tmp_path
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _token(client, username, password="123456"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _artifact(db, tmp, tenant_id, name):
    """直接落一条制品（文件与 DB 记录一致），绕开完整 freeze 生命周期。"""
    tender = Tender(tenant_id=tenant_id, title=f"iso-{tenant_id}", status="analyzing")
    db.add(tender); db.commit(); db.refresh(tender)
    asm = BidAssembly(tenant_id=tenant_id, tender_id=tender.id, name="pkg",
                      created_by="iso", created_at="2026-12-01 00:00")
    db.add(asm); db.commit(); db.refresh(asm)
    ver = BidAssemblyVersion(tenant_id=tenant_id, bid_assembly_id=asm.id, version_no=1,
                             status="FROZEN", created_by="iso", created_at="2026-12-01 00:00")
    db.add(ver); db.commit(); db.refresh(ver)
    data = f"artifact-of-tenant-{tenant_id}-{name}".encode()
    key = f"iso/{name}.bin"
    digest, size = LocalArtifactStore(str(tmp / "artifacts")).put_once(tenant_id, key, data)
    row = BidArtifact(tenant_id=tenant_id, assembly_version_id=ver.id, artifact_type="DOCX",
                      file_name=f"{name}.bin", storage_key=key, media_type="application/octet-stream",
                      size_bytes=size, sha256=digest, created_by="iso", created_at="2026-12-01 00:00")
    db.add(row); db.commit(); db.refresh(row)
    return row, data


def _make_user(db, username, role="member"):
    user = User(username=username, name=username, role=role,
                password_hash=hash_password("pw"), created_at="2026-12-01 00:00")
    db.add(user); db.commit(); db.refresh(user)
    return user


def _bridge(db, tenant_id, username, perms=()):
    """建 TenantUser + 桥接 + 角色/成员关系，返回 legacy user。"""
    principal = TenantUser(tenant_id=tenant_id, username=username, name=username,
                           password_hash=hash_password("pw"), status="active")
    db.add(principal); db.commit(); db.refresh(principal)
    user = _make_user(db, username)
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant_id,
                                tenant_user_id=principal.id, role_code="member"))
    org = Organization(tenant_id=tenant_id, code=f"org-{username}", name="org")
    db.add(org); db.commit(); db.refresh(org)
    role_code = None
    if perms:
        role = Role(tenant_id=tenant_id, code=f"role-{username}", name=username, is_system=False)
        db.add(role); db.commit(); db.refresh(role)
        for code in perms:
            rbac_service.assign_permission_to_role(db, role.id, code)
        role_code = role.code
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()
    return user


def _setup(env):
    client, db, tmp = env
    from tenant import create_tenant

    t1 = create_tenant(db, "iso-t1", "Iso T1")
    t2 = create_tenant(db, "iso-t2", "Iso T2")

    admin = db.query(User).filter_by(username="admin").first()
    # 管理员同时是 T1/T2 成员，但两边都没有 tenant_user 绑定（复现生产形态）
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t1.id, role_code="member"))
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t2.id, role_code="member"))
    db.commit()

    _bridge(db, t1.id, "reader", perms=("bid_assembly.read",))
    _bridge(db, t1.id, "noperm")

    # 仅 T2 成员、未桥接的普通用户
    member = _make_user(db, "t2member")
    db.add(LegacyUserMembership(user_id=member.id, tenant_id=t2.id, role_code="member"))
    db.commit()

    art1, data1 = _artifact(db, tmp, t1.id, "a1")
    art2, data2 = _artifact(db, tmp, t2.id, "a2")
    return client, db, t1, t2, admin, art1, data1, art2, data2


def _get(client, token, path, tenant_header=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if tenant_header is not None:
        headers["X-Tenant-ID"] = str(tenant_header)
    return client.get(path, headers=headers)


def test_unauthenticated_is_401(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    assert _get(client, None, f"/api/bid-artifacts/{art1.id}/download").status_code == 401


def test_multitenant_admin_without_tenant_uses_artifact_tenant(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    token = _token(client, "admin")
    r = _get(client, token, f"/api/bid-artifacts/{art1.id}/download")
    assert r.status_code == 200, r.text
    assert hashlib.sha256(r.content).hexdigest() == art1.sha256
    assert r.headers["X-Artifact-SHA256"] == art1.sha256

    r2 = _get(client, token, f"/api/bid-artifacts/{art2.id}/download")
    assert r2.status_code == 200
    assert r2.content == data2


def test_explicit_tenant_still_wins_and_cross_tenant_is_404(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    token = _token(client, "admin")
    assert _get(client, token, f"/api/bid-artifacts/{art1.id}/download?tenant_id={t1.id}").status_code == 200
    # 显式选了 T2 去取 T1 的制品 → 404（不得跨租户命中）
    assert _get(client, token, f"/api/bid-artifacts/{art1.id}/download?tenant_id={t2.id}").status_code == 404
    # 非成员租户 → 404
    assert _get(client, token, f"/api/bid-artifacts/{art1.id}/download?tenant_id=99999").status_code == 404


def test_x_tenant_id_header_is_honoured(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    token = _token(client, "reader", "pw")
    # 前端同时发 header 与 query；只给 header 也必须生效
    r = _get(client, token, f"/api/bid-artifacts/{art1.id}/download", tenant_header=t1.id)
    assert r.status_code == 200, r.text


def test_bridged_reader_allowed_bridged_noperm_denied(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    reader = _token(client, "reader", "pw")
    assert _get(client, reader, f"/api/bid-artifacts/{art1.id}/download").status_code == 200

    noperm = _token(client, "noperm", "pw")
    assert _get(client, noperm, f"/api/bid-artifacts/{art1.id}/download").status_code == 403
    assert _get(client, noperm, f"/api/bid-artifacts/{art1.id}/download?tenant_id={t1.id}").status_code == 403


def test_unbridged_member_is_denied_but_scoped_to_own_tenant(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    token = _token(client, "t2member", "pw")
    # 自己租户的制品：已确认成员关系，但未桥接且非 admin/manager → 403（不因资源锚定提权）
    assert _get(client, token, f"/api/bid-artifacts/{art2.id}/download").status_code == 403
    # 他租户制品：与不存在同形 → 404
    assert _get(client, token, f"/api/bid-artifacts/{art1.id}/download").status_code == 404


def test_missing_artifact_is_404(env):
    client, db, t1, t2, admin, art1, data1, art2, data2 = _setup(env)
    token = _token(client, "admin")
    assert _get(client, token, "/api/bid-artifacts/999999/download").status_code == 404
