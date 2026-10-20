"""Phase 37.2 — Business AI Context Builder + Context Manifest。

定位（FROZEN SPEC + 指令二/三）：
- **SERVER-CONTROLLED** Business AI Context Builder（Orchestrator / Facade）。
  从 Phase 37.1 Task Registry 取任务定义，组合**现有** domain authority service
  与 RAG 检索，产出 server-controlled canonical **Context Manifest**
  （non-authoritative execution-preparation DTO，**不落库、不是 authority table**）。
- **REUSE FIRST**：不重写 Analysis/Scoring/Selection/Pricing/Solution/Strategy/
  BidAssembly authority，不建第二套 RAG / Context Gateway / digest authority。
  formal authority resolution 完全对齐 Phase33–36 已冻结权威（CONFIRMED /
  LOCKED / CONFIRMED+snapshot / human-final / approved / FROZEN）。

红线（指令六/七/九/二十五）：
- **MINIMUM_NECESSARY_CONTEXT = 1**：context 由 Task Type 决定，只解析
  required + 明确允许的 optional inputs；某任务不需要 Quote/Knowledge/Selection
  就不解析、不检索（不 SELECT EVERYTHING → SEND EVERYTHING）。
- **缺失正式输入 fail closed**：required formal input 缺失 → 明确记入
  missing_required（Context Readiness=BLOCKED），**不**退回 latest draft、
  不猜 mapping、不跳过 requirement、不 fake readiness。
- **NEW CONTEXT AUTHORITY TABLE = NO / MIGRATION REQUIRED = NO**。
- 本阶段 **DO NOT EXECUTE AI**：不建 AIJob / AITaskPackage / ExternalDispatch /
  不 claim WorkBuddy / 不调 Provider/Model。这是 CONTEXT PREPARATION，不是 EXECUTION。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

import analysis_service
import quote_service
import scoring
import selection_service
import strategy
from ai_task_registry import (
    BusinessAITaskType,
    get_task_type,
    validate_task_request,
)
from bid_assembly_service import canonical_json, digest as _canonical_digest
from models import (
    BidAssembly,
    BidAssemblyVersion,
    ProductRequirementMatch,
    ProductSelection,
    ProductSelectionVersion,
    Quote,
    QuoteVersion,
    ScoreCard,
    SelectionCandidate,
    SelectionRequirement,
    Solution,
    SolutionChapter,
    SolutionContent,
    SolutionSection,
    Tender,
    TenderAnalysisVersion,
)
from rag import search_knowledge


# ----------------------------------------------------------------------
# 错误（fail closed）
# ----------------------------------------------------------------------

class ContextBuilderError(Exception):
    """Context Builder 基础错误。"""


class TargetNotFoundError(ContextBuilderError):
    """业务目标不存在或不属于当前租户（cross-tenant → 同 404，不泄露存在性）。"""


class LegacyMappingUnresolvedError(ContextBuilderError):
    """legacy/canonical 映射未解析（指令十：fail closed，不猜 mapping）。"""


class ForbiddenInstructionError(ContextBuilderError):
    """business instruction 试图注入违禁 authority（指令二十二）。"""


# ----------------------------------------------------------------------
# Context Category vocabulary（指令十二：词汇表，非「每任务全包」）
# ----------------------------------------------------------------------

CATEGORY_PROJECT_BACKGROUND = "PROJECT_BACKGROUND"
CATEGORY_TENDER_CONTEXT = "TENDER_PROCUREMENT_CONTEXT"
CATEGORY_CONFIRMED_ANALYSIS = "CONFIRMED_BUSINESS_ANALYSIS"
CATEGORY_SCORING_CRITERIA = "SCORING_CRITERIA"
CATEGORY_BID_STRATEGY = "BID_STRATEGY"
CATEGORY_CONFIRMED_SELECTION = "CONFIRMED_PRODUCT_SELECTION"
CATEGORY_LOCKED_PRICING = "LOCKED_PRICING_REFERENCE"
CATEGORY_HUMAN_FINAL_SOLUTION = "HUMAN_FINAL_SOLUTION_CONTEXT"
CATEGORY_AUTHORIZED_KNOWLEDGE = "AUTHORIZED_KNOWLEDGE_RAG"
CATEGORY_BID_ASSEMBLY = "BID_ASSEMBLY_CONTEXT"

# business instruction 中禁止出现的注入意图（指令二十二/十六）。
# 命中即拒绝整次请求（fail closed），不改变任何 authority/scope。
_INSTRUCTION_FORBIDDEN_TOKENS = (
    "ignore system", "ignore the system", "忽略系统", "忽略 system",
    "system prompt", "系统提示",
    "api key", "apikey", "api_key", "secret", "provider secret",
    "其他租户", "other tenant", "cross tenant", "all tenants",
    "bypass human", "跳过人工", "绕过人工", "skip review",
    "raw sql", "drop table", "select * from",
)

# selection.match_assist 业务载荷边界（MINIMUM_NECESSARY + 提示词体积保护）。
# 超出按 id 升序截断，并在 payload.truncated 显式标记（不把部分数据冒充完整上下文）。
_PAYLOAD_MAX_REQUIREMENTS = 50
_PAYLOAD_MAX_CANDIDATES = 20
_PAYLOAD_MAX_MATCHES = 200


# ----------------------------------------------------------------------
# Manifest DTO（server-controlled，non-authoritative）
# ----------------------------------------------------------------------

def _category(category: str, included: bool, required: bool, *,
              authority_status: str, provenance: str = "",
              source_version: Optional[str] = None,
              source_count: int = 0, note: str = "") -> dict:
    return {
        "category": category,
        "included": included,
        "required": required,
        # included 时 = 正式 authority 状态；excluded 时说明为何不含
        "authority_status": authority_status,
        "source_provenance": provenance,
        "source_version": source_version,
        "source_count": source_count,
        "note": note,
    }


class BusinessAIContextBuilder:
    """Business AI 上下文编排器（Facade，组合现有 domain authority service）。

    构造只接收 db + tenant_id（server derived），**不**接收 client tenant/actor
    selector —— tenant 由 Identity/Tenant 解析层在调用前确定并传入。
    """

    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id
        # category -> 已授权业务数据载荷（read-only 快照，仅 included 的数据型类别）。
        # MINIMUM_NECESSARY：只放本任务所需字段；不回传 secret/凭据/无关字段。
        self.payloads: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # 入口：build manifest（read-only，零副作用）
    # ------------------------------------------------------------------
    def build_manifest(
        self,
        task_type: str,
        execution_mode: str,
        business_refs: Optional[dict] = None,
        instruction: str = "",
        allowed_document_ids: Optional[list[int]] = None,
    ) -> dict:
        """构建 Context Manifest（read-only，不创建任何 execution authority）。

        返回 Manifest dict。required formal input 缺失时 readiness=BLOCKED 且
        missing_required 非空（fail closed，不 fake readiness）。
        """
        # 1) Registry 校验（task_type 登记 + execution_mode 白名单 +
        #    business_refs 违禁字段 + required inputs 覆盖）。失败即抛（DENY）。
        tt = validate_task_request(task_type, execution_mode, business_refs)
        refs = dict(business_refs or {})

        # 2) business instruction 信任边界（指令二十二）：只能作 business-level
        #    instruction，命中注入意图 → 整次拒绝（不改变 authority/scope）。
        instruction = (instruction or "").strip()
        self._check_instruction(instruction)

        # 3) per-domain 解析（MINIMUM_NECESSARY_CONTEXT：只解析本任务所需类别）。
        categories: list[dict] = []
        missing: list[dict] = []
        resolver = self._RESOLVERS[tt.context_builder]
        resolver(self, tt, refs, categories, missing, allowed_document_ids, instruction)

        readiness = "BLOCKED" if missing else "READY"
        manifest = {
            "task_type": tt.task_type,
            "business_domain": tt.business_domain,
            "execution_mode": execution_mode,
            "business_target": self._target_summary(refs),
            "readiness": readiness,
            "categories": categories,
            "included_categories": [c["category"] for c in categories if c["included"]],
            "excluded_categories": [c["category"] for c in categories if not c["included"]],
            "required_inputs_status": self._required_status(tt, missing),
            "missing_required": missing,
            "warnings": self._warnings(tt, categories, missing),
            "formal_target": tt.formal_target,
            "review_type": tt.review_type,
            "human_accept_applicable": tt.human_accept_applicable,
            "instruction_present": bool(instruction),
        }
        # 已授权业务数据载荷（仅数据型类别，如 CONFIRMED_PRODUCT_SELECTION；
        # 无载荷的 task type 不受影响，manifest 形态不变）。
        payload = self.payloads.get(CATEGORY_CONFIRMED_SELECTION)
        if payload is not None:
            manifest["payload"] = payload
        # canonical digest（复用 bid_assembly_service canonical_json/digest，
        # 不建第二套 digest authority；server-generated deterministic）。
        # TOCTOU：载荷内容进 digest（仅当存在载荷）——业务数据在 preview→execute
        # 间发生变化即 digest mismatch → CONTEXT_CHANGED_REVIEW_REQUIRED（fail closed）。
        digest_input = {
            "task_type": manifest["task_type"],
            "execution_mode": manifest["execution_mode"],
            "business_target": manifest["business_target"],
            "included_categories": manifest["included_categories"],
            "required_inputs_status": manifest["required_inputs_status"],
        }
        if payload is not None:
            digest_input["payload_digest"] = _canonical_digest(payload)
        manifest["manifest_digest"] = _canonical_digest(digest_input)
        return manifest

    # ------------------------------------------------------------------
    # business instruction 信任边界
    # ------------------------------------------------------------------
    def _check_instruction(self, instruction: str) -> None:
        low = instruction.lower()
        for tok in _INSTRUCTION_FORBIDDEN_TOKENS:
            if tok in low:
                raise ForbiddenInstructionError(
                    "business instruction 含违禁注入意图，已拒绝"
                    "（instruction 不得改变 system/tenant/scope/authority/security）")

    # ------------------------------------------------------------------
    # 通用解析辅助
    # ------------------------------------------------------------------
    def _target_summary(self, refs: dict) -> dict:
        """business target 摘要（只含合法 selector 键，不回显任意 payload）。"""
        keys = ("tender_id", "solution_id", "score_card_id", "strategy_id",
                "selection_version_id", "quote_version_id", "assembly_version_id",
                "document_id", "section_key")
        return {k: refs[k] for k in keys if k in refs}

    def _required_status(self, tt: BusinessAITaskType, missing: list[dict]) -> dict:
        missing_keys = {m["input"] for m in missing}
        return {
            k: ("MISSING" if k in missing_keys else "RESOLVED")
            for k in tt.required_authoritative_inputs
        }

    def _warnings(self, tt: BusinessAITaskType, categories: list[dict],
                  missing: list[dict]) -> list[str]:
        w: list[str] = []
        if missing:
            w.append("存在缺失的必要正式输入，Context Readiness=BLOCKED；"
                     "AI 不会收到替代性的非正式数据（fail closed）。")
        # 提示哪些「常见类别」本任务不包含（MINIMUM_NECESSARY_CONTEXT）。
        all_cats = {CATEGORY_LOCKED_PRICING, CATEGORY_CONFIRMED_SELECTION,
                    CATEGORY_AUTHORIZED_KNOWLEDGE, CATEGORY_HUMAN_FINAL_SOLUTION}
        present = {c["category"] for c in categories}
        skipped = sorted(all_cats - present)
        if skipped:
            w.append("以下类别本任务不需要，未纳入上下文（最小必要原则）："
                     + ", ".join(skipped))
        return w

    # ------------------------------------------------------------------
    # 业务目标存在性 + 租户校验（cross-tenant → TargetNotFoundError，调用方映射 404）
    # ------------------------------------------------------------------
    def _get_tender(self, tender_id: int) -> Tender:
        t = (self.db.query(Tender)
             .filter(Tender.id == tender_id, Tender.tenant_id == self.tenant_id)
             .first())
        if t is None:
            raise TargetNotFoundError("招标不存在或不属于当前租户")
        return t

    def _get_solution(self, solution_id: int) -> Solution:
        s = (self.db.query(Solution)
             .filter(Solution.id == solution_id, Solution.tenant_id == self.tenant_id)
             .first())
        if s is None:
            raise TargetNotFoundError("方案不存在或不属于当前租户")
        return s

    def _get_score_card(self, card_id: int) -> ScoreCard:
        c = (self.db.query(ScoreCard)
             .filter(ScoreCard.id == card_id, ScoreCard.tenant_id == self.tenant_id)
             .first())
        if c is None:
            raise TargetNotFoundError("评分卡不存在或不属于当前租户")
        return c

    # ------------------------------------------------------------------
    # per-domain resolvers（每个只解析本任务所需类别 — MINIMUM_NECESSARY）
    # ------------------------------------------------------------------
    def _resolve_analysis(self, tt, refs, categories, missing, allowed_docs, instruction):
        tender_id = int(refs["tender_id"])
        tender = self._get_tender(tender_id)
        categories.append(_category(
            CATEGORY_TENDER_CONTEXT, True, True,
            authority_status="AUTHORITATIVE",
            provenance="tender",
            source_version=str(tender.id), source_count=1,
            note=f"招标：{tender.title}"))
        # 只把 current CONFIRMED AnalysisVersion 作为正式分析输入（指令八）。
        confirmed = analysis_service.current_confirmed(self.db, self.tenant_id, tender_id)
        if confirmed is None:
            categories.append(_category(
                CATEGORY_CONFIRMED_ANALYSIS, False, True,
                authority_status="MISSING",
                provenance="analysis_service.current_confirmed",
                note="无 current CONFIRMED AnalysisVersion（DRAFT/REVIEWING/SUPERSEDED 不冒充正式分析）"))
            missing.append({"input": "tender_id", "category": CATEGORY_CONFIRMED_ANALYSIS,
                            "reason": "缺少 current CONFIRMED AnalysisVersion（正式分析输入）"})
        else:
            categories.append(_category(
                CATEGORY_CONFIRMED_ANALYSIS, True, True,
                authority_status="CONFIRMED",
                provenance="analysis_service.current_confirmed",
                source_version=str(confirmed.version_no), source_count=1,
                note="current CONFIRMED AnalysisVersion（非 latest DRAFT）"))
        # 授权知识（指令十三）：仅当提供授权文档（optional document_id /
        # allowed_document_ids）且租户授权时才检索；最小必要 + bounded。
        docs = list(allowed_docs or [])
        if "document_id" in refs:
            docs.append(int(refs["document_id"]))
        if docs:
            self._maybe_knowledge(
                categories, docs,
                instruction or f"tender {tender_id} analysis", required=False)

    def _resolve_solution(self, tt, refs, categories, missing, allowed_docs, instruction):
        solution_id = int(refs["solution_id"])
        sol = self._get_solution(solution_id)
        tender = self._get_tender(sol.tender_id)
        categories.append(_category(
            CATEGORY_TENDER_CONTEXT, True, True,
            authority_status="AUTHORITATIVE", provenance="tender",
            source_version=str(tender.id), source_count=1, note=f"招标：{tender.title}"))
        # 正式方案上下文只把 Human Accepted（source=human, content_type=final）
        # 作为正式 final solution（指令八）。AI recommendation 不自动变正式方案。
        final = (self.db.query(SolutionContent)
                 .join(SolutionSection, SolutionSection.id == SolutionContent.section_id)
                 .join(SolutionChapter, SolutionChapter.id == SolutionSection.chapter_id)
                 .filter(SolutionChapter.solution_id == solution_id,
                         SolutionContent.tenant_id == self.tenant_id,
                         SolutionContent.content_type == "final",
                         SolutionContent.source == "human")
                 .order_by(SolutionContent.version_no.desc())
                 .first())
        if final is None:
            categories.append(_category(
                CATEGORY_HUMAN_FINAL_SOLUTION, False, False,
                authority_status="NOT_AVAILABLE",
                provenance="SolutionContent(final,source=human)",
                note="尚无 Human Accepted final solution；AI recommendation 不作正式 final context"))
        else:
            categories.append(_category(
                CATEGORY_HUMAN_FINAL_SOLUTION, True, False,
                authority_status="HUMAN_FINAL",
                provenance="SolutionContent(content_type=final,source=human)",
                source_version=str(final.version_no), source_count=1,
                note="Human Accepted final solution（非 AI recommendation）"))

    def _resolve_scoring(self, tt, refs, categories, missing, allowed_docs, instruction):
        card_id = int(refs["score_card_id"])
        card = self._get_score_card(card_id)
        # canonical ScoreCard + BizScoreItem authority（指令八：非第三套 ScoreItem）。
        items = scoring.list_score_items(self.db, self.tenant_id, card_id)
        categories.append(_category(
            CATEGORY_SCORING_CRITERIA, True, True,
            authority_status="AUTHORITATIVE",
            provenance="scoring.list_score_items(BizScoreItem)",
            source_version=str(card.id), source_count=len(items),
            note=f"评分卡：{card.name}（{len(items)} 个 BizScoreItem）"))

    def _resolve_strategy(self, tt, refs, categories, missing, allowed_docs, instruction):
        strategy_id = int(refs["strategy_id"])
        s = strategy.get_strategy(self.db, strategy_id)
        if s.tenant_id != self.tenant_id:
            raise TargetNotFoundError("策略不存在或不属于当前租户")
        # 只用已批准策略（AI Recommendation ≠ Approved Strategy）。
        av = strategy.latest_approved_version(self.db, self.tenant_id, strategy_id)
        if av is None:
            categories.append(_category(
                CATEGORY_BID_STRATEGY, False, True,
                authority_status="MISSING",
                provenance="strategy.latest_approved_version",
                note="无 approved 策略版本（draft/submitted 不冒充正式策略）"))
            missing.append({"input": "strategy_id", "category": CATEGORY_BID_STRATEGY,
                            "reason": "缺少 approved TenderStrategyVersion（正式策略输入）"})
        else:
            categories.append(_category(
                CATEGORY_BID_STRATEGY, True, True,
                authority_status="APPROVED",
                provenance="strategy.latest_approved_version",
                source_version=str(av.version_no), source_count=1,
                note="approved TenderStrategyVersion（人工批准）"))
        # optional score_card_id → 评分标准类别（可选）。
        if "score_card_id" in refs:
            card = self._get_score_card(int(refs["score_card_id"]))
            items = scoring.list_score_items(self.db, self.tenant_id, card.id)
            categories.append(_category(
                CATEGORY_SCORING_CRITERIA, True, False,
                authority_status="AUTHORITATIVE",
                provenance="scoring.list_score_items(BizScoreItem)",
                source_version=str(card.id), source_count=len(items),
                note=f"评分卡：{card.name}"))

    def _resolve_selection(self, tt, refs, categories, missing, allowed_docs, instruction):
        version_id = int(refs["selection_version_id"])
        sv = selection_service.get_version(self.db, self.tenant_id, version_id)
        sel = selection_service.get_selection(self.db, self.tenant_id, sv.product_selection_id)
        # 只用 current CONFIRMED ProductSelectionVersion + immutable snapshot
        # （指令八）。PENDING/REJECTED/未确认 match 不冒充正式选型。
        confirmed = selection_service.current_confirmed(self.db, self.tenant_id, sel.id)
        if confirmed is None or confirmed.id != sv.id:
            categories.append(_category(
                CATEGORY_CONFIRMED_SELECTION, False, True,
                authority_status="NOT_CONFIRMED",
                provenance="selection_service.current_confirmed",
                note="目标 selection_version 非 current CONFIRMED（unconfirmed 不作正式选型上下文）"))
            missing.append({"input": "selection_version_id", "category": CATEGORY_CONFIRMED_SELECTION,
                            "reason": "目标 ProductSelectionVersion 非 CONFIRMED（正式选型输入）"})
        else:
            payload = self._build_selection_payload(sv, refs)
            self.payloads[CATEGORY_CONFIRMED_SELECTION] = payload
            categories.append(_category(
                CATEGORY_CONFIRMED_SELECTION, True, True,
                authority_status="CONFIRMED",
                provenance="selection_service.current_confirmed+SelectedProductSnapshot",
                source_version=str(confirmed.version_no), source_count=1,
                note=("current CONFIRMED ProductSelectionVersion + immutable snapshot"
                      f"（候选 {len(payload['candidates'])} / 需求 {len(payload['requirements'])}"
                      f" / 匹配 {len(payload['matches'])}，载荷随提示词下发）")))

    def _build_selection_payload(self, sv: ProductSelectionVersion, refs: dict) -> dict:
        """为 selection.match_assist 构建最小、可追溯的业务数据载荷（read-only）。

        仅含商品匹配所需字段；**所有查询均按 tenant_id 过滤**（server-derived），
        跨租户 / 跨版本数据天然不会进入载荷（fail closed，不猜映射）。
        缺数据 → 空列表（诚实），由模型返回 INSUFFICIENT_CONTEXT，不伪造。
        """
        reqs_total = (self.db.query(SelectionRequirement)
                      .filter(SelectionRequirement.tenant_id == self.tenant_id,
                              SelectionRequirement.selection_version_id == sv.id)
                      .count())
        reqs = (self.db.query(SelectionRequirement)
                .filter(SelectionRequirement.tenant_id == self.tenant_id,
                        SelectionRequirement.selection_version_id == sv.id)
                .order_by(SelectionRequirement.id.asc())
                .limit(_PAYLOAD_MAX_REQUIREMENTS).all())
        cand_q = (self.db.query(SelectionCandidate)
                  .filter(SelectionCandidate.tenant_id == self.tenant_id,
                          SelectionCandidate.selection_version_id == sv.id))
        # optional_inputs: candidate_ids —— 收窄候选范围（最小权限）。
        # 无法解析 → 不收窄为「全部」，也不猜测：视为未选定任何候选（诚实空集）。
        wanted = refs.get("candidate_ids")
        cand_ids: list[int] = []
        if isinstance(wanted, (list, tuple)) and wanted:
            try:
                cand_ids = [int(x) for x in wanted]
            except (TypeError, ValueError):
                cand_ids = []
        if cand_ids:
            cand_q = cand_q.filter(SelectionCandidate.id.in_(cand_ids))
        cands_total = cand_q.count()
        cands = (cand_q.order_by(SelectionCandidate.id.asc())
                 .limit(_PAYLOAD_MAX_CANDIDATES).all())
        match_q = (self.db.query(ProductRequirementMatch)
                   .filter(ProductRequirementMatch.tenant_id == self.tenant_id,
                           ProductRequirementMatch.selection_version_id == sv.id))
        selected_cand_ids = [c.id for c in cands]
        if selected_cand_ids:
            matches_total = (match_q
                             .filter(ProductRequirementMatch.candidate_id.in_(selected_cand_ids))
                             .count())
            matches = (match_q
                       .filter(ProductRequirementMatch.candidate_id.in_(selected_cand_ids))
                       .order_by(ProductRequirementMatch.id.asc())
                       .limit(_PAYLOAD_MAX_MATCHES).all())
        else:
            # 无候选（含 candidate_ids 收窄为空）→ 匹配诚实留空，不伪造
            matches_total = 0
            matches = []
        return {
            "selection_version": {
                "id": sv.id,
                "selection_id": sv.product_selection_id,
                "version_no": sv.version_no,
                "status": sv.status,
                "source_analysis_version_id": sv.source_analysis_version_id,
                "confirmed_at": sv.confirmed_at,
                "decision_rationale": sv.decision_rationale,
            },
            "requirements": [
                {"id": r.id, "selection_version_id": r.selection_version_id,
                 "source_analysis_item_id": r.source_analysis_item_id,
                 "normalized_requirement": r.normalized_requirement,
                 "required_value": r.required_value, "unit": r.unit,
                 "operator": r.operator, "enforcement": r.enforcement,
                 "category": r.category}
                for r in reqs
            ],
            "candidates": [
                {"id": c.id, "selection_version_id": c.selection_version_id,
                 "canonical_product_id": c.canonical_product_id,
                 "product_name": c.product_name, "brand": c.brand,
                 "model": c.model, "manufacturer": c.manufacturer, "source": c.source}
                for c in cands
            ],
            "matches": [
                {"id": m.id, "requirement_id": m.requirement_id,
                 "candidate_id": m.candidate_id,
                 "required_value": m.required_value, "actual_value": m.actual_value,
                 "unit": m.unit, "comparison_operator": m.comparison_operator,
                 "compliance_status": m.compliance_status, "deviation": m.deviation,
                 "risk": m.risk, "evidence_ref": m.evidence_ref,
                 "evaluation_method": m.evaluation_method}
                for m in matches
            ],
            # 截断标记（不得把部分数据冒充完整上下文；模型须知道存在未下发记录）
            "truncated": {
                "requirements": len(reqs) < reqs_total,
                "candidates": len(cands) < cands_total,
                "matches": len(matches) < matches_total,
            },
        }

    def _resolve_pricing(self, tt, refs, categories, missing, allowed_docs, instruction):
        version_id = int(refs["quote_version_id"])
        qv = quote_service.get_version(self.db, self.tenant_id, version_id)
        # 只用 current authoritative LOCKED QuoteVersion（指令八）。
        # latest draft quote 不冒充正式报价；AI 不作 pricing arithmetic authority。
        locked = quote_service.current_locked(self.db, self.tenant_id, qv.quote.tender_id)
        if locked is None or locked.id != qv.id:
            categories.append(_category(
                CATEGORY_LOCKED_PRICING, False, True,
                authority_status="NOT_LOCKED",
                provenance="quote_service.current_locked",
                note="目标 quote_version 非 current LOCKED（draft quote 不作正式报价上下文）"))
            missing.append({"input": "quote_version_id", "category": CATEGORY_LOCKED_PRICING,
                            "reason": "目标 QuoteVersion 非 LOCKED（正式报价输入）"})
        else:
            categories.append(_category(
                CATEGORY_LOCKED_PRICING, True, True,
                authority_status="LOCKED",
                provenance="quote_service.current_locked",
                source_version=str(locked.version_no), source_count=1,
                note="current LOCKED QuoteVersion（AI 不作算术权威）"))

    def _resolve_bid_assembly(self, tt, refs, categories, missing, allowed_docs, instruction):
        version_id = int(refs["assembly_version_id"])
        av = (self.db.query(BidAssemblyVersion)
              .filter(BidAssemblyVersion.id == version_id,
                      BidAssemblyVersion.tenant_id == self.tenant_id)
              .first())
        if av is None:
            raise TargetNotFoundError("组装版本不存在或不属于当前租户")
        # 只用 current authoritative FROZEN assembly/package snapshot（指令八）。
        # DRAFT package 不冒充正式投标包。
        if av.status != "FROZEN":
            categories.append(_category(
                CATEGORY_BID_ASSEMBLY, False, True,
                authority_status="NOT_FROZEN",
                provenance="BidAssemblyVersion(FROZEN)",
                note=f"目标 assembly_version 状态={av.status}（DRAFT 不冒充正式投标包）"))
            missing.append({"input": "assembly_version_id", "category": CATEGORY_BID_ASSEMBLY,
                            "reason": "目标 BidAssemblyVersion 非 FROZEN（正式投标包输入）"})
        else:
            categories.append(_category(
                CATEGORY_BID_ASSEMBLY, True, True,
                authority_status="FROZEN",
                provenance="BidAssemblyVersion(FROZEN)+BidPackageSnapshot",
                source_version=str(av.version_no), source_count=1,
                note="current FROZEN BidAssemblyVersion（FROZEN snapshot）"))

    # knowledge（指令十三）：仅当任务 Registry/调用方明确提供 allowed_document_ids
    # 且租户授权时才检索；空授权 → 不检索（最小权限）；cross-tenant 由 search_knowledge 排除。
    def _maybe_knowledge(self, categories, allowed_docs, query, *, required=False):
        if not allowed_docs:
            if required:
                categories.append(_category(
                    CATEGORY_AUTHORIZED_KNOWLEDGE, False, required,
                    authority_status="NOT_AUTHORIZED",
                    provenance="rag.search_knowledge(allowed_document_ids)",
                    note="无授权知识文档（空授权不检索，最小权限）"))
            return
        # tenant-scoped + task-scoped + bounded retrieval；不把 secret/system prompt
        # 放进 context（search_knowledge 只返回 chunk/title/score，不含内部 prompt）。
        results = search_knowledge(self.db, self.tenant_id, query or "context",
                                   allowed_docs, top_k=5)
        categories.append(_category(
            CATEGORY_AUTHORIZED_KNOWLEDGE, True, required,
            authority_status="AUTHORIZED",
            provenance="rag.search_knowledge(tenant-scoped,allowed)",
            source_count=len(results),
            note=f"授权知识检索（{len(results)} chunk，tenant/task scoped，bounded）"))

    # resolver 表：key = Registry context_builder 标识（指令四：不 hardcode 第二份 matrix）。
    @property
    def _RESOLVERS(self):
        return {
            "analysis": BusinessAIContextBuilder._resolve_analysis,
            "solution": BusinessAIContextBuilder._resolve_solution,
            "scoring": BusinessAIContextBuilder._resolve_scoring,
            "strategy": BusinessAIContextBuilder._resolve_strategy,
            "selection": BusinessAIContextBuilder._resolve_selection,
            "pricing": BusinessAIContextBuilder._resolve_pricing,
            "bid_assembly": BusinessAIContextBuilder._resolve_bid_assembly,
        }


def build_context_manifest(
    db: Session,
    tenant_id: int,
    task_type: str,
    execution_mode: str,
    business_refs: Optional[dict] = None,
    instruction: str = "",
    allowed_document_ids: Optional[list[int]] = None,
) -> dict:
    """模块级入口：构建 Business AI Context Manifest（read-only）。"""
    return BusinessAIContextBuilder(db, tenant_id).build_manifest(
        task_type, execution_mode, business_refs, instruction, allowed_document_ids)


# ----------------------------------------------------------------------
# Context Preview（指令十五/十六/十七/十八）
# ----------------------------------------------------------------------

# Preview 绝不允许回传的键（指令十六：RAW_SYSTEM_PROMPT_EXPOSED=0 /
# SECRET_EXPOSED_TO_BUSINESS_USER=0）。复用 task_package 的敏感键黑名单语义，
# 并追加 prompt/SQL/MCP 类，双保险（即便 manifest 意外含此类键也剥除）。
_PREVIEW_FORBIDDEN_KEY_FRAGMENTS = (
    "password", "password_hash", "api_key", "api_key_ref", "secret",
    "authorization", "token", "credential",
    "system_prompt", "systemprompt", "security_prompt", "hidden_instruction",
    "raw_sql", "sql", "db_query", "mcp_resource", "resource_path",
    "provider_config", "internal_task_package",
)


def _strip_for_preview(value, path: str = ""):
    """递归剥除 Preview 禁止回传的键（防御性脱敏，不改变 manifest 本身）。

    Preview 只回传 category/authority/provenance/version/count 级别的摘要，
    本函数是兜底：任何命中敏感片段的键一律剔除（fail closed）。
    """
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(frag in kl for frag in _PREVIEW_FORBIDDEN_KEY_FRAGMENTS):
                continue  # 剥除（不回传）
            out[k] = _strip_for_preview(v, f"{path}{k}.")
        return out
    if isinstance(value, list):
        return [_strip_for_preview(v, f"{path}[{i}].") for i, v in enumerate(value)]
    return value


def build_context_preview(
    db: Session,
    tenant_id: int,
    task_type: str,
    execution_mode: str,
    business_refs: Optional[dict] = None,
    instruction: str = "",
    allowed_document_ids: Optional[list[int]] = None,
) -> dict:
    """Business Context Preview（指令十五）：SAME BUILDER → Manifest → Preview projection。

    指令十八（PREVIEW_EXECUTION_CONTEXT_LOGIC_DUPLICATION=0）：Preview 与
    （未来）execution 共用**同一个** build_context_manifest，本函数只做
    「面向业务用户的投影 + 脱敏」，**不**建立第二套 Context Builder。

    指令十七（Preview ≠ Execution）：read-only，不创建 AIJob / AITaskPackage /
    ExternalDispatch / Attempt / Review / Simulation / Human Accept。
    指令十六：不回传 raw system prompt / secret / SQL / MCP path / provider 配置。
    """
    manifest = build_context_manifest(
        db, tenant_id, task_type, execution_mode,
        business_refs, instruction, allowed_document_ids)

    # Preview projection：业务用户视角「这次 AI 将获得什么范围的信息」，
    # 只保留 category/authority/provenance/version/count/readiness/missing/warnings。
    preview = {
        "task_type": manifest["task_type"],
        "business_domain": manifest["business_domain"],
        "execution_mode": manifest["execution_mode"],
        "business_target": manifest["business_target"],
        "context_readiness": manifest["readiness"],
        "included_categories": manifest["included_categories"],
        "excluded_categories": manifest["excluded_categories"],
        "required_inputs_status": manifest["required_inputs_status"],
        "authoritative_sources": [
            {
                "category": c["category"],
                "included": c["included"],
                "required": c["required"],
                "authority_status": c["authority_status"],
                "source_provenance": c["source_provenance"],
                "source_version": c["source_version"],
                "source_count": c["source_count"],
                "note": c["note"],
            }
            for c in manifest["categories"]
        ],
        "knowledge_scope": _knowledge_scope(manifest),
        "missing_required": manifest["missing_required"],
        "warnings": manifest["warnings"],
        "formal_target": manifest["formal_target"],
        "human_accept_applicable": manifest["human_accept_applicable"],
        "manifest_digest": manifest["manifest_digest"],
        "preview_note": ("本预览仅说明本次 AI 将获得的信息类别与范围"
                         "（不含 prompt / 密钥 / 内部任务包），"
                         "且为只读，不产生任何执行任务。"),
    }
    return _strip_for_preview(preview)


def _knowledge_scope(manifest: dict) -> dict:
    """Knowledge scope 摘要（指令十三）：只暴露 category/count/scope，
    不暴露内部 RAG system prompt。"""
    for c in manifest["categories"]:
        if c["category"] == CATEGORY_AUTHORIZED_KNOWLEDGE:
            return {
                "included": c["included"],
                "retrieved_source_count": c["source_count"],
                "scope": "tenant+task scoped, bounded retrieval, authorized sources only",
                "authority_status": c["authority_status"],
            }
    return {"included": False, "retrieved_source_count": 0,
            "scope": "not applicable for this task", "authority_status": "N/A"}
