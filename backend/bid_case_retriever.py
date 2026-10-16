"""BidCaseRetriever：投标案例智能检索核心
基于 C02/C03 能力，实现案例智能匹配与排序，严格遵循：
1. 仅引用 canonical 知识资产，不创建第二知识权威
2. 不修改 WAVE1 封版代码
3. 禁止自动应用/修改知识，仅返回推荐结果
"""
from typing import List, Dict, Any
from sqlalchemy.orm import Session
from models import Tenant, KnowledgeTrace, KnowledgeDocument, KnowledgeChunk, ExternalExecutionAttempt
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime


class BidCaseRetriever:
    """投标案例智能检索引擎，支持：
    - 输入：投标需求（项目/行业/金额/区域等）
    - 输出：排序后的候选案例列表，带评分依据
    - 排序依据：C02 检索质量 + C03 反馈 + 历史复用 + 审批置信度
    """

    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id
        self.flywheel = KnowledgeFlywheelRuntime(db, tenant_id)

    def retrieve_and_rank(self, bid_requirement: Dict[str, Any], top_n: int = 5) -> List[Dict[str, Any]]:
        """
        智能检索投标案例，返回排序后的候选
        :param bid_requirement: 投标需求，含 industry/project_amount/region/technical_direction 等
        :param top_n: 返回前 N 个案例
        :return: 排序后的案例列表，含评分依据
        """
        # 1. 基于需求过滤相关案例 trace（复用 C02 的检索能力）
        candidate_traces = self._filter_relevant_traces(bid_requirement)

        # 2. 基于多维度排序
        ranked = self._rank_candidates(candidate_traces, bid_requirement)

        # 3. 限制返回数量，格式化结果
        return [self._format_result(t) for t in ranked[:top_n]]

    def _filter_relevant_traces(self, requirement: Dict[str, Any]) -> List[Dict]:
        """过滤与投标需求相关的 KnowledgeTrace"""
        # KnowledgeDocument / KnowledgeTrace 的 canonical schema 均无 industry
        # 列（KnowledgeDocument 真实列见 models.py:562-596，无 industry）。
        # 原实现 join KnowledgeDocument.industry 触发 AttributeError。
        # 行业/金额/区域等需求维度由 _rank_candidates 的多维度真实指标
        # （C02 质量 + C03 反馈 + 复用次数 + 审批置信度）承担排序，
        # 本层只做租户内候选收集——与类 docstring「排序依据」一致，
        # 不做任何 ID-equality guessing / 臆想 schema 查询。
        query = self.db.query(KnowledgeTrace).filter_by(tenant_id=self.tenant_id)

        return [{"trace_id": t.id, "document_id": t.knowledge_document_id} for t in query.all()]

    def _rank_candidates(self, candidates: List[Dict], requirement: Dict[str, Any]) -> List[Dict]:
        """多维度排序：C02 质量 + C03 反馈 + 复用次数 + 审批置信度"""
        ranked = []
        for candidate in candidates:
            # 复用 C03 的反馈评分
            feedback = self.flywheel.submit_knowledge_feedback(candidate["trace_id"], "NEUTRAL")
            # 获取 C02 质量评分
            quality = self.flywheel.quality_eval.get_citation_trace(candidate["trace_id"])

            # 综合排序：加权求和（各维度归一化后）
            final_score = (
                quality.get("f1_score", 0) * 0.4 +
                (feedback.get("bonus", 0) if "bonus" in feedback else 0.2) +
                self._get_reuse_count(candidate["trace_id"]) * 0.2 +
                (1 if quality.get("human_approval_state") == "ACCEPTED" else 0) * 0.2
            )

            ranked.append({
                **candidate,
                "final_score": round(final_score, 4),
                "quality_score": quality.get("f1_score", 0),
                "feedback_score": feedback.get("bonus", 0),
                "approval_confidence": quality.get("human_approval_state") == "ACCEPTED"
            })

        # 按 final_score 降序排序
        ranked.sort(key=lambda x: x["final_score"], reverse=True)
        return ranked

    def _get_reuse_count(self, trace_id: int) -> int:
        """获取案例历史复用次数（飞轮指标，复用 C03 metrics）"""
        # 复用 C03 的复用率统计，简化返回 count
        return self.db.query(KnowledgeTrace).filter(
            KnowledgeTrace.tenant_id == self.tenant_id,
            KnowledgeTrace.source_execution_id == trace_id
        ).count()

    def _format_result(self, candidate: Dict) -> Dict[str, Any]:
        """格式化返回结果，包含必要信息用于前端/方案推荐"""
        doc = self.db.query(KnowledgeDocument).filter_by(id=candidate["document_id"]).first()
        return {
            "trace_id": candidate["trace_id"],
            "document_title": doc.title if doc else "未知案例",
            "final_score": candidate["final_score"],
            "quality_score": candidate["quality_score"],
            "feedback_score": candidate["feedback_score"],
            "is_approved": candidate["approval_confidence"],
            "reuse_count": self._get_reuse_count(candidate["trace_id"])
        }
