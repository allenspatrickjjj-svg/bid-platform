"""APPLY-01C — strategy_suggest 的业务 Handler（写入 score_items.strategy）。"""
from __future__ import annotations

from typing import Any, Dict

from ai.apply_service import ApplyError, register_handler


@register_handler("strategy_suggest")
def apply_strategy(db, review, payload: Dict[str, Any], context) -> Dict[str, Any]:
    """把已审批的策略写入目标 ScoreItem。

    payload 是服务端在生成时盖章的信封：
        {"_target": {"type","id","project_id","version"}, "result": {...}}
    """
    from models import ScoreItem

    target = payload.get("_target") if isinstance(payload, dict) else None
    if not isinstance(target, dict):
        raise ApplyError("APPLY_NOT_SUPPORTED",
                         "Review has no server-issued target envelope", 409)
    if target.get("type") != "score_item":
        raise ApplyError("UNSUPPORTED_TARGET_TYPE",
                         f"Unsupported target type: {target.get('type')!r}", 409)

    item_id = target.get("id")
    project_id = target.get("project_id")
    target_version = target.get("version")
    if not isinstance(item_id, int) or not isinstance(project_id, int):
        raise ApplyError("INVALID_TARGET", "Target envelope is malformed", 409)

    row = (
        db.query(ScoreItem)
        .filter(ScoreItem.id == item_id)
        .with_for_update()
        .first()
    )
    if row is None:
        raise ApplyError("TARGET_NOT_FOUND", f"ScoreItem {item_id} not found", 409)
    if int(row.tenant_id) != int(context.tenant_id):
        raise ApplyError("TARGET_TENANT_MISMATCH", "Target belongs to another tenant", 403)
    if int(row.project_id or 0) != project_id:
        raise ApplyError("TARGET_PROJECT_MISMATCH", "Target project does not match", 409)
    if int(row.version or 0) != int(target_version or 0):
        raise ApplyError(
            "VERSION_CONFLICT",
            f"ScoreItem version moved: expected {target_version}, current {row.version}",
            409,
        )

    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    strategy = str(result.get("strategy") or "").strip()
    if not strategy:
        raise ApplyError("INVALID_CONTENT", "Strategy content is empty", 409)

    row.strategy = strategy
    row.version = int(row.version or 0) + 1
    db.flush()
    return {
        "target": {"type": "score_item", "id": row.id, "project_id": row.project_id},
        "field": "strategy",
        "version": row.version,
    }
