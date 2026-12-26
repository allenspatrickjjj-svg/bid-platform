"""W2-C03: Knowledge Flywheel E2E API（反馈闭环 / 知识排序 / 经验复用）
基于 C01 Trace + C02 Quality Evaluation，暴露飞轮核心 API，符合：
1. 只读引用 canonical 实体，禁第二知识权威
2. 不修改 Bid Core Runtime API
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from auth import get_current_user, require_permission
from database import get_db
from models import User
from safe_errors import internal_error
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime

router = APIRouter(prefix="/api/knowledge-flywheel", tags=["Knowledge Flywheel"])


@router.post("/feedback/{trace_id}")
async def submit_knowledge_feedback(
    trace_id: int,
    feedback: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.write"))
):
    """提交人工反馈，同步更新知识 trace 状态与飞轮指标"""
    try:
        flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
        result = flywheel.submit_knowledge_feedback(
            trace_id,
            feedback.get("type", "NEUTRAL"),
            feedback.get("comment")
        )
        return {"success": True, "data": result}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        # REPAIR-47A-18：原为 ``400 + f"Feedback failed: {e}"``。业务错误已由
        # 上面的 ValueError→404 分支承接，走到这里的都是未预期缺陷——不得降级
        # 成客户端错误、不得回显内部原文（可能含 SQL/表名）。
        raise internal_error(e, event="knowledge_flywheel.feedback") from e


@router.get("/rank")
async def rank_knowledge_sources(
    trace_ids: List[int],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """基于检索质量 + 人工反馈排序知识源"""
    flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
    ranked = flywheel.rank_knowledge_sources(trace_ids)
    return {"success": True, "data": ranked}


@router.post("/experience/{trace_id}")
async def extract_bid_experience(
    trace_id: int,
    experience_type: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.write"))
):
    """提炼投标经验，关联到知识 trace"""
    try:
        flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
        experience = flywheel.extract_bid_experience(trace_id, experience_type)
        return {"success": True, "data": experience}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        # REPAIR-47A-18：同上（feedback 路径）。
        raise internal_error(e, event="knowledge_flywheel.experience") from e


@router.get("/metrics")
async def get_flywheel_metrics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("knowledge.read"))
):
    """获取知识飞轮核心指标（反馈转化率 / 复用率等）"""
    flywheel = KnowledgeFlywheelRuntime(db, current_user.tenant_id)
    metrics = flywheel.get_flywheel_metrics()
    return {"success": True, "data": metrics}
