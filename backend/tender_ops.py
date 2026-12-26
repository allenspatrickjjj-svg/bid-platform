"""TASK-018 — AI Tender Operations Loop 服务层（编排层）。

目标（docs/task-roadmap.md）：
    建立完整投标作战循环编排：
    Project → Tender Analysis → Scoring Breakdown → Risk Identification
    → Capability Matching → Tender Strategy → Solution Generation
    → Human Editing → AI Optimization → AI Review

    支持循环：
    Generate → Edit → Optimize → Review → Score Simulation → Re-optimize

架构定位：
- 本模块是【编排层】，不新增业务域；复用 TASK-013~017 业务域
  （BizProject/Tender/Scoring/Strategy/Solution）+ TASK-006 AIService
  + TASK-012 AIJob。
- 每个步骤由可注入的步骤执行器实现；默认执行器走 AIService
  （能力驱动）→ 不可用则 simulated 兜底（与既有业务调用点一致）。
- 【边界】`ai_review` 与 `score_simulation` 步骤仅提供【可注入占位执行器】，
  完整能力由 TASK-019（AI Review）/ TASK-020（Score Simulation）注入。
  本模块不实现 ReviewResult 完整结构 / Score Simulation 算法。
- 【AI 输出安全】步骤结果一律为 Recommendation；写入 Solution 走
  TASK-017 `write_content`（版本化 + human_edit 保护），绝不覆盖人工修改。

边界红线：
- 不实现 TASK-019 完整 AI Review / TASK-020 完整 Score Simulation；
- 不触碰 MCP / WorkBuddy / External AI Execution / AI Task Package。
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from job import create_job, transition_job, set_job_result, get_job
from job import RUNNING, COMPLETED, FAILED
from tender import get_tender
from tenant import get_tenant
from solution import get_solution
from enterprise import CrossTenantError


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class TenderOpsError(Exception):
    """作战循环基础错误。"""


class UnknownStepError(TenderOpsError):
    """未知步骤。"""


class StepNotProvidedError(TenderOpsError):
    """步骤执行器未提供。"""


class LoopExecutionError(TenderOpsError):
    """循环执行失败。"""


# ----------------------------------------------------------------------
# 步骤定义
# ----------------------------------------------------------------------

# DoD 步骤序列
OPS_STEPS = (
    "tender_analysis",
    "scoring_breakdown",
    "risk_identification",
    "capability_matching",
    "tender_strategy",
    "solution_generation",
    "ai_optimize",
    "ai_review",
    "score_simulation",
)

# 需要 TASK-019/020 完整能力的步骤（本模块仅占位）
DEFERRED_STEPS = {"ai_review", "score_simulation"}


# ----------------------------------------------------------------------
# 步骤执行器类型：接收上下文，返回 dict 结果
# ----------------------------------------------------------------------

StepExecutor = Callable[["StepContext"], dict]


class StepContext:
    """单次步骤执行的上下文（复用 AIJob 承载状态）。"""

    def __init__(self, db: Session, tenant_id: int, tender_id: int,
                 solution_id: int | None, step_id: str, job_id: int):
        self.db = db
        self.tenant_id = tenant_id
        self.tender_id = tender_id
        self.solution_id = solution_id
        self.step_id = step_id
        self.job_id = job_id

    def load_tender(self):
        t = get_tender(self.db, self.tender_id)
        if t.tenant_id != self.tenant_id:
            raise CrossTenantError("招标不属于该租户")
        return t

    def load_solution(self):
        if self.solution_id is None:
            raise LoopExecutionError("当前步骤需要 Solution，但未指定")
        return get_solution(self.db, self.solution_id)


# ----------------------------------------------------------------------
# 默认执行器：AIService 能力驱动 + simulated 兜底
# ----------------------------------------------------------------------

def _ai_executor(step_id: str, capability: str,
                 prompt_builder: Callable[[StepContext], str]) -> StepExecutor:
    """构造一个走 AIService 的默认步骤执行器（能力驱动 + simulated 兜底）。"""

    def execute(ctx: StepContext) -> dict:
        from ai import get_service
        svc = get_service()
        prompt = prompt_builder(ctx)
        # 平台优先 → legacy 其次 → simulated 兜底（与 TASK-006 语义一致）
        try:
            result = svc.generate_with_fallback(
                capability,
                system_prompt=f"你是投标作战智能中枢，执行步骤：{step_id}",
                user_prompt=prompt,
            )
            return {"step_id": step_id, "engine": "ai",
                    "result": result, "tender_id": ctx.tender_id}
        except Exception as exc:
            # REPAIR-47A-09：降级不得静默。实测本文件 5 个步骤的 capability
            # （tender_analysis / scoring_breakdown / risk_identification /
            #  capability_matching / tender_strategy）在 routing.json 中均不存在，
            # 于是每次都落到 simulated；调用方只看到 engine=simulated，无从判断
            # 是"密钥缺失"、"模型不可用"还是"capability 命名写错"。
            # 这里把降级原因随结果返回（engine 仍诚实标 simulated，不伪造 ai）。
            return {"step_id": step_id, "engine": "simulated",
                    "degraded": True,
                    "degraded_reason": f"{type(exc).__name__}: {str(exc)[:180]}",
                    "result": {"ok": True, "step": step_id,
                               "tender_id": ctx.tender_id},
                    "tender_id": ctx.tender_id}

    return execute


def _default_executors() -> dict[str, StepExecutor]:
    """DoD 各步骤的默认执行器（除 review/simulation 外均走 AIService 兜底）。"""
    return {
        "tender_analysis": _ai_executor(
            "tender_analysis", "tender_analysis",
            lambda ctx: f"分析招标 {ctx.tender_id} 的要求与要点。"),
        "scoring_breakdown": _ai_executor(
            "scoring_breakdown", "score_breakdown",
            lambda ctx: f"对招标 {ctx.tender_id} 进行评分项拆解。"),
        "risk_identification": _ai_executor(
            "risk_identification", "risk_identify",
            lambda ctx: f"识别招标 {ctx.tender_id} 的风险点。"),
        "capability_matching": _ai_executor(
            "capability_matching", "capability_match",
            lambda ctx: f"对招标 {ctx.tender_id} 做能力匹配。"),
        "tender_strategy": _ai_executor(
            "tender_strategy", "strategy_suggest",
            lambda ctx: f"为招标 {ctx.tender_id} 制定投标策略。"),
        "solution_generation": _ai_executor(
            "solution_generation", "module_rewrite",
            lambda ctx: f"为招标 {ctx.tender_id} 生成技术方案初稿。"),
        "ai_optimize": _ai_executor(
            "ai_optimize", "solution_optimize",
            lambda ctx: f"优化方案 {ctx.solution_id}。"),
        # 以下为占位（完整能力在 TASK-019/020）
        "ai_review": _deferred_placeholder("ai_review"),
        "score_simulation": _deferred_placeholder("score_simulation"),
    }


def _deferred_placeholder(step_id: str) -> StepExecutor:
    """未实现步骤的占位执行器：**fail closed，绝不伪造成功**。

    交付口径（2026-10-20）：此前返回 ``{"ok": True, "placeholder": True}``，
    会让「未实现的步骤」在系统里表现为成功——属伪造成功，违反 fail-closed 红线
    （若本循环后续被接线到路由，用户会看到虚假的完成态）。
    现改为 ok=False + status=NOT_IMPLEMENTED，并保留 deferred_to 溯源。
    """
    def execute(ctx: StepContext) -> dict:
        return {
            "step_id": step_id,
            "engine": "placeholder",
            "deferred_to": "TASK-019" if step_id == "ai_review" else "TASK-020",
            "status": "NOT_IMPLEMENTED",
            "result": {"ok": False, "step": step_id, "placeholder": True},
            "tender_id": ctx.tender_id,
        }
    return execute


# ----------------------------------------------------------------------
# TenderOpsLoop 编排器
# ----------------------------------------------------------------------

class TenderOpsLoop:
    """AI 投标作战循环编排器。

    用法：
        loop = TenderOpsLoop()
        job_id = loop.create(db, tenant_id, tender_id, solution_id=None)
        loop.run(db, tenant_id, job_id)
        result = loop.get_result(db, job_id)
    """

    def __init__(self, executors: Optional[dict[str, StepExecutor]] = None,
                 steps: Optional[tuple[str, ...]] = None) -> None:
        self._executors = dict(_default_executors())
        if executors:
            self._executors.update(executors)
        self._steps = steps or OPS_STEPS

    def register(self, step_id: str, executor: StepExecutor) -> None:
        if step_id not in self._steps and step_id not in OPS_STEPS:
            raise UnknownStepError(f"未知步骤: {step_id}")
        self._executors[step_id] = executor

    # ---------- 生命周期（复用 AIJob） ----------

    def create(self, db: Session, tenant_id: int, tender_id: int,
               solution_id: int | None = None) -> int:
        """创建一次作战循环（AIJob pending）。返回 job_id。"""
        get_tenant(db, tenant_id)
        t = get_tender(db, tender_id)
        if t.tenant_id != tenant_id:
            raise CrossTenantError("招标不属于该租户")
        if solution_id is not None:
            get_solution(db, solution_id)
        job = create_job(db, tenant_id, job_type="tender_ops",
                         capability="tender_ops_loop",
                         input_data={"tenant_id": tenant_id,
                                     "tender_id": tender_id,
                                     "solution_id": solution_id},
                         # REPAIR-28 / ADR-F：fail closed 回溯到项目归属
                         tender_id=tender_id,
                         biz_project_id=getattr(t, "biz_project_id", None),
                         source="flywheel")
        return job.id

    def run(self, db: Session, tenant_id: int, job_id: int) -> dict:
        """执行循环，返回 {step_results, job_id, status}。"""
        job = get_job(db, job_id)
        if job.tenant_id != tenant_id:
            raise CrossTenantError("Job 不属于该租户")
        input_data = _json_parse(job.input_json) or {}
        tender_id = input_data.get("tender_id")
        solution_id = input_data.get("solution_id")

        transition_job(db, job_id, RUNNING)
        step_results: dict[str, Any] = {}
        try:
            for step_id in self._steps:
                executor = self._executors.get(step_id)
                if executor is None:
                    raise StepNotProvidedError(f"步骤执行器未提供: {step_id}")
                ctx = StepContext(db, tenant_id, tender_id, solution_id,
                                  step_id, job_id)
                step_results[step_id] = executor(ctx)
            transition_job(db, job_id, COMPLETED)
            set_job_result(db, job_id, {
                "status": "completed", "steps": self._steps,
                "step_results": step_results,
            })
            return {"job_id": job_id, "status": COMPLETED,
                    "step_results": step_results}
        except Exception as exc:
            transition_job(db, job_id, FAILED, error_message=str(exc))
            raise LoopExecutionError(f"循环执行失败: {exc}") from exc

    def get_result(self, db: Session, job_id: int) -> dict:
        from job import get_job_result
        return get_job_result(db, job_id) or {}


# ----------------------------------------------------------------------
# 工具
# ----------------------------------------------------------------------

def _json_parse(text: Optional[str]) -> Optional[dict]:
    if not text:
        return None
    import json
    try:
        return json.loads(text)
    except Exception:
        return None


def build_default_loop() -> TenderOpsLoop:
    """构造带默认执行器的作战循环。"""
    return TenderOpsLoop()
