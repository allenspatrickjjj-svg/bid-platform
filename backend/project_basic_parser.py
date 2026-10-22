"""项目基础信息智能解析（确定性抽取，不做推测）。

场景：用户把招标文件/公告里的零散信息整段粘贴进来，平台自动抽出
项目名称、编号、开标时间、招标单位、代理单位、拦标价等字段并回填表单
（类比「智能地址识别」把一段文本拆成收件人/电话/地址）。

设计红线：
- **只抽取文本中真实出现的内容**，抽不到就是抽不到（列入 missing），
  绝不根据常识补全、绝不臆造金额或日期；
- 每个字段附带**原文证据片段**，用户一眼可核对，抽错可手改；
- 纯确定性（正则 + 规则），不依赖任何 AI 调用；
  因此离线可用、可单测、结果稳定可复现。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# 字段定义：(字段名, 中文标签, 可能的键名别名)
FIELD_SPECS: List[Tuple[str, str, List[str]]] = [
    ("name", "项目名称", ["项目名称", "招标项目名称", "项目名", "采购项目名称", "项目名称（全称）"]),
    ("project_code", "项目编号", ["项目编号", "招标编号", "采购编号", "标段编号"]),
    ("tenderer", "招标单位", ["招标单位", "招标人", "采购人", "采购单位", "建设单位", "招标人名称"]),
    ("agency", "代理机构", ["代理机构", "招标代理", "代理机构名称", "采购代理机构"]),
    ("open_time", "开标时间", ["开标时间", "开标日期", "开启时间"]),
    ("deadline", "投标截止时间", ["投标截止时间", "响应文件递交截止时间", "递交截止时间", "投标截止"]),
    ("bid_ceiling", "拦标价", ["拦标价", "最高限价", "控制价", "最高投标限价", "采购预算金额"]),
    ("budget", "项目预算", ["项目预算", "预算金额", "总投资", "项目总投资"]),
    ("owner", "项目负责人", ["项目负责人", "联系人", "项目联系人"]),
    ("scale", "建设规模", ["建设规模", "项目规模", "采购内容", "建设内容"]),
]

_SEPARATORS = "：:＝=\\s"
# 键名后允许出现的前导噪声（空格/全角空格/制表符）
_KEY_GAP = "[：:\\s]*"


def _aliases_regex(aliases: List[str]) -> str:
    # 长别名优先，避免「项目编号」被「项目」截断
    ordered = sorted(aliases, key=len, reverse=True)
    return "|".join(re.escape(a) for a in ordered)


# 键名前允许的噪声：编号（1. / （1）/ 一、）或项目符号、全角空格。
# 注意：**不能带 ^ 锚点**（未启用 MULTILINE 时 ^ 只匹配字符串开头，
# 会导致除首行外的所有行都匹配不到 —— 这是踩过的真实 bug）。
_LINE_PREFIX = r"[\s\u3000]*(?:[（(]?\d+[)）.][\s、.]*|[-•·*][\s]*)?"
# 键名后允许的分隔符：全角/半角冒号、等号、空格、制表符
_KEY_GAP = r"[：:=\s\u3000\t]*"


def _clean_value(raw: str) -> str:
    v = raw.strip()
    v = v.strip("。;；,，、")
    # 去掉值中残留的行首编号/符号（如「1. 某公司」→「某公司」）
    v = re.sub(r"^[\s\u3000]*[（(]?\d+[)）.][\s]*", "", v)
    v = re.sub(r"[\s\u3000]+", " ", v)
    return v.strip()


def _normalize_datetime(v: str) -> str:
    """把常见中文日期归一化到 YYYY-MM-DD 或 YYYY-MM-DD HH:MM。"""
    s = v.strip()
    m = re.search(
        r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?"
        r"(?:\s*(\d{1,2})\s*[:：时]\s*(\d{1,2}))?", s)
    if not m:
        return s
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    base = f"{y}-{mo:02d}-{d:02d}"
    if m.group(4) and m.group(5):
        return f"{base} {int(m.group(4)):02d}:{int(m.group(5)):02d}"
    return base


_AMOUNT_UNIT_WAN = re.compile(r"(万元|万)")
_AMOUNT_UNIT_YUAN = re.compile(r"(元|人民币)")


def _normalize_amount(v: str) -> Optional[float]:
    """抽取金额（数值），统一折算为**万元**；无法判定则返回 None。"""
    s = v.replace(",", "").replace("，", "")
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    num = float(m.group(1))
    if _AMOUNT_UNIT_YUAN.search(s) and not _AMOUNT_UNIT_WAN.search(s):
        # 「元」→ 万元（1 万 = 10000）
        return round(num / 10000.0, 6)
    return num  # 万元 或无单位（按万元记，属于招标文件常见口径）


def parse_project_basic_info(text: str) -> Dict[str, Any]:
    """从一段自由文本中抽取项目基础信息。

    返回：
      - fields: 抽到的字段（已归一化；金额单位为万元、日期为 YYYY-MM-DD[ HH:MM]）
      - evidence: 每个字段命中的原文片段（供人工核对）
      - missing: 未抽到的字段标签列表
      - unmatched_sample: 未能识别的前若干行（提示用户可手工补充）
    """
    src = (text or "").strip()
    fields: Dict[str, Any] = {}
    evidence: Dict[str, str] = {}

    if not src:
        return {
            "fields": {}, "evidence": {}, "ok": False,
            "missing": [label for _k, label, _a in FIELD_SPECS],
            "message": "输入为空，未解析出任何字段",
        }

    for key, _label, aliases in FIELD_SPECS:
        # 允许键名出现在行首噪声（编号/符号）之后，适配整份文档的排版
        pattern = re.compile(
            r"(?:%s)(?:%s)%s([^\n\r]+)"
            % (_LINE_PREFIX, _aliases_regex(aliases), _KEY_GAP))
        m = pattern.search(src)
        if not m:
            continue
        raw = _clean_value(m.group(1))
        if not raw:
            continue
        value: Any = raw
        if key in ("open_time", "deadline"):
            value = _normalize_datetime(raw)
        elif key in ("bid_ceiling", "budget"):
            num = _normalize_amount(raw)
            if num is None:
                continue
            value = num
            evidence[key] = m.group(0).strip()
            fields[key] = value
            continue
        evidence[key] = m.group(0).strip()
        fields[key] = value

    # 未被任何字段命中的行（取前 3 行，提示人工补充）
    hit_spans = [m.span() for m in
                 [re.compile(r"(?:%s)%s([^\n\r]+)" % (_aliases_regex(aliases), _KEY_GAP))
                  .search(src) for _k, _l, aliases in FIELD_SPECS] if m]
    lines = [ln.strip() for ln in src.splitlines() if ln.strip()]
    unmatched: List[str] = []
    for ln in lines:
        if any(re.search(r"(?:%s)" % _aliases_regex(aliases), ln)
               for _k, _l, aliases in FIELD_SPECS):
            continue
        unmatched.append(ln)
        if len(unmatched) >= 3:
            break

    missing = [label for key, label, _a in FIELD_SPECS if key not in fields]
    return {
        "ok": bool(fields),
        "fields": fields,
        "evidence": evidence,
        "missing": missing,
        "unmatched_sample": unmatched,
        "message": ("已解析出 %d 个字段，请核对后使用；未识别项请手工填写"
                    % len(fields)) if fields else "未能从文本中识别出项目基础信息字段",
    }
