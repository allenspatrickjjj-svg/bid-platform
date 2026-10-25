"""D-03（Phase 51）— AI 投标与否**建议**（建议 ≠ 决策）。

授权依据：`docs/authorization-decisions-v1.2.md` D-03（用户裁决「AI 可给出 bid/no_bid
建议并预填结论，人工可否决/修改」）。三条硬约束：

1. **建议必须标注来源**：capability / 模型/provider / 生成时间 / 依据字段，
   全部写进建议结果与 AIJob 记录，禁止与人工结论混淆。
2. **人工否决必须留痕**：人工结论与 AI 建议不一致时，审计写
   ``action=veto_ai_suggestion``（同时记 ai / human 两个值），可追溯分歧。
3. **未确认前不得驱动下游**：本模块**只生成建议**，绝不写 ``BidDecision``、
   绝不派发、绝不写 Final；决策仍由 `POST /projects/{id}/decision`（带 ``bid.decision``
   权限、服务端派生 decided_by）唯一产生。

实现要点（不新增权威）：
- 建议落在既有 ``AIJob``（``job_type="decision.suggest"``，状态 ``awaiting_review``），
  不新建表、不做迁移；``job_id`` 即建议 id。
- capability 复用既有已接线能力 ``strategy_suggest``（routing.json 已配置），
  不新增未验证的 capability；语义差异通过 ``purpose=decision_advice`` 标注。
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy.orm import Session

#: 建议任务类型（AIJob.job_type）
JOB_TYPE = "decision.suggest"
#: 复用既有已接线 capability（不新增未配置能力）
CAPABILITY = "strategy_suggest"
#: 建议可视为「可解析结论」的取值
VALID_SUGGESTIONS = ("bid", "no_bid")

_SYSTEM_PROMPT = (
    "你是投标决策的**建议提供者**，不是决策者。请基于给定信息给出投标与否的建议，"
    "并说明依据与风险。严禁虚构招标事实、评分条款、预算或客户信息；"
    "信息不足时必须明确说明「信息不足」，不要编造。"
    "输出必须是 JSON："
    '{"suggestion": "bid|no_bid|unknown", "confidence": "low|medium|high", '
    '"basis": ["..."], "risks": ["..."], "missing_info": ["..."]}'
)


class AdvisorError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _basis_fields(project) -> dict:
    """建议看到的信息清单（用于来源标注，不含正文）。"""
    return {
        "project_id": project.id,
        "name": getattr(project, "name", None),
        "industry": getattr(project, "industry", None),
        "status": getattr(project, "status", None),
        "has_budget": getattr(project, "budget", None) is not None,
    }


def _user_prompt(project) -> str:
    return (
        "# 项目信息（仅以下字段，不得假设其它事实）\n"
        + json.dumps(_basis_fields(project), ensure_ascii=False, indent=2)
        + "\n\n请按约定 JSON 输出；信息不足时把缺口写进 missing_info，"
          "suggestion 用 unknown。"
    )


def _parse_suggestion(text: str) -> tuple[dict | None, str]:
    """尽力解析模型输出；解析失败**如实返回 None**（不猜结论）。"""
    if not text:
        return None, "empty"
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    try:
        data = json.loads(raw)
    except Exception:
        return None, "not_json"
    if not isinstance(data, dict):
        return None, "not_object"
    value = data.get("suggestion")
    if value not in VALID_SUGGESTIONS + ("unknown",):
        return None, "bad_value"
    return data, "ok"


def generate_suggestion(db: Session, tenant_id: int, project, user,
                        ai_service=None) -> dict:
    """生成一条 AI 建议（不产生任何决策/下游动作）。"""
    from job import (AWAITING_REVIEW, RUNNING, create_job, get_job,
                     set_job_result, transition_job)

    svc = ai_service
    if svc is None:
        from ai.service import get_service
        svc = get_service()
    if not svc.is_available(CAPABILITY):
        raise AdvisorError(
            f"capability {CAPABILITY!r} 当前不可用（未配置 / 无路由 / 无密钥）")

    input_data = {"purpose": "decision_advice", "project": _basis_fields(project),
                  "requested_by": f"user:{getattr(user, 'id', None)}"}
    job = create_job(db, tenant_id, job_type=JOB_TYPE, capability=CAPABILITY,
                     input_data=input_data,
                     idempotency_key=f"decision-advice-{project.id}-"
                                     f"{datetime.now().strftime('%Y%m%d%H%M%S')}")
    transition_job(db, job.id, RUNNING)
    try:
        text = svc.generate(CAPABILITY, system_prompt=_SYSTEM_PROMPT,
                            user_prompt=_user_prompt(project),
                            request_id=f"decision-advice-{job.id}",
                            metadata={"purpose": "decision_advice",
                                      "tenant_id": tenant_id,
                                      "project_id": project.id})
    except Exception as exc:
        transition_job(db, job.id, "failed",
                       error_message=f"advisor: {str(exc)[:160]}")
        raise AdvisorError(f"AI 建议生成失败：{exc}", 502) from exc

    parsed, parse_state = _parse_suggestion(text if isinstance(text, str)
                                            else json.dumps(text, ensure_ascii=False))
    result = {
        "suggestion": (parsed or {}).get("suggestion") if parse_state == "ok" else None,
        "confidence": (parsed or {}).get("confidence") if parse_state == "ok" else None,
        "basis": (parsed or {}).get("basis", []) if parse_state == "ok" else [],
        "risks": (parsed or {}).get("risks", []) if parse_state == "ok" else [],
        "missing_info": (parsed or {}).get("missing_info", []) if parse_state == "ok" else [],
        "parse_state": parse_state,
        "raw": None if parse_state == "ok" else str(text)[:2000],
        "source": {
            "kind": "ai_suggestion",
            "capability": CAPABILITY,
            "job_id": job.id,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "purpose": "decision_advice",
            "basis_fields": sorted(_basis_fields(project)),
        },
        "is_decision": False,
        "requires_human_confirmation": True,
    }
    transition_job(db, job.id, AWAITING_REVIEW)
    set_job_result(db, job.id, result)
    return {"job_id": job.id, "state": get_job(db, job.id).status, **result}


def load_suggestion(db: Session, tenant_id: int, job_id: int) -> dict:
    """读取本租户的既有建议（用于人工决策时的对比/否决留痕）。"""
    from job import get_job
    try:
        job = get_job(db, job_id)
    except Exception as exc:
        raise AdvisorError(f"建议不存在: {job_id}", 404) from exc
    if job.tenant_id != tenant_id or job.job_type != JOB_TYPE:
        raise AdvisorError(f"建议不存在: {job_id}", 404)
    try:
        return json.loads(job.result_json or "{}")
    except Exception:
        return {}


def is_veto(decision: str, suggestion: dict | None) -> bool:
    """人工结论是否推翻了**可解析**的 AI 建议。

    无法解析（parse_state != ok / suggestion 为 None）时**不判定为否决**——
    没有可比对象就不该伪造「否决」记录。
    """
    if not suggestion:
        return False
    ai = suggestion.get("suggestion")
    if ai not in VALID_SUGGESTIONS:
        return False
    return ai != decision
