"""REPAIR-43 — Provider 启停、密钥掩码与"AI 结果不成为正式成果"。

真实验证（不向外部发送业务资料）：
- 停用 Provider 后，已授权请求也不得发送（REPAIR-43 修复点）；
- 密钥在 API 序列化中只出现掩码；
- 生成结果落 WorkbenchTask draft + 版本，不直接改写已审核内容。
"""
from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import ai_authoring as svc
from auth import hash_password
from database import Base
from models import (AiAuthoringProvider, AiAuthoringRequest, BizProject,
                    Tenant, TenantUser, User, WorkbenchTask)


@pytest.fixture()
def db():
    # REPAIR-47A-19：局部变量原名 `engine`，虽然这里是内存库，但静态隔离守卫
    # （test_test_isolation）按**文本**匹配建表语句的 bind 参数，连注释也会命中，
    # 会把内存库误判成"在真实库建表"。按项目既有约定改名为 `tmp_engine`——
    # 该约定本来就是为了让扫描无歧义。行为零变化。
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    yield session
    session.close()
    tmp_engine.dispose()


def _seed(db, enabled=1, monkeypatch=None):
    if monkeypatch is not None:
        # 隔离测试模式才允许 http/回环地址，生产默认拒绝（保持 SSRF 策略不变）
        monkeypatch.setenv("ALLOW_PRIVATE_PROVIDER", "1")
    t = Tenant(code="r43", name="租户", status="active")
    db.add(t); db.commit(); db.refresh(t)
    u = TenantUser(tenant_id=t.id, username="u43", name="u",
                   password_hash=hash_password("pw"), status="active")
    db.add(u); db.commit(); db.refresh(u)
    p = BizProject(tenant_id=t.id, name="P43", code="R43-P", status="active")
    db.add(p); db.commit(); db.refresh(p)
    provider = AiAuthoringProvider(
        tenant_id=t.id, name="本地测试 Provider",
        base_url="http://127.0.0.1:9", model="stub",
        api_key_enc=svc.encrypt_key("sk-test-1234567890"),
        timeout_s=2, enabled=enabled, note="", created_by="u43", created_at=svc._now())
    db.add(provider); db.commit(); db.refresh(provider)
    text = "R43 测试正文"
    req = AiAuthoringRequest(
        request_id="req-r43-1", tenant_id=t.id, project_id=p.id,
        score_item_id=1, template_id=None, provider_id=provider.id, model="stub",
        payload=text, payload_hash=hashlib.sha256(text.encode()).hexdigest(),
        status="pending", created_by="u43", created_at=svc._now(), expires_at="2099-01-01 00:00")
    db.add(req); db.commit()
    return t, u, p, provider, req


def test_disabled_provider_blocks_send(db, monkeypatch):
    t, u, p, provider, req = _seed(db, enabled=0)
    called = {"n": 0}

    def _boom(*a, **k):
        called["n"] += 1
        raise AssertionError("停用的 Provider 不得被调用")
    monkeypatch.setattr(svc, "_call_provider", _boom)

    with pytest.raises(ValueError) as ei:
        svc.run_request(db, t.id, request_id=req.request_id, confirmed=True, user=u)
    assert "已停用" in str(ei.value)
    assert called["n"] == 0


def test_disable_after_preview_still_blocked(db, monkeypatch):
    """预览时启用、随后停用：发送前必须重新校验（本轮修复点）。"""
    t, u, p, provider, req = _seed(db, enabled=1, monkeypatch=monkeypatch)
    provider.enabled = 0
    db.commit()
    monkeypatch.setattr(svc, "_call_provider",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应调用")))
    with pytest.raises(ValueError) as ei:
        svc.run_request(db, t.id, request_id=req.request_id, confirmed=True, user=u)
    assert "已停用" in str(ei.value)


def test_unconfirmed_request_never_sent(db, monkeypatch):
    t, u, p, provider, req = _seed(db, enabled=1, monkeypatch=monkeypatch)
    monkeypatch.setattr(svc, "_call_provider",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("未确认不得调用")))
    with pytest.raises(ValueError) as ei:
        svc.run_request(db, t.id, request_id=req.request_id, confirmed=False, user=u)
    assert "确认" in str(ei.value)


def test_ai_output_is_draft_not_formal(db, monkeypatch):
    t, u, p, provider, req = _seed(db, enabled=1, monkeypatch=monkeypatch)
    monkeypatch.setattr(svc, "_call_provider",
                        lambda provider_, payload, model: (True, "AI 生成内容", ""))
    out = svc.run_request(db, t.id, request_id=req.request_id, confirmed=True, user=u)
    assert out.get("status") == "sent"
    task = db.query(WorkbenchTask).filter_by(tenant_id=t.id, biz_project_id=p.id).first()
    assert task is not None
    assert task.status == "draft"           # AI 结果只能是草稿
    assert task.content == "AI 生成内容"
    assert int(task.version) >= 2           # 产生新版本，不覆盖历史


def test_api_key_is_masked(db):
    t, u, p, provider, req = _seed(db, enabled=1)
    masked = svc.mask_key(provider.api_key_enc)
    assert masked.startswith("sk-t") and masked.endswith("7890")
    assert "test-1234" not in masked
