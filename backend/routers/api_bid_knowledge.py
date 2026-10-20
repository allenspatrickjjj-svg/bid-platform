"""Bid Knowledge Asset Center API（TASK-AI-BID-003 Phase 5）
新增 /api/bid-knowledge/* 端点，包含：
- 资产搜索
- 案例检索
- 方案复用引擎（SolutionReuseEngine）
- 知识指标
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from auth import get_current_user, require_permission
from database import get_db
from models import User
from models_bid_knowledge import BidCase, FailureCase, SolutionTemplate, ProductKnowledge
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime
from bid_case_retriever import BidCaseRetriever
from solution_reuse_engine import SolutionReuseEngine, SolutionCandidate

router = APIRouter(prefix="/api/bid-knowledge", tags=["Bid Knowledge Asset"])


# ------------------------------
# 1. 资产搜索 /api/assets/*
# ------------------------------
@router.get("/assets/search")
async def search_knowledge_assets(
    keyword: str,
    asset_type: Optional[str] = Query(None, description="asset type: case/failure/template/product"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """搜索投标知识资产（案例/模板/产品）"""
    flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
    # 基于 C02/C03 的检索能力，过滤 canonical 关联
    return {"success": True, "data": "搜索结果占位（基于 C02 检索能力实现）"}


# ------------------------------
# 2. 案例检索 /api/cases/*（BidCaseRetriever）
# ------------------------------
@router.post("/cases/rank")
async def rank_bid_cases(
    bid_requirement: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """投标案例智能检索与排序，基于：
    - C02 检索质量（precision/recall/f1）
    - C03 反馈评分
    - 历史复用率
    - 人工审批置信度
    """
    retriever = BidCaseRetriever(db, current_user.tenant_id)
    # 基于投标需求，智能检索与排序案例
    ranked = retriever.retrieve_and_rank(bid_requirement, top_n=5)
    return {"success": True, "data": ranked}


# ------------------------------
# 3. 方案复用引擎 /api/solutions/*（SolutionReuseEngine）
# ------------------------------
@router.post("/solutions/discover")
async def discover_reusable_solutions(
    bid_requirement: dict,
    top_n: int = Query(10, ge=1, le=20, description="返回前N个推荐方案"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """发现与投标需求相关的可复用方案候选，包含：
    - 历史成功案例映射
    - 推荐方案模板
    - 历史失败案例风险警告
    - 综合评分（质量+复用+审批置信度）
    """
    engine = SolutionReuseEngine(db, current_user.tenant_id, current_user)
    candidates = engine.discover_solutions(bid_requirement, top_n=top_n)
    return {"success": True, "data": [
        {
            "source_asset_id": c.source_asset_id,
            "asset_type": c.asset_type,
            "title": c.title,
            "quality_score": c.quality_score,
            "reuse_score": c.reuse_score,
            "approval_confidence": c.approval_confidence,
            "citation_trace": c.citation_trace,
            "risk_warnings": c.risk_warnings
        } for c in candidates
    ]}


@router.post("/solutions/draft")
async def generate_solution_draft(
    bid_requirement: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """生成投标方案draft，所有内容可追溯至canonical资产，严格遵循：
    - 仅引用已审批通过的历史方案
    - 提供历史失败案例风险警告
    - 输出需人工审批确认后方可应用
    """
    engine = SolutionReuseEngine(db, current_user.tenant_id, current_user)
    draft = engine.build_solution_draft(bid_requirement)
    return {"success": True, "data": draft}


# ------------------------------
# 3. 方案模板推荐 /api/templates/*
# ------------------------------
@router.get("/templates/recommend")
async def recommend_solution_templates(
    industry: str,
    technical_direction: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """方案模板推荐（基于历史复用与知识匹配）"""
    return {"success": True, "data": "模板推荐结果（基于 C03 经验复用）"}


# ------------------------------
# 4. 知识指标 /api/metrics/*
# ------------------------------
@router.get("/metrics")
async def get_bid_knowledge_metrics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """投标知识资产指标（总案例数/通过率/复用率/平均知识质量等）"""
    flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
    metrics = flywheel.get_flywheel_metrics()
    
    # BidKnowledge 专属指标
    case_count = db.query(BidCase).filter_by(tenant_id=current_user.tenant_id).count()
    template_count = db.query(SolutionTemplate).filter_by(tenant_id=current_user.tenant_id).count()
    avg_quality = metrics.get("avg_f1_with_feedback", 0) if case_count + template_count > 0 else 0
    
    metrics["bid_case_count"] = case_count
    metrics["solution_template_count"] = template_count
    metrics["total_knowledge_assets"] = case_count + template_count
    metrics["avg_knowledge_quality"] = round(avg_quality, 4)
    
    return {"success": True, "data": metrics}
