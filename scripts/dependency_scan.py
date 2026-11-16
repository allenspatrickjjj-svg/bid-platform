#!/usr/bin/env python3
"""BP-SEC-POLICY-18 — 依赖漏洞扫描（OSV 公开 API，不安装依赖、不改锁文件）。

用法：python scripts/dependency_scan.py --requirements backend/requirements.txt --json out.json
退出码：发现 HIGH/CRITICAL → 1；否则 0；数据库不可达 → 3（DATA_UNAVAILABLE）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

OSV = "https://api.osv.dev/v1/query"


def parse_requirements(path: Path) -> list[tuple[str, str]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(?:==\s*([0-9][^\s;#]*))?", line)
        if m:
            out.append((m.group(1), m.group(2) or ""))
    return out


def _sev(vuln: dict) -> str:
    for s in vuln.get("severity", []) or []:
        if s.get("type") == "CVSS_V3":
            score = s.get("score", "")
            m = re.search(r"(\d+\.\d+)$", str(score))
            if m:
                v = float(m.group(1))
                return "CRITICAL" if v >= 9 else "HIGH" if v >= 7 else "MEDIUM" if v >= 4 else "LOW"
    # 漏洞记录级的严重度（GHSA 常见位置）
    for key in ("database_specific",):
        v = (vuln.get(key) or {}).get("severity", "")
        if v in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
            return v
    dbs = [d.get("database_specific", {}).get("severity", "") for d in vuln.get("affected", [])]
    for d in dbs:
        if d in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
            return d
    # 安全门禁保守策略：严重度不可知但有已知漏洞 → 按 HIGH 处理（fail-closed）
    return "HIGH"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requirements", default="backend/requirements.txt")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    deps = parse_requirements(Path(args.requirements))
    resolved = []
    for name, ver in deps:
        if ver:
            resolved.append((name, ver)); continue
        try:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=10) as r:
                latest = json.loads(r.read().decode())["info"]["version"]
            resolved.append((name, latest))
        except Exception as exc:  # noqa: BLE001
            resolved.append((name, ""))
    deps = resolved
    findings, unreachable = [], []
    for name, ver in deps:
        if not ver:
            continue
        body = json.dumps({"package": {"name": name, "ecosystem": "PyPI"}, "version": ver}).encode()
        try:
            req = urllib.request.Request(OSV, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=12) as r:
                data = json.loads(r.read().decode())
        except Exception as exc:  # noqa: BLE001
            unreachable.append({"package": name, "error": f"{type(exc).__name__}"})
            continue
        for v in data.get("vulns", []) or []:
            findings.append({"package": name, "version": ver, "id": v.get("id"),
                             "summary": (v.get("summary") or "")[:160],
                             "severity": _sev(v),
                             "aliases": v.get("aliases", [])[:3]})
    unresolved = [n for n, v in deps if not v]
    high = [f for f in findings if f["severity"] in ("HIGH", "CRITICAL")]
    payload = {"requirements": str(args.requirements), "packages_scanned": len(deps),
               "unreachable": unreachable, "findings": findings,
               "high_or_critical": len(high),
               "unresolved_packages": unresolved,
               "version_source": "requirements pin 或 PyPI latest（未锁定依赖的真实安装结果近似）",
               "status": "DATA_UNAVAILABLE" if (deps and len(unreachable) + len(unresolved) >= len(deps)) else "OK"}
    if args.json:
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for f in findings:
        print(f"[vuln] {f['severity']:8s} {f['package']}=={f['version']} {f['id']}")
    print(f"[dependency-scan] packages={len(deps)} findings={len(findings)} high={len(high)} unreachable={len(unreachable)}")
    if payload["status"] == "DATA_UNAVAILABLE":
        return 3
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
