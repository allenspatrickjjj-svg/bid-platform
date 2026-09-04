"""Context Runtime（TASK-010）：Context Package 的组装 / 校验 / 合并。

职责：
- 基于多个「子上下文片段」组装统一的 Context Package。
- 校验必填上下文域（如某个 Agent 能力要求 tenant + project）。
- 序列化输出（供 Agent 执行 / 外部执行 / 审计）。

边界（docs/task-roadmap.md）：
- 本 TASK 只建立 Context Package 容器与组装能力；
- 不实现 RAG 检索（TASK-011）——Knowledge Context 仅承载引用占位；
- 不实现业务域数据模型 / 数据访问（TASK-013+）；
- 不访问 DB、不做权限判定（配合 Tenant Scope / Task Scope 由上层保证）。
"""
from __future__ import annotations

from .entities import ContextPackage


class ContextRuntimeError(Exception):
    """Context 组装/校验失败。"""


class ContextMissingError(ContextRuntimeError):
    """缺少必填上下文域。"""


class ContextRuntime:
    """Context Package 组装运行时（stateless）。"""

    # 可用的上下文域
    KEYS = ("tenant", "project", "tender", "score", "strategy", "product", "knowledge")

    def build(
        self,
        parts: dict,
        *,
        package_id: str | None = None,
        require: tuple[str, ...] = (),
    ) -> ContextPackage:
        """从子上下文片段 dict 组装 Context Package。

        parts: {key: Context 子上下文对象}，key ∈ KEYS。
        require: 必须存在的 key 列表，缺失抛 ContextMissingError。
        """
        pkg = ContextPackage(package_id=package_id)
        for key, ctx in (parts or {}).items():
            if key not in self.KEYS:
                raise ContextRuntimeError(f"未知上下文域: {key}")
            if ctx is not None:
                pkg.set(key, ctx)
        for r in require:
            if pkg.get(r) is None:
                raise ContextMissingError(f"缺少必填上下文域: {r}")
        return pkg

    def merge(self, *packages: ContextPackage) -> ContextPackage:
        """合并多个 Context Package（后置覆盖），返回新包。"""
        if not packages:
            return ContextPackage()
        base = packages[0]
        merged = ContextPackage(
            tenant=base.tenant, project=base.project, tender=base.tender,
            score=base.score, strategy=base.strategy, product=base.product,
            knowledge=base.knowledge, package_id=base.package_id,
        )
        for other in packages[1:]:
            merged.merge(other)
        return merged

    def to_dict(self, pkg: ContextPackage) -> dict:
        return pkg.to_dict()
