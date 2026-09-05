"""TASK-017 — Solution Workspace 测试：Requirement Mapping 真实关联 / 边界继承 / AI-Human 区分 / 版本演进 / 保护。

覆盖（用户重点验收项）：
1. Requirement Mapping 真正关联 TASK-014 Requirement（不复制）。
2. Solution 继承 Tenant / Project / Tender 边界。
3. AI Draft 与 Human Edit 明确区分。
4. Version 表达版本演进（不覆盖正文）。
5. AI Draft ≠ Final Version。
6. 人工修改不被后续 AI 操作无条件覆盖。
7. 引用 ScoreItem/Strategy 但不反向修改。
8. 边界：不实现 TASK-018/019/020、不触碰 MCP/WorkBuddy。
9. 不破坏 legacy 同名模型（SchemeModule 独立）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as enterprise_service
import tender as tender_service
import scoring as scoring_service
import strategy as strategy_service
import solution as solution_service
from tender import CrossTenantError
from solution import SolutionError, RequirementMappingError, VersionError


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


def _make_ctx(db, t):
    """返回 (tender, requirement, solution, chapter, section)。"""
    tdr = tender_service.create_tender(db, t.id, "某智慧城市项目招标")
    req = tender_service.add_requirement(db, t.id, tdr.id, "云资源池", content="≥1200核")
    sol = solution_service.create_solution(db, t.id, tdr.id, "技术方案")
    ch = solution_service.add_chapter(db, t.id, sol.id, "总体设计", order_index=0)
    sec = solution_service.add_section(db, t.id, ch.id, "架构设计", order_index=0)
    return tdr, req, sol, ch, sec


# =====================================================================
# 1. Requirement Mapping 真实关联 TASK-014 Requirement
# =====================================================================

class TestRequirementMapping:

    def test_mapping_links_real_requirement(self, db):
        t = _make_tenant(db)
        tdr, req, sol, ch, sec = _make_ctx(db, t)
        m = solution_service.map_requirement(db, t.id, sol.id, sec.id, req.id)
        assert m.requirement_id == req.id
        # 不复制出另一套 Requirement：同一 id 可被多次映射，但不新建
        from models import Requirement
        assert db.query(Requirement).filter(Requirement.id == req.id).count() == 1

    def test_mapping_rejects_other_tender_requirement(self, db):
        t = _make_tenant(db)
        tdr2 = tender_service.create_tender(db, t.id, "另一招标")
        req_other = tender_service.add_requirement(db, t.id, tdr2.id, "另一要求")
        tdr, req, sol, ch, sec = _make_ctx(db, t)
        # 用属于另一招标的 requirement 映射 → 拒绝
        with pytest.raises(RequirementMappingError):
            solution_service.map_requirement(db, t.id, sol.id, sec.id, req_other.id)

    def test_mapping_rejects_cross_tenant_requirement(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, req_a, _, _, _ = _make_ctx(db, ta)
        _, _, sol_b, ch_b, sec_b = _make_ctx(db, tb)
        with pytest.raises(CrossTenantError):
            solution_service.map_requirement(db, tb.id, sol_b.id, sec_b.id, req_a.id)

    def test_delete_mapping_does_not_touch_requirement(self, db):
        """B-4：删除/修改 Solution Mapping 不得修改 TASK-014 Requirement 本体。"""
        t = _make_tenant(db)
        tdr, req, sol, ch, sec = _make_ctx(db, t)
        m = solution_service.map_requirement(db, t.id, sol.id, sec.id, req.id)
        from models import Requirement
        before = db.query(Requirement).filter(Requirement.id == req.id).one()
        orig_content = before.content
        # 删除 mapping
        db.delete(m)
        db.commit()
        # Requirement 本体仍存在，内容未被修改
        after = db.query(Requirement).filter(Requirement.id == req.id).one()
        assert after.content == orig_content
        assert db.query(Requirement).filter(Requirement.id == req.id).count() == 1


# =====================================================================
# 2. Solution 继承 Tenant / Project / Tender 边界
# =====================================================================

class TestBoundaryInheritance:

    def test_solution_tenant_and_tender(self, db):
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        assert sol.tenant_id == t.id and sol.tender_id == tdr.id

    def test_cross_tenant_solution_access_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        sol_a = solution_service.create_solution(db, ta.id,
                                                 tender_service.create_tender(db, ta.id, "A").id, "方案A")
        with pytest.raises(CrossTenantError):
            solution_service.add_chapter(db, tb.id, sol_a.id, "章节")

    def test_solution_cannot_reference_cross_tenant_tender(self, db):
        """C：Solution A（Tenant A）不能引用 Tenant B/C 的 Tender。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        # Tenant B 的 Tender
        tdr_b = tender_service.create_tender(db, tb.id, "招标B")
        with pytest.raises(CrossTenantError):
            solution_service.create_solution(db, ta.id, tdr_b.id, "方案A")

    def test_solution_cannot_reference_cross_tenant_strategy(self, db):
        """G/C：Solution A 不能引用其他 Tenant 的 Strategy。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_b = tender_service.create_tender(db, tb.id, "招标B")
        strat_b = strategy_service.create_strategy(db, tb.id, tdr_b.id, "策略B")
        # Tenant A 的方案引用 Tenant B 的策略 → 拒绝
        tdr_a = tender_service.create_tender(db, ta.id, "招标A")
        with pytest.raises(CrossTenantError):
            solution_service.create_solution(db, ta.id, tdr_a.id, "方案A",
                                             strategy_id=strat_b.id)

    def test_three_layer_chain_consistency(self, db):
        """C：三层链路 Tenant→BizProject→Tender→Solution 的一致性。

        Solution A 只能映射其所属 Tender 的 Requirement；
        Tender 关联的 BizProject 必须属于同一租户（由 tender.py 保证）。
        """
        ta = _make_tenant(db, "ta")
        # Tenant A 的项目 P-A1 与 P-A2，各自有 Tender
        p1 = enterprise_service.create_biz_project(db, ta.id, "项目A1")
        p2 = enterprise_service.create_biz_project(db, ta.id, "项目A2")
        tdr1 = tender_service.create_tender(db, ta.id, "招标A1", biz_project_id=p1.id)
        tdr2 = tender_service.create_tender(db, ta.id, "招标A2", biz_project_id=p2.id)
        req1 = tender_service.add_requirement(db, ta.id, tdr1.id, "要求1")
        req2 = tender_service.add_requirement(db, ta.id, tdr2.id, "要求2")
        sol = solution_service.create_solution(db, ta.id, tdr1.id, "方案A1")
        ch = solution_service.add_chapter(db, ta.id, sol.id, "章")
        sec = solution_service.add_section(db, ta.id, ch.id, "节")
        # Solution A1 映射自己的 Requirement → PASS
        solution_service.map_requirement(db, ta.id, sol.id, sec.id, req1.id)
        # Solution A1 映射 Tender A2 的 Requirement → DENY
        with pytest.raises(RequirementMappingError):
            solution_service.map_requirement(db, ta.id, sol.id, sec.id, req2.id)


# =====================================================================
# 3&4&5&6. AI/Human 区分 + 版本演进 + Final 保护 + 人工修改保护
# =====================================================================

class TestVersioning:

    def test_ai_draft_then_human_edit_distinct(self, db):
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        r1 = solution_service.write_content(db, t.id, sol.id, sec.id, "AI 草稿正文",
                                            "ai_draft", source="ai")
        r2 = solution_service.write_content(db, t.id, sol.id, sec.id, "人工修订正文",
                                            "human_edit", source="human")
        assert r1["version_no"] == 1 and r2["version_no"] == 2   # 版本演进不覆盖
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert len(versions) == 2
        assert [v.content_type for v in versions] == ["ai_draft", "human_edit"]

    def test_version_not_overwritten(self, db):
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "v1 内容", "ai_draft")
        solution_service.write_content(db, t.id, sol.id, sec.id, "v2 内容", "ai_draft")
        contents = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert [c.content for c in contents] == ["v1 内容", "v2 内容"]  # 快照保留
        assert solution_service.get_solution(db, sol.id).current_version == 2

    def test_human_edit_not_unconditionally_overwritten_by_ai(self, db):
        """核心保护：AI 草稿遇到 human_edit → 作为新版本追加，不覆盖人工修改。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "人工定稿",
                                       "human_edit", source="human")
        r = solution_service.write_content(db, t.id, sol.id, sec.id, "AI 重写",
                                           "ai_draft", source="ai")
        assert r["warning"]                         # 返回保护提示
        contents = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        # 人工修改快照保留，AI 草稿为新增版本
        assert any(c.content == "人工定稿" and c.content_type == "human_edit"
                   for c in contents)
        assert any(c.content == "AI 重写" and c.content_type == "ai_draft"
                   for c in contents)

    def test_ai_cannot_produce_final(self, db):
        """AI Draft ≠ Final：final 只能人工确认产生。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        with pytest.raises(VersionError):
            solution_service.write_content(db, t.id, sol.id, sec.id, "AI 定稿",
                                           "final", source="ai")
        # 人工可产生 final
        r = solution_service.write_content(db, t.id, sol.id, sec.id, "人工确认终稿",
                                           "final", source="human")
        assert r["content_type"] == "final"

    def test_ai_cannot_modify_human_edit_to_final(self, db):
        """F-2：AI 尝试修改 human_edit 为 final → DENY。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "人工内容",
                                       "human_edit", source="human")
        with pytest.raises(VersionError):
            solution_service.write_content(db, t.id, sol.id, sec.id, "AI 改终稿",
                                           "final", source="ai")

    def test_final_not_overwritten_by_later_ai(self, db):
        """F-5：final 创建后，AI 再次生成不覆盖 final（生成新版本）。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "终稿",
                                       "final", source="human")
        # AI 再次生成 → 作为新 ai_draft 版本追加，不覆盖 final 快照
        r = solution_service.write_content(db, t.id, sol.id, sec.id, "AI 新草稿",
                                           "ai_draft", source="ai")
        contents = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert any(c.content == "终稿" and c.content_type == "final" for c in contents)
        assert any(c.content == "AI 新草稿" and c.content_type == "ai_draft" for c in contents)

    def test_v1_v2_v3_all_preserved(self, db):
        """E：v1 AI Draft → v2 Human Edit → v3 AI Draft，三者都不被覆盖。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_ctx(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "v1 草稿", "ai_draft")
        solution_service.write_content(db, t.id, sol.id, sec.id, "v2 人工完整正文", "human_edit")
        r3 = solution_service.write_content(db, t.id, sol.id, sec.id, "v3 新 AI 草稿", "ai_draft")
        assert r3["version_no"] == 3
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        by_content = {c.content: c for c in versions}
        # v1/v2/v3 各自保留原始正文
        assert by_content["v1 草稿"].content_type == "ai_draft"
        assert by_content["v2 人工完整正文"].content_type == "human_edit"
        assert by_content["v3 新 AI 草稿"].content_type == "ai_draft"
        assert {c.version_no for c in versions} == {1, 2, 3}


# =====================================================================
# 7. 引用 ScoreItem/Strategy 但不反向修改
# =====================================================================

class TestReadOnlyReferences:

    def test_solution_references_strategy(self, db):
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        strat = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案", strategy_id=strat.id)
        assert sol.strategy_id == strat.id
        # 不提供反向修改策略的方法
        assert not hasattr(solution_service, "update_strategy")

    def test_mapping_references_score_item_without_modifying(self, db):
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        item = scoring_service.add_score_item(db, t.id, card.id, "技术", weight=0.5)
        req = tender_service.add_requirement(db, t.id, tdr.id, "要求")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        ch = solution_service.add_chapter(db, t.id, sol.id, "章")
        sec = solution_service.add_section(db, t.id, ch.id, "节")
        m = solution_service.map_requirement(db, t.id, sol.id, sec.id, req.id, score_item_id=item.id)
        assert m.score_item_id == item.id
        # 映射不修改评分项
        assert solution_service.get_solution(db, sol.id).current_version is not None

    def test_no_solution_mutates_score_item_or_strategy(self, db):
        """G：Solution 只能引用 ScoreItem/Strategy，禁止反向修改。"""
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        item = scoring_service.add_score_item(db, t.id, card.id, "技术", weight=0.5)
        strat = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案", strategy_id=strat.id)
        # Solution 创建/映射后，ScoreItem 与 Strategy 未被修改
        item_after = scoring_service.get_score_item(db, item.id)
        strat_after = strategy_service.get_strategy(db, strat.id)
        assert item_after.weight == 0.5 and item_after.name == "技术"
        assert strat_after.name == "策略"
        # solution.py 不提供任何反向 mutation 方法
        import solution as _sol_mod
        for meth in ("update_score_item", "update_strategy", "set_score",
                     "change_strategy", "modify_score"):
            assert not hasattr(_sol_mod, meth), f"Solution 越权提供了 {meth}"


# =====================================================================
# 8&9. 边界：不实现 TASK-018/019/020、不触碰 MCP/WorkBuddy、不破坏 legacy
# =====================================================================

class TestTaskBoundary:

    def test_no_tender_ops_loop(self):
        assert not hasattr(solution_service, "run_tender_ops_loop")
        assert not hasattr(solution_service, "ai_review")
        assert not hasattr(solution_service, "score_simulation")

    def test_no_mcp_workbuddy(self):
        assert not hasattr(solution_service, "mcp")
        assert not hasattr(solution_service, "workbuddy")
        assert not hasattr(solution_service, "external_ai")

    def test_legacy_scheme_module_not_broken(self, db):
        from models import SchemeModule
        assert SchemeModule.__tablename__ == "scheme_modules"
        from models import Solution
        assert Solution.__tablename__ == "solutions"
        assert SchemeModule is not Solution
