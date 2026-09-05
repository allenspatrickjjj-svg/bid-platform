"""Context Package 实体（TASK-010）：统一上下文容器与各子上下文结构。

设计（docs/task-roadmap.md TASK-010）：
- 建立统一 `Context Package`，把跨业务域的上下文（Tenant / Project / Tender /
  Score / Strategy / Product / Knowledge）组织为结构化容器。
- 本阶段只定义结构与组装能力，不实现 RAG 检索（TASK-011）、不实现业务域
  数据模型（TASK-013+）；Knowledge Context 仅作「知识库引用占位」。
- Context Package 是【只读、可序列化】的快照，供 Agent 执行 / 外部执行使用；
  它不持有 DB 连接，不直接访问数据源。

安全约定：
- Context Package 只应包含【该任务被授权使用的上下文】（配合 Task Scope）；
- 字段一律为普通数据类型（str / int / list / dict），可安全 JSON 序列化；
- 不放入 secret / password / 完整敏感 payload。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Optional


# ----------------------------------------------------------------------
# 各子上下文结构（均为普通数据类型，可 JSON 序列化）
# ----------------------------------------------------------------------

@dataclass
class TenantContext:
    tenant_id: Optional[int] = None
    tenant_code: str = ""
    tenant_name: str = ""

    def to_dict(self) -> dict:
        return {"tenant_id": self.tenant_id, "tenant_code": self.tenant_code,
                "tenant_name": self.tenant_name}


@dataclass
class ProjectContext:
    project_id: Optional[int] = None
    project_code: str = ""
    name: str = ""
    stage: str = ""
    status: str = ""
    owner: str = ""
    description: str = ""

    def to_dict(self) -> dict:
        return {"project_id": self.project_id, "project_code": self.project_code,
                "name": self.name, "stage": self.stage, "status": self.status,
                "owner": self.owner, "description": self.description}


@dataclass
class TenderContext:
    tender_id: Optional[int] = None
    tenderer: str = ""
    agency: str = ""
    budget: Optional[float] = None
    deadline: str = ""
    scale: str = ""

    def to_dict(self) -> dict:
        return {"tender_id": self.tender_id, "tenderer": self.tenderer,
                "agency": self.agency, "budget": self.budget,
                "deadline": self.deadline, "scale": self.scale}


@dataclass
class ScoreContext:
    score_card_id: Optional[int] = None
    items: list[dict] = field(default_factory=list)   # [{"name","max","target","current","category"}]
    estimated_score: Optional[float] = None

    def to_dict(self) -> dict:
        return {"score_card_id": self.score_card_id, "items": self.items,
                "estimated_score": self.estimated_score}


@dataclass
class StrategyContext:
    strategy_id: Optional[int] = None
    summary: str = ""
    opportunities: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"strategy_id": self.strategy_id, "summary": self.summary,
                "opportunities": self.opportunities, "risks": self.risks}


@dataclass
class ProductContext:
    products: list[dict] = field(default_factory=list)  # [{"name","category","brand","model","quantity","bid_price"}]

    def to_dict(self) -> dict:
        return {"products": self.products}


@dataclass
class KnowledgeContext:
    """知识库上下文：承载【被授权】的知识引用与已授权的检索片段。

    - allowed_document_ids：当前任务被授权的文档 id 列表（Task Scope 控制，
      默认空 = 最小权限 / 无授权）。
    - document_ids：实际进入上下文的文档 id（检索命中的授权文档）。
    - chunks：已授权的检索片段列表（由 TASK-011 RAG 产出，已在授权范围内过滤）。
    - 本阶段不实现 RAG 检索本身（TASK-011 提供）；此处仅作结构化承载。
    """
    knowledge_base_ids: list[int] = field(default_factory=list)
    document_ids: list[int] = field(default_factory=list)
    # 授权范围：当前上下文可访问的知识文档 id（Task Scope 控制，默认空=最小权限）
    allowed_document_ids: list[int] = field(default_factory=list)
    # 已授权的检索片段（由 TASK-011 在 Permission Filter 之后写入）
    chunks: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"knowledge_base_ids": self.knowledge_base_ids,
                "document_ids": self.document_ids,
                "allowed_document_ids": self.allowed_document_ids,
                "chunks": self.chunks}


# ----------------------------------------------------------------------
# Context Package：统一容器
# ----------------------------------------------------------------------

class ContextPackage:
    """统一上下文容器。

    把一个 AI 任务所需的全部被授权上下文组织为一个只读快照。
    用法：
        pkg = ContextPackage(tenant=..., project=...)
        pkg.set("score", ScoreContext(...))
        pkg.tenant  # 访问子上下文
        pkg.to_dict()  # 序列化（供外部执行 / 日志审计）
        pkg.merge(other)  # 合并（后置覆盖）
    """

    def __init__(
        self,
        tenant: Optional[TenantContext] = None,
        project: Optional[ProjectContext] = None,
        tender: Optional[TenderContext] = None,
        score: Optional[ScoreContext] = None,
        strategy: Optional[StrategyContext] = None,
        product: Optional[ProductContext] = None,
        knowledge: Optional[KnowledgeContext] = None,
        *,
        package_id: Optional[str] = None,
    ) -> None:
        self.package_id = package_id or str(uuid.uuid4())
        self._tenant = tenant
        self._project = project
        self._tender = tender
        self._score = score
        self._strategy = strategy
        self._product = product
        self._knowledge = knowledge

    # ---------- 访问器 ----------

    @property
    def tenant(self) -> Optional[TenantContext]:
        return self._tenant

    @property
    def project(self) -> Optional[ProjectContext]:
        return self._project

    @property
    def tender(self) -> Optional[TenderContext]:
        return self._tender

    @property
    def score(self) -> Optional[ScoreContext]:
        return self._score

    @property
    def strategy(self) -> Optional[StrategyContext]:
        return self._strategy

    @property
    def product(self) -> Optional[ProductContext]:
        return self._product

    @property
    def knowledge(self) -> Optional[KnowledgeContext]:
        return self._knowledge

    # ---------- 设置 / 合并 ----------

    def set(self, key: str, ctx: Any) -> None:
        """按 key 设置子上下文（key: tenant/project/tender/score/strategy/product/knowledge）。"""
        attr = f"_{key}"
        if not hasattr(self, attr):
            raise KeyError(f"未知上下文域: {key}")
        setattr(self, attr, ctx)

    def get(self, key: str) -> Any:
        attr = f"_{key}"
        if not hasattr(self, attr):
            raise KeyError(f"未知上下文域: {key}")
        return getattr(self, attr)

    def merge(self, other: "ContextPackage") -> "ContextPackage":
        """把 other 中非空子上下文合并进 self（后置覆盖）。返回 self。"""
        for key in ("tenant", "project", "tender", "score",
                    "strategy", "product", "knowledge"):
            theirs = other.get(key)
            if theirs is not None:
                self.set(key, theirs)
        return self

    # ---------- 序列化 ----------

    def to_dict(self) -> dict:
        return {
            "package_id": self.package_id,
            "tenant": self._tenant.to_dict() if self._tenant else None,
            "project": self._project.to_dict() if self._project else None,
            "tender": self._tender.to_dict() if self._tender else None,
            "score": self._score.to_dict() if self._score else None,
            "strategy": self._strategy.to_dict() if self._strategy else None,
            "product": self._product.to_dict() if self._product else None,
            "knowledge": self._knowledge.to_dict() if self._knowledge else None,
        }

    def present_keys(self) -> list[str]:
        return [k for k in ("tenant", "project", "tender", "score",
                            "strategy", "product", "knowledge")
                if self.get(k) is not None]
