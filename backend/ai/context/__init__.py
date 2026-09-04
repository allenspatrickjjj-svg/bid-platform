"""Context 层（TASK-010）：统一 Context Package 容器与 Context Runtime。

建立跨业务域的标准化上下文容器（Tenant/Project/Tender/Score/Strategy/
Product/Knowledge），供 Agent 执行与外部执行使用。本阶段仅结构与组装，
不实现 RAG 检索（TASK-011）与业务域数据模型（TASK-013+）。

用法：
    from ai.context import (
        ContextPackage, TenantContext, ProjectContext, ScoreContext,
        KnowledgeContext, ContextRuntime,
        ContextRuntimeError, ContextMissingError,
    )
"""
from .entities import (
    ContextPackage,
    KnowledgeContext,
    ProductContext,
    ProjectContext,
    ScoreContext,
    StrategyContext,
    TenderContext,
    TenantContext,
)
from .runtime import (
    ContextMissingError,
    ContextRuntime,
    ContextRuntimeError,
)

__all__ = [
    "ContextPackage",
    "TenantContext",
    "ProjectContext",
    "TenderContext",
    "ScoreContext",
    "StrategyContext",
    "ProductContext",
    "KnowledgeContext",
    "ContextRuntime",
    "ContextRuntimeError",
    "ContextMissingError",
]
