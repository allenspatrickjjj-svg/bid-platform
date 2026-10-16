"""CTX — Phase5-001 招标分析结构化 Context Builder 专项回归。

任务定位（TASK-AI-BID-PHASE5-001 / TENDER-CONTEXT-BUILDER-001）：
- **复用既有实现**：``BusinessAIContextBuilder``（business_ai_context.py，Phase 37.2
  已冻结的 server-controlled Context Builder，read-only、不落库、非 authority）。
  本文件**不新建第二套 Context Builder**，只对既有实现做 Phase5-001 验收级
  测试硬化（§5 CTX-01~CTX-18）。
- 服务层直调（构造时传入 server-derived tenant_id），与 HTTP 层
  ``resolve_tenant_for_user`` 的 fail-closed 语义等价；不 mock 任何授权路径。

红线：不伪造 Provider / 不伪造数据 / 不修改既有测试语义 / 内存 SQLite+StaticPool
隔离，绝不触碰真实库。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from tenant import create_tenant
import solution as solution_service
import analysis_service
from business_ai_context import (
    BusinessAIContextBuilder,
    TargetNotFoundError,
    CATEGORY_TENDER_CONTEXT,
    CATEGORY_CONFIRMED_ANALYSIS,
    CATEGORY_AUTHORIZED_KNOWLEDGE,
)
from models import Tender, TenderAnalysis, TenderAnalysisVersion, AITaskPackage


# ----------------------------------------------------------------------
# 环境（内存 SQLite + StaticPool 隔离，沿 test_phase37_2_context 红线）
# ----------------------------------------------------------------------

@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    yield s
    s.close()
    engine.dispose()


def _mk_tender(db, tenant_id, code="T-1"):
    t = Tender(tenant_id=tenant_id, code=code, title=f"招标{code}",
               status="open")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _mk_confirmed_analysis(db, tenant_id, tender):
    """造 CONFIRMED AnalysisVersion（沿 test_phase37_2_context 正确造法）。"""
    ana = TenderAnalysis(tenant_id=tenant_id, tender_id=tender.id)
    db.add(ana)
    db.commit()
    db.refresh(ana)
    v = TenderAnalysisVersion(tenant_id=tenant_id, tender_analysis_id=ana.id,
                              version_no=1, status="CONFIRMED",
                              created_by="human", created_at="2026-01-01T00:00:00")
    db.add(v)
    db.commit()
    db.refresh(v)
    return ana, v


def _build(db, tenant_id, tender_id, **kw):
    return BusinessAIContextBuilder(db, tenant_id).build_manifest(
        "analysis.suggest", "PLATFORM_AI",
        {"tender_id": tender_id}, **kw)


# =====================================================================
# CTX-01/02 正常构建 + 同租户可见
# =====================================================================

class TestNormalBuild:
    def test_ctx01_canonical_tender_builds_context(self, db):
        t = create_tenant(db, "p5a", "P5A")
        tender = _mk_tender(db, t.id)
        m = _build(db, t.id, tender.id)
        assert m["task_type"] == "analysis.suggest"
        assert m["business_domain"] == "Analysis"
        assert m["business_target"]["tender_id"] == tender.id
        assert m["readiness"] in ("READY", "BLOCKED")
        # Tender Context 类别必包含且权威
        assert CATEGORY_TENDER_CONTEXT in m["included_categories"]

    def test_ctx02_same_tenant_fully_visible(self, db):
        t = create_tenant(db, "p5b", "P5B")
        tender = _mk_tender(db, t.id)
        _mk_confirmed_analysis(db, t.id, tender)
        m = _build(db, t.id, tender.id)
        # 有 CONFIRMED 分析 → readiness READY，analysis 类别 included
        assert m["readiness"] == "READY"
        assert CATEGORY_CONFIRMED_ANALYSIS in m["included_categories"]


# =====================================================================
# CTX-03/04/18 租户边界（cross-tenant / forged / 全链路）
# =====================================================================

class TestTenantBoundary:
    def test_ctx03_cross_tender_invisible(self, db):
        ta = create_tenant(db, "p5ca", "P5CA")
        tb = create_tenant(db, "p5cb", "P5CB")
        tender_b = _mk_tender(db, tb.id, "T-B")
        # 用租户 A 的 builder 读租户 B 的 tender → TargetNotFound（不泄露存在性）
        with pytest.raises(TargetNotFoundError):
            _build(db, ta.id, tender_b.id)

    def test_ctx04_forged_tenant_fail_closed(self, db):
        ta = create_tenant(db, "p5da", "P5DA")
        tb = create_tenant(db, "p5db", "P5DB")
        tender_b = _mk_tender(db, tb.id, "T-B2")
        # 伪造：builder 绑定租户 A，但 business_refs 指向租户 B 的资源。
        # server-derived tenant_id=A 是不可信输入无法覆盖的 → 必然 not found。
        with pytest.raises(TargetNotFoundError):
            BusinessAIContextBuilder(db, ta.id).build_manifest(
                "analysis.suggest", "PLATFORM_AI", {"tender_id": tender_b.id})

    def test_ctx18_tenant_boundary_on_solution_chain(self, db):
        ta = create_tenant(db, "p5ea", "P5EA")
        tb = create_tenant(db, "p5eb", "P5EB")
        tender_b = _mk_tender(db, tb.id, "T-B3")
        sol_b = solution_service.create_solution(db, tb.id, tender_b.id, "方案B")
        db.commit()
        # solution.generate_section 走 solution 链（required: tender_id+solution_id）
        # → 用租户 A 的 builder 读租户 B 的资源 → 同样租户隔离
        with pytest.raises(TargetNotFoundError):
            BusinessAIContextBuilder(db, ta.id).build_manifest(
                "solution.generate_section", "PLATFORM_AI",
                {"tender_id": tender_b.id, "solution_id": sol_b.id})


# =====================================================================
# CTX-05/10 错误语义（不吞 401/403/404 → 服务层 TargetNotFoundError 映射 404）
# =====================================================================

class TestErrorSemantics:
    def test_ctx10_nonexistent_tender_raises_not_found(self, db):
        t = create_tenant(db, "p5f", "P5F")
        with pytest.raises(TargetNotFoundError):
            _build(db, t.id, 999999)

    def test_ctx05_unauthorized_resource_denied_not_500(self, db):
        # 未授权/跨租户资源访问沿既有 error boundary（TargetNotFoundError，
        # 调用方映射 404），绝不抛裸 Exception 变 500。
        ta = create_tenant(db, "p5ga", "P5GA")
        tb = create_tenant(db, "p5gb", "P5GB")
        tender_b = _mk_tender(db, tb.id, "T-B4")
        try:
            _build(db, ta.id, tender_b.id)
            raised = None
        except TargetNotFoundError as e:
            raised = e
        except Exception as e:  # noqa: BLE001 — 任何非 TargetNotFound 都判失败
            raised = ("WRONG_TYPE", type(e).__name__)
        assert isinstance(raised, TargetNotFoundError), (
            f"授权失败应映射为 TargetNotFoundError(→404)，得到: {raised!r}")


# =====================================================================
# CTX-06/07 合法空数据（空集合而非伪数据）
# =====================================================================

class TestEmptyData:
    def test_ctx06_empty_knowledge_returns_empty_not_fabricated(self, db):
        t = create_tenant(db, "p5h", "P5H")
        tender = _mk_tender(db, t.id)
        _mk_confirmed_analysis(db, t.id, tender)
        # 不提供 document_id / allowed_document_ids → 空授权不检索，
        # AUTHORIZED_KNOWLEDGE 类别不得出现（不是伪造成有知识）。
        m = _build(db, t.id, tender.id)
        assert CATEGORY_AUTHORIZED_KNOWLEDGE not in m["included_categories"]

    def test_ctx07_empty_confirmed_analysis_blocked_not_faked(self, db):
        t = create_tenant(db, "p5i", "P5I")
        tender = _mk_tender(db, t.id)
        # 无 CONFIRMED 分析 → readiness=BLOCKED + missing_required 非空（fail closed）
        m = _build(db, t.id, tender.id)
        assert m["readiness"] == "BLOCKED"
        assert len(m["missing_required"]) > 0
        assert CATEGORY_CONFIRMED_ANALYSIS in m["excluded_categories"]


# =====================================================================
# CTX-08/09/16/17 确定性 / 可序列化 / 重复执行一致
# =====================================================================

class TestDeterminism:
    def test_ctx16_output_json_serializable(self, db):
        t = create_tenant(db, "p5j", "P5J")
        tender = _mk_tender(db, t.id)
        m = _build(db, t.id, tender.id)
        # 必须可稳定 JSON 序列化（普通数据类型，无 DB 对象/secret）
        s = json.dumps(m, ensure_ascii=False, sort_keys=True)
        assert isinstance(s, str) and len(s) > 0

    def test_ctx17_same_input_same_output_digest(self, db):
        t = create_tenant(db, "p5k", "P5K")
        tender = _mk_tender(db, t.id)
        m1 = _build(db, t.id, tender.id)
        m2 = _build(db, t.id, tender.id)
        # canonical digest 确定性：相同输入 + 相同 DB 状态 → 相同 digest
        assert m1["manifest_digest"] == m2["manifest_digest"]
        assert m1["included_categories"] == m2["included_categories"]
        assert m1["required_inputs_status"] == m2["required_inputs_status"]

    def test_ctx08_categories_order_stable(self, db):
        t = create_tenant(db, "p5l", "P5L")
        tender = _mk_tender(db, t.id)
        orders = []
        for _ in range(3):
            m = _build(db, t.id, tender.id)
            orders.append(tuple(c["category"] for c in m["categories"]))
        # 重复执行类别顺序稳定（不依赖 dict 随机序 / 无序 DB 返回）
        assert orders[0] == orders[1] == orders[2]

    def test_ctx09_repeat_build_no_unexpected_duplication(self, db):
        t = create_tenant(db, "p5m", "P5M")
        tender = _mk_tender(db, t.id)
        m = _build(db, t.id, tender.id)
        cats = [c["category"] for c in m["categories"]]
        # 同一 category 不重复（重复 source 不产生非预期重复）
        assert len(cats) == len(set(cats))


# =====================================================================
# CTX-11/12 零写入 / 非第二 authority
# =====================================================================

class TestReadOnlyAndAuthority:
    def test_ctx11_build_produces_no_db_write(self, db):
        t = create_tenant(db, "p5n", "P5N")
        tender = _mk_tender(db, t.id)
        writes = []

        @event.listens_for(db, "before_flush")
        def _spy(session, flush_context, instances):
            writes.extend(list(session.new) + list(session.dirty)
                          + list(session.deleted))

        _build(db, t.id, tender.id)
        db.flush()
        assert writes == [], f"Context Builder 不得写业务事实，捕获写入: {writes!r}"

    def test_ctx12_no_new_authority_table_created(self, db):
        t = create_tenant(db, "p5o", "P5O")
        tender = _mk_tender(db, t.id)
        before = db.query(AITaskPackage).count()
        _build(db, t.id, tender.id)
        db.flush()
        # 不创建 AITaskPackage / 任何 execution authority 记录
        assert db.query(AITaskPackage).count() == before
        # manifest 自声明非 authority（readiness 字段存在，无 authority 标记）
        m = _build(db, t.id, tender.id)
        assert "manifest_digest" in m  # 派生 DTO 指纹，非 authority 主键


# =====================================================================
# CTX-13/14/15 Provider / Human Gate / ID-equality
# =====================================================================

class TestBoundaryNoBypass:
    def test_ctx13_no_provider_invocation(self, db):
        # 源码级保证：business_ai_context 不 import 任何 provider/gateway 调用。
        # 运行级保证：build_manifest 是纯 DB 读 + DTO 组装，无网络出口。
        # （conftest 网络出口阻断 fixture 在场时，任何真实 Provider 调用会被拦。）
        import business_ai_context as mod
        import inspect
        src = inspect.getsource(mod)
        for tok in ("launch_business_ai", "gateway_executor.execute",
                    "provider_resolver.resolve_and_call", "requests.post",
                    "httpx.post", "openai.", "volcark"):
            assert tok not in src, f"Context Builder 不得触发 Provider: 命中 {tok}"

    def test_ctx14_no_human_gate_trigger(self, db):
        import business_ai_context as mod
        import inspect
        src = inspect.getsource(mod)
        # 不调 human_review / 不 transition_job / 不 write final
        for tok in ("human_review(", "transition_job(", "write_content(",
                    "ResultReview(", "approve_execution(", "reject_execution("):
            assert tok not in src, f"Context Builder 不得触发 Human Gate: 命中 {tok}"

    def test_ctx15_no_id_equality_guessing(self, db):
        import business_ai_context as mod
        import inspect
        src = inspect.getsource(mod)
        # 无 attempt_no+1 / id+1 / project_id 数字巧合等 ID-equality mapping
        for tok in ("attempt_no + 1", "attempt_no+1", ".id + 1", "id+1 ==",
                    "project_id ==", "user.id ==", "tenant_user_id =="):
            assert tok not in src, f"Context Builder 不得 ID-equality guessing: 命中 {tok}"
