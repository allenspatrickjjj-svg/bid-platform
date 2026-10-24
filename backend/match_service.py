"""Phase 39.3 — 指标自动比对接线（product_match）。

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
  "requirement↔spec 自动比对（product_match 真实调用）"；
  Acceptance："指标自动比对出符合/偏离建议"。

口径与红线：
- **确定性求值复用 Phase 35**：``selection_service.evaluate_match`` 是唯一算术/比较权威
  （本模块不复制第二份比较逻辑，避免口径漂移）。
- **显式关联，不猜**：需求 ↔ 候选参数只通过
  ``canonical_product_specs.requirement_id == selection_requirements.tender_requirement_id``
  这一显式链建立；未建立关联的规格一律忽略（NO guessed mapping）。
- **advisory 不落正式结论**：``evaluate_version`` 返回建议（含 deviation 文本与
  建议动作），**不写** ``product_requirement_matches``；正式匹配仍须走 Phase 35
  ``upsert_match`` + Human Match Review。
- **AI 归因诚实**：``ai_assist`` 走能力路由 ``product_match``（平台→legacy→降级模板），
  返回 ``engine``（llm/simulated）与 ``note``；AI 文本仅供参考，不改任何状态。
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

import selection_service as sel
from models import (
    CanonicalProductSpec,
    ProductSelectionVersion,
    SelectionCandidate,
    SelectionRequirement,
)


class MatchError(Exception):
    """匹配接线基础错误。"""


class MatchValidationError(MatchError):
    """输入校验失败（→ 400）。"""


class MatchNotFoundError(MatchError):
    """资源不存在（→ 404）。"""


class MatchTenancyError(MatchError):
    """跨租户访问（→ 404，不泄露存在性）。"""


# 建议动作（确定性、可审计；不含 AI 主观内容）
_ACTION_COMPLIANT = "参数满足要求，可直接作为合规证据（仍须人工复核确认）"
_ACTION_MISSING = "缺少可比对我方参数：请在候选产品规格中补充该指标实测值/参数"
_ACTION_INCOMPARABLE = "单位或格式不可比：请统一单位/格式后重新比对"
_ACTION_BELOW = "实际参数未达要求：建议更换候选产品或标注为偏离并说明理由"


def _suggestion(status: str, deviation: Optional[str]) -> str:
    if status == "COMPLIANT":
        return _ACTION_COMPLIANT
    if deviation and "缺失" in deviation:
        return _ACTION_MISSING
    if deviation and ("归一化" in deviation or "非法" in deviation or "operator" in deviation):
        return _ACTION_INCOMPARABLE
    return _ACTION_BELOW


def get_version(db: Session, tenant_id: int,
                version_id: int) -> ProductSelectionVersion:
    try:
        return sel.get_version(db, tenant_id, version_id)
    except sel.SelectionError as exc:      # 复用 Phase 35 的 tenant 守卫语义
        raise MatchTenancyError(str(exc)) from exc


def resolve_version_for_tender(db: Session, tenant_id: int,
                               tender_id: int) -> int:
    """按招标定位「当前选型版本」（版本号最大者）；不存在 → 404。

    供寻源/时间控制台等「只知招标、不知版本 id」的场景使用（不猜版本：
    仅取该招标唯一选型工作区的最新版本；无工作区或无版本则明确 404）。
    """
    from selection_service import get_selection_by_tender, list_versions
    selection = get_selection_by_tender(db, tenant_id, tender_id)
    if selection is None:
        raise MatchNotFoundError("该招标尚未建立选型工作区")
    versions = list_versions(db, tenant_id, selection.id)
    if not versions:
        raise MatchNotFoundError("选型工作区尚无版本")
    return max(versions, key=lambda v: v.version_no).id


def _spec_index(db: Session, tenant_id: int,
                product_ids: list[int]) -> dict[tuple[int, int],
                                                CanonicalProductSpec]:
    """按 (product_id, requirement_id) 建索引：只认显式关联。"""
    if not product_ids:
        return {}
    rows = (db.query(CanonicalProductSpec)
            .filter(CanonicalProductSpec.tenant_id == tenant_id,
                    CanonicalProductSpec.product_id.in_(product_ids),
                    CanonicalProductSpec.requirement_id.isnot(None))
            .all())
    return {(r.product_id, r.requirement_id): r for r in rows}


def evaluate_version(db: Session, tenant_id: int, version_id: int) -> dict:
    """对某选型版本做 requirement↔spec 自动比对（只读 advisory）。"""
    version = get_version(db, tenant_id, version_id)

    requirements = (db.query(SelectionRequirement)
                    .filter(SelectionRequirement.tenant_id == tenant_id,
                            SelectionRequirement.selection_version_id == version.id)
                    .order_by(SelectionRequirement.id).all())
    candidates = (db.query(SelectionCandidate)
                  .filter(SelectionCandidate.tenant_id == tenant_id,
                          SelectionCandidate.selection_version_id == version.id)
                  .order_by(SelectionCandidate.id).all())

    spec_index = _spec_index(db, tenant_id,
                             [c.canonical_product_id for c in candidates])

    items: list[dict] = []
    counts = {"COMPLIANT": 0, "UNKNOWN": 0}
    for cand in candidates:
        for req in requirements:
            spec = None
            if req.tender_requirement_id is not None:
                spec = spec_index.get((cand.canonical_product_id,
                                       req.tender_requirement_id))
            if spec is None:
                status, deviation = "UNKNOWN", "未建立 requirement↔spec 显式关联"
            else:
                status, deviation = sel.evaluate_match(
                    required_value=req.required_value
                    if req.required_value is not None
                    else spec.requirement_value,
                    actual_value=spec.our_value,
                    unit=req.unit,
                    operator=req.operator,
                )
            counts[status] = counts.get(status, 0) + 1
            items.append({
                "candidate_id": cand.id,
                "candidate_name": cand.product_name,
                "canonical_product_id": cand.canonical_product_id,
                "requirement_id": req.id,
                "requirement": req.normalized_requirement,
                "required_value": req.required_value,
                "unit": req.unit,
                "operator": req.operator,
                "enforcement": req.enforcement,
                "spec_id": spec.id if spec else None,
                "actual_value": spec.our_value if spec else None,
                "compliance_status": status,
                "deviation": deviation,
                "suggestion": _suggestion(status, deviation),
                "linked": spec is not None,
            })

    return {
        "selection_version_id": version.id,
        "status": version.status,
        "requirements": len(requirements),
        "candidates": len(candidates),
        "pairs": len(items),
        "counts": counts,
        "items": items,
        "advisory_only": True,
        "note": ("本结果为确定性比对建议（复用 Phase 35 evaluate_match），"
                 "不写入正式匹配结论；正式结论须经 upsert_match + 人工复核确认。"),
    }


# ----------------------------------------------------------------------
# AI advisory（能力 product_match）
# ----------------------------------------------------------------------

_AI_SYSTEM = (
    "你是投标选型比对助手。基于『招标要求』与『我方产品参数』判断是否符合，"
    "并给出可执行的改进建议（更换型号、补充证明、或标注偏离及理由）。"
    "不要编造参数；参数缺失时必须明确指出。仅返回 JSON："
    "{\"verdict\": \"COMPLIANT|DEVIATION|UNKNOWN\", \"reason\": \"...\", "
    "\"actions\": [\"...\"]}"
)


def _fallback_ai(status: str, requirement: str, actual: Optional[str]) -> dict:
    if status == "COMPLIANT":
        verdict = "COMPLIANT"
        reason = "按确定性比对，实际参数满足要求。"
    elif actual is None or not str(actual).strip():
        verdict = "UNKNOWN"
        reason = "缺少我方参数，无法判断是否符合。"
    else:
        verdict = "DEVIATION"
        reason = "按确定性比对，实际参数未达要求。"
    return {
        "verdict": verdict,
        "reason": reason,
        "actions": [
            "补齐该指标的原厂彩页/检测报告作为证据",
            "若无法满足，评估更换候选产品或标注偏离并说明补救措施",
        ],
        "requirement": requirement,
        "actual_value": actual,
    }


def ai_assist(db: Session, tenant_id: int, *, version_id: int,
              requirement_id: int, candidate_id: int) -> dict:
    """单对 (requirement, candidate) 的 AI 建议（advisory，不落库）。"""
    version = get_version(db, tenant_id, version_id)

    req = (db.query(SelectionRequirement)
           .filter(SelectionRequirement.tenant_id == tenant_id,
                   SelectionRequirement.id == requirement_id,
                   SelectionRequirement.selection_version_id == version.id)
           .first())
    if req is None:
        raise MatchNotFoundError("选型需求不存在或不属于该版本")
    cand = (db.query(SelectionCandidate)
            .filter(SelectionCandidate.tenant_id == tenant_id,
                    SelectionCandidate.id == candidate_id,
                    SelectionCandidate.selection_version_id == version.id)
            .first())
    if cand is None:
        raise MatchNotFoundError("候选产品不存在或不属于该版本")

    spec = None
    if req.tender_requirement_id is not None:
        spec = (db.query(CanonicalProductSpec)
                .filter(CanonicalProductSpec.tenant_id == tenant_id,
                        CanonicalProductSpec.product_id == cand.canonical_product_id,
                        CanonicalProductSpec.requirement_id == req.tender_requirement_id)
                .first())

    status, deviation = sel.evaluate_match(
        required_value=req.required_value
        if req.required_value is not None else (spec.requirement_value if spec else None),
        actual_value=spec.our_value if spec else None,
        unit=req.unit,
        operator=req.operator,
    )

    engine = "simulated"
    note = "未配置可用大模型，返回规则化建议（须人工复核）。"
    data = None
    try:
        from ai.service import get_service
        from llm import chat_json

        prompt = (
            f"招标要求：{req.normalized_requirement or req.required_value or '（未填写）'}\n"
            f"要求值：{req.required_value} {req.unit or ''}（operator={req.operator}）\n"
            f"候选产品：{cand.product_name} / {cand.brand or ''} {cand.model or ''}\n"
            f"我方参数：{spec.our_value if spec else '（未关联）'}\n"
            f"确定性比对：{status}｜{deviation or '无偏差'}\n"
            "请按系统要求输出 JSON。"
        )
        raw = get_service().generate_with_fallback(
            "product_match",
            system_prompt=_AI_SYSTEM,
            user_prompt=prompt,
            max_tokens=900,
            legacy_chat_json=chat_json,
        )
        if isinstance(raw, dict) and (raw.get("verdict") or raw.get("reason")):
            data = {
                "verdict": str(raw.get("verdict") or status),
                "reason": str(raw.get("reason") or ""),
                "actions": [str(x) for x in (raw.get("actions") or [])],
                "requirement": req.normalized_requirement or req.required_value,
                "actual_value": spec.our_value if spec else None,
            }
            engine = "llm"
            note = "由真实大模型给出建议（advisory，不改正式匹配结论）。"
        else:
            note = "大模型返回结构不符，已回退规则化建议。"
    except Exception as exc:  # noqa: BLE001
        note = f"大模型调用失败，已回退规则化建议：{type(exc).__name__}"

    if data is None:
        data = _fallback_ai(status, req.normalized_requirement or
                            (req.required_value or ""), spec.our_value if spec else None)

    return {
        "selection_version_id": version.id,
        "requirement_id": req.id,
        "candidate_id": cand.id,
        "deterministic_status": status,
        "deterministic_deviation": deviation,
        "engine": engine,
        "note": note,
        "suggestion": data,
        "advisory_only": True,
    }
