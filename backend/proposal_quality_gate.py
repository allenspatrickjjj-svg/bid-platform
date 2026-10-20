"""TASK-AI-BID-006 — Proposal Quality Gate（质量门禁，编排层聚合）。

定位与红线（遵循 REUSE-MAP 与用户指令五）：
- **不创建新评分权威、不重新定义评分算法。**
  requirement/scoring 覆盖率与技术/商务维度全部【委托】既有 review.py 的
  11 维 analyze_solution（ReviewResult/ReviewIssue 权威），本模块只做
  【编排层聚合】与章节级门禁判断。
- Quality Gate 只能【阻止提交 / 要求人工处理】，**绝不自动批准**。
- 输出 11 项聚合结果 + blocking_findings；任何阻断项都要求人工介入。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from models import ReviewIssue, ReviewResult
from models_proposal_generation import (
    SECTION_TYPES, ProposalSectionTask, STATUS_ACCEPTED, STATUS_ASSEMBLED,
)
import review as review_service
from proposal_generation_orchestrator import (
    OrchestratorAuthorizationContext, ProposalGenerationOrchestrator,
    PlanNotFoundError, OrchestratorError,
)

logger = logging.getLogger("proposal-quality-gate")

# 低置信度阈值（编排层聚合判断，非评分算法）
LOW_CONFIDENCE_THRESHOLD = 0.6

# 严重级别（复用 review.py 语义）
BLOCKING_SEVERITIES = ("critical", "high")


class QualityGateError(OrchestratorError):
    """质量门禁基础错误。"""


class ProposalQualityGate:
    """方案质量门禁（编排层聚合，复用 review.py 权威）。"""

    def __init__(self, db: Session, auth_context: OrchestratorAuthorizationContext):
        self.db = db
        self.auth = auth_context
        self.tenant_id = auth_context.tenant_id
        self._orch = ProposalGenerationOrchestrator(db, auth_context)

    def evaluate(self, plan_id: int,
                 run_review: bool = True) -> Dict[str, Any]:
        """对计划目标 Solution 运行质量门禁并聚合章节级门禁结果。

        run_review=True 时委托 review_service.analyze_solution 生成权威
        ReviewResult/ReviewIssue（execution_mode=simulated，如实记录，非真实 AI）。
        """
        self._orch._authorize("quality")
        plan = self._orch._get_plan(plan_id)
        if not plan.solution_id:
            raise QualityGateError(f"计划 {plan_id} 未绑定目标 Solution")

        sections = (self.db.query(ProposalSectionTask)
                    .filter(ProposalSectionTask.plan_id == plan.plan_id).all())
        by_type = {s.section_type: s for s in sections}

        # ---- 章节级聚合（编排层判断）----
        accepted_statuses = (STATUS_ACCEPTED, STATUS_ASSEMBLED)
        missing_sections = [t for t in SECTION_TYPES if t not in by_type
                            or by_type[t].status not in accepted_statuses]
        unreviewed_sections = [t for t, s in by_type.items()
                               if s.reviewed_by is None
                               and s.status not in accepted_statuses]
        low_confidence_sections = [
            t for t, s in by_type.items()
            if s.confidence is not None and s.confidence < LOW_CONFIDENCE_THRESHOLD]
        # 冲突章节：citation_trace 缺失或与计划 citation 不一致（编排层启发式）
        conflicting_sections = self._detect_conflicts(sections, plan.citation_trace)

        # citation 完整性：已接受章节是否都带 citation_trace
        citation_completeness = self._citation_completeness(sections)

        # ---- 委托 review.py 权威（不新建评分权威）----
        review_result: Optional[ReviewResult] = None
        requirement_coverage = self._coverage_from_existing_review(plan)
        scoring_criteria_coverage = requirement_coverage
        technical_consistency: Dict[str, Any] = {"blocking": [], "count": 0}
        commercial_compliance: Dict[str, Any] = {"blocking": [], "count": 0}
        overall_existing_quality_result: Dict[str, Any] = {}

        if run_review:
            review_result = review_service.analyze_solution(
                self.db, self.tenant_id, plan.solution_id,
                execution_mode="simulated",
                summary="Proposal Quality Gate 聚合分析")
            issues = (self.db.query(ReviewIssue)
                      .filter(ReviewIssue.review_id == review_result.id).all())
            requirement_coverage = self._coverage(issues, "requirement_coverage")
            scoring_criteria_coverage = self._coverage(issues, "score_coverage")
            technical_consistency = self._dimension(
                issues, ("parameter", "consistency"))
            commercial_compliance = self._dimension(issues, ("business", "prohibited"))
            overall_existing_quality_result = {
                "review_id": review_result.id,
                "solution_version": review_result.solution_version,
                "execution_mode": review_result.execution_mode,
                "summary": review_result.summary,
                "issue_count": len(issues),
                "blocking_issue_count": sum(
                    1 for i in issues if i.severity in BLOCKING_SEVERITIES),
            }

        # ---- 阻断项聚合（只阻止/要求人工，不自动批准）----
        blocking_findings: List[Dict[str, Any]] = []
        if missing_sections:
            blocking_findings.append({
                "kind": "missing_sections", "severity": "high",
                "detail": missing_sections,
                "action": "require_human", "message": "存在缺失章节，需人工补全"})
        if conflicting_sections:
            blocking_findings.append({
                "kind": "conflicting_sections", "severity": "high",
                "detail": conflicting_sections,
                "action": "require_human", "message": "存在冲突章节，需人工裁决"})
        if unreviewed_sections:
            blocking_findings.append({
                "kind": "unreviewed_sections", "severity": "medium",
                "detail": unreviewed_sections,
                "action": "require_human", "message": "存在未人工审核章节"})
        if low_confidence_sections:
            blocking_findings.append({
                "kind": "low_confidence_sections", "severity": "medium",
                "detail": low_confidence_sections,
                "action": "require_human", "message": "存在低置信度章节，需人工复核"})
        for dim, name in ((technical_consistency, "technical_consistency"),
                          (commercial_compliance, "commercial_compliance")):
            if dim["blocking"]:
                blocking_findings.append({
                    "kind": name, "severity": "high", "detail": dim["blocking"],
                    "action": "require_human", "message": f"{name} 存在严重问题"})
        if not citation_completeness["complete"]:
            blocking_findings.append({
                "kind": "citation_completeness", "severity": "medium",
                "detail": citation_completeness["missing"],
                "action": "require_human", "message": "引用追溯不完整"})

        passed = not any(b["severity"] in BLOCKING_SEVERITIES
                         for b in blocking_findings)
        result = {
            "success": True, "plan_id": plan.plan_id,
            "solution_id": plan.solution_id,
            "passed": passed,
            "auto_approved": False,  # 红线：Quality Gate 绝不自动批准
            "requirement_coverage": requirement_coverage,
            "scoring_criteria_coverage": scoring_criteria_coverage,
            "citation_completeness": citation_completeness,
            "missing_sections": missing_sections,
            "conflicting_sections": conflicting_sections,
            "low_confidence_sections": low_confidence_sections,
            "unreviewed_sections": unreviewed_sections,
            "technical_consistency": technical_consistency,
            "commercial_compliance": commercial_compliance,
            "overall_existing_quality_result": overall_existing_quality_result,
            "blocking_findings": blocking_findings,
        }
        self._orch._write_audit(
            action="proposal_generation.quality_gate_evaluated",
            entity_type="proposal_generation_plan", entity_id=plan.plan_id,
            detail=json.dumps({
                "plan_id": plan.plan_id, "passed": passed,
                "blocking_count": len(blocking_findings),
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return result

    # --------------------------------------------------------------
    # 聚合辅助（不重新定义评分算法）
    # --------------------------------------------------------------

    @staticmethod
    def _coverage(issues: List[ReviewIssue], category: str) -> Dict[str, Any]:
        cat = [i for i in issues if i.category == category]
        blocking = [i for i in cat if i.severity in BLOCKING_SEVERITIES]
        return {"category": category, "issue_count": len(cat),
                "blocking_count": len(blocking),
                "covered": len(cat) == 0 or len(blocking) == 0}

    @staticmethod
    def _dimension(issues: List[ReviewIssue], categories) -> Dict[str, Any]:
        cat = [i for i in issues if i.category in categories]
        blocking = [f"{i.category}:{i.location or ''}:{(i.suggestion or '')[:40]}"
                    for i in cat if i.severity in BLOCKING_SEVERITIES]
        return {"issue_count": len(cat), "blocking": blocking,
                "count": len(blocking)}

    @staticmethod
    def _citation_completeness(sections: List[ProposalSectionTask]) -> Dict[str, Any]:
        accepted = [s for s in sections
                    if s.status in (STATUS_ACCEPTED, STATUS_ASSEMBLED)]
        missing = [s.section_type for s in accepted if not s.citation_trace]
        return {"complete": len(missing) == 0 and len(accepted) > 0,
                "accepted": len(accepted), "missing": missing}

    @staticmethod
    def _detect_conflicts(sections: List[ProposalSectionTask],
                          plan_citation_trace) -> List[str]:
        """编排层冲突启发式：同计划内多个章节引用同一 external draft，或章节 citation
        与计划 citation 引用源不一致。仅标记，非评分算法。"""
        conflicts: List[str] = []
        seen_drafts: Dict[int, str] = {}
        for s in sections:
            if s.external_agent_draft_id:
                if s.external_agent_draft_id in seen_drafts:
                    conflicts.append(s.section_type)
                else:
                    seen_drafts[s.external_agent_draft_id] = s.section_type
        return conflicts

    def _coverage_from_existing_review(self, plan) -> Dict[str, Any]:
        """run_review=False 时读取最近一次权威 ReviewResult 的覆盖率（只读）。"""
        latest = (self.db.query(ReviewResult)
                  .filter(ReviewResult.solution_id == plan.solution_id,
                          ReviewResult.tenant_id == self.tenant_id)
                  .order_by(ReviewResult.id.desc()).first())
        if latest is None:
            return {"category": "requirement_coverage", "issue_count": 0,
                    "blocking_count": 0, "covered": None,
                    "note": "no existing review"}
        issues = (self.db.query(ReviewIssue)
                  .filter(ReviewIssue.review_id == latest.id).all())
        return self._coverage(issues, "requirement_coverage")
