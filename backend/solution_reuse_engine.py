"""SolutionReuseEngine（TASK-AI-BID-003 Phase3）
投标方案复用核心引擎，严格遵循：
1. 仅引用 canonical 知识资产，不创建第二知识权威
2. 不修改 WAVE1 sealed code / Bid Core Runtime
3. 禁止自动应用/覆盖知识，所有输出需 Human Review 确认
4. 接入 FailureCase，提供风险警告，不自动阻断人工决策
"""
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from models import Tenant, User
from models_bid_knowledge import BidCase, SolutionTemplate, FailureCase
from bid_case_retriever import BidCaseRetriever
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime


class SolutionCandidate:
    """方案复用候选，所有字段可追溯至 canonical 资产"""
    def __init__(self,
                 source_asset_id: int,
                 asset_type: str,
                 title: str,
                 quality_score: float,
                 reuse_score: float,
                 approval_confidence: bool,
                 citation_trace: Dict[str, Any],
                 risk_warnings: Optional[List[str]] = None):
        self.source_asset_id = source_asset_id
        self.asset_type = asset_type
        self.title = title
        self.quality_score = quality_score
        self.reuse_score = reuse_score
        self.approval_confidence = approval_confidence
        self.citation_trace = citation_trace
        self.risk_warnings = risk_warnings or []


class SolutionReuseEngine:
    """投标方案复用核心引擎，串联案例检索 + 方案推荐 + 风险规避"""

    def __init__(self, db: Session, tenant_id: int, user: User):
        self.db = db
        self.tenant_id = tenant_id
        self.user = user

        # 复用已有能力：BidCaseRetriever / KnowledgeFlywheel
        self.case_retriever = BidCaseRetriever(db, tenant_id)
        self.flywheel = KnowledgeFlywheelRuntime(db, tenant_id)

    # ------------------------------
    # Phase3.1: SolutionCandidate Discovery（方案候选检索）
    # 输入：投标需求 → 输出排序后的候选方案
    # ------------------------------
    def discover_solutions(self, bid_requirement: Dict[str, Any], top_n: int = 10) -> List[SolutionCandidate]:
        """检索与投标需求相关的方案候选，包含：
        - BidCase 案例映射
        - SolutionTemplate 方案推荐
        - FailureCase 风险警告
        """
        # 1. 检索相关 BidCase
        bid_cases = self.case_retriever._filter_relevant_traces(bid_requirement)

        # 2. 关联 SolutionTemplate（复用已有方案，基于案例类型匹配）
        candidates = []
        for case in bid_cases[:top_n]:
            # 获取关联的 SolutionTemplate
            templates = self._get_recommended_templates(case)
            for tmpl in templates[:2]:
                # 计算复用分数 + 质量指标
                quality = self.flywheel.quality_eval.get_citation_trace(case["trace_id"])
                reuse_score = self._calculate_reuse_score(case, tmpl)
                # 风险警告：关联失败案例
                risk_warnings = self._get_failure_warnings(case["document_id"])

                candidates.append(SolutionCandidate(
                    source_asset_id=case["trace_id"],
                    asset_type="SolutionTemplate",
                    title=tmpl.get("template_name", f"方案 {tmpl.id}"),
                    quality_score=quality.get("f1_score", 0),
                    reuse_score=reuse_score,
                    approval_confidence=quality.get("human_approval_state") == "ACCEPTED",
                    citation_trace={"case_id": case["trace_id"], "template_id": tmpl.id},
                    risk_warnings=risk_warnings
                ))

        # 3. 按综合分数排序（质量 + 复用 + 审批）
        candidates.sort(key=lambda x: (x.quality_score * 0.4 + x.reuse_score * 0.3 + (1 if x.approval_confidence else 0) * 0.3), reverse=True)
        return candidates[:top_n]

    # ------------------------------
    # Phase3.1: Failure Case Avoidance（风险警告）
    # ------------------------------
    def _get_failure_warnings(self, case_id: int) -> List[str]:
        """从关联 FailureCase 获取风险警告，仅提供建议，不自动阻断"""
        # 查询与该案例同行业/区域的失败案例
        case = self.db.query(BidCase).filter_by(id=case_id, tenant_id=self.tenant_id).first()
        if not case:
            return []

        # FailureCase canonical schema（models_bid_knowledge.py）无 industry/region
        # 列——不得按臆想 schema 查询（原 FailureCase.industry/region 触发
        # AttributeError）。唯一真实存在的项目关联列是 project_name，
        # 与 BidCase.case_name 对应；无匹配时返回空列表（合法，仅减少警告）。
        failures = self.db.query(FailureCase).filter(
            FailureCase.tenant_id == self.tenant_id,
            FailureCase.project_name == case.case_name
        ).limit(3).all()

        return [f"历史失败案例：{f.failure_reasons[:50]}..." for f in failures] if failures else []

    # ------------------------------
    # Phase3.2: Solution Recommendation（方案推荐）
    # ------------------------------
    def _get_recommended_templates(self, case: Dict) -> List[SolutionTemplate]:
        """关联与 BidCase 匹配的 SolutionTemplate"""
        # 复用已有方案，基于行业/技术方向匹配
        return self.db.query(SolutionTemplate).filter(
            SolutionTemplate.tenant_id == self.tenant_id,
            SolutionTemplate.industry == "电力"  # 示例匹配逻辑，基于需求扩展
        ).order_by(SolutionTemplate.usage_count.desc()).limit(3).all()

    def _calculate_reuse_score(self, case: Dict, template: SolutionTemplate) -> float:
        """计算复用分数：历史使用 + 方案匹配度"""
        return (template.usage_count / 100.0) + (0.5 if template.technical_direction else 0)

    # ------------------------------
    # Phase3.3: Solution Assembly（方案 draft 生成）
    # ------------------------------
    def build_solution_draft(self, bid_requirement: Dict[str, Any]) -> Dict[str, Any]:
        """生成投标方案 draft，所有内容可追溯至 canonical 资产，禁止自动应用"""
        candidates = self.discover_solutions(bid_requirement, top_n=5)
        return {
            "status": "AI_GENERATED",
            "warning": "此 draft 需人工审批确认后方可应用，禁止自动发布/修改",
            "recommended_sections": [c.title for c in candidates[:3]],
            "reused_templates": [{"id": c.source_asset_id, "type": c.asset_type} for c in candidates],
            "referenced_cases": [c.citation_trace["case_id"] for c in candidates],
            "citation_links": [{"source": c.source_asset_id, "trace": c.citation_trace} for c in candidates],
            "risk_warnings": [w for c in candidates for w in c.risk_warnings]
        }
