#!/usr/bin/env python3
"""空间治理预检（开发前 / 每轮任务收尾时跑一次）。

设计原则：**只读**、**零删除**、**不依赖第三方库**，直接复用 project-cleaner 的结论口径。

    python scripts/project-cleaner/preflight.py --root D:/bid-platform
    python scripts/project-cleaner/preflight.py --root D:/bid-platform --json

退出码：0 = 正常；1 = 有需要处理的空间问题（阈值见 THRESHOLDS）。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scanner as sc  # noqa: E402

#: 触发告警的阈值：D 盘可用空间、basetemp 目录数量、单目录 basetemp 体积。
THRESHOLDS = {
    "min_free_gb": 15.0,
    "max_basetemp_dirs": 5,
    "max_basetemp_bytes": 200 * 1024 * 1024,
}

BASETEMP_PREFIXES = (".basetemp-", ".bt-")


def human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024
    return f"{size:.2f} TB"


def dir_size(path: str, budget: float = 60) -> tuple[int, int, bool]:
    """有预算的目录体积统计（超时返回下限）。"""

    total = files = 0
    import time

    deadline = time.monotonic() + budget
    for dirpath, _dirnames, filenames in os.walk(path):
        if time.monotonic() > deadline:
            return total, files, False
        for name in filenames:
            try:
                total += os.stat(os.path.join(dirpath, name)).st_size
                files += 1
            except OSError:
                continue
    return total, files, True


def http_ok(url: str, timeout: int = 8) -> tuple[bool, str]:
    if not url:
        return False, "skipped"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read(512).decode("utf-8", "replace")
            return resp.status == 200, body.strip()[:120]
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return False, str(exc)[:80]


def docker_restarts() -> dict[str, int]:
    try:
        ids = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True,
                             timeout=60, check=False, encoding="utf-8", errors="replace").stdout.split()
        if not ids:
            return {}
        out = subprocess.run(["docker", "inspect", "--format", "{{.Name}}|{{.RestartCount}}", *ids],
                             capture_output=True, text=True, timeout=90, check=False,
                             encoding="utf-8", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    counts = {}
    for line in out.splitlines():
        name, _, count = line.partition("|")
        if name:
            try:
                counts[name.lstrip("/")] = int(count)
            except ValueError:
                continue
    return counts


def collect(root: str, prod_url: str, nas_url: str) -> dict:
    drive = os.path.splitdrive(os.path.abspath(root))[0] + os.sep
    usage = shutil.disk_usage(drive)
    repo_root = root
    backend = os.path.join(root, "bid-platform", "backend")
    if not os.path.isdir(backend):
        backend = os.path.join(root, "backend")

    basetemps = []
    if os.path.isdir(backend):
        for name in sorted(os.listdir(backend)):
            if name.startswith(BASETEMP_PREFIXES) and os.path.isdir(os.path.join(backend, name)):
                size, files, _ok = dir_size(os.path.join(backend, name), budget=15)
                basetemps.append({"name": name, "bytes": size, "files": files})

    git = sc.collect_git_info(root, enabled=True)
    prod_ok, prod_body = http_ok(prod_url)
    nas_ok, nas_body = http_ok(nas_url)
    return {
        "checked_at": datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S%z"),
        "root": root,
        "disk": {"volume": drive.strip(os.sep), "free": usage.free, "used": usage.used, "total": usage.total},
        "git": {"head": git.get("head"), "tracked_files": len(git.get("tracked_paths", [])),
                "dirty_entries": git.get("dirty_entries")},
        "basetemp": {"count": len(basetemps), "bytes": sum(b["bytes"] for b in basetemps), "dirs": basetemps},
        "prod": {"ok": prod_ok, "body": prod_body},
        "nas": {"ok": nas_ok, "body": nas_body},
        "docker_restarts": docker_restarts(),
    }


def evaluate(data: dict) -> list[str]:
    issues = []
    free_gb = data["disk"]["free"] / 1024 ** 3
    if free_gb < THRESHOLDS["min_free_gb"]:
        issues.append(f"D 盘可用 {free_gb:.2f} GB < {THRESHOLDS['min_free_gb']} GB")
    if data["basetemp"]["count"] > THRESHOLDS["max_basetemp_dirs"]:
        issues.append(f"basetemp 目录 {data['basetemp']['count']} 个 > {THRESHOLDS['max_basetemp_dirs']}，建议清理")
    if data["basetemp"]["bytes"] > THRESHOLDS["max_basetemp_bytes"]:
        issues.append(f"basetemp 占用 {human(data['basetemp']['bytes'])} 超过阈值，建议清理")
    if not data["prod"]["ok"]:
        issues.append("生产 18080 健康检查未通过")
    if not data["nas"]["ok"]:
        issues.append("NAS 健康检查未通过")
    return issues


def render(data: dict, issues: list[str]) -> str:
    lines = [
        f"空间治理预检 @ {data['checked_at']}",
        f"  根目录        : {data['root']}",
        f"  {data['disk']['volume']} 盘        : 可用 {human(data['disk']['free'])} / 已用 {human(data['disk']['used'])}",
        f"  Git           : {str(data['git']['head'])[:8]} / tracked {data['git']['tracked_files']} / dirty {data['git']['dirty_entries']}",
        f"  basetemp      : {data['basetemp']['count']} 个目录 / {human(data['basetemp']['bytes'])}",
        f"  生产 18080    : {'OK' if data['prod']['ok'] else 'FAIL'}",
        f"  NAS           : {'OK' if data['nas']['ok'] else 'FAIL'}",
    ]
    if data["basetemp"]["dirs"]:
        lines.append("  明细：")
        for item in data["basetemp"]["dirs"][:10]:
            lines.append(f"    - {item['name']}: {human(item['bytes'])} / {item['files']} 文件")
    lines.append("结论：" + ("通过" if not issues else "需要处理"))
    for issue in issues:
        lines.append(f"  ! {issue}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="bid-platform 空间治理预检（只读）")
    parser.add_argument("--root", required=True)
    parser.add_argument("--prod-url", default="")
    parser.add_argument("--nas-url", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = collect(sc.resolve_root(args.root), args.prod_url, args.nas_url)
    issues = evaluate(data)
    if args.json:
        data["issues"] = issues
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render(data, issues))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
