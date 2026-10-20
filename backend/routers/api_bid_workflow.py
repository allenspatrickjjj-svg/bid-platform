"""Bid Workflow API（TASK-AI-BID-003 Phase4.4）
投标全流程编排API，实现：
- POST /start 启动工作流
- GET /status/{id} 获取执行状态
- GET /timeline/{id} 获取执行时间线
- POST /approve 人工审批通过
- POST /reject 人工审批拒绝

严格遵循：
1. authentication 认证
2. tenant isolation 租户隔离
3. RBAC 权限控制
4. audit 审计追踪
5. Human Gate 强制关卡
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Path
from sqlalchemy.orm import Session
from typing import Dict, Any, List, Optional
from uuid import UUID
from datetime import datetime
from auth import get_current_user, require_permission
from database import get_db
from models import User
from bid_workflow_orchestrator import BidWorkflowOrchestrator, WorkflowExecution

router = APIRouter(prefix="/api/bid-workflow", tags=["Bid Workflow"])


# ------------------------------
# Phase4.4: 工作流API端点
# ------------------------------
@router.post("/start")
async def start_bid_workflow(
    tender_input: Dict[str, Any],
    bid_id: int = Query(..., description="投标ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("bid.workflow.start"))
):
    """启动投标全流程工作流
    - 认证: 需登录且有权限
    - 租户隔离: 从current_user获取tenant_id
    - 返回: execution_id用于后续追踪
    """
    orchestrator = BidWorkflowOrchestrator(db, current_user.tenant_id, current_user)
    execution = orchestrator.start_workflow(tender_input, bid_id)
    
    # 记录审计日志
    db.add({
        "execution_id": execution.execution_id,
        "action": "WORKFLOW_START",
        "user_id": current_user.id,
        "tenant_id": current_user.tenant_id,
        "bid_id": bid_id,
        "timestamp": datetime.utcnow().isoformat()
    })
    db.commit()
    
    return {
        "success": True,
        "execution_id": execution.execution_id,
        "status": execution.status,
        "current_step": execution.current_step,
        "message": "投标工作流已启动，请遵循AI输出需人工审批约束"
    }


@router.get("/status/{execution_id}")
async def get_workflow_status(
    execution_id: str = Path(..., description="工作流执行ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("bid.workflow.read"))
):
    """获取工作流执行状态
    - 认证: 需登录且有权限
    - 租户隔离: 验证execution所属tenant
    - 返回: 执行状态、当前步骤、时间信息
    """
    orchestrator = BidWorkflowOrchestrator(db, current_user.tenant_id, current_user)
    status = orchestrator.get_execution_status(execution_id)
    
    if not status:
        raise HTTPException(status_code=404, detail="工作流执行不存在或无权访问")
    
    # 验证租户隔离
    if status["tenant_id"] != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="无权访问其他租户的工作流")
    
    return {"success": True, "data": status}


@router.get("/timeline/{execution_id}")
async def get_workflow_timeline(
    execution_id: str = Path(..., description="工作流执行ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("bid.workflow.read"))
):
    """获取工作流完整时间线，用于审计
    - 认证: 需登录且有权限
    - 租户隔离: 验证execution所属tenant
    - 返回: 步骤历史，可审计追踪
    """
    orchestrator = BidWorkflowOrchestrator(db, current_user.tenant_id, current_user)
    timeline = orchestrator.get_execution_timeline(execution_id)
    
    if not timeline:
        raise HTTPException(status_code=404, detail="工作流执行不存在或无权访问")
    
    # 获取状态验证租户
    status = orchestrator.get_execution_status(execution_id)
    if status["tenant_id"] != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="无权访问其他租户的工作流")
    
    return {"success": True, "data": timeline}


@router.post("/approve")
async def approve_workflow_execution(
    execution_id: str = Query(..., description="工作流执行ID"),
    notes: str = Query(..., description="审批意见"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("bid.workflow.approve"))
):
    """人工审批通过工作流，进入下一步（禁止AUTO_APPLY）
    - 认证: 需登录且有权限
    - 租户隔离: 验证execution所属tenant
    - Human Gate: 状态变为APPROVED
    """
    orchestrator = BidWorkflowOrchestrator(db, current_user.tenant_id, current_user)
    
    # 验证租户
    status = orchestrator.get_execution_status(execution_id)
    if not status:
        raise HTTPException(status_code=404, detail="工作流执行不存在")
    if status["tenant_id"] != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="无权审批其他租户的工作流")
    
    result = orchestrator.approve_execution(execution_id, current_user.username, notes)
    
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    
    # 审计日志
    db.add({
        "execution_id": execution_id,
        "action": "WORKFLOW_APPROVE",
        "user_id": current_user.id,
        "tenant_id": current_user.tenant_id,
        "notes": notes,
        "timestamp": datetime.utcnow().isoformat()
    })
    db.commit()
    
    return {"success": True, "data": result, "message": "审批通过，请继续后续人工步骤，禁止自动应用"}


@router.post("/reject")
async def reject_workflow_execution(
    execution_id: str = Query(..., description="工作流执行ID"),
    notes: str = Query(..., description="拒绝意见"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("bid.workflow.reject"))
):
    """人工审批拒绝工作流，终止流程（禁止AUTO_APPLY）
    - 认证: 需登录且有权限
    - 租户隔离: 验证execution所属tenant
    - Human Gate: 状态变为REJECTED，禁止自动应用
    """
    orchestrator = BidWorkflowOrchestrator(db, current_user.tenant_id, current_user)
    
    # 验证租户
    status = orchestrator.get_execution_status(execution_id)
    if not status:
        raise HTTPException(status_code=404, detail="工作流执行不存在")
    if status["tenant_id"] != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="无权拒绝其他租户的工作流")
    
    result = orchestrator.reject_execution(execution_id, current_user.username, notes)
    
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    
    # 审计日志
    db.add({
        "execution_id": execution_id,
        "action": "WORKFLOW_REJECT",
        "user_id": current_user.id,
        "tenant_id": current_user.tenant_id,
        "notes": notes,
        "timestamp": datetime.utcnow().isoformat()
    })
    db.commit()
    
    return {"success": True, "data": result, "message": "审批拒绝，工作流终止，禁止自动应用"}
