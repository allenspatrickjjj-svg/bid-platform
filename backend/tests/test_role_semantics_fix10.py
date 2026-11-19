"""FIX-10 角色语义：普通成员 / 平台管理员 两条路径都要成立。"""
import pytest
import routers.rbac as rbac_router
from test_security_tenant_path_batch2 import world, _login  # 复用夹具


def test_platform_admin_can_list_other_tenant_roles(world, monkeypatch):
    """平台管理员保留跨租户可见性（FIX-09 显式旁路）。"""
    c, db, ids = world
    _, tb = ids["B"]
    auth = _login(c, "alpha")
    monkeypatch.setattr(rbac_router, "is_platform_admin", lambda _db, _uid: True)
    r = c.get(f"/api/tenants/{tb.id}/roles", headers=auth)
    assert r.status_code == 200, r.text[:160]


def test_plain_member_cannot_list_other_tenant_roles(world, monkeypatch):
    """普通成员（非平台管理员）不得跨租户。"""
    c, db, ids = world
    _, tb = ids["B"]
    auth = _login(c, "alpha")
    monkeypatch.setattr(rbac_router, "is_platform_admin", lambda _db, _uid: False)
    r = c.get(f"/api/tenants/{tb.id}/roles", headers=auth)
    assert r.status_code in (403, 404), r.text[:160]
