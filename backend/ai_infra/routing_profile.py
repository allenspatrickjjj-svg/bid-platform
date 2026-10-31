"""WAVE2 AI Gateway — Routing Profile（C-5.5 / D-13 scope ①）。

按 task_type 声明的**确定性有序候选链**（primary + fallback 序列）：

- 数据形态镜像 ``packages/config/routing.json`` 的 capability 级
  ``primary`` / ``fallback[]`` 链（该文件自述为 TASK-002+ 目标形态），
  但键取 **ai_infra 命名空间的 task_type**（bid_analysis 等）——
  跨命名空间映射（routing.json 的 capability 键 ↔ ai_infra 的
  task_type 键）**必须显式构造**，禁按名猜 / 静默映射（D-13 scope ①）；
- 本类只做**结构校验与持有**：空键 / 空链 / 非二元组候选 / 链内重复
  均构造期 fail-closed（RoutingProfileError）；
- 与注册表的一致性（已注册 / enabled / 能力匹配）**不在本层校验**——
  配置层与运行期分离：同一 profile 可配不同 registry，候选的有效性
  由 ``ModelRouter.candidates()`` 决策时逐候选剔除（D-13 scope ①
  决策树）；
- 未声明链的 task_type 由 ModelRouter 回退静态表（向后兼容）。
"""
from __future__ import annotations

from types import MappingProxyType
from typing import Dict, Mapping, Optional, Tuple


class RoutingProfileError(ValueError):
    """Routing Profile 结构校验失败。fail-closed。"""

    error_code = "routing_profile_error"


Candidate = Tuple[str, str]


class RoutingProfile:
    """task_type → 有序候选链（primary 在前，fallback 依序殿后）。

    构造即校验（fail-closed）::

        profile = RoutingProfile({
            "bid_analysis": (("starsea", "deepseek-v4-pro"),
                             ("mock", "mock-analysis")),
        })

    ``chains`` 只读暴露（MappingProxyType）；``chain_for`` 返回原始链
    （未声明的 task_type 返回 None，由调用方回退静态表）。
    """

    def __init__(
        self,
        chains: Optional[Mapping[str, Tuple[Candidate, ...]]] = None,
    ) -> None:
        validated: Dict[str, Tuple[Candidate, ...]] = {}
        for task_type, chain in (chains or {}).items():
            if not task_type or not task_type.strip():
                raise RoutingProfileError(
                    f"invalid task_type key {task_type!r} in routing profile"
                )
            if not chain:
                raise RoutingProfileError(
                    f"empty candidate chain for task_type {task_type!r}"
                )
            seen: set = set()
            normalized = []
            for candidate in chain:
                if (
                    not isinstance(candidate, tuple)
                    or len(candidate) != 2
                    or not all(isinstance(part, str) and part for part in candidate)
                ):
                    raise RoutingProfileError(
                        f"invalid candidate {candidate!r} in chain for "
                        f"task_type {task_type!r}; expected (provider_id, model_id)"
                    )
                if candidate in seen:
                    raise RoutingProfileError(
                        f"duplicate candidate {candidate!r} in chain for "
                        f"task_type {task_type!r}"
                    )
                seen.add(candidate)
                normalized.append(candidate)
            validated[task_type] = tuple(normalized)
        self._chains: Mapping[str, Tuple[Candidate, ...]] = MappingProxyType(validated)

    @property
    def chains(self) -> Mapping[str, Tuple[Candidate, ...]]:
        """全部候选链（只读视图）。"""
        return self._chains

    def chain_for(self, task_type: str) -> Optional[Tuple[Candidate, ...]]:
        """task_type 的候选链；未声明返回 None（调用方回退静态表）。"""
        if not task_type:
            return None
        return self._chains.get(task_type)

    def supported_task_types(self) -> Tuple[str, ...]:
        """声明了链的 task_type（排序，确定性）。"""
        return tuple(sorted(self._chains))

    def __len__(self) -> int:
        return len(self._chains)
