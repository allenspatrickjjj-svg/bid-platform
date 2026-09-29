"""Dependency-injection source ports for the Commander application foundation.

These are abstract contracts only. The application foundation operates through
supplied authoritative snapshots and never reaches into ORM, HTTP, provider
SDKs, the WorkBuddy client, or MCP transport itself.

006C-R is responsible for wiring concrete implementations of
:class:`SourceProvider` to the current server-side authorities. Until then, any
dimension without a provider resolves to DEGRADED(source-not-wired) at the
application boundary — never to a fabricated success.
"""

from __future__ import annotations

from typing import Dict, Optional, Protocol, runtime_checkable

from commander.contracts import AccessContext, SourceSnapshot


@runtime_checkable
class SourceProvider(Protocol):
    """Supplies an authoritative snapshot for one Situation dimension.

    Concrete implementations are provided by the server (006C-R) and bound to
    actual domain services. The application layer only consumes the resulting
    :class:`SourceSnapshot`; it does not own the data or its retrieval.
    """

    dimension: str

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:  # pragma: no cover - interface
        ...


def collect_providers(*providers) -> Dict[str, SourceProvider]:
    """Build a dimension -> provider map from provider instances.

    Raises ``ValueError`` if two providers target the same dimension, since the
    application boundary must remain deterministic (no ambiguous authority).
    """
    mapping: Dict[str, SourceProvider] = {}
    for provider in providers:
        if not hasattr(provider, "dimension") or not hasattr(provider, "provide"):
            raise TypeError("each provider must implement the SourceProvider protocol")
        dim = provider.dimension
        if dim in mapping:
            raise ValueError(f"duplicate source provider for dimension: {dim}")
        mapping[dim] = provider
    return mapping
