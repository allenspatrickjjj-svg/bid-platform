"""评分点逐条覆盖分析（AI_AUTHORING_QUALITY_01 · 第 1 项）。

纯规则、可复核：
* 把招标评分细则拆成「条款」，逐条与我方方案正文比对；
* 用中文 2-gram + 数字/单位 做重合度，分 已覆盖 / 部分覆盖 / 未覆盖 / 待确认；
* 不推断、不补写，只报告"哪条没写到"。

阈值可调（环境变量 QUALITY_COVER / QUALITY_PARTIAL），默认 0.60 / 0.30。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Set

from sqlalchemy.orm import Session

from models import BizProject, BizScoreItem, Requirement, WorkbenchChapter, WorkbenchTask

COVER = float(os.environ.get("QUALITY_COVER", "0.60"))
PARTIAL = float(os.environ.get("QUALITY_PARTIAL", "0.30"))
MIN_SCORE = float(os.environ.get("QUALITY_MIN_SCORE", "60"))
RULES_VERSION = "q2.1"

BANDS = [(85, "优秀"), (75, "良好"), (60, "待完善"), (0, "不合格")]
KINDS = ("内容缺失", "证据缺失", "人工待确认", "确认不符合")


def grade_of(score: float) -> str:
    for floor, label in BANDS:
        if score >= floor:
            return label
    return "不合格"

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


def _assert_item_belongs_to_project(db: Session, tenant_id: int, project_id: int,
                                    item) -> None:
    """评分项的项目归属校验（fail closed，但容忍 legacy 空归属）。

    REPAIR-47A-10：``score_items_v2`` **没有** ``biz_project_id``，归属链是
    ``BizScoreItem.score_card_id → ScoreCard.tender_id → Tender.biz_project_id``。
    此前 ``analyze_item`` 只按 ``(id, tenant_id)`` 取评分项，不校验项目归属，于是

        GET /api/quality/projects/{projectA}/items/{projectB 的评分项}

    返回 200，且 ``_proposal_for_item`` 会拿 **projectA 的方案正文**去比对
    **projectB 的评分项**，产出一个既不属于 A 也不属于 B 的覆盖率数字
    （不落库，但结论无效且会被前端当成 A 的覆盖分析展示）。

    语义：能证明不一致才拒（404）；归属链任一环缺失或
    ``Tender.biz_project_id IS NULL``（legacy 招标尚未绑定 canonical 项目）
    时保持原行为 —— 不因"无法证明"而拒绝，否则会把所有未绑定项目的评分项
    一律打成 404，属于过度收紧。
    """
    from models import ScoreCard, Tender
    row = (db.query(Tender.biz_project_id)
           .join(ScoreCard, ScoreCard.tender_id == Tender.id)
           .filter(ScoreCard.id == item.score_card_id,
                   ScoreCard.tenant_id == tenant_id,
                   Tender.tenant_id == tenant_id)
           .first())
    if row is None:
        return
    bound_project_id = row[0]
    if bound_project_id is not None and int(bound_project_id) != int(project_id):
        raise LookupError("评分项不存在或不属于当前项目")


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
    _assert_item_belongs_to_project(db, tenant_id, project_id, item)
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


def score_task(db: Session, tenant_id: int, task_id: int, *, persist: bool = True,
               user=None) -> Dict[str, Any]:
    """兼容旧调用：内部走九维评分，并补齐旧字段（key/detail）。"""
    r = evaluate_task(db, tenant_id, task_id, persist=persist, user=user)
    dims = []
    for d in r["dimensions"]:
        dims.append({**d, "key": d["name"], "detail": d["reason"]})
    return {**r, "dimensions": dims,
            "note": f"规则版本 {RULES_VERSION}；阈值 {MIN_SCORE}；"
                    f"覆盖/参数/承诺/结构/针对性/证据/未证实/残留/空泛 九维合计 100"}


# ---------------------------------------------------------------- 九维评分（v2）

LEGACY = re.compile(r"(合同编号|甲方[:：]|其他项目|上一项目|本项目之外的|原项目)")


def _dim(name: str, score: float, max_score: float, reason: str,
         suggestion: str = "", source: str = "", kind: str = "") -> Dict[str, Any]:
    return {"name": name, "score": round(max(0.0, min(max_score, score)), 1),
            "max": max_score, "reason": reason, "suggestion": suggestion,
            "source": source, "kind": kind}


def evaluate(text: str, requirement: str, *, claims: List[Dict[str, Any]] | None = None,
             project_name: str = "") -> Dict[str, Any]:
    """九维评分（纯函数），返回维度明细与问题清单。"""
    text = text or ""
    req = requirement or ""
    claims = claims or []
    req_tokens = tokens(req)
    txt_tokens = tokens(text)
    dims: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []

    # 1 覆盖 25（无评分细则时按"待人工确认"给中性分，不冤判）
    has_req = bool(req.strip())
    cov = analyze_text(req, text) if has_req else {"coverage_ratio": 0.0, "clauses": []}
    ratio = cov["coverage_ratio"]
    if has_req:
        dims.append(_dim("评分要求覆盖", ratio * 25, 25,
                         f"条款覆盖率 {ratio * 100:.1f}%",
                         "按未覆盖条款逐条补写" if ratio < 0.6 else "",
                         kind="内容缺失" if ratio < 0.6 else ""))
    else:
        dims.append(_dim("评分要求覆盖", 15 if text else 0, 25,
                         "未提取到评分细则，无法计算覆盖率（待人工确认）",
                         "补充该评分点的招标原文后再评分",
                         kind="人工待确认" if text else "内容缺失"))
    for c in cov.get("clauses", []):
        if c["status"] == "missing":
            issues.append({"kind": "内容缺失", "dim": "评分要求覆盖",
                           "text": c["clause"][:80],
                           "suggestion": "补写该条款的响应内容"})

    # 2 技术参数响应 12
    req_nums = set(NUM.findall(SCORE_NUM.sub(" ", req)))
    matched = req_nums & set(NUM.findall(SCORE_NUM.sub(" ", text)))
    tp = (len(matched) / len(req_nums)) if req_nums else (1.0 if text else 0.0)
    dims.append(_dim("技术参数响应完整性", tp * 12, 12,
                     f"招标数值 {len(req_nums)} 个，方案覆盖 {len(matched)} 个",
                     "逐项列出招标参数并给出响应值" if tp < 0.8 else "",
                     kind="内容缺失" if tp < 0.8 else ""))
    missed = sorted(req_nums - matched)[:5]
    if missed:
        issues.append({"kind": "内容缺失", "dim": "技术参数响应完整性",
                       "text": f"未响应的招标数值：{'、'.join(missed)}",
                       "suggestion": "在对应章节写明取值与依据"})

    # 3 商务服务承诺 10
    biz_words = ["售后", "响应", "进度", "培训", "质保", "应急", "备件"]
    need = [w for w in biz_words if w in req] or biz_words[:4]
    hit = [w for w in need if w in text]
    bc = len(hit) / max(len(need), 1)
    dims.append(_dim("商务服务承诺完整性", bc * 10, 10,
                     f"需覆盖 {len(need)} 项，已见 {len(hit)} 项",
                     "按服务类评分点补写承诺与执行方式" if bc < 1 else "",
                     kind="内容缺失" if bc < 1 else ""))
    if bc < 1:
        issues.append({"kind": "内容缺失", "dim": "商务服务承诺完整性",
                       "text": f"缺少：{'、'.join(w for w in need if w not in hit)}",
                       "suggestion": "补充服务内容、时限与保障措施（时限需核实）"})

    # 4 结构 10
    structure = _structure_score(text)
    dims.append(_dim("章节结构合理性", structure["score"] / 15 * 10, 10,
                     f"小标题 {structure['heads']} 个，平均段长 {structure['avg_para_len']} 字",
                     "按评分点分节，单段 40–220 字" if structure["score"] < 12 else ""))

    # 5 针对性 10（无细则时给中性分）
    tgt = (len(req_tokens & txt_tokens) / len(req_tokens)) if req_tokens else 0.0
    if req_tokens:
        dims.append(_dim("方案内容针对性", min(1.0, tgt * 3) * 10, 10,
                         f"与招标要求的词重合 {tgt * 100:.1f}%",
                         "直接回应招标措辞与项目特征" if tgt < 0.25 else ""))
    else:
        dims.append(_dim("方案内容针对性", 6 if text else 0, 10,
                         "无评分细则，按中性计（待人工判断针对性）",
                         "对照建设内容核对是否贴合本项目"))

    # 6 证据一致 10
    num_claims = [c for c in claims if NUM.search(c.get("text") or "")]
    cited = [c for c in num_claims
             if re.search(r"检测|报告|彩页|依据|招标文件|规格书|证书", c.get("text") or "")]
    ev = (len(cited) / len(num_claims)) if num_claims else 1.0
    dims.append(_dim("证据与原文一致性", ev * 10, 10,
                     f"含数字的表述 {len(num_claims)} 条，附依据 {len(cited)} 条",
                     "为参数与承诺标注出处（检测报告/彩页/招标原文）" if ev < 0.6 else "",
                     kind="证据缺失" if ev < 0.6 else ""))
    for c in num_claims:
        if c not in cited:
            issues.append({"kind": "证据缺失", "dim": "证据与原文一致性",
                           "text": (c.get("text") or "")[:70],
                           "suggestion": "补充参数出处，否则删除具体数值"})

    # 7 未证实承诺 8
    high_pending = [c for c in claims
                    if c.get("level") == "high" and c.get("status", "pending") == "pending"]
    up = max(0.0, 8 - 2 * len(high_pending))
    dims.append(_dim("未经证实的承诺", up, 8,
                     f"高风险未核实承诺 {len(high_pending)} 条",
                     "逐条核实或改写为可兑现表述" if high_pending else "",
                     kind="人工待确认" if high_pending else ""))
    for c in high_pending[:5]:
        issues.append({"kind": "人工待确认", "dim": "未经证实的承诺",
                       "text": (c.get("text") or "")[:70],
                       "suggestion": "到核验清单标记已核实，或删除该承诺"})

    # 8 旧项目残留 8
    legacy_hits = LEGACY.findall(text)
    lg = max(0.0, 8 - 3 * len(legacy_hits))
    dims.append(_dim("旧项目专有残留", lg, 8,
                     f"疑似旧项目表述 {len(legacy_hits)} 处",
                     "替换为本项目名称与编号" if legacy_hits else "",
                     kind="确认不符合" if legacy_hits else ""))
    if legacy_hits:
        issues.append({"kind": "确认不符合", "dim": "旧项目专有残留",
                       "text": "、".join(sorted(set(legacy_hits))),
                       "suggestion": "删除或替换为当前项目信息"})

    # 9 空泛/重复 7
    spec = _specificity_score(text)
    conc = _conciseness_score(text)
    fluf = max(0.0, 7 - min(4, spec["filler_hits"]) - (3 if conc["dup_ratio"] > 0.15 else 0))
    dims.append(_dim("空泛与重复内容", fluf, 7,
                     f"套话 {spec['filler_hits']} 处，重复句 {conc['dup_ratio'] * 100:.1f}%",
                     "删套话、合并重复表述" if fluf < 7 else ""))

    total = round(sum(d["score"] for d in dims), 1)
    return {"score": total, "grade": grade_of(total), "rules_version": RULES_VERSION,
            "dimensions": dims, "issues": issues, "threshold": MIN_SCORE,
            "needs_rewrite": total < MIN_SCORE}


def evaluate_task(db: Session, tenant_id: int, task_id: int, *, persist: bool = True,
                  user=None) -> Dict[str, Any]:
    """读取任务并评分；persist=True 时写快照。"""
    import hashlib
    from datetime import datetime as _dt

    import claim_audit as ca
    from models import QualitySnapshot, WorkbenchTask

    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    text = (task.content or "").strip()
    req = ""
    project_name = ""
    if task.score_item_id:
        item = (db.query(BizScoreItem)
                .filter(BizScoreItem.id == task.score_item_id,
                        BizScoreItem.tenant_id == tenant_id).first())
        if item is not None:
            project_name = item.name
            if item.requirement_id:
                r = (db.query(Requirement)
                     .filter(Requirement.id == item.requirement_id,
                             Requirement.tenant_id == tenant_id).first())
                req = (r.content if r else "") or ""
    claims = ca.analyze_task(db, tenant_id, task_id)["claims"] if text else []

    result = evaluate(text, req, claims=claims, project_name=project_name)
    result.update({"task_id": task_id, "title": task.title,
                   "task_version": int(task.version or 0),
                   "task_status": task.status,
                   "empty": not text})
    if not text:
        result["issues"] = [{"kind": "内容缺失", "dim": "正文", "text": "正文为空",
                             "suggestion": "先写正文再评分"}]

    if persist:
        snap = QualitySnapshot(
            tenant_id=tenant_id, project_id=task.biz_project_id or 0,
            task_id=task_id, task_version=int(task.version or 0),
            content_hash=hashlib.sha256(text.encode()).hexdigest()[:32],
            score=result["score"], grade=result["grade"],
            rules_version=RULES_VERSION,
            dimensions_json=json.dumps(result["dimensions"], ensure_ascii=False),
            issues_json=json.dumps(result["issues"], ensure_ascii=False),
            created_by=getattr(user, "username", "") or "",
            created_at=_dt.now().strftime("%Y-%m-%d %H:%M"))
        db.add(snap)
        db.commit()
    return result


def latest_snapshot(db: Session, tenant_id: int, task_id: int):
    from models import QualitySnapshot

    return (db.query(QualitySnapshot)
            .filter(QualitySnapshot.tenant_id == tenant_id,
                    QualitySnapshot.task_id == task_id)
            .order_by(QualitySnapshot.id.desc()).first())


def submit_gate(db: Session, tenant_id: int, task_id: int) -> Dict[str, Any]:
    """提交审核前的服务端判定：低分且无放行 → 拒绝。"""
    from models import QualityOverride

    result = evaluate_task(db, tenant_id, task_id, persist=True)
    score = result["score"]
    version = result["task_version"]
    override = (db.query(QualityOverride)
                .filter(QualityOverride.tenant_id == tenant_id,
                        QualityOverride.task_id == task_id,
                        QualityOverride.task_version == version)
                .order_by(QualityOverride.id.desc()).first())
    blocked = score < MIN_SCORE and override is None
    return {"score": score, "grade": result["grade"], "threshold": MIN_SCORE,
            "task_version": version, "blocked": blocked,
            "override": bool(override),
            "issues": result["issues"][:6],
            "message": (f"质量分 {score} 低于阈值 {MIN_SCORE}，需先修改或由有权限人员放行"
                        if blocked else "")}


def create_override(db: Session, tenant_id: int, task_id: int, *,
                    reason: str, user) -> Dict[str, Any]:
    from datetime import datetime as _dt

    from models import QualityOverride, WorkbenchTask

    reason = (reason or "").strip()
    if len(reason) < 8:
        raise ValueError("放行理由至少 8 个字")
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    result = evaluate_task(db, tenant_id, task_id, persist=False)
    row = QualityOverride(tenant_id=tenant_id, project_id=task.biz_project_id or 0,
                          task_id=task_id, task_version=int(task.version or 0),
                          score=result["score"], reason=reason,
                          approved_by=getattr(user, "username", "") or "",
                          approved_at=_dt.now().strftime("%Y-%m-%d %H:%M"))
    db.add(row)
    db.commit()
    return {"task_id": task_id, "task_version": row.task_version,
            "score": row.score, "reason": reason,
            "approved_by": row.approved_by, "approved_at": row.approved_at}


def history(db: Session, tenant_id: int, task_id: int) -> Dict[str, Any]:
    from models import QualityOverride, QualitySnapshot

    snaps = (db.query(QualitySnapshot)
             .filter(QualitySnapshot.tenant_id == tenant_id,
                     QualitySnapshot.task_id == task_id)
             .order_by(QualitySnapshot.id.desc()).limit(20).all())
    ovrs = (db.query(QualityOverride)
            .filter(QualityOverride.tenant_id == tenant_id,
                    QualityOverride.task_id == task_id)
            .order_by(QualityOverride.id.desc()).limit(20).all())
    return {"snapshots": [{"id": s.id, "score": s.score, "grade": s.grade,
                           "task_version": s.task_version,
                           "rules_version": s.rules_version,
                           "created_at": s.created_at, "created_by": s.created_by}
                          for s in snaps],
            "overrides": [{"id": o.id, "score": o.score, "reason": o.reason,
                           "task_version": o.task_version,
                           "approved_by": o.approved_by, "approved_at": o.approved_at}
                          for o in ovrs]}


def dashboard(db: Session, tenant_id: int) -> Dict[str, Any]:
    """跨项目质量看板：按项目聚合 + 薄弱评分点 + 时间趋势。"""
    from models import BizProject, QualitySnapshot, WorkbenchTask

    tasks = (db.query(WorkbenchTask)
             .filter(WorkbenchTask.tenant_id == tenant_id).all())
    task_ids = [t.id for t in tasks]
    snaps = []
    if task_ids:
        snaps = (db.query(QualitySnapshot)
                 .filter(QualitySnapshot.tenant_id == tenant_id,
                         QualitySnapshot.task_id.in_(task_ids))
                 .order_by(QualitySnapshot.id).all())

    latest: Dict[int, Any] = {}
    for s_ in snaps:
        latest[s_.task_id] = s_          # 后写覆盖 → 取最新

    projects: Dict[int, Dict[str, Any]] = {}
    grades = {"优秀": 0, "良好": 0, "待完善": 0, "不合格": 0}
    blocked = 0
    for t in tasks:
        pid = t.biz_project_id or 0
        row = projects.setdefault(pid, {"project_id": pid, "tasks": 0, "scores": [],
                                        "unverified_high": 0, "last_scored_at": "",
                                        "grades": {k: 0 for k in grades}})
        row["tasks"] += 1
        snap = latest.get(t.id)
        if snap is None:
            continue
        row["scores"].append(snap.score)
        row["grades"][snap.grade] = row["grades"].get(snap.grade, 0) + 1
        row["last_scored_at"] = max(row["last_scored_at"] or "", snap.created_at or "")
        grades[snap.grade] = grades.get(snap.grade, 0) + 1
        if snap.score < MIN_SCORE:
            blocked += 1

    names = {p.id: p.name for p in
             (db.query(BizProject)
              .filter(BizProject.tenant_id == tenant_id).all())}
    project_rows = []
    for pid, row in projects.items():
        scores = row["scores"]
        project_rows.append({
            "project_id": pid, "name": names.get(pid, f"项目#{pid}"),
            "tasks": row["tasks"], "scored": len(scores),
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "min_score": min(scores) if scores else None,
            "grades": row["grades"],
            "last_scored_at": row["last_scored_at"],
        })
    project_rows.sort(key=lambda x: (x["avg_score"] is None, x["avg_score"] or 0))

    # 薄弱评分点：取每个任务最新快照最低的若干条
    weak = []
    for t in tasks:
        snap = latest.get(t.id)
        if snap is None:
            continue
        issues = json.loads(snap.issues_json or "[]")
        weak.append({"task_id": t.id, "project_id": t.biz_project_id,
                     "title": t.title, "score": snap.score, "grade": snap.grade,
                     "task_version": snap.task_version,
                     "top_issue": (issues[0]["text"][:60] if issues else "")})
    weak.sort(key=lambda x: x["score"])

    # 趋势：按日聚合平均分
    trend: Dict[str, List[float]] = {}
    for s_ in snaps:
        day = (s_.created_at or "")[:10]
        if day:
            trend.setdefault(day, []).append(s_.score)
    trend_rows = [{"date": d, "avg": round(sum(v) / len(v), 1), "count": len(v)}
                  for d, v in sorted(trend.items())]

    all_scores = [s_.score for s_ in latest.values()]
    return {"projects": project_rows,
            "weak": weak[:10],
            "trend": trend_rows,
            "totals": {"projects": len(project_rows), "tasks": len(tasks),
                       "scored": len(all_scores),
                       "avg_score": round(sum(all_scores) / len(all_scores), 1) if all_scores else None,
                       "blocked": blocked, "threshold": MIN_SCORE,
                       "grades": grades},
            "note": "按每个任务的最新一次评分统计；趋势按评分日期聚合。"}
