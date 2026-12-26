"""路由层域异常 → HTTPException 的统一映射（REPAIR-47A-17）。

## 为什么需要这个模块

7 个 router 模块各自复制了同一份映射函数（``_err``）：

```python
def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(400, str(exc))
    return HTTPException(500, str(exc))
```

这份实现有两处确定性缺陷，且在 7 处重复（修好一处，其余照样出问题）：

1. **``PermissionError`` 落进兜底分支**。``PermissionError`` 继承 ``OSError``，
   **不是** ``ValueError`` 的子类，所以"无权访问 / 跨租户"这类确定性授权失败
   会变成 **500**，并被 ``api_errors`` 当作服务器故障。
   本仓库大量服务层直接用 ``raise PermissionError(...)`` 表达授权拒绝
   （``bid_knowledge_service`` / ``context_intelligence.permission`` /
   ``agent_optimization`` / ``execution_runtime`` …），因此这条路径真实可达。

2. **兜底 500 回显 ``str(exc)``**。违反 ``api_errors`` 的既定红线
   （500 不返回 SQL / DSN / 堆栈 / 路径），而数据库驱动异常的 str 里恰好带这些。

## 五条纪律

**其一：``HTTPException`` 原样透出。**
路由里已经写好的 400/403/404/409 业务语义（含 ``detail`` 里的业务错误码）
必须先返回原对象，不能被重新包装 —— 否则状态码与业务码都会被改掉。

**其二：权限拒绝必须按"类"判定，不能按"名字"判定。**
本仓库存在**同名不同源**的 ``PermissionDeniedError``：

* ``rbac.PermissionDeniedError``（基类 ``RbacError``）
* ``proposal_generation_orchestrator.PermissionDeniedError``（基类 ``OrchestratorError``）

两者**互不继承**。若按类名字符串匹配，会把语义不同的两类混在一起；若只捕获其中
一个（REPAIR-47A-13 的老问题），另一个会穿透成 500。这里用
**模块限定 + ``isinstance``** 精确判定，且与 Python 内置 ``PermissionError``
分三条独立分支，互不替代。

**其三：``PermissionError`` 必须单独判定。**
它继承 ``OSError``，既不是 ``ValueError`` 也不是 ``LookupError``，
任何"只判 ValueError/LookupError"的映射都会把它漏进兜底 500。

**其四：未知异常一律脱敏。**
交给 ``safe_errors.internal_error``：写白名单日志（只记类名）+ 固定文案，
``api_errors`` 再为 5xx 显式下发 ``retryable: false``（见 REPAIR-47A-16）。

**其五：不做静默降级。**
若某个域异常类解析失败，``resolved_classes()`` 会暴露 ``None``，由契约测试
断言"五个必需类型全部可解析"，而不是让状态码悄悄退回 500。

## 依赖层次（循环导入）

``router_errors`` 只依赖 ``safe_errors``（→ ``fastapi``），二者都不导入任何
router，因此不构成环。其余域模块（rbac / identity_bridge / enterprise /
knowledge_traceability / result_pipeline）在**函数内惰性解析**：这些模块会间接
导入 ``models`` / ``database``，若在模块级导入，路由包加载顺序就可能与之互锁。
惰性解析只在异常路径发生，成本可忽略，且解析结果缓存。
"""
from __future__ import annotations

from typing import Dict, Tuple

from fastapi import HTTPException

from safe_errors import internal_error

#: 语义类别 → (模块名, 类名)。**精确到模块**，避免同名不同源被误判。
_SPECS: Dict[str, Tuple[str, str]] = {
    # 401 需要真人主体（Human Gate）
    "human_principal": ("result_pipeline", "HumanPrincipalRequiredError"),
    # 403 授权拒绝 / 身份未绑定
    "rbac_denied": ("rbac", "PermissionDeniedError"),
    "identity_not_bound": ("identity_bridge", "IdentityNotBoundError"),
    # 404 资源定位失败
    "cross_tenant": ("enterprise", "CrossTenantError"),
    "trace_reference": ("knowledge_traceability", "KnowledgeTraceReferenceError"),
}

_cache: Dict[str, "type | None"] = {}


def resolved_classes() -> Dict[str, "type | None"]:
    """返回已解析的域异常类型（``None`` 表示该模块/类不可用）。

    供契约测试断言"五个必需类型全部可解析"。若某次重构把
    ``rbac.PermissionDeniedError`` 改名/移走，这里会暴露为 ``None``，
    而不会静默退化成 500（静默退化正是本轮要消灭的缺陷形态）。
    """
    for key, (mod_name, cls_name) in _SPECS.items():
        if key in _cache:
            continue
        cls = None
        try:
            mod = __import__(mod_name, fromlist=[cls_name])
            candidate = getattr(mod, cls_name, None)
            if isinstance(candidate, type) and issubclass(candidate, BaseException):
                cls = candidate
        except Exception:  # pragma: no cover - 可选依赖缺失
            cls = None
        _cache[key] = cls
    return dict(_cache)


def _cls(key: str) -> tuple:
    cls = resolved_classes().get(key)
    return (cls,) if cls is not None else ()


def authorization_status(exc: Exception) -> "int | None":
    """若 ``exc`` 属于"授权/身份"类别，返回对应状态码（401/403），否则 ``None``。

    单独抽出这个判定，是因为有些 router 有自己的兜底语义（例如质量整改把
    SQLAlchemyError 映射为 503 并携带业务码 ``QUALITY_REMEDIATION_STORAGE_UNAVAILABLE``），
    不能整体换成 :func:`domain_error` —— 那会丢掉既有业务码。它们只需要在
    兜底之前插一段"授权拒绝先走 403"的判断。

    判定同样**按类**：三条独立分支（rbac / identity_bridge / 内置 PermissionError），
    不做类名字符串匹配。
    """
    human_principal = _cls("human_principal")
    if human_principal and isinstance(exc, human_principal):
        return 401
    rbac_denied = _cls("rbac_denied")
    if rbac_denied and isinstance(exc, rbac_denied):
        return 403
    identity_not_bound = _cls("identity_not_bound")
    if identity_not_bound and isinstance(exc, identity_not_bound):
        return 403
    if isinstance(exc, PermissionError):
        return 403
    return None


def domain_error(exc: Exception) -> HTTPException:
    """把服务层/域层异常映射为带正确语义的 HTTPException。

    ==========  =========================================================
    401         需要真人主体（Human Gate）
    403         rbac 授权拒绝 / 身份未绑定 / Python 内置 ``PermissionError``
    404         跨租户 / 追溯引用定位失败 / 其他 ``LookupError``
    400         入参或状态机校验失败（``ValueError`` 及其子类）
    500         其余未知异常 —— **脱敏**，不回显 ``str(exc)``
    ==========  =========================================================

    已构造好的 ``HTTPException`` 原样返回，避免覆盖既有 400/403/404/409 语义。
    """
    # 0) 已经是 HTTP 异常：原样透出（业务码/文案/语义全部保留）
    if isinstance(exc, HTTPException):
        return exc

    # 1) 401 —— 需要真人主体（Human Gate）。先于 403 判定。
    human_principal = _cls("human_principal")
    if human_principal and isinstance(exc, human_principal):
        return HTTPException(status_code=401, detail=str(exc))

    # 2) 403 —— 三条**独立**分支，互不替代：
    #    a. rbac 的 PermissionDeniedError（RBAC 判定）
    #    b. identity_bridge 的 IdentityNotBoundError（身份平面未绑定）
    #    c. Python 内置 PermissionError（服务层约定的授权拒绝）
    #    注意：不按类名匹配，因此 proposal_generation_orchestrator 的同名
    #    PermissionDeniedError **不会**在这里被吞掉——它有自己的业务映射
    #    （见 proposal_generation._map_error），由调用方在其域内处理。
    rbac_denied = _cls("rbac_denied")
    if rbac_denied and isinstance(exc, rbac_denied):
        return HTTPException(status_code=403, detail=str(exc))
    identity_not_bound = _cls("identity_not_bound")
    if identity_not_bound and isinstance(exc, identity_not_bound):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))

    # 3) 404 —— 跨租户 / 追溯引用 / 其他 LookupError
    cross_tenant = _cls("cross_tenant")
    if cross_tenant and isinstance(exc, cross_tenant):
        return HTTPException(status_code=404, detail=str(exc))
    trace_reference = _cls("trace_reference")
    if trace_reference and isinstance(exc, trace_reference):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))

    # 4) 400 —— 入参 / 状态机校验
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))

    # 5) 500 —— 脱敏。文案固定；api_errors 会为 5xx 显式下发 retryable:false。
    return internal_error(exc, event="router.domain_error")
