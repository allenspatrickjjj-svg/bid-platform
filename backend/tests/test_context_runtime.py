"""TASK-010 — Context Runtime 测试：Context Package 结构 / 组装 / 合并 / 校验。

覆盖：
- 各子上下文结构（Tenant/Project/Tender/Score/Strategy/Product/Knowledge）。
- ContextPackage 组装、访问、序列化、present_keys。
- ContextRuntime.build：组装、必填校验、未知域拒绝。
- ContextRuntime.merge：后置覆盖合并。
- 边界：本阶段不实现 RAG 检索 / 业务域数据模型（Knowledge 仅为引用占位）。
"""
from __future__ import annotations

import pytest

from ai.context import (
    ContextPackage,
    ContextRuntime,
    KnowledgeContext,
    ProductContext,
    ProjectContext,
    ScoreContext,
    StrategyContext,
    TenderContext,
    TenantContext,
    ContextMissingError,
    ContextRuntimeError,
)


# =====================================================================
# 子上下文结构
# =====================================================================

class TestSubContexts:

    def test_tenant_to_dict(self):
        c = TenantContext(tenant_id=1, tenant_code="t1", tenant_name="租户甲")
        assert c.to_dict() == {"tenant_id": 1, "tenant_code": "t1",
                               "tenant_name": "租户甲"}

    def test_project_to_dict(self):
        c = ProjectContext(project_id=10, name="某项目", stage="方案编制")
        d = c.to_dict()
        assert d["project_id"] == 10 and d["stage"] == "方案编制"

    def test_score_context_default_list(self):
        c = ScoreContext()
        assert c.items == []  # 默认空列表，非共享引用

    def test_knowledge_is_reference_placeholder_only(self):
        """Knowledge Context 仅承载引用占位（allowed_document_ids 默认最小权限）。"""
        c = KnowledgeContext(allowed_document_ids=[1, 2, 3])
        assert c.allowed_document_ids == [1, 2, 3]
        assert c.document_ids == []


# =====================================================================
# ContextPackage 容器
# =====================================================================

class TestContextPackage:

    def test_build_and_access(self):
        pkg = ContextPackage(
            tenant=TenantContext(tenant_id=1),
            project=ProjectContext(project_id=10),
        )
        assert pkg.tenant.tenant_id == 1
        assert pkg.project.project_id == 10
        assert pkg.score is None

    def test_set_get(self):
        pkg = ContextPackage()
        pkg.set("score", ScoreContext(estimated_score=88.0))
        assert pkg.get("score").estimated_score == 88.0
        with pytest.raises(KeyError):
            pkg.set("unknown_domain", object())
        with pytest.raises(KeyError):
            pkg.get("unknown_domain")

    def test_to_dict_roundtrip(self):
        pkg = ContextPackage(
            tenant=TenantContext(tenant_id=1, tenant_code="t1"),
            project=ProjectContext(project_id=10, name="P"),
        )
        d = pkg.to_dict()
        assert d["package_id"]
        assert d["tenant"]["tenant_code"] == "t1"
        assert d["project"]["name"] == "P"
        assert d["tender"] is None
        assert d["knowledge"] is None

    def test_present_keys(self):
        pkg = ContextPackage(
            tenant=TenantContext(tenant_id=1),
            strategy=StrategyContext(summary="s"),
        )
        assert set(pkg.present_keys()) == {"tenant", "strategy"}

    def test_merge_package_overrides(self):
        base = ContextPackage(
            tenant=TenantContext(tenant_id=1, tenant_name="甲"),
            project=ProjectContext(project_id=10),
        )
        other = ContextPackage(
            tenant=TenantContext(tenant_id=2, tenant_name="乙"),
            score=ScoreContext(estimated_score=90.0),
        )
        base.merge(other)
        assert base.tenant.tenant_id == 2       # 后置覆盖
        assert base.score.estimated_score == 90.0
        assert base.project.project_id == 10     # 未被覆盖


# =====================================================================
# ContextRuntime
# =====================================================================

class TestContextRuntime:

    def test_build_from_parts(self):
        rt = ContextRuntime()
        pkg = rt.build({
            "tenant": TenantContext(tenant_id=1),
            "project": ProjectContext(project_id=10),
            "score": ScoreContext(estimated_score=85.0),
        })
        assert pkg.tenant.tenant_id == 1
        assert pkg.score.estimated_score == 85.0

    def test_build_requires_present_keys(self):
        rt = ContextRuntime()
        with pytest.raises(ContextMissingError):
            rt.build({"tenant": TenantContext(tenant_id=1)}, require=("project",))

    def test_build_rejects_unknown_key(self):
        rt = ContextRuntime()
        with pytest.raises(ContextRuntimeError):
            rt.build({"bogus": object()})

    def test_merge_multiple_packages(self):
        rt = ContextRuntime()
        p1 = ContextPackage(tenant=TenantContext(tenant_id=1),
                            project=ProjectContext(project_id=10))
        p2 = ContextPackage(tenant=TenantContext(tenant_id=2),
                            tender=TenderContext(tenderer="某局"))
        p3 = ContextPackage(strategy=StrategyContext(summary="策略"))
        merged = rt.merge(p1, p2, p3)
        assert merged.tenant.tenant_id == 2      # 后置覆盖
        assert merged.project.project_id == 10   # 保留
        assert merged.tender.tenderer == "某局"
        assert merged.strategy.summary == "策略"

    def test_to_dict_passthrough(self):
        rt = ContextRuntime()
        pkg = ContextPackage(tenant=TenantContext(tenant_id=1))
        assert rt.to_dict(pkg)["tenant"]["tenant_id"] == 1


# =====================================================================
# 边界确认：不越界到 RAG / 业务域
# =====================================================================

class TestContextBoundary:

    def test_knowledge_has_no_retrieval_method(self):
        """Knowledge Context 本身无检索能力（RAG 检索由 TASK-011 提供）。
        `chunks` 是 TASK-011 写入的已授权片段数据字段，不是检索方法。"""
        c = KnowledgeContext()
        assert not hasattr(c, "retrieve")
        assert not hasattr(c, "search")
        # chunks 是结构化数据字段（TASK-011 写入已授权片段），非检索方法
        assert isinstance(c.chunks, list)

    def test_context_has_no_db_access(self):
        """Context Package 不持 DB 连接，仅含可 JSON 序列化的普通数据。"""
        pkg = ContextPackage(project=ProjectContext(project_id=1))
        d = pkg.to_dict()
        import json
        json.dumps(d)  # 可安全序列化
        assert not hasattr(pkg, "engine")
        assert not hasattr(pkg, "session")
