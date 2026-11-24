"""TP-01 — module_rewrite 的业务 Handler（写入 scheme_modules.content）。

目标由**服务端**在生成时盖章（``_target``），客户端无法指定。
"""
from __future__ import annotations

from typing import Any, Dict

from ai.apply_service import ApplyError, register_handler


@register_handler("module_rewrite")
def apply_module_rewrite(db, review, payload: Dict[str, Any], context) -> Dict[str, Any]:
    from datetime import datetime, timezone
    from models import SchemeModule

    target = payload.get("_target") if isinstance(payload, dict) else None
    if not isinstance(target, dict):
        raise ApplyError("APPLY_NOT_SUPPORTED",
                         "Review has no server-issued target envelope", 409)
    if target.get("type") != "scheme_module":
        raise ApplyError("UNSUPPORTED_TARGET_TYPE",
                         f"Unsupported target type: {target.get('type')!r}", 409)

    module_id = target.get("id")
    project_id = target.get("project_id")
    expected_version = target.get("version")
    if not isinstance(module_id, int) or not isinstance(project_id, int):
        raise ApplyError("INVALID_TARGET", "Target envelope is malformed", 409)

    row = (db.query(SchemeModule)
           .filter(SchemeModule.id == module_id)
           .with_for_update()
           .first())
    if row is None:
        raise ApplyError("TARGET_NOT_FOUND", f"SchemeModule {module_id} not found", 409)
    if int(row.tenant_id) != int(context.tenant_id):
        raise ApplyError("TENANT_MISMATCH", "Target belongs to another tenant", 403)
    if int(row.project_id or 0) != int(project_id):
        raise ApplyError("PROJECT_MISMATCH", "Target does not belong to the project", 409)

    current_version = int(row.version or 0)
    if expected_version is not None and int(expected_version) != current_version:
        raise ApplyError(
            "VERSION_CONFLICT",
            f"Chapter version changed: expected {expected_version}, actual {current_version}",
            409,
        )

    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    content = str(result.get("content") or "").strip()
    if not content:
        raise ApplyError("EMPTY_CONTENT", "Generated content is empty", 409)

    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    row.content = content
    row.version = current_version + 1
    row.updated_at = now
    row.applied_at = now
    row.progress = 100
    return {"module_id": row.id, "version": row.version, "content_length": len(content)}
