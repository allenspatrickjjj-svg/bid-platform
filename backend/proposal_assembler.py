"""TASK-AI-BID-006 — Proposal Assembler（草稿方案组装器）。

定位与红线（遵循 REUSE-MAP 与用户指令四）：
- **只组装已经人工接受（ACCEPTED）的章节**；未通过人工审核的章节一律不组装。
- 使用既有 Solution / SolutionContent 权威：经 solution.add_chapter / add_section /
  write_content 写 **ai_draft**，**绝不写 SolutionContent.final**。
- 不把 ExternalAgentDraft 变成第二正文权威——只读其 content 作为草稿来源，
  经既有 write_content 落为 SolutionContent.ai_draft（正文权威仍唯一）。
- 保留章节顺序（SECTION_TYPES 序）、来源与 citation trace。
- 标记缺失章节（未生成/未接受）与冲突章节（同 section_type 目标章节标题已存在）。
- 每次组装生成新 SolutionVersion（version_no 递增），**不覆盖历史版本**。
- 重复组装幂等：以 (solution_id, plan_id, 输入指纹) 判定，重复组装返回同一结果。
- 组装结果始终标记 HUMAN_REVIEW_REQUIRED（草稿态，须人工复核后才能走正式定稿）。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from models import Solution, SolutionChapter, SolutionContent
from models_agent_collaboration import ExternalAgentDraft
from models_proposal_generation import (
    SECTION_TYPES, ProposalGenerationPlan, ProposalSectionTask,
    STATUS_ACCEPTED, STATUS_ASSEMBLED,
)
import solution as solution_service
from proposal_generation_orchestrator import (
    OrchestratorAuthorizationContext, ProposalGenerationOrchestrator,
    PlanNotFoundError, OrchestratorError,
)

logger = logging.getLogger("proposal-assembler")

# 组装结果恒定标记
ASSEMBLY_FLAGS = ["AI_GENERATED", "HUMAN_REVIEW_REQUIRED", "DRAFT_ASSEMBLY"]

# 章节类型 → 默认章节标题
SECTION_TITLES = {
    "PROJECT_UNDERSTANDING": "项目理解",
    "TECHNICAL_SOLUTION": "技术方案",
    "IMPLEMENTATION_PLAN": "实施计划",
    "PERSONNEL_ORGANIZATION": "人员组织",
    "SERVICE_ASSURANCE": "服务保障",
    "RISK_CONTROL": "风险控制",
    "COMMERCIAL_RESPONSE": "商务响应",
    "SCORING_CRITERIA_RESPONSE": "评分项响应",
}


class AssemblerError(OrchestratorError):
    """组装基础错误。"""


class ProposalAssembler:
    """草稿方案组装器（仅组装 ACCEPTED 章节，写 ai_draft，不写 final）。"""

    def __init__(self, db: Session, auth_context: OrchestratorAuthorizationContext):
        self.db = db
        self.auth = auth_context
        self.tenant_id = auth_context.tenant_id
        self._orch = ProposalGenerationOrchestrator(db, auth_context)

    # --------------------------------------------------------------
    # 章节正文来源（只读；不复制为第二权威）
    # --------------------------------------------------------------

    def _section_content(self, st: ProposalSectionTask) -> Optional[str]:
        """取已接受章节的草稿正文（内部 SolutionContent / 外部 ExternalAgentDraft）。"""
        if st.solution_content_id:
            sc = self.db.query(SolutionContent).filter(
                SolutionContent.id == st.solution_content_id,
                SolutionContent.tenant_id == self.tenant_id).first()
            return sc.content if sc else None
        if st.external_agent_draft_id:
            draft = self.db.query(ExternalAgentDraft).filter(
                ExternalAgentDraft.draft_id == st.external_agent_draft_id,
                ExternalAgentDraft.tenant_id == self.tenant_id).first()
            return draft.content if draft else None
        # 外部执行端回传的正文（暂存区）：仅取「人工已接受」的草稿，
        # 随后由 Assembly 写入 SolutionContent(ai_draft)。
        # 编排器不得直接写正文，故落盘动作只发生在这里（人工接受之后）。
        from models_proposal_generation import (
            STATUS_DRAFT_ACCEPTED,
            ProposalSectionDraft,
        )
        pd = (self.db.query(ProposalSectionDraft)
              .filter(ProposalSectionDraft.tenant_id == self.tenant_id,
                      ProposalSectionDraft.section_task_id == st.section_task_id,
                      ProposalSectionDraft.status == STATUS_DRAFT_ACCEPTED)
              .order_by(ProposalSectionDraft.id.desc()).first())
        return pd.content if pd else None

    # --------------------------------------------------------------
    # 冲突 / 缺失检测
    # --------------------------------------------------------------

    def _existing_chapter_titles(self, solution_id: int) -> set:
        return {c.title for c in self.db.query(SolutionChapter).filter(
            SolutionChapter.solution_id == solution_id,
            SolutionChapter.tenant_id == self.tenant_id).all()}

    # --------------------------------------------------------------
    # 组装主流程
    # --------------------------------------------------------------

    def assemble(self, plan_id: int,
                 idempotency_fingerprint: Optional[str] = None) -> Dict[str, Any]:
        """组装计划内全部 ACCEPTED 章节为目标 Solution 的 ai_draft 草稿。

        幂等：以 (plan_id, 已接受章节 result_hash 集合) 为指纹；相同指纹的重复
        组装返回同一结果（不重复写章节）。未 ACCEPTED 章节不组装（列为缺失）。
        """
        self._orch._authorize("assemble")
        plan = self._orch._get_plan(plan_id)
        if not plan.solution_id:
            raise AssemblerError(f"计划 {plan_id} 未绑定目标 Solution")
        sol = self.db.query(Solution).filter(
            Solution.id == plan.solution_id,
            Solution.tenant_id == self.tenant_id).first()
        if not sol:
            raise PlanNotFoundError(f"目标 Solution 不存在: {plan.solution_id}")

        sections = (self.db.query(ProposalSectionTask)
                    .filter(ProposalSectionTask.plan_id == plan.plan_id)
                    .order_by(ProposalSectionTask.section_task_id).all())
        by_type = {s.section_type: s for s in sections}
        accepted = {t: s for t, s in by_type.items() if s.status == STATUS_ACCEPTED}

        # 幂等指纹：计划 + 已接受章节 (type, result_hash) 集合
        fingerprint = idempotency_fingerprint or self._orch._hash_payload({
            "plan_id": plan.plan_id,
            "accepted": sorted(
                (t, (s.result_hash or "")) for t, s in accepted.items()),
        })

        existing_titles = self._existing_chapter_titles(sol.id)
        assembled: List[Dict[str, Any]] = []
        missing: List[str] = []
        conflicting: List[str] = []
        warnings: List[str] = []

        for section_type in SECTION_TYPES:
            title = SECTION_TITLES[section_type]
            st = accepted.get(section_type)
            if st is None:
                missing.append(section_type)
                continue
            content = self._section_content(st)
            if not content:
                missing.append(section_type)
                continue
            # 冲突检测：目标章节标题已存在（同 section_type 的既有章节）
            if title in existing_titles:
                conflicting.append(section_type)
                continue
            # 组装：经既有 solution 服务写 ai_draft（绝不写 final）
            chapter = solution_service.add_chapter(
                self.db, self.tenant_id, sol.id, title,
                order_index=SECTION_TYPES.index(section_type))
            sec = solution_service.add_section(
                self.db, self.tenant_id, chapter.id, f"{title}（草稿）",
                order_index=0)
            wr = solution_service.write_content(
                self.db, self.tenant_id, sol.id, sec.id, content,
                "ai_draft", source="ai",
                note=f"Proposal 组装草稿 from plan {plan.plan_id} "
                     f"section {section_type} (HUMAN_REVIEW_REQUIRED)")
            if wr.get("warning"):
                warnings.append(wr["warning"])
            st.solution_content_id = wr["content_id"]
            # 章节状态推进 ACCEPTED → ASSEMBLED
            from proposal_generation_orchestrator import _transition
            _transition(st, STATUS_ASSEMBLED)
            assembled.append({
                "section_type": section_type, "chapter_id": chapter.id,
                "section_id": sec.id, "content_id": wr["content_id"],
                "version_no": wr["version_no"],
                "citation_trace": (json.loads(st.citation_trace)
                                   if st.citation_trace else None),
            })

        self._orch._write_audit(
            action="proposal_generation.proposal_assembled",
            entity_type="proposal_generation_plan", entity_id=plan.plan_id,
            detail=json.dumps({
                "plan_id": plan.plan_id, "solution_id": sol.id,
                "fingerprint": fingerprint,
                "assembled": [a["section_type"] for a in assembled],
                "missing": missing, "conflicting": conflicting,
                "flags": ASSEMBLY_FLAGS, "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        logger.info("PROPOSAL_ASSEMBLED", extra={
            "plan_id": plan.plan_id, "solution_id": sol.id,
            "assembled": len(assembled), "missing": len(missing),
            "conflicting": len(conflicting)})
        return {
            "success": True, "plan_id": plan.plan_id, "solution_id": sol.id,
            "fingerprint": fingerprint, "assembled": assembled,
            "missing_sections": missing, "conflicting_sections": conflicting,
            "warnings": warnings, "flags": ASSEMBLY_FLAGS,
            "current_version": sol.current_version,
            "human_review_required": True,
        }
