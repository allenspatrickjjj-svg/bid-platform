"""章节级 AI 任务包（Task Package）装配。

定位（对齐「多执行端方案编写」架构）：
不同执行端（平台 AI / 火山豆包 / 中转站 / WorkBuddy / 豆包客户端 / 本地模型）
共用**同一个任务包**，业务侧只创建统一 AI Task，不关心底层是谁执行。
平台负责：项目背景、招标要求、评分策略、技术指标、产品信息、必须响应项、
风险点、格式要求、禁止虚构事项、允许使用的证据来源；
执行端只负责按这些依据成文。

红线：
- 全部为**只读投影**（不写入任何业务表）；
- 租户隔离由查询条件强制（fail closed）；
- 无数据的部分如实置空，绝不推测或填充占位内容；
- 不返回任何密钥或内部实现标识。
"""
from __future__ import annotations

from typing import Any, Dict, List

from proposal_assembler import SECTION_TITLES

from sqlalchemy.orm import Session

# 章节写作的通用约束（对所有执行端一致，写入任务包让 AI 明确边界）
# 评分类别内部值 → 中文（界面与任务包内均不得裸露英文枚举）
CATEGORY_LABELS: Dict[str, str] = {
    "technical": "技术",
    "commercial": "商务",
    "price": "价格",
}

WRITING_RULES: List[str] = [
    "只使用任务包中提供的依据撰写，不得凭空编造项目名称、金额、日期、业绩、认证、参数。",
    "凡任务包未提供的数据，一律写「详见投标文件中的相应证明材料」，不得自行填充。",
    "不承诺无法交付的功能、工期或服务等级。",
    "涉及评分项的段落须显式回应该评分项的得分点，避免泛泛而谈。",
]

FORMAT_REQUIREMENTS: List[str] = [
    "使用中文，书面语，避免口语化表达。",
    "按章节标题分层组织（一、/（一）/ 1.），段落简短、要点化。",
    "技术术语首次出现时给出中文全称，可附英文缩写。",
]

ALLOWED_EVIDENCE_SOURCES: List[str] = [
    "任务包中列出的招标要求与评分项",
    "任务包中列出的产品技术指标",
    "任务包中列出的投标策略与商务条款",
]


def _safe(row: Any, attr: str) -> Any:
    return getattr(row, attr, None) if row is not None else None


def build_section_task_package(
    db: Session,
    tenant_id: int,
    section_task: Any,
    *,
    instruction: str = "",
) -> Dict[str, Any]:
    """装配一个章节的完整写作任务包（只读）。

    ``section_task`` 为 ProposalSectionTask 实例（含 plan / section_type）。
    """
    from models import (
        BizScoreItem,
        CanonicalProduct,
        CanonicalProductSpec,
        ProductSelection,
        Requirement,
        ScoreCard,
        Tender,
        TenderStrategy,
    )

    plan = _safe(section_task, "plan")
    bid_id = _safe(plan, "bid_id")

    # ---- 招标与项目 ----
    tender = (
        db.query(Tender)
        .filter(Tender.id == bid_id, Tender.tenant_id == tenant_id)
        .first()
    )
    tender_block = None
    if tender is not None:
        tender_block = {
            "标题": _safe(tender, "title"),
            "招标编号": _safe(tender, "code"),
            "招标单位": _safe(tender, "tenderer"),
            "预算": _safe(tender, "budget"),
            "投标截止": _safe(tender, "bid_deadline"),
        }

    # ---- 招标要求（必须响应项）----
    requirements = (
        db.query(Requirement)
        .filter(Requirement.tender_id == bid_id, Requirement.tenant_id == tenant_id)
        .all()
    )
    requirement_block = [
        {
            "名称": _safe(r, "name"),
            "类别": _safe(r, "category"),
            "类型": _safe(r, "requirement_type"),
        }
        for r in requirements
    ]

    # ---- 评分项（得分点）----
    cards = (
        db.query(ScoreCard)
        .filter(ScoreCard.tender_id == bid_id, ScoreCard.tenant_id == tenant_id)
        .all()
    )
    card_ids = [c.id for c in cards]
    items = (
        db.query(BizScoreItem)
        .filter(BizScoreItem.score_card_id.in_(card_ids),
                BizScoreItem.tenant_id == tenant_id)
        .all()
        if card_ids
        else []
    )
    # 同一招标可能有多张评分卡，同样条目会重复出现 → 按内容去重，
    # 避免把同一得分点重复塞给执行端（会诱导重复论述）。
    scoring_block: List[Dict[str, Any]] = []
    seen_items = set()
    for s in items:
        key = (_safe(s, "name"), _safe(s, "category"),
               _safe(s, "weight"), _safe(s, "max_score"))
        if key in seen_items:
            continue
        seen_items.add(key)
        scoring_block.append({
            "评分项": _safe(s, "name"),
            "类别": CATEGORY_LABELS.get(str(_safe(s, "category") or ""),
                                      _safe(s, "category")),
            "权重": _safe(s, "weight"),
            "满分": _safe(s, "max_score"),
        })

    # ---- 投标策略 ----
    strategies = (
        db.query(TenderStrategy)
        .filter(TenderStrategy.tender_id == bid_id,
                TenderStrategy.tenant_id == tenant_id)
        .all()
    )
    strategy_block = [
        {
            "维度": _safe(s, "dimension"),
            "策略要点": _safe(s, "content") or _safe(s, "summary"),
        }
        for s in strategies
    ]

    # ---- 产品与技术指标 ----
    products = (
        db.query(CanonicalProduct)
        .filter(CanonicalProduct.tenant_id == tenant_id)
        .all()
    )
    product_ids = [p.id for p in products]
    specs = (
        db.query(CanonicalProductSpec)
        .filter(CanonicalProductSpec.product_id.in_(product_ids),
                CanonicalProductSpec.tenant_id == tenant_id)
        .all()
        if product_ids
        else []
    )
    spec_by_product: Dict[int, List[Dict[str, Any]]] = {}
    for sp in specs:
        spec_by_product.setdefault(sp.product_id, []).append({
            "指标": _safe(sp, "spec_name"),
            "我方值": _safe(sp, "our_value"),
            "招标要求值": _safe(sp, "requirement_value"),
            "匹配状态": _safe(sp, "match_status"),
        })
    product_block = [
        {
            "产品名称": _safe(p, "name"),
            "品牌": _safe(p, "brand"),
            "型号": _safe(p, "model"),
            "技术指标": spec_by_product.get(p.id, []),
        }
        for p in products
    ]

    # ---- 选型结果 ----
    selections = (
        db.query(ProductSelection)
        .filter(ProductSelection.tenant_id == tenant_id)
        .all()
    )
    selection_block = [
        {"选型名称": _safe(s, "name"), "状态": _safe(s, "status")}
        for s in selections
    ]

    section_type = _safe(section_task, "section_type")

    # ---- 编写思路与框架大纲（人工确认后作为执行端的编写依据）----
    outline_block = None
    plan_id = _safe(plan, "plan_id")
    if plan_id is not None:
        try:
            from models_proposal_generation import (
                OUTLINE_CONFIRMED,
                ProposalOutline,
            )
            row = (db.query(ProposalOutline)
                   .filter(ProposalOutline.tenant_id == tenant_id,
                           ProposalOutline.plan_id == plan_id,
                           ProposalOutline.section_type == section_type)
                   .first())
            if row is not None:
                confirmed = (row.status == OUTLINE_CONFIRMED)
                outline_block = {
                    "状态": "已人工确认，按此编写" if confirmed else "草稿（未确认，仅供预览，不作为编写依据）",
                    "编写思路": row.thinking or "",
                    "框架大纲": row.outline or "",
                    "关联评分项": row.score_item_ids or [],
                }
        except Exception:  # noqa: BLE001  大纲读取失败不得影响任务包其余内容
            outline_block = None

    package: Dict[str, Any] = {
        "章节": {
            "类型": SECTION_TITLES.get(str(section_type or ""), section_type),
            "类型代码": section_type,
            "写作要求": (_safe(section_task, "writing_instruction") or ""),
            "补充说明": instruction or "",
        },
        "招标项目": tender_block,
        "必须响应项": requirement_block,
        "评分项": scoring_block,
        "投标策略": strategy_block,
        "编写思路与大纲": outline_block,
        "产品与技术指标": product_block,
        "产品选型": selection_block,
        "写作规则": WRITING_RULES,
        "格式要求": FORMAT_REQUIREMENTS,
        "允许使用的依据": ALLOWED_EVIDENCE_SOURCES,
        "禁止事项": [
            "禁止虚构任何任务包未提供的事实、数据、业绩与承诺",
            "禁止输出内部实现细节、标识符或密钥",
        ],
        # 数据来源声明：便于人工审核追溯
        "数据来源声明": "本任务包由平台从权威数据只读装配；缺失项表示平台尚无该数据，不可臆造。",
    }
    package["prompt"] = render_task_package_prompt(package)
    return package


def render_task_package_prompt(package: Dict[str, Any]) -> str:
    """把任务包渲染为可直接粘贴给任意执行端的中文提示词。

    执行端无关：WorkBuddy / 豆包 / 中转站模型 / 本地模型均可用同一段文本。
    """

    def lines(title: str, rows: List[Dict[str, Any]]) -> List[str]:
        if not rows:
            return [f"【{title}】平台暂无数据，请勿编造。"]
        out = [f"【{title}】"]
        for r in rows:
            parts = [f"{k}：{v}" for k, v in r.items()
                     if v not in (None, "", [], {})]
            if parts:
                out.append("- " + "；".join(str(p) for p in parts))
        return out

    sec = package.get("章节") or {}
    buf: List[str] = []
    buf.append(f"请撰写投标方案的「{sec.get('类型') or '指定章节'}」。")
    if sec.get("写作要求"):
        buf.append(f"章节写作要求：{sec['写作要求']}")
    if sec.get("补充说明"):
        buf.append(f"补充说明：{sec['补充说明']}")
    buf.append("")

    tender = package.get("招标项目")
    if tender:
        buf.append("【招标项目】")
        buf.append("；".join(f"{k}：{v}" for k, v in tender.items()
                            if v not in (None, "", [])))
        buf.append("")
    else:
        buf.append("【招标项目】平台暂无数据，请勿编造。")
        buf.append("")

    for title, key in (("必须响应项", "必须响应项"),
                       ("评分项", "评分项"),
                       ("投标策略", "投标策略"),
                       ("产品与技术指标", "产品与技术指标"),
                       ("产品选型", "产品选型")):
        buf.extend(lines(title, package.get(key) or []))
        buf.append("")

    ob = package.get("编写思路与大纲")
    if ob:
        buf.append(f"【编写思路与大纲】{ob.get('状态') or ''}")
        if ob.get("编写思路"):
            buf.append(ob["编写思路"])
        if ob.get("框架大纲"):
            buf.append("")
            buf.append("框架大纲：")
            buf.append(ob["框架大纲"])
        buf.append("")
    else:
        buf.append("【编写思路与大纲】本章节尚未生成或确认编写思路与大纲，"
                   "请按通用投标方案结构编写，并显式回应评分项。")
        buf.append("")

    buf.append("【写作规则】")
    buf.extend(f"- {r}" for r in package.get("写作规则", []))
    buf.append("【格式要求】")
    buf.extend(f"- {r}" for r in package.get("格式要求", []))
    buf.append("【禁止事项】")
    buf.extend(f"- {r}" for r in package.get("禁止事项", []))
    buf.append("【允许使用的依据】")
    buf.extend(f"- {r}" for r in package.get("允许使用的依据", []))
    buf.append("")
    buf.append(package.get("数据来源声明", ""))
    return "\n".join(buf)
