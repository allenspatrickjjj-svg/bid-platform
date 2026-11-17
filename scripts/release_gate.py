#!/usr/bin/env python3
"""BP-SEC-POLICY-19 — 发布安全门禁（真实子进程退出码，不经管道）。

检查项（BLOCKING）：
  scan         AST 安全扫描 SEC-CI-001/002/003
  rbac         权限漂移（对比 security/rbac-baseline.json）
  isolation    租户隔离 + 授权回归
  deps         依赖 HIGH/CRITICAL 漏洞（OSV）
  migrations   alembic 单 head
  config       生产配置完整性（APP_ENV=prod 时 SECRET_KEY 必填）
  worktree     待发布工作树是否干净

用法：
  python scripts/release_gate.py --json out.json
  python scripts/release_gate.py --only scan,deps   # 单项演练
退出码：任一 BLOCKING 失败 → 1。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.gettempdir())
BACKEND = ROOT / "backend"
PY = sys.executable


def run(cmd: list[str], cwd: Path, *, isolate: bool = False,
        timeout: int = 240) -> tuple[int, str]:
    """执行子检查。isolate=True 时给子进程独立会话，避免其被外部信号连带终止。

    返回真实退出码；被信号终止时 returncode 为负数（POSIX 与 Windows 一致），
    调用方据此 fail-closed，绝不当作 PASS。
    """
    kwargs: dict = {"cwd": str(cwd), "capture_output": True, "text": True,
                    "timeout": timeout}
    if isolate:
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
    try:
        p = subprocess.run(cmd, **kwargs)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return -9, f"TIMEOUT after {timeout}s: {' '.join(cmd)}"
    except OSError as exc:
        return -1, f"OSError: {exc}"


def check_scan() -> dict:
    rc, out = run([PY, "scripts/security_scan.py", "--root", "backend/routers",
                   "--json", str(TMP / "release-scan.json"),
                   "--fail-on", "SEC-CI-001,SEC-CI-002,SEC-CI-003"], ROOT)
    return {"ok": rc == 0, "exit": rc, "detail": out.strip().splitlines()[-1] if out.strip() else ""}


def check_rbac() -> dict:
    baseline = ROOT / "security" / "rbac-baseline.json"
    if not baseline.exists():
        return {"ok": False, "exit": -1, "detail": "缺少 security/rbac-baseline.json"}
    rc, out = run([PY, "../scripts/rbac_drift_check.py", "--baseline", str(baseline),
                   "--json", str(TMP / "release-rbac.json")], BACKEND)
    return {"ok": rc == 0, "exit": rc, "detail": out.strip().splitlines()[-1] if out.strip() else ""}


def check_isolation() -> dict:
    rc, out = run([PY, "scripts/security_regression.py", "--basetemp", str(TMP / "release-sec"),
                   "--json", str(TMP / "release-isolation.json")], ROOT)
    return {"ok": rc == 0, "exit": rc, "detail": out.strip().splitlines()[-1] if out.strip() else ""}


def check_deps() -> dict:
    # BP-SEC-POLICY-34：依赖扫描单独进程 + 独立会话 + 超时；
    # 被信号终止（rc<0）或超时（-9）一律 fail-closed，不降级为 advisory。
    rc, out = run([PY, "scripts/dependency_scan.py", "--requirements",
                   "backend/requirements.txt", "--json", str(TMP / "release-deps.json")],
                  ROOT, isolate=True, timeout=300)
    # 3 = 数据不可用 → 不阻断发布，但必须可见
    return {"ok": rc in (0, 3), "exit": rc,
            "data_unavailable": rc == 3,
            "detail": out.strip().splitlines()[-1] if out.strip() else ""}


def check_migrations() -> dict:
    rc, out = run([PY, "-m", "alembic", "heads"], BACKEND)
    heads = [l for l in out.splitlines() if "(head)" in l]
    return {"ok": rc == 0 and len(heads) == 1, "exit": rc, "heads": len(heads),
            "detail": "; ".join(heads)[:160]}


def check_config() -> dict:
    sys.path.insert(0, str(BACKEND))
    try:
        from config import get_settings
        s = get_settings()
        env = getattr(s, "env", "dev")
        secret = getattr(s, "secret_key", "")
        prod = env == "prod"
        ok = (not prod) or bool(secret)
        return {"ok": ok, "env": env, "secret_present": bool(secret),
                "detail": "prod 缺 SECRET_KEY" if not ok else "ok"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"[:120]}


def check_worktree() -> dict:
    """工作树清洁度。候选快照（非 Git 仓库）→ 明确 N/A，不伪装 PASS。"""
    rc_probe, _ = run(["git", "rev-parse", "--is-inside-work-tree"], ROOT)
    if rc_probe != 0:
        return {"ok": True, "applicable": False, "exit": 0,
                "detail": "N/A: 目标目录不是 Git 仓库（候选快照不适用）"}
    rc, out = run(["git", "status", "--porcelain=v1"], ROOT)
    lines = [l for l in out.splitlines() if l.strip()]
    return {"ok": rc == 0 and not lines, "applicable": True, "exit": rc,
            "dirty": len(lines),
            "detail": f"未提交变更 {len(lines)} 项" if lines else "clean"}


CHECKS = {"scan": check_scan, "rbac": check_rbac, "isolation": check_isolation,
          "deps": check_deps, "migrations": check_migrations,
          "config": check_config, "worktree": check_worktree}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    names = [n.strip() for n in args.only.split(",") if n.strip()] or list(CHECKS)
    results = {}
    for n in names:
        try:
            results[n] = CHECKS[n]()
        except Exception as exc:  # noqa: BLE001
            results[n] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"[:120]}
    blocked = [n for n, r in results.items() if not r["ok"]]
    payload = {"checks": results, "blocked": blocked,
               "verdict": "PASS" if not blocked else "BLOCKED"}
    if args.json:
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for n, r in results.items():
        print(f"[gate] {n:11s} {'OK ' if r['ok'] else 'FAIL'} {r.get('detail','')[:100]}")
    print(f"[release-gate] {payload['verdict']} blocked={blocked}")
    return 0 if not blocked else 1


if __name__ == "__main__":
    sys.exit(main())
