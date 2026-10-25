"""D-02（Phase 50）— 平台内置官方模板包（章节骨架 + 写作指引）。

授权依据：`docs/authorization-decisions-v1.2.md` D-02（用户裁决「内置官方模板包」，
由工程侧起草模板正文，标注为平台预置，可被客户覆盖/派生）。

**内容红线（D-02 明示）**：不得虚构具体招标事实、评分条款或客户信息。
因此本包只提供：
- 章节骨架（结构，不含任何具体项目事实）；
- 每章的**写作指引**（该怎么写、要引用什么证据、常见失分点），
  一律使用「按招标文件要求」「以实际证明材料为准」这类指向性表述，
  **不写任何分值、金额、工期天数、客户名称、地域限定**。

使用方式：
- `list_builtin_templates()` / `get_builtin_template(code)` —— 只读目录，与数据库无关；
- `adopt_template(db, tenant_id, code, actor)` —— 把内置模板**采纳**为租户模板
  （写入既有 `solution_templates` 表，source=platform_builtin，记录 forked_from_code），
  此后客户可自行修改/派生（覆盖即改自己的副本，不影响内置包）。
"""
from __future__ import annotations

import copy
import json
from typing import Iterable

from sqlalchemy.orm import Session

SOURCE_BUILTIN = "platform_builtin"

#: 内置模板包（唯一事实来源，随代码发布；不写库、不依赖租户）。
BUILTIN_TEMPLATES: list[dict] = [
    {
        "code": "tech-solution-standard",
        "name": "技术方案（标准结构）",
        "template_type": "技术方案",
        "industry": "",
        "summary": "通用技术方案骨架：从需求理解到运维交付的完整闭环，"
                   "强调逐条响应的可追溯性。",
        "chapters": [
            {
                "title": "项目理解与需求分析",
                "sections": ["项目背景与建设目标", "招标范围与边界", "需求逐条理解",
                             "关键约束与假设"],
                "guide": "逐条复述招标文件的要求并给出响应结论；不确定处标注「需澄清」，"
                         "不得替招标人补全未写明的内容。引用需求编号以便评审核对。",
            },
            {
                "title": "总体技术方案",
                "sections": ["总体思路", "技术路线选型", "方案与需求的对应关系"],
                "guide": "先给结论再给依据；选型必须说明替代方案与不选的理由；"
                         "所有指标口径与招标文件保持一致，不自造指标。",
            },
            {
                "title": "系统架构与关键技术",
                "sections": ["逻辑架构", "数据架构", "集成与接口", "关键技术点"],
                "guide": "用架构图 + 文字说明；接口需写明交互双方与协议；"
                         "关键技术点应能对应到可验证的实现或案例证据。",
            },
            {
                "title": "实施计划与组织",
                "sections": ["实施阶段划分", "里程碑与交付物", "项目组织与职责", "沟通机制"],
                "guide": "阶段划分以交付物为锚点；组织表写清角色与决策权限；"
                         "工期与人力以招标文件要求与内部确认结果为准，"
                         "不承诺未经确认的数字。",
            },
            {
                "title": "质量与安全保障",
                "sections": ["质量保证体系", "测试与验收方法", "安全与合规措施",
                             "变更与风险管理"],
                "guide": "验收方法要与招标文件的验收条款对齐；安全措施须可落地（谁做、何时做、留什么证据）。",
            },
            {
                "title": "运维与服务",
                "sections": ["运维范围", "服务响应机制", "备件与工具", "持续改进"],
                "guide": "服务响应按招标文件约定表述；未约定的用「按合同约定」，"
                         "不自行承诺时限数字作为既定事实。",
            },
            {
                "title": "培训与知识转移",
                "sections": ["培训对象与内容", "培训方式", "知识转移清单"],
                "guide": "区分「操作培训」与「运维培训」；交付物列清单（手册、录屏、题库）便于核对；"
                         "培训范围以招标文件与合同约定为准。",
            },
            {
                "title": "附录",
                "sections": ["需求响应表", "偏离表", "证明材料索引"],
                "guide": "响应表逐条对应招标编号；偏离表只列真实偏离并说明影响与补救；"
                         "证明材料索引须能定位到具体页码/文件，作为可核验证据。",
            },
        ],
    },
    {
        "code": "commercial-solution-standard",
        "name": "商务方案（标准结构）",
        "template_type": "商务方案",
        "industry": "",
        "summary": "通用商务方案骨架：资格、响应、履约能力与合规承诺，"
                   "以「可核验」为组织原则。",
        "chapters": [
            {
                "title": "投标人资格与资质",
                "sections": ["主体资格", "资质证书", "财务状况", "信用与合规记录"],
                "guide": "按招标文件的资格条件顺序逐条对应；证书写清有效期与发证机构；"
                         "不使用无法核验的表述。",
            },
            {
                "title": "商务响应与偏离",
                "sections": ["商务条款响应", "付款与结算方式响应", "偏离说明"],
                "guide": "逐条引用招标条款编号并给出「响应/偏离/需澄清」结论；"
                         "偏离必须说明原因与替代方案，并以合同约定为最终口径。",
            },
            {
                "title": "履约能力与业绩",
                "sections": ["同类项目经验", "履约保障措施", "分包与外协说明"],
                "guide": "业绩以合同/验收材料为准并注明可核验方式；"
                         "**不得罗列未经授权的客户名称**，必要时以「某行业客户」表述。",
            },
            {
                "title": "项目管理与团队",
                "sections": ["项目组织", "关键人员", "人员保障机制"],
                "guide": "人员表写明角色与职责边界；简历信息以本人授权为准，"
                         "不写入未获授权的个人信息。",
            },
            {
                "title": "风险与合规",
                "sections": ["商务风险识别", "廉洁与保密承诺", "争议解决"],
                "guide": "风险要写「触发条件—影响—应对」；承诺条款不得超出公司可承受范围，"
                         "需内部授权确认后再定稿，并与合同约定保持一致。",
            },
            {
                "title": "服务承诺",
                "sections": ["服务范围承诺", "售后与质保承诺", "违约与补救"],
                "guide": "承诺与合同条款一致；未明确的时限用「按合同约定」，"
                         "不自行加码为既定事实。",
            },
        ],
    },
    {
        "code": "ops-service-standard",
        "name": "服务与运维方案（标准结构）",
        "template_type": "服务方案",
        "industry": "",
        "summary": "通用运维服务骨架：范围—体系—响应—持续改进，"
                   "适合作为 SLA 类响应的结构化底稿。",
        "chapters": [
            {
                "title": "服务范围与边界",
                "sections": ["服务对象与范围", "服务边界与除外责任", "服务目录"],
                "guide": "范围与除外责任成对出现，避免后续扯皮；服务目录按条目化表述，"
                         "边界以招标文件与合同约定为准。",
            },
            {
                "title": "服务体系与流程",
                "sections": ["组织与角色", "事件/问题/变更流程", "知识库与文档"],
                "guide": "流程写清输入、动作、输出与责任人；与本项目实际团队对应，不虚构岗位；"
                         "流程节点须可被合同约定的验收方式核验。",
            },
            {
                "title": "响应与升级机制",
                "sections": ["受理渠道", "分级与升级", "重大事件处置"],
                "guide": "分级口径与招标文件一致；时限未约定则写「按合同约定」，"
                         "不把它写成既定数字。",
            },
            {
                "title": "工具与备件",
                "sections": ["监控与巡检工具", "备品备件策略", "工具清单"],
                "guide": "只列真实具备的工具与备件；外购项注明来源与到位条件，"
                         "并提供可核验的清单或授权证明。",
            },
            {
                "title": "持续改进与报告",
                "sections": ["服务报告机制", "指标回顾", "改进闭环"],
                "guide": "报告周期与内容按合同约定；指标回顾需说明数据来源，不虚构达成率。",
            },
        ],
    },
]

_BY_CODE = {t["code"]: t for t in BUILTIN_TEMPLATES}


class BuiltinTemplateError(Exception):
    pass


def list_builtin_templates() -> list[dict]:
    """只读目录（不含正文），供前端选择器使用。"""
    return [
        {"code": t["code"], "name": t["name"], "template_type": t["template_type"],
         "industry": t["industry"], "summary": t["summary"],
         "chapter_count": len(t["chapters"]), "source": SOURCE_BUILTIN}
        for t in BUILTIN_TEMPLATES
    ]


def get_builtin_template(code: str) -> dict:
    tpl = _BY_CODE.get(code)
    if tpl is None:
        raise BuiltinTemplateError(f"内置模板不存在: {code}")
    out = copy.deepcopy(tpl)
    out["source"] = SOURCE_BUILTIN
    return out


def _structure_payload(tpl: dict) -> str:
    """落库格式：chapters 内嵌写作指引（复用既有 chapter_structure JSON 列，免迁移）。"""
    return json.dumps(
        {"source": SOURCE_BUILTIN,
         "summary": tpl["summary"],
         "chapters": tpl["chapters"]},
        ensure_ascii=False)


def adopt_template(db: Session, tenant_id: int, code: str, actor=None,
                   template_code: str | None = None):
    """把内置模板采纳为**本租户**模板（可后续自行修改，不影响内置包）。

    幂等：同租户同 code 已采纳 → 直接返回既有行（不重复插入）。
    """
    from models_bid_knowledge import SolutionTemplate

    tpl = _BY_CODE.get(code)
    if tpl is None:
        raise BuiltinTemplateError(f"内置模板不存在: {code}")

    target_code = template_code or code
    existing = (db.query(SolutionTemplate)
                .filter_by(tenant_id=tenant_id, template_code=target_code).first())
    if existing is not None:
        return existing, False

    row = SolutionTemplate(
        tenant_id=tenant_id,
        template_code=target_code,
        template_type=tpl["template_type"],
        industry=tpl["industry"],
        technical_direction="",
        chapter_structure=_structure_payload(tpl),
        usage_count=0,
        # 采纳 = 已由人工选择，但仍需人工在项目内确认后再使用（不冒充“已评审”）
        human_approval_state="PENDING",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, True


def template_codes() -> Iterable[str]:
    return tuple(_BY_CODE)
