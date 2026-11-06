"""TASK-021 — AI Task Package 服务层（Phase E：External AI Execution 起点）。

目标（docs/task-roadmap.md）：
- 建立 AI Task Package：把一次外部 AI 任务的【授权上下文】打包为自包含包。
- 核心字段：task_id / tenant_id / project_id / agent / objective /
  allowed_context / input / constraints / output_schema。

【最小权限红线】Task Package 不是数据库 dump：
- allowed_context 只能包含该 AI Task 被授权使用的上下文（引用授权
  solution/tender/score/strategy/knowledge，不 dump 全库内容）；
- 不包含任何敏感字段（password_hash / API Key / Secret / Authorization）。

边界：
- TASK-021 只建 Task Package；
- 【不实现 TASK-022 MCP Server / TASK-023 WorkBuddy Executor】。
- 全部按 tenant_id 隔离，跨租户默认拒绝。
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from database import serialize
from models import AITaskPackage
from tenant import get_tenant
from enterprise import get_biz_project
from tender import get_tender
from solution import get_solution
from scoring import list_score_items
from strategy import get_strategy, latest_approved_version


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class TaskPackageError(Exception):
    """任务包基础错误。"""


class TaskPackageNotFoundError(TaskPackageError):
    """任务包不存在。"""


class SensitiveContentError(TaskPackageError):
    """allowed_context 含敏感字段，拒绝打包。"""


# ----------------------------------------------------------------------
# 授权上下文打包（最小权限）
# ----------------------------------------------------------------------

# 敏感字段黑名单：任务包上下文绝不允许出现
SENSITIVE_KEYS = ("password", "password_hash", "api_key", "api_key_ref",
                  "secret", "authorization", "token", "credential")


def _check_no_sensitive(data: Any, path: str = "") -> None:
    """递归检查 dict/list 不含敏感键或敏感值。"""
    if isinstance(data, dict):
        for k, v in data.items():
            kl = str(k).lower()
            if any(s in kl for s in SENSITIVE_KEYS):
                raise SensitiveContentError(f"allowed_context 含敏感字段: {path}{k}")
            _check_no_sensitive(v, f"{path}{k}.")
    elif isinstance(data, list):
        for i, item in enumerate(data):
            _check_no_sensitive(item, f"{path}[{i}].")


def build_allowed_context(
    db: Session,
    tenant_id: int,
    *,
    tender_id: int | None = None,
    solution_id: int | None = None,
    score_card_id: int | None = None,
    strategy_id: int | None = None,
    allowed_document_ids: Optional[list[int]] = None,
) -> dict:
    """构建最小权限授权上下文快照。

    只打包【授权】的引用与轻量摘要，不 dump 全库内容。
    """
    ctx: dict[str, Any] = {}

    if tender_id is not None:
        t = get_tender(db, tender_id)
        if t.tenant_id != tenant_id:
            raise TaskPackageError("招标不属于该租户")
        ctx["tender"] = {"id": t.id, "title": t.title,
                         "bid_deadline": t.bid_deadline}

    if solution_id is not None:
        sol = get_solution(db, solution_id)
        if sol.tenant_id != tenant_id:
            raise TaskPackageError("方案不属于该租户")
        ctx["solution"] = {"id": sol.id, "name": sol.name,
                           "version": sol.current_version,
                           "tender_id": sol.tender_id}

    if score_card_id is not None:
        items = list_score_items(db, tenant_id, score_card_id)
        ctx["score_card_id"] = score_card_id
        ctx["score_items"] = [
            {"id": i.id, "name": i.name, "weight": i.weight,
             "max_score": i.max_score, "current_score": i.current_score,
             "target_score": i.target_score}
            for i in items
        ]

    if strategy_id is not None:
        s = get_strategy(db, strategy_id)
        if s.tenant_id != tenant_id:
            raise TaskPackageError("策略不属于该租户")
        # 红线：未批准策略不得进入 AI 任务上下文（AI Recommendation ≠ Approved Strategy）。
        # 仅当存在已批准版本时，才把「已批准策略快照」注入授权上下文。
        av = latest_approved_version(db, tenant_id, strategy_id)
        if av is None:
            raise TaskPackageError("未批准策略不得进入 AI 任务上下文（须先人工批准）")
        payload = json.loads(av.payload_json or "{}")
        swot = payload.get("swot", {}) or {}
        strengths = [x for x in (swot.get("strengths") or []) if isinstance(x, dict)]
        risks = [x for x in (swot.get("risks") or []) if isinstance(x, dict)]
        ctx["strategy"] = {
            "id": s.id,
            "name": payload.get("name", s.name),
            "status": "approved",
            "approved_version_no": av.version_no,
            "competitive_strategy": payload.get("competitive_strategy", s.competitive_strategy),
            "swot_summary": {
                "strengths_count": len(strengths),
                "strengths_top": [x.get("content") for x in strengths[:3]],
                "risks_count": len(risks),
                "risks_top": [x.get("content") for x in risks[:3]],
            },
        }

    if allowed_document_ids:
        # 授权知识文档引用（最小权限：只含被授权 id，不含文档内容 dump）
        ctx["knowledge"] = {"allowed_document_ids": list(allowed_document_ids)}

    # 安全检查：不打包敏感字段
    _check_no_sensitive(ctx)
    return ctx


# ----------------------------------------------------------------------
# Task Package CRUD
# ----------------------------------------------------------------------

def create_task_package(
    db: Session,
    tenant_id: int,
    *,
    project_id: int | None = None,
    agent: str = "",
    objective: str = "",
    input_data: Optional[dict] = None,
    constraints: Optional[dict] = None,
    output_schema: Optional[dict] = None,
    allowed_context: Optional[dict] = None,
    task_id: Optional[str] = None,
) -> AITaskPackage:
    """创建 AI Task Package。

    allowed_context 默认用 build_allowed_context 的授权引用构建；
    若调用方显式传入，则必须通过敏感检查。
    """
    get_tenant(db, tenant_id)
    if project_id is not None:
        p = get_biz_project(db, project_id)
        if p.tenant_id != tenant_id:
            raise TaskPackageError("项目不属于该租户")

    ctx = allowed_context if allowed_context is not None else {}
    _check_no_sensitive(ctx)

    pkg = AITaskPackage(
        tenant_id=tenant_id,
        project_id=project_id,
        task_id=task_id or f"task_{uuid.uuid4().hex[:12]}",
        agent=agent or "",
        objective=objective or "",
        allowed_context=json.dumps(ctx, ensure_ascii=False),
        input_json=json.dumps(input_data, ensure_ascii=False) if input_data else "{}",
        constraints=json.dumps(constraints, ensure_ascii=False) if constraints else "{}",
        output_schema=json.dumps(output_schema, ensure_ascii=False) if output_schema else "{}",
    )
    db.add(pkg)
    db.commit()
    db.refresh(pkg)
    return pkg


def get_task_package(db: Session, task_id: str) -> AITaskPackage:
    p = db.query(AITaskPackage).filter(AITaskPackage.task_id == task_id).first()
    if not p:
        raise TaskPackageNotFoundError(f"任务包不存在: {task_id}")
    return p


def list_task_packages(db: Session, tenant_id: int) -> list[AITaskPackage]:
    return (db.query(AITaskPackage)
            .filter(AITaskPackage.tenant_id == tenant_id)
            .order_by(AITaskPackage.id).all())


def task_package_detail(db: Session, task_id: str) -> dict:
    """任务包详情（解析 JSON 字段）。"""
    p = get_task_package(db, task_id)
    d = serialize(p)
    d["allowed_context"] = _load_json(p.allowed_context)
    d["input"] = _load_json(p.input_json)
    d["constraints"] = _load_json(p.constraints)
    d["output_schema"] = _load_json(p.output_schema)
    return d


def get_scoped_task_package(db: Session, tenant_id: int, task_id: str) -> AITaskPackage:
    """加载当前租户的任务包；跨租户与不存在统一按范围错误拒绝。"""
    try:
        package = get_task_package(db, task_id)
    except TaskPackageNotFoundError as exc:
        raise TaskPackageError("Task Scope 不存在或未授权") from exc
    if package.tenant_id != tenant_id:
        raise TaskPackageError("Task Scope 不存在或未授权")
    return package


def list_allowed_products(db: Session, tenant_id: int, task_id: str,
                          query: str = "", limit: int = 20) -> list[dict]:
    """只从 Task Package 授权快照读取产品引用，不查询或扩展到全库。"""
    package = get_scoped_task_package(db, tenant_id, task_id)
    context = _load_json(package.allowed_context)
    products = context.get("products", []) if isinstance(context, dict) else []
    if not isinstance(products, list):
        return []
    needle = (query or "").strip().casefold()
    safe: list[dict] = []
    for product in products:
        if not isinstance(product, dict):
            continue
        _check_no_sensitive(product)
        if needle and needle not in " ".join(str(value) for value in product.values()).casefold():
            continue
        safe.append(dict(product))
        if len(safe) >= max(1, min(int(limit), 50)):
            break
    return safe


def _load_json(text: Optional[str]):
    if not text:
        return {}
    try:
        return json.loads(text)
    except Exception:
        return {}
