"""Phase 12.4 — Capability Matching 测试（企业能力 → 策略）。

覆盖：
- 能力登记：类别/证据类型枚举校验；**事实能力必须携带核实人**（缺 → 拒绝）。
- **AI 推断 ≠ 企业事实**：ai_inference 可登记，但生成策略时一律跳过。
- 能力 → 策略：仅已核实的 human_fact 进入 Strength，provenance=capability，幂等。
- Tenant Isolation：跨租户登记 / 跨租户匹配均拒绝。
- 边界：不实现 approval/versioning（12.5）；不碰 Agent / 确认机制。

隔离纪律：内存 SQLite + StaticPool，不触碰真实库。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import enterprise as enterprise_service
import strategy as strategy_service
import capability as capability_service
from enterprise import CrossTenantError
from strategy import StrategyError


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_enterprise(db, t, code="e1"):
    return enterprise_service.create_enterprise(db, t.id, code, f"企业{code}")


def _make_strategy(db, t, name="策略A"):
    tdr = tender_service.create_tender(db, t.id, "某招标")
    return strategy_service.create_strategy(db, t.id, tdr.id, name)


# =====================================================================
# 能力登记
# =====================================================================

class TestCapabilityCrud:

    def test_create_human_fact_capability(self, db):
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        cap = capability_service.create_capability(
            db, t.id, ent.id, "CMMI5 认证", category="qualification",
            level="五级", valid_until="2028-12-31",
            evidence_ref="证书 CMMI-2025-001", verified_by="张三")
        assert cap.tenant_id == t.id and cap.enterprise_id == ent.id
        assert cap.evidence_type == "human_fact"
        assert cap.verified_by == "张三" and cap.verified_at

    def test_human_fact_without_verifier_rejected(self, db):
        """红线：未核实的能力不得伪装为企业事实。"""
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        with pytest.raises(StrategyError):
            capability_service.create_capability(db, t.id, ent.id, "某资质",
                                                 verified_by="")

    def test_invalid_category_or_evidence_type_rejected(self, db):
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        with pytest.raises(StrategyError):
            capability_service.create_capability(db, t.id, ent.id, "x",
                                                 category="bogus", verified_by="张三")
        with pytest.raises(StrategyError):
            capability_service.create_capability(db, t.id, ent.id, "x",
                                                 evidence_type="bogus")

    def test_ai_inference_can_be_recorded_but_unverified(self, db):
        """AI 推断可登记（记录推断本身），但无核实人、默认不进入策略。"""
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        cap = capability_service.create_capability(db, t.id, ent.id, "疑似具备大模型能力",
                                                   category="technical",
                                                   evidence_type="ai_inference")
        assert cap.evidence_type == "ai_inference"
        assert not cap.verified_by and not cap.verified_at

    def test_list_capabilities_filters(self, db):
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        capability_service.create_capability(db, t.id, ent.id, "资质A", verified_by="张三")
        capability_service.create_capability(db, t.id, ent.id, "推断B",
                                             category="technical",
                                             evidence_type="ai_inference")
        assert len(capability_service.list_capabilities(db, t.id)) == 2
        assert len(capability_service.list_capabilities(
            db, t.id, evidence_type="human_fact")) == 1
        assert len(capability_service.list_capabilities(
            db, t.id, enterprise_id=ent.id, evidence_type="ai_inference")) == 1

    def test_cross_tenant_capability_registration_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        ent_a = _make_enterprise(db, ta, "ea")
        with pytest.raises(CrossTenantError):
            capability_service.create_capability(db, tb.id, ent_a.id, "x",
                                                 verified_by="张三")


# =====================================================================
# 能力 → 策略
# =====================================================================

class TestCapabilityToStrategy:

    def test_only_verified_facts_enter_strategy(self, db):
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        s = _make_strategy(db, t)
        capability_service.create_capability(db, t.id, ent.id, "CMMI5",
                                             level="五级", verified_by="张三")
        capability_service.create_capability(db, t.id, ent.id, "疑似大模型能力",
                                             category="technical",
                                             evidence_type="ai_inference")
        res = capability_service.generate_strengths_from_capabilities(
            db, t.id, s.id, enterprise_id=ent.id, created_by="user-1")
        assert res["created_count"] == 1
        assert res["skipped_inference"] == 1     # AI 推断绝不作为企业事实
        swot = strategy_service.get_strategy_swot(db, t.id, s.id)
        assert len(swot["strengths"]) == 1
        assert "CMMI5" in swot["strengths"][0]["content"]
        assert swot["strengths"][0]["source_type"] == "capability"
        assert swot["strengths"][0]["source_ref"].startswith("能力#")
        assert swot["strengths"][0]["created_by"] == "user-1"

    def test_generate_is_idempotent(self, db):
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        s = _make_strategy(db, t)
        capability_service.create_capability(db, t.id, ent.id, "ISO27001",
                                             verified_by="李四")
        first = capability_service.generate_strengths_from_capabilities(
            db, t.id, s.id, enterprise_id=ent.id)
        second = capability_service.generate_strengths_from_capabilities(
            db, t.id, s.id, enterprise_id=ent.id)
        assert first["created_count"] == 1
        assert second["created_count"] == 0 and second["skipped_existing"] == 1

    def test_missing_evidence_fact_without_verifier_skipped(self, db):
        """human_fact 但核实人为空（历史脏数据）同样不得进入策略。"""
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        s = _make_strategy(db, t)
        cap = capability_service.create_capability(db, t.id, ent.id, "待核实资质",
                                                   verified_by="王五")
        cap.verified_by = ""      # 模拟核实人被清空
        db.commit()
        res = capability_service.generate_strengths_from_capabilities(
            db, t.id, s.id, enterprise_id=ent.id)
        assert res["created_count"] == 0 and res["skipped_inference"] == 1

    def test_cross_tenant_strategy_or_enterprise_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        ent_a = _make_enterprise(db, ta, "ea")
        capability_service.create_capability(db, ta.id, ent_a.id, "资质A",
                                             verified_by="张三")
        s_b = _make_strategy(db, tb, "策略B")
        with pytest.raises(CrossTenantError):
            capability_service.generate_strengths_from_capabilities(
                db, tb.id, s_b.id, enterprise_id=ent_a.id)
        s_a = _make_strategy(db, ta, "策略A")
        with pytest.raises(CrossTenantError):
            capability_service.generate_strengths_from_capabilities(
                db, tb.id, s_a.id, enterprise_id=None)
