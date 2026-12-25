"""TASK-025 — Tender Operations Flywheel（投标作战飞轮，Phase F）。

链路（docs/task-roadmap.md）：
    Project Opportunity
    → Tender Analysis
    → Strategy
    → Solution
    → AI Execution
    → AI Review
    → Score Simulation
    → Human Confirmation
    → Tender
    → Result
    → Retrospective
    → Knowledge

形成飞轮：
    更多项目 → 更多企业知识 → 更强 Context → 更好的策略
    → 更好的方案 → 更高的中标能力

架构定位：
- 本模块是【编排层】，复用已有能力，不重复造轮子：
    * TenderOpsLoop（TASK-018）：Tender Analysis / Strategy / Solution / AI Execution
    * analyze_solution（TASK-019）：AI Review
    * simulate_scores（TASK-020）：Score Simulation
    * human_review（TASK-024）：Human Confirmation / Result
    * rag（TASK-011）：Retrospective → Knowledge 沉淀（飞轮知识闭环）
- 飞轮末尾把复盘经验沉淀到 RAG KnowledgeBase，形成"更多知识→更强 Context"。

安全：
- 全部按 tenant_id 隔离，跨租户默认拒绝。
- 知识沉淀走 RAG（Permission Filter 在 SQL 数据路径层，未授权不可见）。

边界：
- 本 TASK 不实现 TASK-026 Observability / Audit / Cost（独立 TASK）。
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from tender import get_tender, CrossTenantError
from tenant import get_tenant
from job import get_job
import tender_ops as ops
import solution as solution_service
import review as review_service
import simulation as sim_service
import result_pipeline as rp
import rag as rag_service
from models import (
    KnowledgeDocument,
    KnowledgeBase,
    SolutionContent,
    SolutionSection,
    SolutionChapter,
    ResultReview,
    ReviewResult,
)


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class FlywheelError(Exception):
    """飞轮基础错误。"""


class KnowledgeGateError(FlywheelError):
    """Knowledge Deposit 门禁拒绝（fail closed）：未满足「已确认终稿」前置条件。"""


# Phase 28 — 知识沉淀权限点（须由已认证人类主体持有，AI/MCP/WorkBuddy 执行体不得绕过）
KNOWLEDGE_DEPOSIT_PERMISSION = "knowledge.deposit"

# 已确认终稿沉淀来源租户经验知识库的固定 code
ACCEPTED_FINAL_KB_CODE = "bid-experience"


def _positive_int(value):
    """严格正整数校验（拒绝 bool / 字符串数字 / None / 0 / 负数）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _resolve_knowledge_principal(db: Session, tenant_id: int, principal_user_id):
    """【Knowledge Gate】Authenticated User.id → Identity Bridge → TenantUser → RBAC。

    复用 result_pipeline 的 Human Gate 语义：服务端唯一可信链路，
    缺少 principal / 未绑定 / 缺 knowledge.deposit 权限一律 fail closed。
    """
    from identity_bridge import require_principal
    from rbac import assert_permission
    from result_pipeline import HumanPrincipalRequiredError

    uid = _positive_int(principal_user_id)
    if uid is None:
        raise HumanPrincipalRequiredError(
            "Knowledge Deposit 必须由已认证用户发起：缺少服务端 principal")
    principal = require_principal(db, uid, tenant_id)
    assert_permission(db, tenant_id, principal.id, KNOWLEDGE_DEPOSIT_PERMISSION)
    return principal


# ----------------------------------------------------------------------
# 飞轮
# ----------------------------------------------------------------------

class TenderFlywheel:
    """投标作战飞轮编排器。

    用法：
        fw = TenderFlywheel()
        fw.run(db, tenant_id, tender_id, project_id=None, solution_id=None)
    """

    def __init__(self, ops_loop: Optional[ops.TenderOpsLoop] = None) -> None:
        self._ops = ops_loop or ops.build_default_loop()

    def run(self, db: Session, tenant_id: int, tender_id: int,
            project_id: int | None = None,
            solution_id: int | None = None) -> dict:
        """执行一次完整飞轮。返回各阶段结果 + 知识沉淀信息。"""
        get_tenant(db, tenant_id)
        t = get_tender(db, tender_id)
        if t.tenant_id != tenant_id:
            raise CrossTenantError("招标不属于该租户")

        # 未显式指定方案时，自动挂接该招标名下的最新方案：
        # 复盘页/上层调用通常只给 tender_id；若该招标已有方案，则让编排完整
        # 跑过 AI Review 与 Score Simulation；无方案时保持原行为（仅 Ops Loop）。
        if solution_id is None:
            solution_id = self._latest_solution_id(db, tenant_id, tender_id)

        # 阶段1: Tender Analysis → Strategy → Solution → AI Execution（TASK-018 Ops Loop）
        ops_result = self._run_ops_loop(db, tenant_id, tender_id, solution_id)

        # 阶段2: AI Review（TASK-019）
        review_id = None
        if solution_id is not None:
            rv = review_service.analyze_solution(db, tenant_id, solution_id)
            review_id = rv.id

        # 阶段3: Score Simulation（TASK-020）
        simulation_id = None
        if solution_id is not None:
            sim = sim_service.simulate_scores(db, tenant_id, solution_id,
                                              review_id=review_id)
            simulation_id = sim.id

        # 阶段4: Human Confirmation 之前的飞轮编排到此为止。
        # 【Knowledge Gate】正式知识沉淀只允许在【人工 Accept 之后】执行，
        # 由 deposit_knowledge(confirmed=True) 显式触发；run() 不沉淀。
        knowledge_document_ids: list[int] = []

        return {
            "tender_id": tender_id,
            "solution_id": solution_id,
            "ops_loop": ops_result,
            "review_id": review_id,
            "simulation_id": simulation_id,
            "knowledge_document_ids": knowledge_document_ids,
        }

    # ------------------------------------------------------------------
    # 阶段1：Ops Loop（复用 TASK-018）
    # ------------------------------------------------------------------

    def _latest_solution_id(self, db: Session, tenant_id: int,
                            tender_id: int) -> Optional[int]:
        """解析该招标名下的最新方案 id（同租户、同招标，id 最大）。

        无方案时返回 None，编排退化为仅 Ops Loop（评审/仿真无方案可挂，跳过）。
        """
        from models import Solution
        sol = (db.query(Solution)
               .filter(Solution.tenant_id == tenant_id,
                       Solution.tender_id == tender_id)
               .order_by(Solution.id.desc())
               .first())
        return sol.id if sol is not None else None

    def _run_ops_loop(self, db, tenant_id, tender_id, solution_id) -> dict:
        job_id = self._ops.create(db, tenant_id, tender_id,
                                  solution_id=solution_id)
        return self._ops.run(db, tenant_id, job_id)

    # ------------------------------------------------------------------
    # 阶段4：Retrospective → Knowledge（复用 TASK-011 RAG，带人工确认 Gate）
    # ------------------------------------------------------------------

    def deposit_knowledge(self, db, tenant_id, tender_id,
                          project_id: int | None = None,
                          review_id: Optional[int] = None,
                          simulation_id: Optional[int] = None,
                          confirmed: bool = False, commit: bool = True) -> list[int]:
        """把复盘经验沉淀到企业知识库。

        【Knowledge Gate】只有 confirmed=True（表示该结果已通过人工 Accept）
        才允许沉淀；Reject / Revise / 未人工确认一律不沉淀（返回空）。
        知识沉淀仍走 RAG，租户与权限边界由 rag 层保证。
        """
        if not confirmed:
            # 未经人工 Accept 的结果不得进入正式企业知识闭环
            return []
        return self._deposit_knowledge(db, tenant_id, tender_id,
                                       project_id=project_id,
                                       review_id=review_id,
                                       simulation_id=simulation_id,
                                       commit=commit)

    def _deposit_knowledge(self, db, tenant_id, tender_id,
                           project_id: int | None,
                           review_id: Optional[int],
                           simulation_id: Optional[int],
                           commit: bool = True) -> list[int]:
        """复盘并把经验沉淀到知识库（RAG KnowledgeBase）。

        创建/复用租户"投标经验库"，把本次复盘摘要作为文档写入，
        供后续飞轮更强 Context。
        """
        get_tenant(db, tenant_id)
        # 获取或创建租户投标经验知识库
        kb = _ensure_knowledge_base(db, tenant_id, commit=commit)
        # 幂等：同一 (tenant, flywheel-retrospective, tender) 只沉淀一份。
        # 唯一约束 uq_knowledge_document_legacy_source 提供数据库级保护，
        # 这里先查一次避免无谓的插入/函数异常。
        from models import KnowledgeDocument
        existing = (db.query(KnowledgeDocument)
                    .filter(KnowledgeDocument.tenant_id == tenant_id,
                            KnowledgeDocument.source_type == "flywheel-retrospective",
                            KnowledgeDocument.source_id == tender_id)
                    .first())
        if existing is not None:
            return [existing.id]
        # 组装复盘知识文档内容
        content = self._build_retrospective_content(
            db, tenant_id, tender_id, review_id, simulation_id)
        doc = rag_service.add_document(
            db, kb.id, tenant_id, title=content["title"],
            content=content["body"], source="flywheel-retrospective",
            commit=commit)
        # 打上去重键，让重复回流在数据库层也被挡住
        doc.source_type = "flywheel-retrospective"
        doc.source_id = tender_id
        if commit:
            db.commit()
        return [doc.id]

    def deposit_accepted_final(self, db: Session, tenant_id: int, solution_id: int,
                              final_version: int, principal_user_id=None) -> dict:
        """Phase 28 正式 Knowledge Deposit（已确认终稿 → 企业知识库）。

        委托模块级 ``deposit_accepted_final``：fail closed 校验 + 溯源 + 去重/幂等。
        """
        return deposit_accepted_final(db, tenant_id, solution_id, final_version,
                                     principal_user_id=principal_user_id)

    def _build_retrospective_content(self, db, tenant_id, tender_id,
                                     review_id, simulation_id) -> dict:
        t = get_tender(db, tender_id)
        title = f"复盘-{t.title or tender_id}"
        parts = [f"招标: {t.title}"]
        if review_id is not None:
            detail = review_service.review_detail(db, review_id)
            n_issues = len(detail.get("issues", []))
            parts.append(f"AI 评审发现问题数: {n_issues}")
        if simulation_id is not None:
            sim = sim_service.simulation_detail(db, simulation_id)
            parts.append(f"预计得分: {sim.get('expected_score')}, "
                         f"区间: [{sim.get('score_range_min')}, {sim.get('score_range_max')}]")
        return {"title": title, "body": "\n".join(parts)}


def build_flywheel() -> TenderFlywheel:
    return TenderFlywheel()


def _ensure_knowledge_base(db: Session, tenant_id: int, *, commit: bool = True):
    """获取租户的投标经验知识库；不存在则创建。"""
    kb = (db.query(KnowledgeBase)
          .filter(KnowledgeBase.tenant_id == tenant_id,
                  KnowledgeBase.code == ACCEPTED_FINAL_KB_CODE)
          .first())
    if kb:
        return kb
    return rag_service.create_knowledge_base(
        db, tenant_id, ACCEPTED_FINAL_KB_CODE, "投标经验库",
        "飞轮复盘与已确认终稿沉淀的投标经验知识", commit=commit)


# ----------------------------------------------------------------------
# Phase 28 — 正式 Knowledge Deposit（已确认终稿 → 企业知识库）
# ----------------------------------------------------------------------

def _find_accepted_final_content(db: Session, tenant_id: int, solution_id: int,
                                 final_version: int):
    """定位方案被人工确认的终稿正文（content_type=final, source=human）。

    返回 SolutionContent 或 None（fail closed 时由调用方拒绝）。
    """
    return (db.query(SolutionContent)
            .join(SolutionSection, SolutionSection.id == SolutionContent.section_id)
            .join(SolutionChapter, SolutionChapter.id == SolutionSection.chapter_id)
            .filter(SolutionChapter.solution_id == solution_id,
                    SolutionContent.tenant_id == tenant_id,
                    SolutionContent.content_type == "final",
                    SolutionContent.source == "human",
                    SolutionContent.version_no == final_version)
            .first())


def _authoritative_digest(db: Session, tenant_id: int, job_id: int):
    """取 ReviewResult 记录的权威结果 digest（溯源链锚点）。"""
    rr = (db.query(ReviewResult)
          .filter(ReviewResult.tenant_id == tenant_id,
                  ReviewResult.source_job_id == job_id)
          .order_by(ReviewResult.id.desc()).first())
    return rr.source_result_digest if rr is not None else None


def deposit_accepted_final(db: Session, tenant_id: int, solution_id: int,
                           final_version: int, principal_user_id=None) -> dict:
    """把【已确认终稿】沉淀到企业知识库（Phase 28 正式知识回流）。

    【Knowledge Gate — fail closed】严格校验完整人工确认链，任何缺失均拒绝：
      - 必须存在人工确认终稿（content_type=final, source=human, version）
      - 必须存在 decision='accept' 的 ResultReview（且 final_version 一致）
      - 来源 Job 必须 completed 且租户一致、input 指向该方案
      - 必须存在权威 ReviewResult（source_result_digest 锚点）
    不允许：未确认 External Result / 仅有 Review / 仅有 Simulation /
    被 reject 的结果 / 跨租户 Final 进入本租户知识库。

    【溯源】沉淀文档携带完整 provenance：tenant / solution / final_version /
    originating job / accepted human principal / 权威 digest / 完整链路说明。

    【去重/幂等】同一 (tenant, solution, accepted final version) 只沉淀一份：
      - 首次 → 新建（created=True）
      - 完全一致的重放 → 返回既有（created=False，幂等）
      - 同键但 digest 冲突（篡改） → 拒绝（KnowledgeGateError）

    调用方必须提供已认证 principal_user_id（服务端会话 User.id）；
    缺 principal / 未绑定 / 缺 knowledge.deposit 权限一律 fail closed。
    """
    principal = _resolve_knowledge_principal(db, tenant_id, principal_user_id)

    # ① 方案存在且租户一致
    sol = solution_service.get_solution(db, solution_id)
    if sol.tenant_id != tenant_id:
        raise CrossTenantError("方案不属于该租户")

    # ② 人工确认终稿（final, human）必须存在
    final_content = _find_accepted_final_content(
        db, tenant_id, solution_id, final_version)
    if final_content is None:
        raise KnowledgeGateError(
            "缺少人工确认终稿（content_type=final, source=human）：知识沉淀被拒绝")

    # ③ 必须存在 decision='accept' 的 ResultReview（Human Accept 证据）
    accept = (db.query(ResultReview)
              .filter(ResultReview.tenant_id == tenant_id,
                      ResultReview.solution_id == solution_id,
                      ResultReview.final_version == final_version,
                      ResultReview.decision == "accept")
              .order_by(ResultReview.id.desc()).first())
    if accept is None:
        raise KnowledgeGateError(
            "缺少人工 Accept（decision=accept 的 ResultReview）：知识沉淀被拒绝")

    # ④ 来源 Job 必须 completed + 租户一致 + input 指向该方案
    job = get_job(db, accept.job_id)
    if job.tenant_id != tenant_id:
        raise CrossTenantError("来源 Job 不属于该租户")
    if job.status != "completed":
        raise KnowledgeGateError(
            f"来源 Job 状态 {job.status} 非 completed：人工确认未完成，沉淀被拒绝")
    try:
        job_input = __import__("json").loads(job.input_json or "{}")
        if isinstance(job_input, dict) and int(job_input.get("solution_id", 0)) != solution_id:
            raise KnowledgeGateError("来源 Job 与方案不匹配：沉淀被拒绝")
    except (TypeError, ValueError):
        raise KnowledgeGateError("来源 Job input 非法：沉淀被拒绝")

    # ⑤ 权威 digest 锚点（ReviewResult.source_result_digest）
    authoritative_digest = _authoritative_digest(db, tenant_id, accept.job_id)
    if not authoritative_digest:
        raise KnowledgeGateError("缺少权威结果 digest（ReviewResult）：沉淀被拒绝")

    # ⑥ 去重/幂等：同一 (tenant, solution, final_version) 只沉淀一份
    existing = (db.query(KnowledgeDocument)
                .filter(KnowledgeDocument.tenant_id == tenant_id,
                        KnowledgeDocument.solution_id == solution_id,
                        KnowledgeDocument.final_version == final_version)
                .first())
    if existing is not None:
        if existing.source_digest != authoritative_digest:
            raise KnowledgeGateError(
                "同源终稿 digest 冲突（疑似篡改）：拒绝重复沉淀")
        return {"knowledge_document_id": existing.id, "created": False,
                "idempotent": True, "solution_id": solution_id,
                "final_version": final_version}

    # ⑦ 正式沉淀
    kb = _ensure_knowledge_base(db, tenant_id)
    content = final_content.content or ""
    provenance = __import__("json").dumps({
        "tenant_id": tenant_id,
        "solution_id": solution_id,
        "final_version": final_version,
        "originating_job_id": accept.job_id,
        "accepted_by": accept.reviewed_by,
        "accepted_by_principal_user_id": principal_user_id,
        "source_digest": authoritative_digest,
        "review_id": (db.query(ReviewResult.id)
                      .filter(ReviewResult.tenant_id == tenant_id,
                              ReviewResult.source_job_id == accept.job_id)
                      .order_by(ReviewResult.id.desc()).scalar()),
        "chain": ("WorkBuddy Attempt#1 -> External Result -> digest -> "
                  "Review#authoritative -> Simulation#linked -> Human Accept "
                  f"({accept.reviewed_by}) -> Solution Final v{final_version} "
                  "(source=human) -> Knowledge Deposit"),
    }, ensure_ascii=False)

    doc = KnowledgeDocument(
        knowledge_base_id=kb.id,
        tenant_id=tenant_id,
        title=f"已确认终稿-方案{solution_id} v{final_version}",
        source="accepted-final",
        content_hash=__import__("hashlib").sha256(
            content.encode("utf-8")).hexdigest(),
        solution_id=solution_id,
        final_version=final_version,
        originating_job_id=accept.job_id,
        accepted_by=accept.reviewed_by,
        source_digest=authoritative_digest,
        provenance=provenance,
    )
    db.add(doc)
    db.flush()
    # 自动分块 + 嵌入（RAG 检索可用），与既有 add_document 行为一致
    _index_document_chunks(db, tenant_id, doc, content)
    db.commit()
    db.refresh(doc)
    return {"knowledge_document_id": doc.id, "created": True,
            "idempotent": False, "solution_id": solution_id,
            "final_version": final_version}


def _index_document_chunks(db: Session, tenant_id: int, doc: KnowledgeDocument,
                           content: str) -> None:
    """对沉淀文档分块 + 生成嵌入（复用 rag 的 HashEmbedding，零外部依赖）。"""
    from rag import chunk_text, HashEmbedding
    provider = HashEmbedding()
    pieces = chunk_text(content)
    embeddings = provider.embed(pieces) if pieces else []
    for i, (piece, emb) in enumerate(zip(pieces, embeddings)):
        from models import KnowledgeChunk
        db.add(KnowledgeChunk(
            document_id=doc.id, tenant_id=tenant_id, chunk_index=i,
            content=piece, embedding=__import__("json").dumps(emb),
            metadata_json=__import__("json").dumps({
                "embedding_provider": provider.__class__.__name__,
                "embedding_version": getattr(provider, "version", None),
                "source": "accepted-final",
            }, ensure_ascii=False),
        ))
