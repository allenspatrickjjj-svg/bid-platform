"""MULTIFORMAT_AUTHORING_01 — 风险扫描与授权令牌。"""
from __future__ import annotations

import multiformat_export as mf


def test_scan_detects_service_commitments():
    risks = mf.scan_risks("提供 7×24 响应，4 小时内到场，质保 3 年", "售后服务")
    labels = {r["label"] for r in risks}
    assert any("7×24" in x for x in labels)
    assert any("到场" in x for x in labels)
    assert any("质保" in x for x in labels)


def test_scan_ignores_neutral_text():
    assert mf.scan_risks("本章描述系统组成与接口关系。", "技术方案") == []


def test_token_expired_rejected(monkeypatch):
    monkeypatch.setitem(mf._TOKENS, "t1", {"tenant": 3, "pid": 1, "payload": {},
                                           "exp": 0})
    try:
        mf._consume("t1", 3)
    except ValueError as exc:
        assert "过期" in str(exc)
    else:
        raise AssertionError("应当拒绝过期令牌")


def test_token_tenant_isolation(monkeypatch):
    import time as _t

    monkeypatch.setitem(mf._TOKENS, "t2", {"tenant": 3, "pid": 1, "payload": {},
                                           "exp": _t.time() + 100})
    try:
        mf._consume("t2", 4)
    except ValueError as exc:
        assert "过期" in str(exc)
    else:
        raise AssertionError("跨租户应被拒绝")


def test_unknown_token_rejected():
    try:
        mf._consume("nope", 3)
    except ValueError:
        pass
    else:
        raise AssertionError("未知令牌应被拒绝")
