"""飞轮评审/仿真示范数据（幂等种子）。

目的
----
V1.0-27 让飞轮编排在只传 tender_id 时自动挂接招标最新方案，从而跑通
Ops → AI Review → Score Simulation。但既有 demo 方案（sol1/sol2）是空壳：
无章节正文、无 Requirement / ScoreItem 映射，导致规则评审只产出占位 issue、
仿真 expected_score=0.0。本种子造一个【自包含的富数据示范招标】，让：

  - AI Review（10 维确定性规则检查）产出真实的改进项 issue；
  - Score Simulation 产出非零预计得分、得分区间、失分项与提升建议。

设计（诚实、可解释，不人为制造高危/禁限问题）
--------------------------------------------
  - 方案整体健康：有章节正文、有商务说明、映射 6 条要求 + 5 个评分项、
    正文覆盖绝大部分要求 → 覆盖率/完整性/格式/一致性/禁限等检查均通过。
  - 留 1 个真实改进项：要求「近三年同类项目业绩」已映射但正文未体现
    → parameter 检查产 1 条 medium issue（合理的待补强项）。
  - 2 个低分评分项（自主可控、售后服务 current < max*0.5）
    → 仿真失分项 + 提升建议非空，expected_score 为非零真实值。

幂等
----
以租户 code + 招标 code 为幂等键，已存在则直接返回（不重复造数）。
可独立运行：`python demo_flywheel.py`，也可由 main 启动时 ensure_* 调用。

安全
----
全部走服务层（tender/scoring/solution），携带 tenant_id，受跨租户校验约束；
不直接写业务表（仅对 BizScoreItem.current_score 这一 AI 推荐分字段赋值）。
"""
from __future__ import annotations

import logging

from database import Base, SessionLocal, engine
from models import BizScoreItem
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
import solution as solution_service

logger = logging.getLogger("demo_flywheel")

DEMO_TENANT_CODE = "mcp-demo"
DEMO_TENANT_NAME = "MCP 演示租户"
DEMO_TENDER_CODE = "DEMO-FLY-001"
DEMO_TENDER_TITLE = "智慧城市政务云平台示范项目（评审·仿真演示）"


# ----------------------------------------------------------------------
# 示范数据内容
# ----------------------------------------------------------------------

# 招标要求：(name, category, requirement_type, content)
REQUIREMENTS = [
    ("等保三级安全合规", "technical", "must",
     "整体技术架构须符合网络安全等级保护三级要求，提供安全保障体系设计。"),
    ("云资源池规模", "technical", "must",
     "新建云资源池不低于 1200 核 vCPU / 4.8TB 内存 / 2.5PB 存储。"),
    ("国产化率要求", "technical", "must",
     "关键软硬件自主可控，国产化率不低于 60%，提供信创适配证明。"),
    ("售后服务响应", "business", "must",
     "提供 7×24 小时运维服务，故障 2 小时到场，配备本地备件库。"),
    ("近三年同类项目业绩", "business", "should",
     "投标人须提供近三年同类政务云项目业绩证明。"),
    ("投标报价竞争力", "price", "must",
     "投标报价合理且具备市场竞争力，需附分项报价测算依据。"),
]

# 评分项：(name, category, weight, max_score, current_score, 关联要求下标)
# weight 之和 = 1.0；max_score 之和 = 100。
SCORE_ITEMS = [
    ("技术方案", "technical", 0.30, 20.0, 17.0, 0),   # 等保三级
    ("技术指标响应", "technical", 0.25, 20.0, 18.0, 1),  # 云资源池
    ("自主可控", "technical", 0.15, 15.0, 6.0, 2),    # 国产化率（低分→失分项）
    ("售后服务", "business", 0.15, 15.0, 5.0, 3),     # 售后（低分→失分项）
    ("投标报价", "price", 0.15, 30.0, 25.0, 5),       # 报价
]

# 方案章节 → 小节 → 正文（正文刻意覆盖要求名，唯独不含「近三年同类项目业绩」）
CHAPTERS = [
    ("技术方案", [
        ("1.1 总体架构与安全合规",
         "本方案采用自主可控的云平台总体架构，面向某市政务云建设。"
         "针对等保三级安全合规要求，安全体系严格遵循网络安全等级保护三级标准，"
         "涵盖物理、网络、主机、应用、数据五层防护与统一安全管理中心，"
         "并提供完整的安全保障体系设计与测评配合承诺。"
         "在云资源池规模方面，按 1200 核 vCPU、4.8TB 内存、2.5PB 分布式存储规划，"
         "配套核心交换与下一代防火墙，满足全市 40 余部门业务系统上云。"),
        ("1.2 自主可控方案",
         "针对国产化率要求，关键软硬件优先选用国产产品，计算节点搭载国产 CPU 与"
         "国产操作系统（麒麟/统信），国产化率经测算不低于 60%，"
         "并提供信创生态适配清单与第三方检测报告，确保自主可控指标可核查、可验收。"),
    ]),
    ("商务方案", [
        ("2.1 售后服务体系",
         "针对售后服务响应要求，提供 7×24 小时全天候运维服务，承诺故障 2 小时到场，"
         "在本市设立本地化服务团队与备件库，保障业务连续性。"),
        ("2.2 投标报价",
         "投标报价基于资源池建设、安全设备与三年运维服务分项测算，"
         "在保证毛利合理的前提下报价具备市场竞争力，附明细报价表与下浮说明。"),
    ]),
    ("项目业绩", [
        ("3.1 同类项目经验",
         "公司长期从事政务云与数据中心集成业务，拥有专业的实施与运维团队，"
         "具备大型云平台项目的交付能力与质量管理体系。"),
    ]),
]

# 要求 → 小节 的映射（要求下标 -> 章节下标/小节下标）；业绩要求(4)映射到业绩小节
# 评分项通过 SCORE_ITEMS 里的要求下标关联，map 时一并挂 score_item_id。
REQ_TO_SECTION = {
    0: (0, 0),   # 等保三级 -> 技术方案/1.1
    1: (0, 0),   # 云资源池 -> 技术方案/1.1
    2: (0, 1),   # 国产化率 -> 技术方案/1.2
    3: (1, 0),   # 售后     -> 商务方案/2.1
    5: (1, 1),   # 报价     -> 商务方案/2.2
    4: (2, 0),   # 业绩     -> 项目业绩/3.1（正文未体现 → medium 改进项）
}


def build_flywheel_demo(db) -> dict:
    """在给定会话上幂等创建飞轮示范数据（核心逻辑，便于测试注入隔离库）。

    返回 {created, tenant_id, tender_id, solution_id}。已存在（租户 code +
    招标 code 命中）则 created=False，不重复造数。
    """
    tenant = tenant_service.get_tenant_by_code(db, DEMO_TENANT_CODE)
    if tenant is None:
        tenant = tenant_service.create_tenant(
            db, DEMO_TENANT_CODE, DEMO_TENANT_NAME,
            "飞轮评审/仿真示范租户")
    tid = tenant.id

    existing = (db.query(tender_service.Tender)
                .filter(tender_service.Tender.tenant_id == tid,
                        tender_service.Tender.code == DEMO_TENDER_CODE)
                .first())
    if existing is not None:
        return {"created": False, "tenant_id": tid,
                "tender_id": existing.id, "solution_id": None}

    # ---- 招标 ----
    tdr = tender_service.create_tender(
        db, tid, DEMO_TENDER_TITLE, code=DEMO_TENDER_CODE,
        tenderer="某市大数据管理局", agency="某省招标代理有限公司",
        budget=1280.0, bid_deadline="2026-09-20 10:00",
        open_time="2026-09-20 10:30")

    # ---- 招标要求 ----
    reqs = []
    for name, cat, rtype, content in REQUIREMENTS:
        reqs.append(tender_service.add_requirement(
            db, tid, tdr.id, name, category=cat,
            requirement_type=rtype, content=content,
            source_ref="招标文件 · 示范"))

    # ---- 评分卡 + 评分项 ----
    card = scoring_service.create_score_card(
        db, tid, tdr.id, "评审评分卡（示范）",
        description="飞轮评分仿真示范用评分卡", total_score=100.0)
    items = []
    for name, cat, w, max_s, cur_s, req_idx in SCORE_ITEMS:
        it = scoring_service.add_score_item(
            db, tid, card.id, name, category=cat,
            weight=w, max_score=max_s,
            requirement_id=reqs[req_idx].id, target_score=max_s)
        # current_score 为 AI 推荐当前得分（add_score_item 不含此参，单独赋值）
        it.current_score = cur_s
        it.status = "scored"
        db.add(it)
        db.commit()
        db.refresh(it)
        items.append(it)

    # ---- 方案 + 章节/小节 + 正文 ----
    sol = solution_service.create_solution(
        db, tid, tdr.id, "政务云投标方案（示范）",
        description="面向智慧城市政务云项目的完整投标方案，含技术与商务分册，"
                    "用于演示 AI 评审与评分仿真全流程。")
    section_ids: dict[tuple[int, int], int] = {}
    for ci, (ch_title, sections) in enumerate(CHAPTERS):
        ch = solution_service.add_chapter(db, tid, sol.id, ch_title,
                                          order_index=ci)
        for si, (sec_title, _body) in enumerate(sections):
            sec = solution_service.add_section(db, tid, ch.id, sec_title,
                                               order_index=si)
            section_ids[(ci, si)] = sec.id

    # 写入小节正文（版本化 AI 草稿）
    for ci, (_ch_title, sections) in enumerate(CHAPTERS):
        for si, (_sec_title, body) in enumerate(sections):
            solution_service.write_content(
                db, tid, sol.id, section_ids[(ci, si)],
                body, "ai_draft", source="ai")

    # ---- Requirement Mapping（要求 + 评分项 挂到小节）----
    # 评分项 -> 要求下标（与 SCORE_ITEMS 末尾一致）
    item_by_req_idx = {req_idx: it for it, (_n, _c, _w, _m, _cur, req_idx)
                       in zip(items, SCORE_ITEMS)}
    for req_idx, (ci, si) in REQ_TO_SECTION.items():
        score_item = item_by_req_idx.get(req_idx)
        solution_service.map_requirement(
            db, tid, sol.id, section_ids[(ci, si)], reqs[req_idx].id,
            score_item_id=score_item.id if score_item is not None else None)

    logger.info("飞轮示范数据已创建：tenant=%s tender=%s solution=%s",
                tid, tdr.id, sol.id)
    return {"created": True, "tenant_id": tid,
            "tender_id": tdr.id, "solution_id": sol.id}


def ensure_flywheel_demo() -> dict:
    """启动/脚本入口：建表并在默认引擎上幂等创建飞轮示范数据。"""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        return build_flywheel_demo(db)
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = ensure_flywheel_demo()
    print("飞轮示范数据：", result)
