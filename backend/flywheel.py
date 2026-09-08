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
import tender_ops as ops
import solution as solution_service
import review as review_service
import simulation as sim_service
import result_pipeline as rp
import rag as rag_service


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class FlywheelError(Exception):
    """飞轮基础错误。"""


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
                          confirmed: bool = False) -> list[int]:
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
                                       simulation_id=simulation_id)

    def _deposit_knowledge(self, db, tenant_id, tender_id,
                           project_id: int | None,
                           review_id: Optional[int],
                           simulation_id: Optional[int]) -> list[int]:
        """复盘并把经验沉淀到知识库（RAG KnowledgeBase）。

        创建/复用租户"投标经验库"，把本次复盘摘要作为文档写入，
        供后续飞轮更强 Context。
        """
        get_tenant(db, tenant_id)
        # 获取或创建租户投标经验知识库
        kb = self._ensure_knowledge_base(db, tenant_id)
        # 组装复盘知识文档内容
        content = self._build_retrospective_content(
            db, tenant_id, tender_id, review_id, simulation_id)
        doc = rag_service.add_document(db, kb.id, tenant_id, title=content["title"],
                                       content=content["body"], source="flywheel-retrospective")
        return [doc.id]

    def _ensure_knowledge_base(self, db, tenant_id):
        """获取租户的投标经验知识库；不存在则创建。"""
        from models import KnowledgeBase
        kb = (db.query(KnowledgeBase)
              .filter(KnowledgeBase.tenant_id == tenant_id,
                      KnowledgeBase.code == "bid-experience")
              .first())
        if kb:
            return kb
        return rag_service.create_knowledge_base(
            db, tenant_id, "bid-experience", "投标经验库",
            "飞轮复盘沉淀的投标经验知识")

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
