"""审计事务结构守卫（REPAIR-47A-23 / 47A-28 / 47A-29 / 47A-31 共用）。

纯 AST 静态分析，不连数据库、不 import 业务模块 —— 因此可在任何环境下运行，
也不会因业务模块的 import 副作用而改变被测代码。

七条规则（每条都对应一次真实缺陷）：

* **R1 顺序**：同一函数内 ``_audit(...)`` 之前已出现提交调用
  → 业务与审计落在两次提交，业务先落库。
* **R2 静默**：审计助手的 ``except`` 处理器体只剩 ``pass``/``...``
  → 审计丢失不可观测（REPAIR-47A-21 的原始缺陷）。47A-31 起覆盖全部 13 个
  已知入口名，不再只认 ``_audit``。
* **R3 服务层内部提交**：``_audit`` 之前调用了一个**自身含 commit** 的外部函数
  （按 import 解析到 ``backend/<module>.py`` 并检查该函数体）
  → 路由层把审计前移也无效，必须改服务层，属架构决策。
* **R4 权限异常降级为 500**：``except`` 捕获权限/鉴权类异常后返回 500
  → 权限拒绝被伪装成服务端故障，客户端会重试。
* **R5 审计入口自行提交**：``record_audit`` / ``audit_write`` 未传 ``commit=False``，
  且同函数另有 ``db.commit()`` → 入口默认 ``commit=True``，那一行本身就是一次提交，
  后面的 ``db.commit()`` 成了空操作（REPAIR-47A-29 的原始缺陷形态）。
  仅把调用移到 ``db.commit()`` 之前**不算修复**，必须显式 ``commit=False``。
* **R6 未登记入口顺序（47A-31 新增）**：入口名不在 R1 名单内（``_audit_write`` /
  ``_audit_route`` / ``_audit_account`` / ``_write_audit`` 等），同函数内审计点之前
  已有提交，且**该助手本身确实自带提交** → 与 R1 同义的两次事务。
  额外要求「助手确实自提交」，是为了不把 ``_write_audit``（只 add+flush、
  审计与后续 commit 同事务）误判。
* **R7 空审计实现（47A-31 新增）**：名为审计入口，函数体内既无
  ``add``/``commit``/``flush``，也未委托其它审计入口 → 调用点再完美也没有落库。
  实测命中 ``execution_runtime/checkpoint.py::_log_checkpoint_to_audit``（``pass``）
  与 ``agent_governance/audit_center.py::record_event``（只写内存列表）。

设计取舍：R3 只解析**一层**调用（不递归传递闭包）。这是刻意的 ——
一层足以覆盖本仓的真实形态（路由 → 服务函数），递归会引入大量假阳性
且难以向评审人解释。该局限已写入报告。47A-31 实测到一层无法覆盖的真实形态：
``proposal_generation_orchestrator.advance_section_external`` 通过实例方法调用
``gateway.import_result_as_draft``，后者在第二层 ``self.db.commit()``（共用同一
Session），事务被切两段而 R3 静默 —— 已登记为 ``REPAIR-47A-34``。

另一处已记录的局限：``_funcs`` 用 ``ast.walk`` 收集函数，因此**嵌套函数**的
审计点会分别被内层函数和外层函数各报一次。``_dedupe`` 只去掉 (func, lineno,
kind) 完全相同的重复项，内层/外层的两条记录函数名不同，会同时保留 ——
这会让命中数偏多（宁多报不漏报），但不影响「是否命中」。本仓两个受管模块
当前无嵌套函数，故 7 站点的计数是精确的。

识别范围与**豁免**是两件事：``AUDIT_ENTRY_NAMES_EXTENDED`` 只扩大「能看见什么」，
不构成任何放行；命中后仍需逐点定性（47A-31 报告 §4–§5）。
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

#: 提交调用的文本特征。用文本包含而非精确匹配，是因为仓内提交入口不止一个
#: （`db.commit` / `_commit_operation` / `commit_or_flush` / 局部 `_commit`）。
COMMIT_TOKENS = ("db.commit(", "_commit_operation(", "commit_or_flush(", "_commit(")

#: 权限/鉴权类异常的名字特征（R4）。
PERMISSION_HINTS = ("Permission", "Forbidden", "Unauthorized", "NotAuthorized",
                    "AccessDenied", "Authorization")

#: 审计写入入口名（R1 判定「审计点」时认这些名字）。
#:
#: * ``_audit``        —— `routers/` 与 `agent_confirmation` / `platform_executor` 的模块助手；
#: * ``record_audit``  —— `observability` 的公共入口，`knowledge_traceability` 等直接调用。
#:
#: **刻意不含 ``audit_write``**：`routers/` 内实测有 2 处「先提交后 audit_write」，
#: 它们不在任何已登记 allowlist 内，若把 ``audit_write`` 纳入默认集，47A-23 的
#: 交叉验证（两套独立实现比对 routers）会立刻失配。这 2 处的归属需单独评审，
#: 属后续任务（已写入 REPAIR-47A-29 报告「已知限制」），不在本轮悄悄放大范围。
AUDIT_ENTRY_NAMES = ("_audit", "record_audit")

#: 「助手自带提交」检查（R5）针对的审计入口：它们默认 `commit=True`。
SELF_COMMITTING_ENTRY_NAMES = ("record_audit", "audit_write")

#: 全仓审计入口名（REPAIR-47A-31 普查结果：48 个定义、322 个调用点）。
#:
#: **这是一份「识别用」清单，不是「豁免用」清单**：把它纳入规则是为了让 R1/R2/R6
#: 看见原本结构上不可见的调用点，命中后仍然要逐点定性，不允许用台账掩盖。
#:
#: 不含 ``_event`` / ``record_event``：这两个名字过于通用（`db.event`、事件总线都可能
#: 出现同名方法），按名字匹配会引入假阳性。它们的写入点由 R7（no-write）覆盖。
AUDIT_ENTRY_NAMES_EXTENDED = AUDIT_ENTRY_NAMES + (
    "audit_write",
    "_audit_write",
    "_audit_account",
    "_audit_route",
    "_audit_denied",
    "_audit_draft_denied",
    "_write_audit",
    "_write_decision_audit",
    "_write_apply_audit",
    "_log_audit_event",
    "_log_checkpoint_to_audit",
    "persist_audit_event",
    "_security_event",
)

#: R7 认为「确实写了存储」的最小证据：显式 add/commit/flush，或继续委托另一个审计入口。
_WRITE_CALLS = ("add", "commit", "flush")

_EMPTY_BODIES = (ast.Pass, ast.Expr)   # `pass` / `...`（Ellipsis 是 Expr 里的 Constant）


@dataclass(frozen=True)
class Site:
    """一个被守卫命中的位置。``func`` 用函数名（与 R1 的历史口径一致）。"""

    func: str
    lineno: int
    kind: str
    detail: str = ""

    @property
    def key(self) -> str:
        return f"{self.func}"


def _is_commit(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    text = ast.unparse(node)
    return any(tok in text for tok in COMMIT_TOKENS)


def _dedupe(hits: list[Site]) -> list[Site]:
    """去掉 (func, lineno, kind) 完全相同的重复项，保持首次出现的顺序。

    嵌套函数会让同一审计点被内外层函数各报一次（函数名不同 → 不会被去掉），
    这是刻意的取舍：宁可多报也不漏报；精确去重只消除真正重复的记录。
    """
    seen: set[tuple[str, int, str]] = set()
    out: list[Site] = []
    for hit in hits:
        key = (hit.func, hit.lineno, hit.kind)
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
    return out


def _commit_linenos(fn: ast.AST) -> list[int]:
    return [n.lineno for n in ast.walk(fn) if _is_commit(n)]


def _audit_calls(fn: ast.AST, names: tuple[str, ...] = AUDIT_ENTRY_NAMES) -> list[ast.Call]:
    """收集审计调用点，**同时支持裸名与属性形式**。

    REPAIR-47A-31 之前这里用 ``getattr(node.func, "id", None)``，只匹配
    ``ast.Name``；于是 ``self._audit(...)`` / ``helper._write_audit(...)`` 这类
    ``ast.Attribute`` 形式**永远不可见**（实测 `_write_audit` 22 处全为属性形式，
    `mcp_tools._audit` 9 处为属性形式）。这是实现缺陷，不是设计取舍。
    """
    out = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        else:
            continue
        if name in names:
            out.append(node)
    return out


def _funcs(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


# ----------------------------------------------------------------------
# R1 — 顺序
# ----------------------------------------------------------------------
def post_commit_audit_sites(tree: ast.AST) -> list[Site]:
    """审计点之前已出现提交调用，且该审计**没有**显式延迟提交。

    ``commit=False`` 一律豁免：它表示审计加入当前事务、由后续提交兑现。这个豁免是
    必要的 —— 本仓存在合法的「两段式」函数（先抢占/租约提交，再写业务结果并带着审计
    一起提交，如 ``routers/external_dispatch.py::submit``：L380 `_audit(commit=False)`
    → L384 `_commit_operation`）。R1 在 AST 层无法区分「那句更早的提交是抢占」还是
    「那句更早的提交是业务落库」，因此不能把「前有提交」本身当缺陷信号；延迟提交的
    正确性由 R5 反向把关（若入口没传 `commit=False`，它就会自己提交，R5 立刻报）。

    收紧过、又被证据推翻的记录：REPAIR-47A-29 曾把豁免改为「仅当后续无提交时豁免」，
    结果把上面那种合法两段式判成缺陷（47A-28 的交叉验证当场失配）。结论是原豁免正确，
    不能靠「前有提交」推断业务已落库。
    """
    hits: list[Site] = []
    for fn in _funcs(tree):
        commits = _commit_linenos(fn)
        if not commits:
            continue
        for call in _audit_calls(fn):
            if "commit=False" in ast.unparse(call):
                continue          # 显式延迟提交，由后续提交统一兑现（R5 反向把关）
            earlier = [c for c in commits if c < call.lineno]
            if not earlier:
                continue
            hits.append(Site(fn.name, call.lineno, "post_commit_audit",
                             detail=f"earlier_commit_lines={earlier}"))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# R2 — 静默吞掉审计异常
# ----------------------------------------------------------------------
def _is_empty_body(body: list[ast.stmt]) -> bool:
    for stmt in body:
        if isinstance(stmt, ast.Pass):
            continue
        if (isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is Ellipsis):
            continue
        return False
    return True


def silent_audit_swallow(tree: ast.AST) -> list[Site]:
    """审计助手内的 ``except`` 处理器体为空 → 审计失败完全不可观测。

    REPAIR-47A-31：原实现硬编码 ``fn.name != "_audit"``，其余 12 个入口名的静默
    吞错结构上不可测。现改为对全部已知助手名生效（实测仓内新增命中 0 处 ——
    `_write_audit` / `_audit_draft_denied` 的 except 都有 rollback+raise，
    `import_intel._audit` / `scoring_workbench._audit` 有 logger.error，均非空体）。
    """
    hits: list[Site] = []
    for fn in _funcs(tree):
        if fn.name not in AUDIT_ENTRY_NAMES_EXTENDED:
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.ExceptHandler) and _is_empty_body(node.body):
                hits.append(Site(fn.name, node.lineno, "silent_swallow",
                                 detail="except 处理器体只剩 pass/..."))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# 语义探测：审计助手是否自带提交
# ----------------------------------------------------------------------
def audit_helper_commits(tree: ast.AST) -> bool | None:
    """``_audit`` 是否自行提交。

    ``True``  → 助手内部有提交（或走 ``audit_write`` 的 ``commit=True`` 默认值）；
    ``False`` → 只 ``db.add``/``flush``，提交责任在调用方；
    ``None``  → 本模块没有 ``_audit`` 助手。

    这个区别直接决定判断口径：助手不提交时，"提交在审计之前"才构成两次事务；
    助手自带提交时，任何一次 ``_audit`` 都是独立事务。
    """
    for fn in _funcs(tree):
        if fn.name != "_audit":
            continue
        if _commit_linenos(fn):
            return True
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                text = ast.unparse(node)
                # audit_write / record_audit 的默认 commit=True 即提交
                if "audit_write(" in text or "record_audit(" in text:
                    return "commit=False" not in text
        return False
    return None


# ----------------------------------------------------------------------
# R3 — 服务层内部提交（一层解析）
# ----------------------------------------------------------------------
def _symbol_map(tree: ast.AST) -> dict[str, str]:
    """名字 → 来源模块。覆盖 ``from X import f`` 与 ``import X as a``。"""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                out[alias.asname or alias.name] = node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                out[alias.asname or alias.name.split(".")[0]] = alias.name
    return out


def _resolve_module_file(module: str, base_dir: Path) -> Path | None:
    rel = module.replace(".", "/")
    for cand in (base_dir / f"{rel}.py", base_dir / rel / "__init__.py"):
        if cand.is_file():
            return cand
    return None


def _function_commits(path: Path, func_name: str) -> bool:
    """目标模块里**该函数自身**是否含提交调用（不递归）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name == func_name:
            return bool(_commit_linenos(node))
    return False


def _called_symbols(fn: ast.AST) -> list[tuple[int, str, str]]:
    """返回 ``(行号, 名字, 属性名或空)``：形如 ``f(...)`` 或 ``mod.f(...)``。"""
    out = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            out.append((node.lineno, func.id, ""))
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            out.append((node.lineno, func.value.id, func.attr))
    return out


def internal_commit_before_audit(tree: ast.AST, base_dir: Path) -> list[Site]:
    """``_audit`` 之前调用了一个自身含 commit 的外部函数。

    必须**逐个审计点**比较，不能只比该函数里第一个审计点：一个函数里可能先有
    一个"失败分支"的审计（早于所有服务调用），再有正常路径的审计（晚于服务调用）。
    拿首个审计点当基准会把后者整段漏掉 —— 这是本守卫实现过程中真实踩到的坑。
    """
    symbols = _symbol_map(tree)
    cache: dict[tuple[str, str], bool] = {}
    hits: list[Site] = []
    for fn in _funcs(tree):
        audits = _audit_calls(fn)
        if not audits:
            continue
        committing_calls: list[tuple[int, str]] = []
        for lineno, name, attr in _called_symbols(fn):
            module = symbols.get(name)
            if not module:
                continue
            target = attr or name
            path = _resolve_module_file(module, base_dir)
            if path is None:
                continue
            cache_key = (str(path), target)
            if cache_key not in cache:
                cache[cache_key] = _function_commits(path, target)
            if cache[cache_key]:
                committing_calls.append((lineno, f"{module}.{target}"))
        if not committing_calls:
            continue
        for audit in audits:
            earlier = sorted({name for lineno, name in committing_calls
                              if lineno < audit.lineno})
            if earlier:
                hits.append(Site(fn.name, audit.lineno, "internal_commit",
                                 detail="committing_calls=" + ",".join(earlier)))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# R4 — 权限异常降级为 500
# ----------------------------------------------------------------------
def _has_500(node: ast.AST) -> bool:
    """异常处理器体内是否把状态码写成 500。

    必须同时看**位置参数**和**关键字参数**：本仓绝大多数端点的真实形态是
    ``HTTPException(status_code=500, detail=...)``，只看 ``sub.args`` 会整体漏掉 ——
    这是实现过程中负向控制抓到的真实盲点（合成的 ``raise HTTPException(500, 'x')``
    能命中，而真实写法 ``status_code=500`` 不命中）。
    """
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            text = ast.unparse(sub)
            if "HTTPException(" in text or "internal_error(" in text \
                    or "PlatformExecutionError(" in text:
                candidates = list(sub.args)
                for kw in sub.keywords:
                    if kw.arg in ("status_code", "code"):
                        candidates.append(kw.value)
                for arg in candidates:
                    if isinstance(arg, ast.Constant) and arg.value == 500:
                        return True
                    # HTTP_500_INTERNAL_SERVER_ERROR / status.HTTP_500_...
                    name = getattr(arg, "id", None) or getattr(arg, "attr", None)
                    if isinstance(name, str) and "500" in name:
                        return True
    return False


def permission_exception_as_500(tree: ast.AST) -> list[Site]:
    """捕获权限类异常后返回 500（应映射 403，否则客户端会重试）。"""
    hits: list[Site] = []
    for fn in _funcs(tree):
        for node in ast.walk(fn):
            if not isinstance(node, ast.ExceptHandler) or node.type is None:
                continue
            name = ast.unparse(node.type)
            if not any(h in name for h in PERMISSION_HINTS):
                continue
            if _has_500(node):
                hits.append(Site(fn.name, node.lineno, "permission_as_500",
                                 detail=f"except {name}"))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# R5 — 审计入口在业务函数内自行提交
# ----------------------------------------------------------------------
def self_committing_audit_entries(
        tree: ast.AST,
        names: tuple[str, ...] = SELF_COMMITTING_ENTRY_NAMES) -> list[Site]:
    """``record_audit`` / ``audit_write`` 未传 ``commit=False``，且同函数另有 ``db.commit()``。

    这两件事同时成立才构成缺陷：入口默认 ``commit=True``（``observability.py:189``），
    于是「审计那一行」本身就是一次提交，函数里后续那句 ``db.commit()`` 变成空操作 ——
    业务与审计落在**两次**提交，且提交边界在审计之前。

    只移动调用位置、不传 ``commit=False`` 不算修复（REPAIR-47A-29 指令明确禁止）：
    那只是让助手自己先提交，业务回滚依旧撤不回审计，反之亦然。
    """
    hits: list[Site] = []
    for fn in _funcs(tree):
        if not _commit_linenos(fn):
            continue            # 没有显式提交：入口自带提交即唯一提交，不属于本题
        for call in _audit_calls(fn, names):
            text = ast.unparse(call)
            if "commit=False" in text:
                continue
            hits.append(Site(fn.name, call.lineno, "audit_entry_self_commits",
                             detail=f"{getattr(call.func, 'id', '?')}() 未传 commit=False"))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# R6 — 未纳入 R1 名单的审计入口，在业务提交后仍然自行提交
# ----------------------------------------------------------------------
def _module_entry_self_commits(tree: ast.AST, name: str) -> bool:
    """**同文件内**同名助手是否自带提交（一跳，不跨文件、不递归）。

    为什么必须查函数体而不是看名字：REPAIR-47A-31 第二阶段实测，
    ``routers/crud._audit_write`` 转发 ``record_audit`` 未传 ``commit=False``
    → 默认 ``commit=True``；而 ``external_agent_gateway._write_audit`` 只
    ``add + flush`` → 不自提交。两者名字都像「写审计」，提交语义相反。
    """
    for fn in _funcs(tree):
        if fn.name != name:
            continue
        if _commit_linenos(fn):
            return True
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                callee = func.id
            elif isinstance(func, ast.Attribute):
                callee = func.attr
            else:
                continue
            if callee in SELF_COMMITTING_ENTRY_NAMES and "commit=False" not in ast.unparse(node):
                return True
        return False
    return False


def unregistered_entry_post_commit(tree: ast.AST) -> list[Site]:
    """R1 名单之外的审计入口：业务已提交、且该入口自带提交 → 两次事务。

    与 R1 的区别只有两点：入口名集合更宽；并额外要求「入口确实自带提交」，
    避免把 `_write_audit`（只 add+flush，审计与后续 commit 同事务）误判。
    """
    extended_only = tuple(n for n in AUDIT_ENTRY_NAMES_EXTENDED
                          if n not in AUDIT_ENTRY_NAMES)
    hits: list[Site] = []
    for fn in _funcs(tree):
        commits = _commit_linenos(fn)
        if not commits:
            continue
        for call in _audit_calls(fn, extended_only):
            if "commit=False" in ast.unparse(call):
                continue
            func = call.func
            name = func.id if isinstance(func, ast.Name) else func.attr
            if not _module_entry_self_commits(tree, name):
                continue
            earlier = [c for c in commits if c < call.lineno]
            if not earlier:
                continue
            hits.append(Site(fn.name, call.lineno, "unregistered_entry_post_commit",
                             detail=f"{name}() 未传 commit=False；助手自带提交；"
                                    f"earlier_commit_lines={earlier}"))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# R7 — 名为「写审计」但函数体不产生任何持久化
# ----------------------------------------------------------------------
#: R7 检查的名字集合：在 R6 的基础上补两个通用度可接受的入口
#: （实测全仓仅 `governance.py` / `agent_governance/audit_center.py` 定义）。
WRITE_CHECK_ENTRY_NAMES = AUDIT_ENTRY_NAMES_EXTENDED + ("_event", "record_event")


def audit_entry_without_write(tree: ast.AST) -> list[Site]:
    """审计入口函数体内既无 add/commit/flush，也未委托其它审计入口 → 空实现。

    这条规则补的是 R1–R5 的结构性盲区：前五条全部检查**调用点**，没有任何一条
    检查「被调用的那个函数到底写没写」。实测命中 2 处：

    * ``execution_runtime/checkpoint.py::_log_checkpoint_to_audit`` —— 函数体是
      注释 + ``pass``；
    * ``agent_governance/audit_center.py::record_event`` —— 只
      ``self._pending_records.append(record)``，内存列表，不落库。
    """
    hits: list[Site] = []
    for fn in _funcs(tree):
        if fn.name not in WRITE_CHECK_ENTRY_NAMES:
            continue
        wrote = False
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                callee = func.id
            elif isinstance(func, ast.Attribute):
                callee = func.attr
            else:
                continue
            if callee in _WRITE_CALLS or callee in WRITE_CHECK_ENTRY_NAMES:
                if callee == fn.name:
                    continue          # 自递归不算写入
                wrote = True
                break
        if not wrote:
            hits.append(Site(fn.name, fn.lineno, "audit_entry_noop",
                             detail="无 add/commit/flush，也未委托其它审计入口"))
    return _dedupe(hits)


# ----------------------------------------------------------------------
# 汇总
# ----------------------------------------------------------------------
def scan_tree(tree: ast.AST, base_dir: Path) -> list[Site]:
    return (post_commit_audit_sites(tree)
            + silent_audit_swallow(tree)
            + internal_commit_before_audit(tree, base_dir)
            + permission_exception_as_500(tree)
            + self_committing_audit_entries(tree)
            + unregistered_entry_post_commit(tree)
            + audit_entry_without_write(tree))


def scan_file(path: Path, base_dir: Path) -> list[Site]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return []
    return scan_tree(tree, base_dir)
