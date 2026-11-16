#!/usr/bin/env python3
"""BP-SEC-POLICY-17 — 全仓安全静态扫描（AST 级，非正则）。

规则：
  SEC-CI-001  客户端租户直接信任（payload/body 的 tenant_id 流入服务层，未经会话解析）
  SEC-CI-002  读接口以 Query(tenant_id) 作为租户边界
  SEC-CI-003  数字默认租户（payload.get("tenant_id", <int>)）
  SEC-CI-004  写接口使用可选认证（get_optional_current_user）
  SEC-CI-005  写接口缺少业务权限闸

用法：
  python scripts/security_scan.py --root backend --json out.json
  python scripts/security_scan.py --root backend --fail-on SEC-CI-001,SEC-CI-002
退出码：发现违规 → 1；否则 0。
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable

# ---------------------------------------------------------------- 例外登记
# 每条例外必须给出理由；扫描器会把"被豁免"的项一并输出，便于复核。
EXCEPTIONS = {
    # (文件 glob, 函数名) → 理由
    ("routers/auth.py", "login"): "认证入口，登录前无会话",
    ("routers/auth.py", "logout"): "认证入口",
    ("routers/auth.py", "refresh"): "会话续期，自带旧凭证校验",
    ("routers/auth.py", "change_password"): "改密，自带旧密码校验",
    ("routers/governance.py", "system_bootstrap"): "引导令牌机制",
    ("routers/ai_infra.py", "*"): "公开只读可观测面（无 DB 依赖，文档明示）",
    ("routers/external_dispatch.py", "*"): "MCP 执行器数据面，经 _executor_tenant + lease 双层",
}
PERM_MARKERS = (
    "has_permission", "_require_project_permission", "require_review_context",
    "has_review_permission", "require_governor", "require_admin", "require_permission",
    "_authorize", "_enforce_review_permission", "_actor",
    "_require_perm", "is_platform_admin", "resolve_principal",
)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
RESOLVE_MARKERS = ("resolve_tenant_for_user", "session_tenant", "require_legacy_tenant")
WRITE_CALL_MARKERS = ("db.add(", "db.commit(", "db.delete(", ".flush(", "db.execute(")


@dataclass
class Finding:
    rule: str
    file: str
    line: int
    function: str
    message: str
    snippet: str = ""


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    exceptions_applied: list[dict] = field(default_factory=list)

    def add(self, f: Finding) -> None:
        self.findings.append(f)


def _is_tenant_key(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "tenant_id"


def _is_payload_get_tenant(node: ast.AST) -> bool:
    """payload.get("tenant_id" ...) / data.get(...) 的 AST 形态。"""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and len(node.args) >= 1
        and _is_tenant_key(node.args[0])
    )


def _numeric_default(node: ast.Call) -> int | None:
    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, int):
        return node.args[1].value
    for kw in node.keywords:
        if kw.arg == "default" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
            return kw.value.value
    return None


def _decorator_http_methods(fn: ast.AST) -> set[str]:
    out: set[str] = set()
    for dec in getattr(fn, "decorator_list", []):
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
            name = dec.func.attr.upper()
            if name in WRITE_METHODS | {"GET"}:
                out.add(name)
    return out


def _param_names(fn: ast.AST) -> set[str]:
    a = getattr(fn, "args", None)
    if a is None:
        return set()
    return {x.arg for x in list(a.args) + list(a.kwonlyargs)}


def _uses(fn: ast.AST, markers: Iterable[str]) -> bool:
    src = ast.unparse(fn)
    return any(m in src for m in markers)



def _tenant_param_is_query(fn: ast.AST) -> bool:
    """参数 tenant_id 的默认值是否为 Query(...)（路径参数不算）。"""
    a = getattr(fn, "args", None)
    if a is None:
        return False
    all_args = list(a.args) + list(a.kwonlyargs)
    defaults = list(a.defaults) + [d for d in a.kw_defaults if d is not None]
    # kw_defaults 与 kwonlyargs 对齐；简化：按名字在 defaults 尾部匹配
    for idx, arg in enumerate(all_args):
        if arg.arg != "tenant_id":
            continue
        # 位置参数默认值：从 args 尾部对齐
        pos = a.args.index(arg) if arg in a.args else -1
        if pos >= 0 and a.defaults:
            offset = len(a.args) - len(a.defaults)
            if pos >= offset:
                d = a.defaults[pos - offset]
                return isinstance(d, ast.Call) and getattr(getattr(d, "func", None), "id", None) == "Query"
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        if arg.arg == "tenant_id" and isinstance(d, ast.Call):
            return getattr(getattr(d, "func", None), "id", None) == "Query"
    return False


def _local_tenant_wrappers(tree: ast.AST) -> set[str]:
    """模块内调用 resolve_tenant_for_user 的包装函数（如 v11._tenant）。"""
    out: set[str] = set()
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        if "resolve_tenant_for_user" in ast.unparse(fn):
            out.add(fn.name)
    return out


def scan_source(src: str, filename: str) -> tuple[list[Finding], list[dict]]:
    tree = ast.parse(src)
    findings: list[Finding] = []
    applied: list[dict] = []
    wrappers = _local_tenant_wrappers(tree)

    def excused(func_name: str) -> str | None:
        for (fpat, fname), reason in EXCEPTIONS.items():
            if (fpat == filename or Path(filename).match(fpat)) and fname in ("*", func_name):
                return reason
        return None

    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        methods = _decorator_http_methods(fn)
        is_route = bool(methods)
        params = _param_names(fn)
        src_fn = ast.unparse(fn)
        wrapper_used = any(f"{w}(" in src_fn for w in wrappers if w != fn.name)
        resolved = (any(m in src_fn for m in RESOLVE_MARKERS)
                    or "session_tenant" in params or wrapper_used)
        reason = excused(fn.name)
        if reason and is_route:
            applied.append({"file": filename, "function": fn.name, "reason": reason})

        # SEC-CI-003 数字默认租户（任何位置，最高优先）
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and _is_payload_get_tenant(node):
                default = _numeric_default(node)
                if default is not None and not reason:
                    findings.append(Finding(
                        "SEC-CI-003", filename, node.lineno, fn.name,
                        f'数字默认租户 payload.get("tenant_id", {default}) —— 缺失上下文时应 fail-closed',
                        ast.unparse(node)[:120]))

        # SEC-CI-002 读接口以 Query(tenant_id) 为边界
        if is_route and "GET" in methods and "tenant_id" in params and not resolved and not reason:
            if _tenant_param_is_query(fn):
                findings.append(Finding(
                    "SEC-CI-002", filename, fn.lineno, fn.name,
                    "读接口用 Query(tenant_id) 作租户边界，未做会话成员解析",
                    fn.name))

        # SEC-CI-001 客户端租户直传（写接口）
        if is_route and (methods & WRITE_METHODS) and not resolved and not reason:
            if 'get("tenant_id")' in src_fn or "get('tenant_id')" in src_fn:
                findings.append(Finding(
                    "SEC-CI-001", filename, fn.lineno, fn.name,
                    "写接口把客户端 tenant_id 直传服务层，未经 resolve_tenant_for_user",
                    fn.name))

        # SEC-CI-004 可选认证的写接口
        if is_route and (methods & WRITE_METHODS) and "get_optional_current_user" in src_fn and not reason:
            findings.append(Finding(
                "SEC-CI-004", filename, fn.lineno, fn.name,
                "写接口使用可选认证（get_optional_current_user）", fn.name))

        # SEC-CI-005 写接口缺业务权限闸（仅当函数自身确有写操作）
        if is_route and (methods & WRITE_METHODS) and not reason:
            own_write = any(m in src_fn for m in WRITE_CALL_MARKERS)
            has_perm = any(m in src_fn for m in PERM_MARKERS)
            if own_write and not has_perm:
                findings.append(Finding(
                    "SEC-CI-005", filename, fn.lineno, fn.name,
                    "写接口缺少业务权限闸（无任何 RBAC 判定）", fn.name))
    return findings, applied


def scan_tree(root: Path) -> ScanResult:
    res = ScanResult()
    for p in sorted(root.rglob("*.py")):
        if "__pycache__" in p.parts or ".basetemp" in str(p):
            continue
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
            f, a = scan_source(src, p.relative_to(root.parent).as_posix())
        except SyntaxError as exc:
            res.add(Finding("SEC-CI-000", str(p), exc.lineno or 0, "<module>", f"语法错误：{exc.msg}"))
            continue
        res.findings.extend(f)
        res.exceptions_applied.extend(a)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="backend")
    ap.add_argument("--json", default="")
    ap.add_argument("--fail-on", default="SEC-CI-001,SEC-CI-002,SEC-CI-003,SEC-CI-004,SEC-CI-005")
    args = ap.parse_args(argv)
    root = Path(args.root)
    res = scan_tree(root)
    fail_rules = {x.strip() for x in args.fail_on.split(",") if x.strip()}
    blocking = [f for f in res.findings if f.rule in fail_rules]
    payload = {
        "root": str(root),
        "total_findings": len(res.findings),
        "blocking": len(blocking),
        "by_rule": {},
        "findings": [asdict(f) for f in res.findings],
        "exceptions_applied": res.exceptions_applied,
    }
    for f in res.findings:
        payload["by_rule"][f.rule] = payload["by_rule"].get(f.rule, 0) + 1
    if args.json:
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for f in res.findings:
        print(f"{f.file}:{f.line}: {f.rule} {f.function} — {f.message}")
    print(f"\n[security-scan] findings={len(res.findings)} blocking={len(blocking)} rules={payload['by_rule']}")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
