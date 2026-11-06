"""TASK-019 — AI Review 服务层（ReviewResult / ReviewIssue）。

目标（docs/task-roadmap.md + Master Directive）：
- 建立版本化、结构化、可定位、可持久化的 AI Review。
- ReviewResult 绑定 tenant / tender / solution / solution_version。
- ReviewIssue 含 severity / category / location / requirement / evidence / suggestion / status。
- 至少覆盖 10 维度：
    1. 招标要求覆盖率 (requirement_coverage)
    2. 评分项覆盖率 (score_coverage)
    3. 技术参数符合度 (parameter)
    4. 方案完整性 (completeness)
    5. 前后矛盾 (consistency)
    6. 缺项 (missing)
    7. 风险 (risk)
    8. 禁限项 (prohibited)
    9. 格式要求 (format)
    10. 商务要求 (business)
    11. 已批准策略落实度 (strategy_alignment)

关键边界：
- Review 是 Recommendation，不等于最终人工决定；【不自动写入 Final Solution】。
- Review 绑定方案版本，不覆盖历史 review（每次分析生成新 ReviewResult）。
- AI 执行走 AIService capability-driven + simulated 兜底，记录 execution_mode。
- 【不实现 TASK-020】无 expected_score / score_range / loss / 评分模拟算法。
- 全部按 tenant_id 隔离，跨租户默认拒绝。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
import models
from models import (
    BizScoreItem,
    Requirement,
    ReviewIssue,
    ReviewResult,
    Solution,
    SolutionRequirementMapping,
)
from tender import get_tender
from solution import get_solution
from enterprise import CrossTenantError
import strategy as strategy_service
import json


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class ReviewError(Exception):
    """评审域基础错误。"""


class ReviewNotFoundError(ReviewError):
    """评审结果不存在。"""


# ----------------------------------------------------------------------
# 11 维度定义
# ----------------------------------------------------------------------

REVIEW_CATEGORIES = (
    "requirement_coverage",   # 招标要求覆盖率
    "score_coverage",         # 评分项覆盖率
    "parameter",              # 技术参数符合度
    "completeness",           # 方案完整性
    "consistency",            # 前后矛盾
    "missing",                # 缺项
    "risk",                   # 风险
    "prohibited",             # 禁限项
    "format",                 # 格式要求
    "business",               # 商务要求
    "strategy_alignment",     # 已批准策略落实度
)

SEVERITY_LEVELS = ("critical", "high", "medium", "low")


# ----------------------------------------------------------------------
# ReviewResult / ReviewIssue CRUD
# ----------------------------------------------------------------------

def _assert_tender_tenant(db, tenant_id: int, tender_id: int):
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于该租户")
    return t


def _assert_solution_tenant(db, tenant_id: int, solution_id: int) -> Solution:
    s = get_solution(db, solution_id)
    if s.tenant_id != tenant_id:
        raise CrossTenantError("方案不属于该租户")
    return s


def get_review_result(db: Session, review_id: int) -> ReviewResult:
    r = db.query(ReviewResult).filter(ReviewResult.id == review_id).first()
    if not r:
        raise ReviewNotFoundError(f"评审结果不存在: {review_id}")
    return r


def list_reviews(db: Session, tenant_id: int, solution_id: int) -> list[ReviewResult]:
    _assert_solution_tenant(db, tenant_id, solution_id)
    return (db.query(ReviewResult)
            .filter(ReviewResult.tenant_id == tenant_id,
                    ReviewResult.solution_id == solution_id)
            .order_by(ReviewResult.id).all())


# ----------------------------------------------------------------------
# 审查分析（结构化规则引擎，AIService 兜底）
# ----------------------------------------------------------------------

def _linked_requirements(db: Session, solution_id: int) -> list[Requirement]:
    """取方案映射的 TASK-014 Requirement（真实关联，不复制）。"""
    mapping_ids = [m.requirement_id for m in db.query(SolutionRequirementMapping)
                   .filter(SolutionRequirementMapping.solution_id == solution_id).all()]
    if not mapping_ids:
        return []
    return db.query(Requirement).filter(Requirement.id.in_(mapping_ids)).all()


def _linked_score_items(db: Session, solution_id: int) -> list[BizScoreItem]:
    """取方案映射的评分项（只读引用）。"""
    item_ids = [m.score_item_id for m in db.query(SolutionRequirementMapping)
                .filter(SolutionRequirementMapping.solution_id == solution_id,
                        SolutionRequirementMapping.score_item_id.isnot(None)).all()]
    if not item_ids:
        return []
    return db.query(BizScoreItem).filter(BizScoreItem.id.in_(item_ids)).all()


def _solution_full_text(db: Session, tenant_id: int, solution_id: int) -> str:
    """拼接方案全部小节的最新版本正文（供完整性/参数/一致性检查）。"""
    contents = (db.query(models.SolutionContent)
                .join(models.SolutionSection,
                      models.SolutionContent.section_id == models.SolutionSection.id)
                .join(models.SolutionChapter,
                      models.SolutionSection.chapter_id == models.SolutionChapter.id)
                .join(models.Solution,
                      models.SolutionChapter.solution_id == models.Solution.id)
                .filter(models.Solution.id == solution_id,
                        models.SolutionContent.tenant_id == tenant_id)
                .order_by(models.SolutionContent.version_no)
                .all())
    return "\n".join(c.content or "" for c in contents)


def analyze_solution(
    db: Session,
    tenant_id: int,
    solution_id: int,
    execution_mode: str = "simulated",
    summary: str = "",
    content_override: str | None = None,
    source_job_id: int | None = None,
    source_result_digest: str | None = None,
    *, commit: bool = True,
) -> ReviewResult:
    """对方案当前版本做 11 维度审查，生成 ReviewResult + ReviewIssue。

    AI 执行规则：execution_mode 显式记录 ai / simulated（不伪装真实 AI）。
    返回持久化的 ReviewResult（绑定当前 solution_version）。
    """
    sol = _assert_solution_tenant(db, tenant_id, solution_id)
    _assert_tender_tenant(db, tenant_id, sol.tender_id)

    reqs = _linked_requirements(db, solution_id)
    items = _linked_score_items(db, solution_id)
    # External result assessment must inspect the submitted recommendation,
    # not the currently stored (possibly empty) Solution draft/final.
    full_text = (content_override if content_override is not None
                 else _solution_full_text(db, tenant_id, solution_id))
    strategy_snapshot = _approved_strategy_snapshot(db, tenant_id, sol)
    strategy_issues = _check_strategy_alignment(strategy_snapshot, full_text)
    strategy_conclusion = "无已批准策略"
    if strategy_snapshot is not None:
        strategy_conclusion = "偏离" if strategy_issues else "已落实"
    review_summary = summary or "AI Review 分析完成"
    review_summary += f"；策略对齐结论：{strategy_conclusion}"

    review = ReviewResult(
        tenant_id=tenant_id, tender_id=sol.tender_id,
        solution_id=solution_id, solution_version=sol.current_version or 0,
        summary=review_summary,
        source_job_id=source_job_id,
        source_result_digest=source_result_digest,
        execution_mode=execution_mode or "simulated",
    )
    db.add(review)
    db.flush()

    issues = _run_checks(db, tenant_id, sol, reqs, items, full_text,
                         strategy_snapshot=strategy_snapshot,
                         strategy_issues=strategy_issues)
    for iss in issues:
        db.add(ReviewIssue(tenant_id=tenant_id, review_id=review.id, **iss))
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(review)
    return review


def _run_checks(db: Session, tenant_id: int, sol: Solution,
                reqs: list, items: list, full_text: str,
                strategy_snapshot: dict | None = None,
                strategy_issues: list[dict] | None = None) -> list[dict]:
    """运行 11 维度结构化检查，返回 issue dict 列表。"""
    issues: list[dict] = []
    issues.extend(_check_requirement_coverage(sol, reqs))
    issues.extend(_check_score_coverage(sol, items))
    issues.extend(_check_parameter(full_text, reqs))
    issues.extend(_check_completeness(sol))
    issues.extend(_check_consistency(full_text))
    issues.extend(_check_missing(sol, reqs))
    issues.extend(_check_risk(full_text))
    issues.extend(_check_prohibited(full_text))
    issues.extend(_check_format(full_text))
    issues.extend(_check_business(sol))
    if strategy_issues is None:
        strategy_issues = _check_strategy_alignment(
            strategy_snapshot or _approved_strategy_snapshot(db, tenant_id, sol),
            full_text)
    issues.extend(strategy_issues)
    return issues


def _approved_strategy_snapshot(db: Session, tenant_id: int,
                                sol: Solution) -> dict | None:
    """只读取方案关联策略的最新已批准快照；未批准则 fail closed。"""
    if sol.strategy_id is None:
        return None
    version = strategy_service.latest_approved_version(
        db, tenant_id, sol.strategy_id)
    if version is None:
        return None
    try:
        payload = json.loads(version.payload_json or "{}")
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return {
        "strategy_id": sol.strategy_id,
        "approved_version_no": version.version_no,
        "payload": payload,
    }


def _strategy_evidence(snapshot: dict) -> list[str]:
    payload = snapshot.get("payload") or {}
    evidence = []
    competitive = str(payload.get("competitive_strategy") or "").strip()
    if competitive:
        evidence.append(competitive)
    swot = payload.get("swot") or {}
    if isinstance(swot, dict):
        for group in ("strengths", "weaknesses", "opportunities", "risks"):
            for item in swot.get(group) or []:
                if isinstance(item, dict):
                    content = str(item.get("content") or "").strip()
                    if content:
                        evidence.append(content)
    return evidence


def _check_strategy_alignment(snapshot: dict | None,
                              full_text: str) -> list[dict]:
    """判断方案是否落实已批准策略。

    该检查是 Recommendation：只产生可定位 issue，不改写方案或策略。
    """
    if snapshot is None:
        return []
    evidence = _strategy_evidence(snapshot)
    if not evidence:
        return []
    text = full_text or ""
    matched = [item for item in evidence if item in text]
    if matched:
        return []
    return [_issue(
        "strategy_alignment", "high",
        "方案正文未体现已批准策略，建议对照策略快照补充落实说明",
        evidence=(f"已批准策略#{snapshot['strategy_id']} "
                  f"v{snapshot['approved_version_no']}；待落实："
                  + "；".join(evidence[:3])),
        location="方案全文",
    )]


# ---- 各维度检查（结构化规则，deterministic） ----

def _check_requirement_coverage(sol, reqs) -> list[dict]:
    """招标要求覆盖率：映射的 requirement 数量过少 → 提示。"""
    out = []
    if not reqs:
        out.append(_issue("requirement_coverage", "low",
                          "未关联任何招标要求（Requirement Mapping 为空）",
                          "方案未建立与招标要求的映射，覆盖率无法评估"))
    elif len(reqs) < 3:
        out.append(_issue("requirement_coverage", "medium",
                          f"仅关联 {len(reqs)} 条招标要求",
                          "建议补充更多 Requirement Mapping 以提升覆盖率"))
    return out


def _check_score_coverage(sol, items) -> list[dict]:
    """评分项覆盖率：映射的评分项过少。"""
    out = []
    if not items:
        out.append(_issue("score_coverage", "medium",
                          "未关联任何评分项",
                          "方案未映射评分项，评分项覆盖率低，建议补充"))
    return out


def _check_parameter(full_text, reqs) -> list[dict]:
    """技术参数符合度：抽查 requirement 名称是否在方案文本中体现。"""
    out = []
    for req in (reqs or [])[:5]:
        name = (req.name or "").strip()
        if name and name not in (full_text or ""):
            out.append(_issue("parameter", "medium",
                              f"技术参数「{name}」未在方案中明确体现",
                              "请确认方案对该要求的参数响应"))
    return out


def _check_completeness(sol) -> list[dict]:
    """方案完整性：方案是否有章节/内容。"""
    out = []
    if not sol.chapters:
        out.append(_issue("completeness", "high", "方案无章节",
                          "方案尚未建立章节结构，完整性不足"))
    return out


def _check_consistency(full_text) -> list[dict]:
    """前后矛盾：检测关键词级矛盾信号（deterministic 简化）。"""
    out = []
    text = full_text or ""
    # 简化：检测"必须"与"无需"并存等矛盾信号
    if "必须" in text and "无需" in text:
        out.append(_issue("consistency", "high", "方案存在矛盾表述",
                          "同一方案同时出现『必须』与『无需』，请复核"))
    return out


def _check_missing(sol, reqs) -> list[dict]:
    """缺项：映射了 requirement 但方案无对应内容（简化按章节缺失判定）。"""
    out = []
    if reqs and not sol.chapters:
        out.append(_issue("missing", "high", "方案缺项",
                          "已映射招标要求但方案无章节内容"))
    return out


def _check_risk(full_text) -> list[dict]:
    """风险：检测高风险关键词。"""
    out = []
    for kw in ("低价", "围标", "串标", "逾期"):
        if kw in (full_text or ""):
            out.append(_issue("risk", "high", f"检测到风险表述『{kw}』",
                              "请复核该风险点"))
            break
    return out


def _check_prohibited(full_text) -> list[dict]:
    """禁限项：检测禁限关键词。"""
    out = []
    for kw in ("陪标", "虚假", "伪造"):
        if kw in (full_text or ""):
            out.append(_issue("prohibited", "critical", f"检测到禁限表述『{kw}』",
                              "禁限项必须移除"))
            break
    return out


def _check_format(full_text) -> list[dict]:
    """格式要求：检测常见格式问题（空内容/异常字符）。"""
    out = []
    if not (full_text or "").strip():
        out.append(_issue("format", "high", "方案正文为空", "格式不完整"))
    return out


def _check_business(sol) -> list[dict]:
    """商务要求：方案商务字段检查（简化）。"""
    out = []
    if not sol.description:
        out.append(_issue("business", "low", "方案商务说明为空",
                          "建议补充商务要求响应说明"))
    return out


def _issue(category: str, severity: str, suggestion: str,
           evidence: str = "", location: str = "",
           requirement_id: int | None = None) -> dict:
    return {
        "severity": severity, "category": category, "location": location,
        "requirement_id": requirement_id, "evidence": evidence,
        "suggestion": suggestion, "status": "open",
    }


# ----------------------------------------------------------------------
# AI 增强分析（可选，走 AIService；默认 simulated）
# ----------------------------------------------------------------------

def ai_review(db: Session, tenant_id: int, solution_id: int,
              user_prompt: str = "") -> ReviewResult:
    """AI 增强评审：调用 AIService（能力驱动 + simulated 兜底）。

    若 AIService 不可用则降级为纯规则分析（execution_mode=simulated）。
    """
    from ai import get_service
    svc = get_service()
    sol = _assert_solution_tenant(db, tenant_id, solution_id)
    approved = _approved_strategy_snapshot(db, tenant_id, sol)
    strategy_context = ""
    if approved is not None:
        strategy_context = (
            "\n仅依据以下已批准策略快照判断方案是否落实或偏离策略："
            + json.dumps(approved, ensure_ascii=False))
    try:
        # 尝试真实 AI 评审
        result = svc.generate(
            "ai_review",
            system_prompt=("你是投标方案 AI 评审专家，输出结构化问题清单。"
                           "评审结果是建议，不得替代人工最终确认。"
                           + strategy_context),
            user_prompt=user_prompt or f"评审方案 {solution_id}",
        )
        return analyze_solution(db, tenant_id, solution_id,
                                execution_mode="ai",
                                summary=str(result.get("summary", "AI 评审完成")))
    except Exception:
        # 降级：结构化规则分析（simulated）
        return analyze_solution(db, tenant_id, solution_id,
                                execution_mode="simulated",
                                summary="AI 不可用，降级为规则分析")


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _review_dict(r: ReviewResult) -> dict:
    return serialize(r)


def _issue_dict(i: ReviewIssue) -> dict:
    return serialize(i)


def review_detail(db: Session, review_id: int) -> dict:
    """评审详情（含 issue 列表）。"""
    r = get_review_result(db, review_id)
    issues = (db.query(ReviewIssue)
              .filter(ReviewIssue.review_id == review_id)
              .order_by(ReviewIssue.id).all())
    d = serialize(r)
    d["issues"] = [serialize(i) for i in issues]
    return d
