"""MCP Agent Connector（Phase2）
封装 MCP Runtime 调用接口，复用既有 MCP Runtime，不绕过路由
"""
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime
import time

from mcp_runtime import ToolRegistry, ToolExecutor
from mcp_tools import MCPAuthContext, TOOL_PERMISSIONS

logger = logging.getLogger("mcp-agent-connector")

class MCPAgentConnector:
    """MCP Agent 连接器，复用 Phase C-1 MCP Runtime 边界
    - 不绕过 MCP 路由直接执行工具
    - 支持 Fake/Mock Connector（测试与开发使用）
    - Provider 配置校验
    - 错误归一化与超时处理
    """
    
    def __init__(self, db: Session, tenant_id: int, provider: Optional[str] = None, fake_mode: bool = False):
        self.db = db
        self.tenant_id = tenant_id
        self.provider = provider or "fake" if fake_mode else "default"
        self.fake_mode = fake_mode
        
        # Fake/Mock Connector（测试使用）
        if fake_mode:
            self.fake_results = {
                "bid_strategy": {
                    "status": "success",
                    "data": {"strategy": "mock strategy for testing"},
                    "latency_ms": 50
                },
                "solution_design": {
                    "status": "success",
                    "data": {"solution": "mock solution"},
                    "latency_ms": 80
                },
                "error": {
                    "status": "failed",
                    "error_code": "PROVIDER_ERROR",
                    "error_message": "Fake provider error",
                    "latency_ms": 30
                }
            }
        else:
            # 真实 MCP Runtime 初始化
            self.registry = ToolRegistry(db, tenant_id)
            self.executor = ToolExecutor(db, self._get_auth_context())
    
    def _get_auth_context(self) -> MCPAuthContext:
        """获取 MCP 认证上下文，复用 MCP 路由的认证逻辑"""
        return MCPAuthContext(
            tenant_id=self.tenant_id,
            user_id=None  # 将由 Gateway 传入当前用户
        )
    
    def health_check(self) -> Dict[str, Any]:
        """检查 MCP Provider 健康状态"""
        if self.fake_mode:
            return {
                "status": "healthy",
                "provider": self.provider,
                "fake_mode": True,
                "timestamp": datetime.utcnow().isoformat()
            }
        
        # 真实健康检查
        try:
            tools = self.registry.list_tools()
            return {
                "status": "healthy",
                "provider": self.provider,
                "tool_count": len(tools),
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "provider": self.provider,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }
    
    def list_capabilities(self) -> List[Dict[str, Any]]:
        """获取支持的能力列表"""
        if self.fake_mode:
            return [
                {"name": "bid_strategy", "display_name": "投标策略", "description": "生成投标策略建议"},
                {"name": "solution_design", "display_name": "方案设计", "description": "生成技术方案设计"}
            ]
        
        # 复用 MCP 路由的能力列表
        tools = self.registry.list_tools()
        return [{"name": t.tool_name, "display_name": t.display_name, "description": t.description} for t in tools]
    
    def submit_task(self, capability: str, params: Dict[str, Any], timeout: int = 120) -> Dict[str, Any]:
        """提交 MCP 任务，复用 executor"""
        if self.fake_mode:
            # Fake 模式返回模拟结果，支持错误注入
            time.sleep(min(self.fake_results.get(capability, {}).get("latency_ms", 100)/1000, timeout))
            return self.fake_results.get(capability, self.fake_results["bid_strategy"])
        
        # 真实调用 MCP Executor
        start_time = time.time()
        try:
            result = self.executor.execute_tool(
                tool_name=capability,
                params=params,
                execution_id=None  # 由外部生成 task_id
            )
            elapsed = (time.time() - start_time) * 1000
            return {
                "status": "success",
                "data": result,
                "latency_ms": elapsed,
                "timeout": timeout
            }
        except Exception as e:
            elapsed = (time.time() - start_time) * 1000
            # 错误归一化
            error_code = type(e).__name__
            return {
                "status": "failed",
                "error_code": error_code,
                "error_message": str(e),
                "latency_ms": elapsed,
                "timeout": timeout,
                "retryable": self._is_retryable_error(error_code)
            }
    
    def get_task_status(self, task_id: str) -> Dict[str, Any]:
        """获取任务状态（查询 MCP Execution）"""
        if self.fake_mode:
            return {"task_id": task_id, "status": "completed", "fake_mode": True}
        
        # 查询 MCP Execution 状态
        try:
            status = self.executor.get_task_status(task_id)
            return status
        except Exception as e:
            return {"task_id": task_id, "status": "unknown", "error": str(e)}
    
    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        """取消任务"""
        if self.fake_mode:
            return {"task_id": task_id, "status": "cancelled", "fake_mode": True}
        
        try:
            result = self.executor.cancel_task(task_id)
            return {"task_id": task_id, "status": "cancelled", "result": result}
        except Exception as e:
            return {"task_id": task_id, "status": "failed", "error": str(e)}
    
    def fetch_result(self, task_id: str) -> Dict[str, Any]:
        """获取任务结果"""
        if self.fake_mode:
            return {"task_id": task_id, "result": self.fake_results["bid_strategy"], "fake_mode": True}
        
        try:
            result = self.executor.fetch_result(task_id)
            return {"task_id": task_id, "result": result}
        except Exception as e:
            return {"task_id": task_id, "error": str(e)}
    
    def get_default_provider(self) -> str:
        """获取默认 provider"""
        return self.provider
    
    def _is_retryable_error(self, error_code: str) -> bool:
        """判断错误是否可重试：技术错误可重试，业务错误不可重试"""
        retryable_errors = {"TimeoutError", "ConnectionError", "NetworkError", "RateLimitError"}
        return error_code in retryable_errors
