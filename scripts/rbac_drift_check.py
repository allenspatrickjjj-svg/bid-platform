#!/usr/bin/env python3
"""BP-SEC-POLICY-18 — RBAC 权限漂移检测。

快照：权限注册表、SYSTEM_ONLY、BIZ_ADMIN 默认集、权限→端点映射、ensure_system_rbac 幂等性。
用法：
  python scripts/rbac_drift_check.py --snapshot out.json          # 生成基准
  python scripts/rbac_drift_check.py --baseline out.json --json r.json  # 比对，有漂移 → exit 1
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

RISK_BY_KIND = {
    "permission_removed": "HIGH",
    "permission_added": "MEDIUM",
    "system_only_expanded": "HIGH",
    "system_only_reduced": "HIGH",
    "biz_admin_granted": "MEDIUM",
    "biz_admin_revoked": "MEDIUM",
    "idempotency_broken": "HIGH",
}


def endpoint_usage() -> dict[str, list[str]]:
    """AST 扫描：权限点被哪些端点使用（字符串常量出现在路由函数内）。"""
    usage: dict[str, list[str]] = {}
    for p in sorted((ROOT / "backend" / "routers").glob("*.py")):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            is_route = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                           and d.func.attr in ("get", "post", "put", "patch", "delete")
                           for d in fn.decorator_list)
            if not is_route:
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and "." in node.value:
                    v = node.value
                    if v.count(".") <= 2 and v.replace(".", "").replace("_", "").isalpha():
                        usage.setdefault(v, []).append(f"{p.name}::{fn.name}")
    return usage


def snapshot() -> dict:
    import rbac
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from database import Base

    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng)()
    # 幂等性：连续两次 ensure 后计数必须相同
    rbac.ensure_system_rbac(db)
    first = db.query(rbac.Permission).count()
    rbac.ensure_system_rbac(db)
    second = db.query(rbac.Permission).count()
    return {
        "permissions": dict(sorted(rbac.SYSTEM_PERMISSIONS.items())),
        "system_only": sorted(rbac.SYSTEM_ONLY_PERMISSIONS),
        "biz_admin": sorted(rbac.BIZ_ADMIN_PERMISSIONS),
        "permission_count": len(rbac.SYSTEM_PERMISSIONS),
        "idempotency": {"after_first": first, "after_second": second,
                        "stable": first == second},
        "endpoint_usage": endpoint_usage(),
    }


def diff(base: dict, cur: dict) -> list[dict]:
    out: list[dict] = []
    bp, cp = base.get("permissions", {}), cur.get("permissions", {})
    for code in sorted(set(bp) - set(cp)):
        out.append({"kind": "permission_removed", "code": code, "before": bp[code], "after": None})
    for code in sorted(set(cp) - set(bp)):
        out.append({"kind": "permission_added", "code": code, "before": None, "after": cp[code]})
    for code in sorted(set(bp) & set(cp)):
        if bp[code] != cp[code]:
            out.append({"kind": "permission_renamed", "code": code,
                        "before": bp[code], "after": cp[code]})
    bs, cs = set(base.get("system_only", [])), set(cur.get("system_only", []))
    for code in sorted(cs - bs):
        out.append({"kind": "system_only_expanded", "code": code})
    for code in sorted(bs - cs):
        out.append({"kind": "system_only_reduced", "code": code})
    bb, cb = set(base.get("biz_admin", [])), set(cur.get("biz_admin", []))
    for code in sorted(cb - bb):
        out.append({"kind": "biz_admin_granted", "code": code})
    for code in sorted(bb - cb):
        out.append({"kind": "biz_admin_revoked", "code": code})
    if not cur.get("idempotency", {}).get("stable", True):
        out.append({"kind": "idempotency_broken",
                    "detail": cur.get("idempotency")})
    for item in out:
        item["risk"] = RISK_BY_KIND.get(item["kind"], "LOW")
        item["affected_endpoints"] = cur.get("endpoint_usage", {}).get(item.get("code", ""), [])
        item["affected_roles"] = ["platform_admin"] + (
            ["biz_admin"] if item["kind"].startswith("biz_admin") else [])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    cur = snapshot()
    if args.snapshot:
        Path(args.snapshot).write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[rbac-drift] snapshot written: {args.snapshot} ({cur['permission_count']} permissions)")
        return 0
    if not args.baseline:
        print("[rbac-drift] 需要 --snapshot 或 --baseline")
        return 2
    base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    changes = diff(base, cur)
    payload = {"baseline_count": base.get("permission_count"),
               "current_count": cur["permission_count"],
               "drift": changes, "drift_count": len(changes),
               "current": cur}
    if args.json:
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in changes:
        print(f"[drift] {c['risk']:6s} {c['kind']:24s} {c.get('code','')}")
    print(f"[rbac-drift] drift={len(changes)} baseline={payload['baseline_count']} current={payload['current_count']}")
    return 1 if changes else 0


if __name__ == "__main__":
    sys.exit(main())
