"""Phase 40 — 结果统计单一口径（Result Metrics）。

背景（spec §Phase 40）：系统内并存两套结果载体——legacy ``BidResult``（V0.1 单体域，
中文取值「中标/未中标」）与 canonical ``SubmissionEvidence``（V1.1 域，取值
``won/lost``）。两者各自被统计会造成「同一租户两个中标率」。

**单一口径定义（唯一实现，任何统计都必须走本模块）**：

1. **canonical 优先**：租户存在 canonical ``SubmissionEvidence(result)`` 时，
   统计**只**基于 canonical；未建立显式桥的 legacy ``BidResult`` **不并入**
   （NO ID-equality guessing），仅以 ``unmapped_legacy_count`` 披露规模。
2. **legacy 兼容兜底**：租户**完全没有** canonical 结果、且存在 legacy 结果时，
   统计 legacy 并在 ``source=legacy_compat`` 显式标注（demo/历史租户可读）。
3. **显式桥投影**：legacy 结果若存在 ``bid_result → submission_evidence`` 显式桥，
   由 ``canonical_view.result_view`` 归入 canonical 行，不重复计数。
4. 取值归一化：``won/中标`` → won；``lost/未中标`` → lost；其余 → other（不猜）。

``source`` 三态：``canonical`` / ``legacy_compat`` / ``empty``，用于前端与审计
判断当前口径，杜绝「看起来一样的两个数字来自不同来源」。
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from canonical_view import result_view
from models import BidResult

WON_VALUES = {"won", "中标"}
LOST_VALUES = {"lost", "未中标"}


def normalize_result(value: Optional[str]) -> str:
    """统一结果取值；未知值 → ``other``（不猜测为中标/未中标）。"""
    text = (value or "").strip().lower()
    if text in WON_VALUES:
        return "won"
    if text in LOST_VALUES:
        return "lost"
    return "other"


def _empty() -> dict:
    return {
        "source": "empty",
        "canonical_count": 0,
        "mapped_legacy_count": 0,
        "unmapped_legacy_count": 0,
        "won": 0,
        "lost": 0,
        "other": 0,
        "win_rate": 0.0,
        "won_amount": 0.0,
        "lost_reasons": [],
        "top_units": [],
    }


def compute(db: Session, tenant_id: int) -> dict:
    """租户结果指标（单一口径；见模块 docstring）。

    返回字段：
      source                canonical / legacy_compat / empty
      canonical_count       canonical SubmissionEvidence 结果条数
      mapped_legacy_count   经显式桥投影进 canonical 的 legacy 行数
      unmapped_legacy_count 未建桥、**未计入**指标的 legacy 行数（披露用）
      won / lost / other    归一化后的条数
      win_rate              中标率（%），分母 = won + lost
      won_amount            中标金额合计（canonical 优先取 award/bid 金额）
      lost_reasons / top_units  派生明细（口径与上面一致）
    """
    canonical_rows = result_view(db, tenant_id)
    mapped_ids = {p.get("bid_result_id")
                  for row in canonical_rows
                  for p in (row.get("projected_results") or [])}

    legacy_rows = (db.query(BidResult)
                   .filter(BidResult.tenant_id == tenant_id).all())
    unmapped_legacy = [r for r in legacy_rows if r.id not in mapped_ids]

    if canonical_rows:
        source = "canonical"
        won = lost = other = 0
        won_amount = 0.0
        top_units: dict[str, float] = {}
        lost_reasons = []
        for row in canonical_rows:
            bucket = normalize_result(row.get("result"))
            if bucket == "won":
                won += 1
                amount = row.get("award_amount")
                if amount is None:
                    amount = row.get("bid_amount") or 0
                won_amount += float(amount or 0)
                unit = row.get("procuring_unit") or "未填写采购单位"
                top_units[unit] = top_units.get(unit, 0) + float(amount or 0)
                lost_reasons.append({"name": f"项目#{row.get('project_id')}",
                                     "reason": row.get("reference") or "—"})
            elif bucket == "lost":
                lost += 1
            else:
                other += 1
        return {
            "source": source,
            "canonical_count": len(canonical_rows),
            "mapped_legacy_count": len(mapped_ids),
            "unmapped_legacy_count": len(unmapped_legacy),
            "won": won,
            "lost": lost,
            "other": other,
            "win_rate": round(won / max(1, won + lost) * 100, 1),
            "won_amount": round(won_amount, 2),
            "lost_reasons": [x for x in lost_reasons if x["reason"] != "—"][:20],
            "top_units": sorted(
                [{"unit": k, "amount": round(v, 2)} for k, v in top_units.items()],
                key=lambda x: -x["amount"]),
        }

    if unmapped_legacy:
        # 兼容兜底：租户完全没有 canonical 结果（demo / 历史租户）
        won_rows = [r for r in unmapped_legacy
                    if normalize_result(r.result) == "won"]
        lost_rows = [r for r in unmapped_legacy
                     if normalize_result(r.result) == "lost"]
        other = len(unmapped_legacy) - len(won_rows) - len(lost_rows)
        units: dict[str, float] = {}
        for r in won_rows:
            unit = r.purchase_unit or "未填写采购单位"
            units[unit] = units.get(unit, 0) + float(r.bid_amount or 0)
        return {
            "source": "legacy_compat",
            "canonical_count": 0,
            "mapped_legacy_count": 0,
            "unmapped_legacy_count": len(unmapped_legacy),
            "won": len(won_rows),
            "lost": len(lost_rows),
            "other": other,
            "win_rate": round(len(won_rows) / max(1, len(won_rows) + len(lost_rows)) * 100, 1),
            "won_amount": round(sum(float(r.bid_amount or 0) for r in won_rows), 2),
            "lost_reasons": [
                {"name": r.project.name if r.project else "—", "reason": r.reason}
                for r in lost_rows],
            "top_units": sorted(
                [{"unit": k, "amount": round(v, 2)} for k, v in units.items()],
                key=lambda x: -x["amount"]),
        }

    return _empty()
