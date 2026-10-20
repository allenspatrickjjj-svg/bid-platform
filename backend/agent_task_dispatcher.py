"""Agent Task Dispatcher（Phase2）
任务调度器，负责：
- 幂等提交
- 状态流转管理
- 并发控制
- 重试策略（指数退避）
- timeout/cancellation
- 审计日志
"""
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime, timedelta
import random

from models_agent_collaboration import ExternalAgentTask

logger = logging.getLogger("agent-task-dispatcher")

# 重试配置
MAX_RETRIES = 5
BASE_DELAY = 1  # 基础延迟秒数
MAX_DELAY = 300  # 最大延迟秒数（5分钟）
CONCURRENT_LIMIT = 10  # 并发任务数限制
TASK_TIMEOUT = 3600  # 任务超时秒数（1小时）

class AgentTaskDispatcher:
    """Agent 任务调度器，严格遵循：
    1. 幂等提交：使用 idempotency_key 防止重复
    2. 合法状态流转：强制执行状态机校验
    3. 并发限制：防止过载
    4. timeout 与取消：支持任务超时和手动取消
    5. 重试策略：指数退避，只重试可重试错误
    6. 审计日志：完整记录所有调度事件
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id
        self.concurrent_count = self._get_concurrent_count()
    
    def _get_concurrent_count(self) -> int:
        """获取当前并发任务数"""
        try:
            running = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.tenant_id == self.tenant_id,
                ExternalAgentTask.status.in_(["QUEUED", "RUNNING"])
            ).count()
            return running
        except Exception as e:
            logger.error("Failed to get concurrent count", extra={
                "tenant_id": self.tenant_id, "error": str(e)
            })
            return 0
    
    def _is_available(self) -> bool:
        """检查是否可提交新任务（并发限制）"""
        return self.concurrent_count < CONCURRENT_LIMIT
    
    def submit_task(self, task: ExternalAgentTask) -> Dict[str, Any]:
        """提交任务到队列，带幂等和并发检查"""
        # 1. 并发限制检查
        if not self._is_available():
            return {
                "success": False,
                "status": "QUEUE_FULL",
                "message": f"并发任务数已达上限（{CONCURRENT_LIMIT}），请稍后重试"
            }
        
        # 2. 幂等校验
        if task.idempotency_key:
            existing = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.tenant_id == self.tenant_id,
                ExternalAgentTask.idempotency_key == task.idempotency_key
            ).first()
            if existing:
                return {
                    "success": True,
                    "task_id": existing.task_id,
                    "status": existing.status,
                    "idempotent": True
                }
        
        # 3. 状态机校验：仅允许 DRAFT/WAITING_HUMAN_APPROVAL 状态的任务被调度
        if task.status not in ["DRAFT", "WAITING_HUMAN_APPROVAL"]:
            return {
                "success": False,
                "status": "INVALID_STATE",
                "message": f"任务状态 {task.status} 不可调度，仅允许 DRAFT 或 WAITING_HUMAN_APPROVAL"
            }
        
        # 4. 提交到队列
        task.status = "QUEUED"
        task.created_at = datetime.utcnow()
        
        self.db.add(task)
        self.db.flush()
        
        # 5. 审计日志
        logger.info("TASK_SUBMITTED", extra={
            "task_id": task.task_id,
            "tenant_id": self.tenant_id,
            "correlation_id": task.correlation_id,
            "idempotency_key": task.idempotency_key
        })
        
        self.db.commit()
        return {
            "success": True,
            "task_id": task.task_id,
            "status": "QUEUED"
        }
    
    def execute_task(self, task_id: int) -> Dict[str, Any]:
        """执行任务，状态流转到 RUNNING，支持超时"""
        try:
            # 1. 获取任务并校验所有权
            task = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.task_id == task_id,
                ExternalAgentTask.tenant_id == self.tenant_id
            ).first()
            if not task:
                return {"success": False, "error": "任务不存在"}
            
            # 2. 状态流转校验：QUEUED → RUNNING
            if task.status != "QUEUED":
                return {
                    "success": False,
                    "error": f"任务状态 {task.status} 不可执行，需为 QUEUED"
                }
            
            # 3. 检查超时（如果已排队过久）
            if task.created_at:
                queue_time = (datetime.utcnow() - task.created_at).total_seconds()
                if queue_time > TASK_TIMEOUT:
                    task.status = "TIMED_OUT"
                    task.failure_code = "QUEUE_TIMEOUT"
                    task.failure_message = f"任务排队超时 {queue_time:.0f} 秒，超过最大限制 {TASK_TIMEOUT} 秒"
                    self.db.commit()
                    return {
                        "success": False,
                        "status": "TIMED_OUT",
                        "error": "任务排队超时"
                    }
            
            # 4. 更新状态到 RUNNING
            task.status = "RUNNING"
            task.started_at = datetime.utcnow()
            
            self.db.commit()
            
            # 5. 审计日志
            logger.info("TASK_STARTED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "started_at": task.started_at.isoformat()
            })
            
            return {"success": True, "task_id": task_id, "status": "RUNNING"}
            
        except Exception as e:
            logger.error("TASK_EXECUTE_FAILED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "error": str(e)
            })
            return {"success": False, "error": str(e)}
    
    def complete_task(self, task_id: int, success: bool = True, result_data: Dict = None) -> Dict[str, Any]:
        """完成任务，状态流转到 SUCCEEDED 或 FAILED"""
        try:
            task = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.task_id == task_id,
                ExternalAgentTask.tenant_id == self.tenant_id
            ).first()
            if not task:
                return {"success": False, "error": "任务不存在"}
            
            # 状态校验：RUNNING → SUCCEEDED/FAILED
            valid_transitions = {
                "RUNNING": ["SUCCEEDED", "FAILED"]
            }
            if task.status not in valid_transitions:
                return {
                    "success": False,
                    "error": f"任务状态 {task.status} 不可完成，需为 RUNNING"
                }
            
            # 更新状态
            if success:
                task.status = "SUCCEEDED"
                task.completed_at = datetime.utcnow()
                task.failure_code = None
                task.failure_message = None
            else:
                task.status = "FAILED"
                task.completed_at = datetime.utcnow()
                task.retry_count += 1
            
            self.db.commit()
            
            # 审计日志
            logger.info("TASK_COMPLETED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "success": success,
                "result_data": result_data
            })
            
            return {
                "success": True,
                "task_id": task_id,
                "status": task.status,
                "retry_count": task.retry_count
            }
            
        except Exception as e:
            logger.error("TASK_COMPLETE_FAILED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "error": str(e)
            })
            return {"success": False, "error": str(e)}
    
    def cancel_task(self, task_id: int) -> Dict[str, Any]:
        """取消任务，仅允许取消 QUEUED 或 RUNNING 状态的任务"""
        try:
            task = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.task_id == task_id,
                ExternalAgentTask.tenant_id == self.tenant_id
            ).first()
            if not task:
                return {"success": False, "error": "任务不存在"}
            
            # 状态校验：仅允许取消 QUEUED/RUNNING
            if task.status not in ["QUEUED", "RUNNING"]:
                return {
                    "success": False,
                    "error": f"任务状态 {task.status} 不可取消，仅允许 QUEUED 或 RUNNING"
                }
            
            # 更新状态
            task.status = "CANCELLED"
            task.completed_at = datetime.utcnow()
            
            self.db.commit()
            
            # 审计日志
            logger.info("TASK_CANCELLED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id
            })
            
            return {"success": True, "task_id": task_id, "status": "CANCELLED"}
            
        except Exception as e:
            logger.error("TASK_CANCEL_FAILED", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "error": str(e)
            })
            return {"success": False, "error": str(e)}
    
    def get_retry_delay(self, retry_count: int) -> float:
        """指数退避算法，计算重试延迟秒数"""
        delay = BASE_DELAY * (2 ** retry_count)  # 指数退避
        jitter = random.uniform(0, 0.1 * delay)  # 添加随机抖动
        return min(delay + jitter, MAX_DELAY)
    
    def should_retry(self, failure_code: str) -> bool:
        """判断错误是否可重试：技术错误可重试，业务/策略错误不可重试"""
        retryable_codes = {
            "TimeoutError", "ConnectionError", "NetworkError", 
            "RateLimitError", "ServiceUnavailable", "InternalError"
        }
        return failure_code in retryable_codes and self.concurrent_count < CONCURRENT_LIMIT

    def get_task_status(self, task_id: int) -> Dict[str, Any]:
        """获取任务完整状态"""
        try:
            task = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.task_id == task_id,
                ExternalAgentTask.tenant_id == self.tenant_id
            ).first()
            if not task:
                return {"success": False, "error": "任务不存在"}
            
            return {
                "success": True,
                "task_id": task_id,
                "status": task.status,
                "created_at": task.created_at,
                "started_at": task.started_at,
                "completed_at": task.completed_at,
                "retry_count": task.retry_count,
                "failure_code": task.failure_code,
                "failure_message": task.failure_message,
                "correlation_id": task.correlation_id
            }
        except Exception as e:
            logger.error("GET_TASK_STATUS_FAILED", extra={
                "task_id": task_id, "error": str(e)
            })
            return {"success": False, "error": str(e)}
