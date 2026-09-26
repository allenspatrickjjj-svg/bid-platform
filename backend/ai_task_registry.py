"""Phase 37.1 — Business AI Task Type Registry（server-controlled, code/config only）。

定位（FROZEN SPEC §4 / §8）：
- 服务端受控的 Business AI Task Type 注册表。**不是数据库 authority table**，
  不落 DB、不需要 migration；启动时以 code/config 形式注册内置 Task Type。
- 每个 Task Type 声明：业务域、允许的执行方式、所需 RBAC 权限、权威输入、
  上下文构建器、输出类型、评审类型、是否适用评分模拟 / 人工接受、正式目标实体、
  重试语义。
- 前端**不得**发送任意 system_prompt / tenant scope / SQL / database query /
  MCP resource path / provider secret 作为执行 authority。Task Type 只能引用
  本注册表中已登记的 task_type；上下文由服务端 Context Builder 解析。

边界（红线）：
- Registry 只描述任务元数据 + 校验业务请求是否合法，**不执行** AI 任务、
  **不**替代 AIJob / AITaskPackage / ExternalDispatch 等 execution authority。
- AI Result != 正式业务事实。formal_target 仅 Solution 允许写正式实体
  （经现有 Human Accept 强门），其余一律 advisory。

复用：required_permissions 复用现有 business-domain RBAC 码（tender.read /
tender.write / review.accept / knowledge.deposit / bid_assembly.* 等），
不创建第二套 AI permission system，无 ai.superuser / ai.all。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ----------------------------------------------------------------------
# 执行方式 / 业务域（受控枚举）
# ----------------------------------------------------------------------

EXECUTION_MODES = ("PLATFORM_AI", "WORKBUDDY")

BUSINESS_DOMAINS = (
    "Solution", "Scoring", "Strategy", "Selection",
    "Pricing", "BidAssembly", "Analysis",
)

# 前端禁止上送的字段（不得作为执行 authority 的一部分）。这些键出现在
# business_refs / instruction payload 中一律拒绝（fail closed）。
FORBIDDEN_CLIENT_KEYS = (
    "system_prompt", "systemPrompt",
    "tenant_scope", "tenantScope",
    "sql", "query", "db_query", "database_query",
    "mcp_resource", "mcp_resource_path", "resource_path",
    "provider_secret", "api_key", "apiKey", "secret", "token",
    "raw_db_access", "rawDbAccess",
)


class TaskRegistryError(Exception):
    """Registry 基础错误。"""


class UnknownTaskTypeError(TaskRegistryError):
    """引用了未登记的 task_type。"""


class ExecutionModeNotAllowedError(TaskRegistryError):
    """该 Task Type 不允许所请求的执行方式。"""


class ForbiddenClientFieldError(TaskRegistryError):
    """请求含前端禁止上送的字段（system_prompt / SQL / MCP path / secret 等）。"""


class MissingAuthoritativeInputError(TaskRegistryError):
    """缺少 Task Type 声明的权威输入。"""


# ----------------------------------------------------------------------
# Task Type 定义
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class BusinessAITaskType:
    """一个受控 Business AI Task Type 的完整声明（不可变）。"""

    task_type: str                              # 唯一标识，如 solution.generate_section
    business_domain: str                        # BUSINESS_DOMAINS 之一
    allowed_execution_modes: tuple              # EXECUTION_MODES 子集
    required_permissions: tuple                 # 复用现有 RBAC 码
    required_authoritative_inputs: tuple = ()   # 必须提供的权威输入键（business_refs）
    optional_inputs: tuple = ()                 # 可选输入键
    context_builder: str = "default"            # 引用 §5 Context Builder 标识
    output_type: str = "text"                   # 输出类型/Schema 标识
    review_type: str = "advisory"               # 评审类型
    score_simulation_applicable: bool = False
    human_accept_applicable: bool = False
    formal_target: Optional[str] = None         # 正式目标实体（仅 Solution 非空）
    retry_semantics: str = "attempt_lineage"    # 复用 attempt lineage
    description: str = ""

    def __post_init__(self):
        if self.business_domain not in BUSINESS_DOMAINS:
            raise TaskRegistryError(f"未知 business_domain: {self.business_domain}")
        bad = [m for m in self.allowed_execution_modes if m not in EXECUTION_MODES]
        if bad:
            raise TaskRegistryError(f"未知 execution_mode: {bad}")
        if not self.allowed_execution_modes:
            raise TaskRegistryError("allowed_execution_modes 不能为空")
        # 红线：仅 Solution 域允许写正式实体
        if self.formal_target is not None and self.business_domain != "Solution":
            raise TaskRegistryError(
                f"formal_target 仅 Solution 域允许（当前域 {self.business_domain}）")


# ----------------------------------------------------------------------
# Registry（module-level，启动时注册内置 Task Type）
# ----------------------------------------------------------------------

_REGISTRY: dict[str, BusinessAITaskType] = {}


def register_task_type(tt: BusinessAITaskType) -> None:
    """注册一个 Task Type（启动时调用）。重复注册同一 task_type 拒绝。"""
    if tt.task_type in _REGISTRY:
        raise TaskRegistryError(f"task_type 重复注册: {tt.task_type}")
    _REGISTRY[tt.task_type] = tt


def get_task_type(task_type: str) -> BusinessAITaskType:
    tt = _REGISTRY.get(task_type)
    if tt is None:
        raise UnknownTaskTypeError(f"未登记的 task_type: {task_type}")
    return tt


def list_task_types() -> list[BusinessAITaskType]:
    return [_REGISTRY[k] for k in sorted(_REGISTRY)]


def _clear_for_tests() -> None:
    """测试隔离用：清空注册表并重新注册内置类型。"""
    _REGISTRY.clear()
    _register_builtin()


# ----------------------------------------------------------------------
# 请求校验（fail closed）
# ----------------------------------------------------------------------

def _scan_forbidden(data, path: str = "") -> None:
    """递归拒绝前端禁止上送的字段。"""
    if isinstance(data, dict):
        for k, v in data.items():
            kl = str(k).lower()
            for bad in FORBIDDEN_CLIENT_KEYS:
                if kl == bad.lower():
                    raise ForbiddenClientFieldError(
                        f"请求含前端禁止字段: {path}{k}（task scope/context 由服务端解析）")
            _scan_forbidden(v, f"{path}{k}.")
    elif isinstance(data, list):
        for i, item in enumerate(data):
            _scan_forbidden(item, f"{path}[{i}].")


def validate_task_request(
    task_type: str,
    execution_mode: str,
    business_refs: Optional[dict] = None,
) -> BusinessAITaskType:
    """校验一次业务 AI 任务发起请求是否合法。

    - task_type 必须已登记；
    - execution_mode 必须在该 Task Type 允许集合内；
    - business_refs 不得含前端禁止字段，且必须覆盖 required_authoritative_inputs。

    返回 Task Type 定义供调用方（Context Builder / Launcher）继续使用。
    """
    tt = get_task_type(task_type)
    if execution_mode not in tt.allowed_execution_modes:
        raise ExecutionModeNotAllowedError(
            f"task_type {task_type} 不允许执行方式 {execution_mode}"
            f"（允许: {list(tt.allowed_execution_modes)}）")
    refs = business_refs or {}
    if not isinstance(refs, dict):
        raise TaskRegistryError("business_refs 必须为对象")
    _scan_forbidden(refs)
    missing = [k for k in tt.required_authoritative_inputs if k not in refs]
    if missing:
        raise MissingAuthoritativeInputError(
            f"task_type {task_type} 缺少权威输入: {missing}")
    return tt


# ----------------------------------------------------------------------
# 内置 Task Type（与 AUDIT §6 Business Task Matrix 一致）
# ----------------------------------------------------------------------

def _register_builtin() -> None:
    # P0 — Solution：唯一允许写正式实体（经 Human Accept 强门）的域
    register_task_type(BusinessAITaskType(
        task_type="solution.generate_section",
        business_domain="Solution",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.write",),
        required_authoritative_inputs=("tender_id", "solution_id"),
        optional_inputs=("section_key", "instruction"),
        context_builder="solution",
        output_type="solution_section",
        review_type="solution_review",
        score_simulation_applicable=True,
        human_accept_applicable=True,
        formal_target="SolutionContent",   # final, source=human（现有强门）
        description="生成/优化技术方案章节，人工接受后写正式 SolutionContent",
    ))
    register_task_type(BusinessAITaskType(
        task_type="solution.consistency_review",
        business_domain="Solution",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("solution_id",),
        optional_inputs=("review_dimensions",),
        context_builder="solution",
        output_type="review_findings",
        review_type="consistency_review",
        score_simulation_applicable=False,
        human_accept_applicable=False,
        formal_target=None,                 # advisory，不直接写
        description="方案一致性/完整性评审（advisory）",
    ))
    # P1 — Scoring / Strategy / Selection（均 advisory，不绕 Human Authority）
    register_task_type(BusinessAITaskType(
        task_type="scoring.coverage_check",
        business_domain="Scoring",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("score_card_id",),
        optional_inputs=("tender_id",),
        context_builder="scoring",
        output_type="coverage_findings",
        review_type="coverage_review",
        formal_target=None,
        description="评分覆盖检查（advisory，不改评分权威）",
    ))
    register_task_type(BusinessAITaskType(
        task_type="strategy.optimize",
        business_domain="Strategy",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("strategy_id",),
        optional_inputs=("score_card_id", "instruction"),
        context_builder="strategy",
        output_type="strategy_suggestion",
        review_type="strategy_review",
        formal_target=None,                 # 不绕 Phase33/策略批准
        description="投标策略优化建议（advisory，不绕人工批准）",
    ))
    register_task_type(BusinessAITaskType(
        task_type="selection.match_assist",
        business_domain="Selection",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("selection_version_id",),
        optional_inputs=("candidate_ids",),
        context_builder="selection",
        output_type="match_suggestion",
        review_type="match_review",
        formal_target=None,                 # 不绕 Phase35 Human Match Review
        description="选型参数匹配辅助（advisory，不绕 Phase35 人工复核）",
    ))
    # P2 — Pricing / BidAssembly / Analysis（advisory）
    register_task_type(BusinessAITaskType(
        task_type="pricing.review",
        business_domain="Pricing",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("quote_version_id",),
        optional_inputs=("tender_id",),
        context_builder="pricing",
        output_type="pricing_findings",
        review_type="pricing_review",
        formal_target=None,                 # 不改 Phase34 算术权威
        description="报价审查建议（advisory，不改 Phase34 算术权威）",
    ))
    register_task_type(BusinessAITaskType(
        task_type="bid_assembly.completeness_review",
        business_domain="BidAssembly",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("bid_assembly.read",),
        required_authoritative_inputs=("assembly_version_id",),
        optional_inputs=(),
        context_builder="bid_assembly",
        output_type="completeness_findings",
        review_type="completeness_review",
        formal_target=None,                 # 不自动 Freeze Phase36 包
        description="投标组装完整性审查（advisory，不自动 Freeze）",
    ))
    register_task_type(BusinessAITaskType(
        task_type="analysis.suggest",
        business_domain="Analysis",
        allowed_execution_modes=("PLATFORM_AI", "WORKBUDDY"),
        required_permissions=("tender.read",),
        required_authoritative_inputs=("tender_id",),
        optional_inputs=("document_id",),
        context_builder="analysis",
        output_type="analysis_suggestion",
        review_type="analysis_review",
        formal_target=None,                 # 不绕 Phase33 CONFIRMED lifecycle
        description="招标分析建议（advisory，不绕 Phase33 确认生命周期）",
    ))


_register_builtin()
