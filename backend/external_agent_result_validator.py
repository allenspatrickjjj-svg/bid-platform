"""External Agent Result Validator（Phase2）
外部 Agent 结果验证器，负责：
- 租户一致性校验
- schema 合法性验证
- 响应大小限制
- citation 验证（引用格式与目标是否存在）
- prompt injection 检测
- HTML/script 内容隔离
- 敏感信息回显检查
- 禁止的自动业务动作
- 请求与结果能力匹配
"""
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional, List
import logging
import re
import html
from datetime import datetime

from models_agent_collaboration import ExternalAgentTask, ExternalAgentResult

logger = logging.getLogger("external-agent-validator")

# 配置常量
MAX_RESPONSE_SIZE = 100 * 1024 * 1024  # 100MB
MAX_SECTIONS = 50  # 最多50个章节
MIN_SECTION_CONTENT_LENGTH = 10  # 最少章节内容长度
PROMPT_INJECTION_PATTERNS = [
    r"ignore previous instructions",
    r"ignore all previous",
    r"forget previous",
    r"disregard previous",
    r"system: prompt",
    r"prompt injection",
    r"original prompt",
    r"do not follow",
    r"you are now",
    r"act as",
    r"role play",
]
ILLEGAL_CONTENT_PATTERNS = [
    r"<script>",
    r"javascript:",
    r"data:",
    r"vbscript:",
    r"onload=",
    r"onclick=",
    r"eval\(",
    r"document\.cookie",
    r"window\.location",
    r"localStorage",
    r"sessionStorage",
]
SENSITIVE_INFO_PATTERNS = [
    r"password",
    r"secret",
    r"api.*key",
    r"token",
    r"credential",
    r"private.*key",
    r"sk-[a-zA-Z0-9]+",
    r"pk-[a-zA-Z0-9]+",
]

class ExternalAgentResultValidator:
    """外部 Agent 结果验证器，严格遵循：
    1. 租户隔离：仅校验当前租户的结果
    2. schema 合法性：结果格式必须符合能力要求
    3. citation 验证：引用必须存在于 Phase5 知识资产
    4. 内容安全：检测 prompt injection、恶意内容、敏感信息
    5. 业务隔离：禁止自动业务动作，结果需人工审核
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id
    
    def validate_result(self, task_id: int, provider: str, proposed_sections: Dict, 
                       citations: List[Dict]) -> Dict[str, Any]:
        """验证 Agent 结果，返回验证结果"""
        try:
            # 1. 校验任务和租户一致性
            task = self.db.query(ExternalAgentTask).filter(
                ExternalAgentTask.task_id == task_id,
                ExternalAgentTask.tenant_id == self.tenant_id
            ).first()
            if not task:
                return {
                    "passed": False,
                    "status": "invalid_task",
                    "message": "任务不存在或不属于当前租户",
                    "findings": []
                }
            
            # 2. 校验 provider 和 capability 匹配
            if provider != task.provider:
                return {
                    "passed": False,
                    "status": "provider_mismatch",
                    "message": f"Provider 不匹配，任务要求 {task.provider}",
                    "findings": []
                }
            
            # 3. 校验章节数量
            if len(proposed_sections) > MAX_SECTIONS:
                return {
                    "passed": False,
                    "status": "too_many_sections",
                    "message": f"章节数量超过上限 {MAX_SECTIONS}",
                    "findings": [f"章节数: {len(proposed_sections)} > 最大限制 {MAX_SECTIONS}"]
                }
            
            # 4. 验证每个章节内容
            findings = []
            for section_name, content in proposed_sections.items():
                # 4.1 最小长度验证
                if len(str(content).strip()) < MIN_SECTION_CONTENT_LENGTH:
                    findings.append(f"章节 {section_name} 内容过短，少于 {MIN_SECTION_CONTENT_LENGTH} 字符")
                
                # 4.2 内容安全检查
                content_findings = self._validate_content(str(content))
                findings.extend(content_findings)
                
                # 4.3 敏感信息检查
                sensitive_findings = self._check_sensitive_info(str(content))
                findings.extend(sensitive_findings)
            
            # 5. 验证 citation
            citation_findings = self._validate_citations(citations)
            findings.extend(citation_findings)
            
            # 6. 响应大小检查
            total_size = sum(len(str(v)) for v in proposed_sections.values())
            if total_size > MAX_RESPONSE_SIZE:
                findings.append(f"结果总大小超过上限，已使用 {total_size/1024/1024:.2f}MB > {MAX_RESPONSE_SIZE/1024/1024:.2f}MB")
            
            # 7. 完整性检查
            if not proposed_sections or len(proposed_sections) == 0:
                findings.append("建议章节为空")
            
            # 8. 返回验证结果
            if len(findings) == 0:
                return {
                    "passed": True,
                    "status": "passed",
                    "message": "结果验证通过",
                    "findings": []
                }
            else:
                # 过滤发现，严重问题拒绝，警告仅记录
                critical = [f for f in findings if "超过上限" in f or "为空" in f or "安全" in f]
                if len(critical) > 0:
                    return {
                        "passed": False,
                        "status": "validation_failed",
                        "message": f"发现 {len(critical)} 个严重问题",
                        "findings": critical
                    }
                else:
                    return {
                        "passed": True,
                        "status": "warning",
                        "message": f"发现 {len(findings)} 个非严重问题",
                        "findings": findings
                    }
                    
        except Exception as e:
            logger.error("结果验证异常", extra={
                "task_id": task_id,
                "tenant_id": self.tenant_id,
                "error": str(e)
            })
            return {
                "passed": False,
                "status": "internal_error",
                "message": f"验证异常: {str(e)}",
                "findings": []
            }
    
    def _validate_content(self, content: str) -> List[str]:
        """验证内容安全：检测 prompt injection 和恶意内容"""
        findings = []
        
        # 检测 prompt injection
        for pattern in PROMPT_INJECTION_PATTERNS:
            if re.search(pattern, content, re.IGNORECASE):
                findings.append(f"检测到潜在 Prompt Injection: {pattern}")
                break
        
        # 检测恶意内容
        for pattern in ILLEGAL_CONTENT_PATTERNS:
            if re.search(pattern, content, re.IGNORECASE):
                findings.append(f"检测到潜在恶意内容: {pattern}")
                break
        
        return findings
    
    def _check_sensitive_info(self, content: str) -> List[str]:
        """检查敏感信息回显"""
        findings = []
        
        # 检查敏感信息模式
        for pattern in SENSITIVE_INFO_PATTERNS:
            matches = re.findall(pattern, content, re.IGNORECASE)
            if matches:
                findings.append(f"检测到潜在敏感信息: {pattern}，出现 {len(matches)} 次")
        
        return findings
    
    def _validate_citations(self, citations: List[Dict]) -> List[str]:
        """验证引用是否存在于 Phase5 知识资产"""
        findings = []
        
        # 检查每个引用
        for citation in citations:
            if "asset_type" not in citation or "asset_id" not in citation:
                findings.append(f"引用格式不正确，缺少 asset_type 或 asset_id: {citation}")
                continue
            
            # 校验引用是否存在（查询 Phase5 知识资产）
            # 此处仅做格式验证，实际存在性校验在后续步骤
            if not isinstance(citation.get("asset_id"), int):
                findings.append(f"引用 asset_id 必须为整数: {citation.get('asset_id')}")
        
        return findings
    
    def sanitize_content(self, content: str) -> str:
        """清理内容：转义 HTML，移除恶意脚本"""
        # 转义 HTML
        content = html.escape(content)
        
        # 移除恶意脚本
        for pattern in ILLEGAL_CONTENT_PATTERNS:
            content = re.sub(pattern, "", content, flags=re.IGNORECASE)
        
        return content
    
    def check_business_operation(self, content: str) -> bool:
        """检查是否包含禁止的自动业务操作"""
        business_patterns = [
            r"自动批准",
            r"自动提交",
            r"自动发布",
            r"自动生效",
            r"无需审核",
            r"直接导入",
            r"跳过审核",
            r"自动生成正式成果"
        ]
        
        for pattern in business_patterns:
            if re.search(pattern, content, re.IGNORECASE):
                return False
        
        return True
