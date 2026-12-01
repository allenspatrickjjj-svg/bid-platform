"""评分点逐条覆盖分析（AI_AUTHORING_QUALITY_01 · 第 1 项）。

纯规则、可复核：
* 把招标评分细则拆成「条款」，逐条与我方方案正文比对；
* 用中文 2-gram + 数字/单位 做重合度，分 已覆盖 / 部分覆盖 / 未覆盖 / 待确认；
* 不推断、不补写，只报告"哪条没写到"。

阈值可调（环境变量 QUALITY_COVER / QUALITY_PARTIAL），默认 0.60 / 0.30。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Set

from sqlalchemy.orm import Session

from models import BizProject, BizScoreItem, Requirement, WorkbenchChapter, WorkbenchTask

COVER = float(os.environ.get("QUALITY_COVER", "0.60"))
PARTIAL = float(os.environ.get("QUALITY_PARTIAL", "0.30"))
MIN_SCORE = float(os.environ.get("QUALITY_MIN_SCORE", "60"))

STOP = set("的 了 和 与 及 或 应 需 必须 提供 满足 要求 相关 内容 进行 具备 具有 以及 并 且 等 中 上 下 为 是 有 无 可 能 按 照 对 于 该 其 此 一 二 三 四 五".split())
CJK = re.compile(r"[\u4e00-\u9fa5]+")
NUM = re.compile(r"\d+(?:\.\d+)?")
RATE = re.compile(r"\d+\s*[×xX]\s*\d+")
SCORE_NUM = re.compile(r"[（(]?\s*\d+(?:\.\d+)?\s*分\s*[）)]?")
LEAD_NUM = re.compile(r"^\s*\d{1,2}\s*[.、)）]\s*")
CLAUSE_SPLIT = re.compile(r"[。；;\n]+|(?<=[）)])\s*(?=\d{1,2}[.、])|(?=\d{1,2}[.、])")


def tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    body = LEAD_NUM.sub("", (text or "").strip())
    out.update(r.replace(" ", "") for r in RATE.findall(body))
    body = SCORE_NUM.sub(" ", body)          # 分值数字不参与"内容一致性"判断
    for run in CJK.findall(body):
        if len(run) <= 2:
            if run not in STOP:
                out.add(run)
        else:
            for i in range(len(run) - 1):
                gram = run[i:i + 2]
                if gram not in STOP:
                    out.add(gram)
    out.update(NUM.findall(body))
    return out


def split_clauses(text: str, limit: int = 40) -> List[str]:
    """把评分细则拆成可核对的条款，去重并限长。"""
    raw = re.sub(r"\s+", " ", (text or "")).strip()
    if not raw:
        return []
    parts = CLAUSE_SPLIT.split(raw)
    out: List[str] = []
    seen: Set[str] = set()
    for p in parts:
        s = p.strip(" 　:：-—、")
        if len(s) < 6:
            continue
        if len(s) > 120:
            s = s[:120]
        key = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _snippet(text: str, terms: Set[str]) -> str:
    for t in terms:
        idx = text.find(t)
        if idx >= 0:
            start = max(0, idx - 20)
            return text[start:start + 60].replace("\n", " ")
    return ""


def analyze_text(requirement: str, proposal: str, limit: int = 40) -> Dict[str, Any]:
    """单评分点：条款级覆盖。"""
    clauses = split_clauses(requirement, limit)
    prop_tokens = tokens(proposal)
    prop_text = (proposal or "")
    rows = []
    counts = {"covered": 0, "partial": 0, "missing": 0, "pending": 0}
    for c in clauses:
        ct = tokens(c)
        if not ct:
            continue
        hit = ct & prop_tokens
        ratio = len(hit) / len(ct)
        clause_body = SCORE_NUM.sub(" ", LEAD_NUM.sub("", c))
        has_digit = bool(NUM.search(clause_body))
        digit_hit = bool(set(NUM.findall(clause_body)) &
                         set(NUM.findall(SCORE_NUM.sub(" ", prop_text))))
        if "待确认" in prop_text and ratio < COVER:
            status = "pending"
        elif ratio >= COVER and (not has_digit or digit_hit):
            status = "covered"
        elif ratio >= PARTIAL:
            status = "partial"
        else:
            status = "missing"
        counts[status] += 1
        rows.append({
            "clause": c,
            "status": status,
            "ratio": round(ratio, 3),
            "matched": sorted(hit)[:8],
            "missing_terms": sorted(ct - prop_tokens)[:8],
            "evidence": _snippet(prop_text, hit if hit else set()),
            "digit_mismatch": has_digit and not digit_hit,
        })
    total = max(len(rows), 1)
    return {
        "clauses": rows,
        "summary": counts,
        "coverage_ratio": round((counts["covered"] + counts["partial"] * 0.5) / total, 3),
        "thresholds": {"covered": COVER, "partial": PARTIAL},
        "clause_count": len(rows),
    }


def _proposal_for_item(db: Session, tenant_id: int, project_id: int,
                       item_id: int) -> str:
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.tenant_id == tenant_id,
                    WorkbenchTask.biz_project_id == project_id,
                    WorkbenchTask.score_item_id == item_id).first())
    if task is not None and (task.content or "").strip():
        return task.content or ""
    ch = (db.query(WorkbenchChapter)
          .filter(WorkbenchChapter.tenant_id == tenant_id,
                  WorkbenchChapter.biz_project_id == project_id,
                  WorkbenchChapter.name.in_(
                      db.query(BizScoreItem.name)
                      .filter(BizScoreItem.id == item_id))).first())
    return (ch.focus or "") if ch is not None else ""


def analyze_item(db: Session, tenant_id: int, project_id: int,
                 item_id: int) -> Dict[str, Any]:
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""
    proposal = _proposal_for_item(db, tenant_id, project_id, item_id)
    result = analyze_text(req_text, proposal)
    result.update({"item": {"id": item.id, "name": item.name,
                            "max_score": float(item.max_score or 0)},
                   "has_proposal": bool(proposal.strip())})
    return result


def analyze_project(db: Session, tenant_id: int, project_id: int) -> Dict[str, Any]:
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")
    tasks = (db.query(WorkbenchTask)
             .filter(WorkbenchTask.tenant_id == tenant_id,
                     WorkbenchTask.biz_project_id == project_id,
                     WorkbenchTask.score_item_id.isnot(None)).all())
    items = []
    for t in tasks:
        if not (t.content or "").strip():
            items.append({"item_id": t.score_item_id, "title": t.title,
                          "status": "empty", "coverage_ratio": 0,
                          "summary": {"covered": 0, "partial": 0, "missing": 0,
                                      "pending": 0}, "clauses": []})
            continue
        r = analyze_item(db, tenant_id, project_id, t.score_item_id)
        items.append({"item_id": t.score_item_id,
                      "title": r["item"]["name"],
                      "max_score": r["item"]["max_score"],
                      "status": "analyzed",
                      "coverage_ratio": r["coverage_ratio"],
                      "summary": r["summary"],
                      "clauses": [c for c in r["clauses"] if c["status"] != "covered"][:10]})
    items.sort(key=lambda x: x["coverage_ratio"])
    return {"project": {"id": project.id, "name": project.name},
            "items": items,
            "note": "按条款重合度计算，低分项优先补写；未覆盖项不代表招标方否决。"}


def missing_brief(result: Dict[str, Any]) -> str:
    """把未覆盖条款整理成可直接复制的补写清单。"""
    lines = [f"评分点：{result['item']['name']}（{result['item']['max_score']} 分）",
             f"覆盖率：{result['coverage_ratio'] * 100:.1f}%（"
             f"已覆盖 {result['summary']['covered']} / 部分 {result['summary']['partial']} / "
             f"未覆盖 {result['summary']['missing']}）", ""]
    for c in result["clauses"]:
        if c["status"] == "covered":
            continue
        lines.append(f"[{c['status']}] {c['clause']}")
        if c["missing_terms"]:
            lines.append(f"    缺关键词：{'、'.join(c['missing_terms'][:6])}")
    return "\n".join(lines)


FILLER = ("我们将", "我方将", "确保", "优质", "高效", "全方位", "一站式", "专业团队",
          "丰富经验", "行业领先", "竭诚", "秉承", "致力于", "严格按", "切实")
UNIT = re.compile(r"\d+(?:\.\d+)?\s*(?:小时|分钟|工作日|天|年|个月|个|台|套|人|次|%|万元|元|㎡|m2|mm|cm|m|Hz|K|cd|dpi|TB|GB|W)")


def _structure_score(text: str) -> Dict[str, Any]:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    heads = [ln for ln in lines if re.match(r"^#{1,4}\s|^[一二三四五六七八九十]+、|^\d{1,2}[\.、]", ln)]
    paras = [ln for ln in lines if ln not in heads]
    avg_len = sum(len(x) for x in paras) / max(len(paras), 1)
    score = min(10, len(heads) * 2.5)
    if 40 <= avg_len <= 220:
        score += 5
    elif avg_len > 0:
        score += 2
    return {"heads": len(heads), "avg_para_len": round(avg_len, 1),
            "score": round(min(15, score), 1)}


def _specificity_score(text: str) -> Dict[str, Any]:
    body = text or ""
    total = max(len(body), 1)
    nums = len(UNIT.findall(body))
    fillers = sum(body.count(w) for w in FILLER)
    density = nums / total * 1000            # 每千字具体指标数
    filler_rate = fillers / total * 100
    score = min(15, density * 1.5)
    score -= min(8, filler_rate * 2)
    return {"numbers": nums, "density_per_1k": round(density, 2),
            "filler_hits": fillers, "filler_rate_pct": round(filler_rate, 2),
            "score": round(max(0, min(15, score)), 1)}


def _conciseness_score(text: str) -> Dict[str, Any]:
    sents = [s.strip() for s in re.split(r"[。！？；\n]", text or "") if len(s.strip()) > 2]
    if not sents:
        return {"dup_ratio": 0, "score": 0}
    uniq = len(set(sents))
    dup = 1 - uniq / len(sents)
    return {"sentences": len(sents), "dup_ratio": round(dup, 3),
            "score": round(max(0, 15 * (1 - dup * 2)), 1)}


def score_task(db: Session, tenant_id: int, task_id: int) -> Dict[str, Any]:
    """草稿质量评分卡（0-100）：覆盖 / 结构 / 具体度 / 承诺风险 / 简洁度。"""
    from models import WorkbenchTask

    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    text = (task.content or "").strip()
    if not text:
        return {"task_id": task_id, "title": task.title, "score": 0, "grade": "D",
                "dimensions": [], "issues": [{"type": "empty", "text": "正文为空"}],
                "note": "先写正文再评分"}

    import claim_audit as ca

    coverage = None
    if task.score_item_id:
        try:
            coverage = analyze_item(db, tenant_id, task.biz_project_id or 0,
                                    task.score_item_id)
        except Exception:  # noqa: BLE001
            coverage = None
    cov_ratio = coverage["coverage_ratio"] if coverage else 0.0

    structure = _structure_score(text)
    specificity = _specificity_score(text)
    concise = _conciseness_score(text)

    claims = ca.analyze_task(db, tenant_id, task_id)
    high_pending = sum(1 for c in claims["claims"]
                       if c["level"] == "high" and c["status"] == "pending")
    claim_score = max(0, 20 - 5 * high_pending)

    dims = [
        {"key": "coverage", "name": "评分要求覆盖", "score": round(cov_ratio * 35, 1),
         "max": 35, "detail": f"条款覆盖率 {cov_ratio * 100:.1f}%"},
        {"key": "structure", "name": "结构完整", "score": structure["score"], "max": 15,
         "detail": f"小标题 {structure['heads']} 个，平均段长 {structure['avg_para_len']} 字"},
        {"key": "specificity", "name": "内容具体度", "score": specificity["score"], "max": 15,
         "detail": f"具体指标 {specificity['numbers']} 处，套话 {specificity['filler_hits']} 处"},
        {"key": "claims", "name": "承诺风险", "score": claim_score, "max": 20,
         "detail": f"未核实高风险承诺 {high_pending} 条"},
        {"key": "conciseness", "name": "简洁度", "score": concise["score"], "max": 15,
         "detail": f"重复句占比 {concise['dup_ratio'] * 100:.1f}%"},
    ]
    total = round(sum(d["score"] for d in dims), 1)
    grade = "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 55 else "D"

    issues = []
    if cov_ratio < 0.6:
        issues.append({"type": "coverage",
                       "text": f"评分要求覆盖仅 {cov_ratio * 100:.1f}%，先补齐未覆盖条款"})
    if structure["heads"] < 3:
        issues.append({"type": "structure", "text": "小标题偏少，建议按评分点分节"})
    if specificity["density_per_1k"] < 3:
        issues.append({"type": "specificity",
                       "text": "缺少具体指标（数量/时限/单位），易被评为主观空泛"})
    if high_pending:
        issues.append({"type": "claims",
                       "text": f"有 {high_pending} 条未核实的对外承诺（7×24/时限/质保），需先核实"})
    if concise["dup_ratio"] > 0.15:
        issues.append({"type": "conciseness", "text": "重复句偏多，建议合并"})

    return {"task_id": task_id, "title": task.title, "score": total, "grade": grade,
            "dimensions": dims, "issues": issues,
            "note": "分值为相对参考：覆盖 35 + 结构 15 + 具体度 15 + 承诺 20 + 简洁 15。"}


SKELETONS = {
    "technical": [("需求理解与响应范围", ["逐条对应招标技术要求编号", "明确边界：不含哪些内容"]),
                  ("总体技术方案", ["系统架构与组成", "关键技术路线与依据", "与招标指标的对应关系"]),
                  ("设备与选型说明", ["型号、参数、数量", "参数来源（彩页/检测报告）"]),
                  ("实施与调试", ["实施步骤与里程碑", "调试与试运行", "验收标准与方式"]),
                  ("质量与风险", ["质量控制点", "风险与应对"])],
    "after_sales": [("服务目标与范围", ["服务对象与边界", "服务级别定义"]),
                    ("响应机制", ["报修渠道", "响应与到场时限（需核实）"]),
                    ("备件保障", ["备件库位置与清单", "更换时限（需核实）"]),
                    ("巡检与预防", ["巡检周期与内容", "记录与报告"]),
                    ("培训与移交", ["培训对象、课时、内容", "交付文档清单"])],
    "implementation": [("实施组织", ["项目组织与职责", "人员配置（需核实）"]),
                       ("实施计划", ["阶段划分与工期", "关键路径"]),
                       ("进度保障", ["资源投入", "延期应对"]),
                       ("验收与移交", ["验收条件", "移交清单"])],
    "schedule": [("总体进度安排", ["里程碑与时间点", "与招标工期对应"]),
                 ("分阶段计划", ["准备/实施/调试/验收各阶段"]),
                 ("进度控制", ["周报与例会", "偏差纠正"])],
    "training": [("培训目标", ["对象与预期效果"]),
                 ("培训内容与课时", ["课程大纲", "实操安排"]),
                 ("培训师资与资料", ["讲师资质（需核实）", "教材与考核"])],
    "quality": [("质量目标", ["质量指标"]),
                ("质量控制体系", ["三级复核", "过程记录"]),
                ("质量改进", ["问题闭环"])],
    "emergency": [("风险识别", ["主要风险清单"]),
                  ("应急响应", ["分级与响应时限（需核实）"]),
                  ("恢复与演练", ["恢复流程", "演练计划"])],
}


def skeleton_for(kind: str) -> Dict[str, Any]:
    secs = SKELETONS.get((kind or "").strip(), SKELETONS["technical"])
    return {"kind": kind or "technical",
            "sections": [{"title": t, "points": p} for t, p in secs],
            "note": "骨架只给结构与关注点；具体承诺与参数需按招标原文核实后填写。"}


def skeleton_text(kind: str) -> str:
    sk = skeleton_for(kind)
    lines = []
    for i, s in enumerate(sk["sections"], start=1):
        lines.append(f"{i}. {s['title']}")
        for p in s["points"]:
            lines.append(f"   - {p}")
        lines.append("")
    return "\n".join(lines).rstrip()


def gate(db: Session, tenant_id: int, task_id: int) -> Dict[str, Any]:
    """AI 生成后的质量闸门：返回评分与是否需要重写。"""
    result = score_task(db, tenant_id, task_id)
    score = result["score"]
    return {"quality": {"score": score, "grade": result["grade"],
                        "dimensions": result["dimensions"],
                        "issues": result["issues"][:4]},
            "threshold": MIN_SCORE,
            "needs_rewrite": score < MIN_SCORE,
            "hint": (f"质量分 {score} 低于阈值 {MIN_SCORE}，建议按问题清单重写后再提交审核"
                     if score < MIN_SCORE else f"质量分 {score}，达到阈值 {MIN_SCORE}")}
