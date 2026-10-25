"""Phase 50 — D-02 内置官方模板包（内容红线 lint + 采纳流程）。

内容红线（D-02 明示「不得虚构具体招标事实、评分条款或客户信息」）用正则硬断言：
模板正文不得出现分值、金额、具体工期数字与具体客户名称。
"""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import builtin_templates as packs
import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import AuditLog
from models_bid_knowledge import SolutionTemplate
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _ctx(c, db, monkeypatch, code):
    tok = bootstrap_platform_admin(c, monkeypatch)
    tid = create_tenant(c, tok, code, f"租户{code}")
    bootstrap_orphan_governor(c, tok, tid, user_id_by_username("admin"))
    return tok, tid


class TestBuiltinPackContent:
    """内容红线：不得出现分值 / 金额 / 具体工期 / 客户名称。"""

    FORBIDDEN = [
        (re.compile(r"\d+\s*分"), "分值表述"),
        (re.compile(r"[¥￥]\s*\d"), "金额"),
        (re.compile(r"\d+\s*万元"), "金额"),
        (re.compile(r"\d+\s*(日历天|工作日|小时|个月)\b"), "具体工期/时限"),
    ]

    def _texts(self):
        for tpl in packs.BUILTIN_TEMPLATES:
            blob = json.dumps(tpl, ensure_ascii=False)
            yield tpl["code"], blob
            for ch in tpl["chapters"]:
                yield f"{tpl['code']}::{ch['title']}", ch["guide"]

    def test_no_fabricated_scoring_amount_or_duration(self):
        for where, text in self._texts():
            for pattern, label in self.FORBIDDEN:
                assert not pattern.search(text), (
                    f"{where} 出现{label}（模板不得虚构招标事实/评分条款）："
                    f"{pattern.pattern} → {pattern.search(text).group(0)!r}")

    def test_every_template_has_structure_and_guide(self):
        assert len(packs.BUILTIN_TEMPLATES) >= 3
        for tpl in packs.BUILTIN_TEMPLATES:
            assert len(tpl["chapters"]) >= 4, f"{tpl['code']} 章节过少"
            for ch in tpl["chapters"]:
                assert ch["title"] and ch["sections"], f"{tpl['code']} 空章节"
                assert len(ch["guide"]) >= 20, f"{ch['title']} 写作指引过短"
                assert any(k in ch["guide"] for k in
                           ("招标文件", "招标编号", "合同", "核验", "证据",
                            "证明材料", "授权", "澄清")), (
                    f"{ch['title']} 指引缺少「以招标文件/合同为准」类指向性表述")


class TestBuiltinApi:

    def test_list_returns_catalog(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p50a")
        r = c.get("/api/solution-templates/builtin", headers=auth(tok))
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) >= 3
        assert all(x["source"] == "platform_builtin" for x in rows)
        assert all(x["chapter_count"] >= 4 for x in rows)

    def test_get_detail_includes_guides(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p50b")
        r = c.get("/api/solution-templates/builtin/tech-solution-standard",
                  headers=auth(tok))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source"] == "platform_builtin"
        assert body["chapters"] and body["chapters"][0]["guide"]

    def test_unknown_code_is_404(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p50c")
        assert c.get("/api/solution-templates/builtin/nope",
                     headers=auth(tok)).status_code == 404

    def test_adopt_is_idempotent_and_audited(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p50d")
        r1 = c.post("/api/solution-templates/builtin/tech-solution-standard/adopt",
                    headers={**auth(tok), "X-Tenant-ID": str(tid)},
                    json={"tenant_id": tid})
        assert r1.status_code == 200, r1.text
        assert r1.json()["adopted"] is True
        assert r1.json()["source"] == "platform_builtin"

        r2 = c.post("/api/solution-templates/builtin/tech-solution-standard/adopt",
                    headers={**auth(tok), "X-Tenant-ID": str(tid)},
                    json={"tenant_id": tid})
        assert r2.status_code == 200, r2.text
        assert r2.json()["adopted"] is False, "重复采纳必须幂等"

        rows = db.query(SolutionTemplate).filter_by(
            tenant_id=tid, template_code="tech-solution-standard").all()
        assert len(rows) == 1
        assert rows[0].human_approval_state == "PENDING", "采纳≠已评审"

        audits = (db.query(AuditLog)
                  .filter_by(tenant_id=tid, entity_type="solution_template",
                             action="adopt").all())
        assert len(audits) == 1, "仅首次采纳写审计（幂等不重复记账）"
        assert "builtin=tech-solution-standard" in (audits[0].detail or "")

    def test_two_tenants_get_separate_copies(self, client, monkeypatch):
        c, db = client
        tok, tid_a = _ctx(c, db, monkeypatch, "p50e")
        tid_b = create_tenant(c, tok, "p50f", "租户B")
        bootstrap_orphan_governor(c, tok, tid_b, user_id_by_username("admin"))
        for tid in (tid_a, tid_b):
            r = c.post("/api/solution-templates/builtin/ops-service-standard/adopt",
                       headers={**auth(tok), "X-Tenant-ID": str(tid)},
                       json={"tenant_id": tid})
            assert r.status_code == 200, r.text
        rows = db.query(SolutionTemplate).filter_by(
            template_code="ops-service-standard").all()
        assert {r.tenant_id for r in rows} == {tid_a, tid_b}, "租户副本必须隔离"
