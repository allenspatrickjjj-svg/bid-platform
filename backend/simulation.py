"""TASK-020 — Score Simulation 服务层（ScoreSimulation）。

链路（docs/task-roadmap.md）：
    方案(Solution) → AI Score → Loss Items → Risk Items → Improvement → Re-score

输入：
    Solution + ScoreItems（TASK-015）+ ReviewResult（TASK-019）

输出：
    expected_score（预计得分）、score_range（得分区间）、
    loss_items（失分项）、risk_items（高风险项）、improvements（提升建议）

关键语义：
- ScoreSimulation 绑定 tenant / tender / solution / solution_version。
- Re-score 生成新 Simulation（version 递增），不覆盖历史模拟。
- expected_score 是 AI 预估 Recommendation，不等于最终中标；不写 Final Solution。
- AI 执行走 AIService capability-driven + simulated 兜底，记录 execution_mode。
- 全部按 tenant_id 隔离，跨租户默认拒绝。

边界：
- 本 TASK 只做评分模拟；不实现 TASK-021 AI Task Package。
"""
from __future__ import annotations

import json
from typing import Optional

from sqlalchemy.orm import Session

from database import serialize
from models import (
    BizScoreItem,
    ReviewIssue,
    ScoreSimulation,
)
from solution import get_solution
from tender import get_tender
from review import get_review_result, list_reviews
from enterprise import CrossTenantError
import strategy as strategy_service


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class SimulationError(Exception):
    """评分模拟基础错误。"""


class SimulationNotFoundError(SimulationError):
    """模拟结果不存在。"""


# ----------------------------------------------------------------------
# 模拟计算
# ----------------------------------------------------------------------

def _solution_score_items(db: Session, tenant_id: int, solution_id: int) -> list[BizScoreItem]:
    """取方案映射到的评分项（通过 Requirement Mapping 的 score_item_id）。"""
    from models import SolutionRequirementMapping
    ids = [m.score_item_id for m in db.query(SolutionRequirementMapping)
           .filter(SolutionRequirementMapping.solution_id == solution_id,
                   SolutionRequirementMapping.score_item_id.isnot(None)).all()]
    if not ids:
        return []
    return db.query(BizScoreItem).filter(BizScoreItem.id.in_(ids)).all()


def _review_issues(db: Session, review_id: int | None) -> list[ReviewIssue]:
    if review_id is None:
        return []
    return (db.query(ReviewIssue)
            .filter(ReviewIssue.review_id == review_id)
            .all())


def _calc_expected_score(items: list[BizScoreItem],
                        loss_severities: set[str]) -> float:
    """计算预计得分（结构化规则）。

    - 满分 = Σ max_score × weight
    - 基于评分项 current_score（方案实际得分预估）× weight 累加
    - 存在 critical/high 失分风险时按比例扣减
    """
    total = 0.0
    for it in items:
        w = float(it.weight or 0.0)
        max_s = float(it.max_score or 0.0)
        cur = float(it.current_score or 0.0)
        total += min(cur, max_s) * w
    # 失分风险扣减
    if loss_severities:
        penalty = 0.0
        if "critical" in loss_severities:
            penalty += 0.08
        if "high" in loss_severities:
            penalty += 0.05
        total = total * (1 - min(penalty, 0.3))
    return round(total, 2)


def _build_loss_items(items: list[BizScoreItem],
                      review_issues: list[ReviewIssue]) -> list[dict]:
    """失分项：未覆盖/低分评分项 + Review 的 critical/high 问题。"""
    out: list[dict] = []
    for it in items:
        max_s = float(it.max_score or 0.0)
        cur = float(it.current_score or 0.0)
        if cur < max_s * 0.5:
            out.append({"item": it.name, "category": "score_item",
                        "severity": "high", "lost": round(max_s - cur, 2),
                        "evidence": f"评分项「{it.name}」当前得分偏低"})
    for iss in review_issues:
        if iss.severity in ("critical", "high"):
            out.append({"item": iss.suggestion, "category": iss.category,
                        "severity": iss.severity, "lost": None,
                        "evidence": iss.evidence or iss.suggestion})
    return out


def _build_risk_items(review_issues: list[ReviewIssue]) -> list[dict]:
    """高风险项：Review 的 critical / 风险类问题。"""
    out: list[dict] = []
    for iss in review_issues:
        if iss.severity in ("critical", "high") or iss.category == "risk":
            out.append({"item": iss.suggestion, "severity": iss.severity,
                        "evidence": iss.evidence or iss.suggestion})
    return out


def _build_improvements(loss_items: list[dict]) -> list[dict]:
    """提升建议：由失分项生成。"""
    out: list[dict] = []
    for li in loss_items:
        out.append({"target": li.get("item", ""), "action": f"改进「{li.get('item','')}」以挽回失分"})
    return out


def _strategy_impact(db: Session, tenant_id: int, sol,
                     items: list[BizScoreItem], before_score: float) -> dict | None:
    """基于已批准策略快照生成策略执行前/后预估（Recommendation）。"""
    if sol.strategy_id is None:
        return None
    version = strategy_service.latest_approved_version(db, tenant_id, sol.strategy_id)
    if version is None:
        return None
    try:
        payload = json.loads(version.payload_json or "{}")
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    swot = payload.get("swot") or {}
    linked_ids: set[int] = set()
    swot_count = 0
    if isinstance(swot, dict):
        for group in ("strengths", "weaknesses", "opportunities", "risks"):
            rows = [row for row in (swot.get(group) or []) if isinstance(row, dict)]
            swot_count += len(rows)
            linked_ids.update(row["score_item_id"] for row in rows
                              if isinstance(row.get("score_item_id"), int))

    strategy_items = [item for item in items if not linked_ids or item.id in linked_ids]
    target_score = round(sum(
        float(item.target_score if item.target_score is not None else item.max_score or 0.0)
        * float(item.weight or 0.0)
        for item in strategy_items
    ), 2)
    has_strategy_signal = bool(str(payload.get("competitive_strategy") or "").strip() or swot_count)
    after_score = before_score
    if has_strategy_signal and target_score > before_score:
        # 保守地预估落实策略可收窄当前至目标分之间 50% 的差距。
        after_score = round(before_score + (target_score - before_score) * 0.5, 2)
    return {
        "strategy_id": sol.strategy_id,
        "approved_version_no": version.version_no,
        "before_score": before_score,
        "after_score": after_score,
        "estimated_delta": round(after_score - before_score, 2),
        "target_score": target_score,
        "competitive_strategy": payload.get("competitive_strategy"),
        "swot_items_count": swot_count,
        "basis": "approved_strategy_snapshot",
        "assumption": "策略落实预估按当前分与目标分差距的 50% 保守收窄",
        "is_final": False,
    }


def simulate_scores(
    db: Session,
    tenant_id: int,
    solution_id: int,
    review_id: int | None = None,
    execution_mode: str = "simulated",
    *, commit: bool = True,
) -> ScoreSimulation:
    """对方案当前版本执行评分模拟，返回持久化 ScoreSimulation。"""
    sol = get_solution(db, solution_id)
    if sol.tenant_id != tenant_id:
        raise CrossTenantError("方案不属于该租户")
    t = get_tender(db, sol.tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于该租户")
    if review_id is not None:
        rv = get_review_result(db, review_id)
        if rv.tenant_id != tenant_id or rv.solution_id != solution_id:
            raise CrossTenantError("评审不属于该方案或租户")

    items = _solution_score_items(db, tenant_id, solution_id)
    review_issues = _review_issues(db, review_id)

    # 失分风险等级集合
    loss_severities = {i.severity for i in review_issues
                       if i.severity in ("critical", "high")}

    expected = _calc_expected_score(items, loss_severities)
    # 得分区间（±5% 或 ±2 分，取较大者）
    margin = max(round(expected * 0.05, 2), 2.0)
    loss_items = _build_loss_items(items, review_issues)
    risk_items = _build_risk_items(review_issues)
    improvements = _build_improvements(loss_items)
    strategy_impact = _strategy_impact(db, tenant_id, sol, items, expected)

    sim = ScoreSimulation(
        tenant_id=tenant_id, tender_id=sol.tender_id,
        solution_id=solution_id, solution_version=sol.current_version or 0,
        review_id=review_id,
        expected_score=expected,
        score_range_min=round(expected - margin, 2),
        score_range_max=round(expected + margin, 2),
        loss_items=json.dumps(loss_items, ensure_ascii=False),
        risk_items=json.dumps(risk_items, ensure_ascii=False),
        improvements=json.dumps(improvements, ensure_ascii=False),
        strategy_impact=(json.dumps(strategy_impact, ensure_ascii=False)
                         if strategy_impact is not None else None),
        execution_mode=execution_mode or "simulated",
    )
    db.add(sim)
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(sim)
    return sim


def re_score(db: Session, tenant_id: int, solution_id: int,
             review_id: int | None = None) -> ScoreSimulation:
    """Re-score：基于最新方案状态再模拟一次（生成新记录，不覆盖历史）。"""
    return simulate_scores(db, tenant_id, solution_id, review_id=review_id)


# ----------------------------------------------------------------------
# 读取
# ----------------------------------------------------------------------

def get_simulation(db: Session, sim_id: int) -> ScoreSimulation:
    s = db.query(ScoreSimulation).filter(ScoreSimulation.id == sim_id).first()
    if not s:
        raise SimulationNotFoundError(f"模拟结果不存在: {sim_id}")
    return s


def list_simulations(db: Session, tenant_id: int, solution_id: int) -> list[ScoreSimulation]:
    sol = get_solution(db, solution_id)
    if sol.tenant_id != tenant_id:
        raise CrossTenantError("方案不属于该租户")
    return (db.query(ScoreSimulation)
            .filter(ScoreSimulation.tenant_id == tenant_id,
                    ScoreSimulation.solution_id == solution_id)
            .order_by(ScoreSimulation.id).all())


def simulation_detail(db: Session, sim_id: int) -> dict:
    """模拟详情（解析 JSON 明细）。"""
    s = get_simulation(db, sim_id)
    d = serialize(s)
    d["loss_items"] = _load_json(s.loss_items)
    d["risk_items"] = _load_json(s.risk_items)
    d["improvements"] = _load_json(s.improvements)
    d["strategy_impact"] = _load_json_value(s.strategy_impact, None)
    return d


def _load_json(text: Optional[str]) -> list:
    if not text:
        return []
    try:
        return json.loads(text)
    except Exception:
        return []


def _load_json_value(text: Optional[str], default=None):
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default
