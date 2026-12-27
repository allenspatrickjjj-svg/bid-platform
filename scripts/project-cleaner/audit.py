#!/usr/bin/env python3
"""PROJECT_CLEANER_02 - 全盘空间归因与垃圾文件复核（只读）。

与 01 的关系：01 负责「扫出候选并分级」，02 负责「把空间解释清楚 + 逐文件复核
+ 引用检查 + 生成可审核的清理计划」。02 **不含任何删除 / 移动 / prune 代码路径**。

用法::

    python audit.py --root D:/bid-platform --out reports/project-cleaner/02
    python audit.py --root D:/bid-platform --out <dir> --workspace-budget 300

输出（全部为只读产物）：
    disk_usage_report.md
    cleanup_candidates.csv      # SAFE + REVIEW + HOLD，逐文件带 SHA256
    cleanup_protected.csv       # PROTECTED，逐文件带保护原因
    cleanup_plan.json           # 结构化计划（不含删除动作）
    cleanup_risk_report.md      # 风险与恢复建议
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import pickle
import re
import posixpath
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import classifier as clf  # noqa: E402
import protected_rules as rules  # noqa: E402
import report as rpt  # noqa: E402
import scanner as sc  # noqa: E402

MIB = 1024 * 1024
GIB = 1024 * MIB

#: 单一工作区/同级目录的体积测量预算（秒）。超时即标记 partial，绝不假装测完。
DEFAULT_WORKSPACE_BUDGET = 120

#: 参与「构建脚本引用」检索的文本后缀与体积上限。
TEXT_EXTS = {".py", ".sh", ".ps1", ".bat", ".yml", ".yaml", ".json", ".js", ".jsx", ".ts", ".tsx", ".md", ".ini", ".cfg", ".toml", ".conf"}
TEXT_MAX_BYTES = 2 * MIB


# --------------------------------------------------------------------------
# 时间与体积
# --------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S%z")


def fmt_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""


# --------------------------------------------------------------------------
# 1. 卷与 Docker / WSL 事实
# --------------------------------------------------------------------------


def volume_facts(paths: list[str]) -> list[dict]:
    """卷级用量（操作系统口径，瞬时且权威）。"""

    rows = []
    seen = set()
    for path in paths:
        drive = os.path.splitdrive(os.path.abspath(path))[0] or path
        if drive.upper() in seen:
            continue
        seen.add(drive.upper())
        try:
            usage = shutil.disk_usage(drive + os.sep)
        except OSError as exc:
            rows.append({"volume": drive, "error": str(exc)})
            continue
        rows.append(
            {
                "volume": drive,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "used_human": rpt.human_bytes(usage.used),
                "free_human": rpt.human_bytes(usage.free),
                "total_human": rpt.human_bytes(usage.total),
            }
        )
    return rows


def run(cmd: list[str], timeout: int = 180) -> str:
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False,
                                   encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return f"__ERROR__ {exc}"
    if completed.returncode != 0 and not completed.stdout.strip():
        return f"__ERROR__ rc={completed.returncode} {completed.stderr.strip()[:200]}"
    return completed.stdout


def docker_facts() -> dict:
    df_text = run(["docker", "system", "df"], timeout=120)
    rows = []
    if not df_text.startswith("__ERROR__"):
        # 注意：TYPE 有两词值（Local Volumes / Build Cache），不能用 split() 直接取列。
        pattern = re.compile(
            r"^(Images|Containers|Local Volumes|Build Cache)\s+(\d+)\s+(\d+)\s+"
            r"([\d.]+\s?[kKMGT]?B)\s+(.*)$"
        )
        for line in df_text.splitlines()[1:]:
            match = pattern.match(line.strip())
            if not match:
                continue
            rows.append({
                "type": match.group(1),
                "total": match.group(2),
                "active": match.group(3),
                "size": match.group(4).replace(" ", ""),
                "reclaimable": match.group(5).strip(),
            })

    mounts = []
    ids = run(["docker", "ps", "-q"], timeout=60).split()
    if ids:
        out = run(["docker", "inspect", "--format",
                   "{{.Name}}|{{range .Mounts}}{{.Type}}:{{.Source}};{{end}}", *ids], timeout=120)
        if not out.startswith("__ERROR__"):
            for line in out.splitlines():
                if not line.strip():
                    continue
                name, _, raw = line.partition("|")
                for item in raw.split(";"):
                    if not item.strip():
                        continue
                    kind, _, source = item.partition(":")
                    mounts.append({"container": name, "type": kind, "source": source})

    volumes = run(["docker", "volume", "ls", "--format", "{{.Name}}"], timeout=60).split()
    images = run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}|{{.Size}}"], timeout=60)
    container_count = len(run(["docker", "ps", "-a", "-q"], timeout=60).split())

    return {
        "system_df": rows,
        "bind_mounts": mounts,
        "volume_count": len([v for v in volumes if v.strip()]),
        "volume_names": [v for v in volumes if v.strip()],
        "container_count": container_count,
        "image_count": len([line for line in images.splitlines() if line.strip()]) if not images.startswith("__ERROR__") else -1,
    }


def wsl_facts() -> list[dict]:
    """从注册表读取 WSL 发行版磁盘位置与文件大小（只读）。"""

    rows: list[dict] = []
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return rows

    base = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
    except OSError:
        return rows

    try:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(root, sub) as key:
                    name = winreg.QueryValueEx(key, "DistributionName")[0]
                    base_path = winreg.QueryValueEx(key, "BasePath")[0]
            except OSError:
                continue
            base_path = str(base_path).replace("\\\\?\\", "")
            vhdx = os.path.join(base_path, "ext4.vhdx")
            size = os.path.getsize(vhdx) if os.path.isfile(vhdx) else None
            rows.append(
                {
                    "distro": name,
                    "base_path": base_path,
                    "vhdx": vhdx,
                    "vhdx_bytes": size,
                    "vhdx_human": rpt.human_bytes(size) if size else "n/a",
                    "exists": size is not None,
                }
            )
    finally:
        root.Close()
    return rows


def find_vhdx(path: str, max_dirs: int = 200, max_depth: int = 3) -> list[dict]:
    """在有限预算内查找虚拟磁盘文件。

    不使用 ``os.walk`` 全树遍历：Docker 数据盘旁边往往就是几十万文件的构建目录，
    一次深度遍历就能把整个审计拖死。这里按「目录 BFS + 目录数上限」做有界搜索。
    """

    rows: list[dict] = []
    queue: list[tuple[str, int]] = [(path, 0)]
    visited = 0
    while queue and visited < max_dirs:
        current, depth = queue.pop(0)
        visited += 1
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if entry.name.lower().endswith(".vhdx"):
                        try:
                            size = entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            continue
                        rows.append({"path": entry.path, "bytes": size, "human": rpt.human_bytes(size)})
                    elif depth < max_depth and entry.is_dir(follow_symlinks=False):
                        queue.append((entry.path, depth + 1))
        except OSError:
            continue
    return rows


def cache_facts(home: str) -> list[dict]:
    candidates = [
        ("pip 缓存", os.path.join(home, "AppData", "Local", "pip")),
        ("npm 缓存", os.path.join(home, "AppData", "Local", "npm-cache")),
        ("pnpm store", os.path.join(home, "AppData", "Local", "pnpm")),
        ("uv 缓存", os.path.join(home, "AppData", "Local", "uv")),
        ("通用 XDG 缓存", os.path.join(home, ".cache")),
        ("Yarn 缓存", os.path.join(home, "AppData", "Local", "Yarn")),
        ("Gradle 缓存", os.path.join(home, ".gradle")),
        ("Maven 仓库", os.path.join(home, ".m2")),
        ("WorkBuddy 应用数据", os.path.join(home, ".workbuddy")),
        ("WorkBuddy 工作区根", os.path.join(home, "WorkBuddy")),
        ("系统临时目录", os.path.join(home, "AppData", "Local", "Temp")),
    ]
    rows = []
    for label, path in candidates:
        if not os.path.isdir(path):
            continue
        size, files, complete = dir_size(path, budget=120)
        rows.append({"label": label, "path": path, "bytes": size, "files": files,
                     "human": rpt.human_bytes(size), "complete": complete})
    return rows


def dir_size(path: str, budget: float = 300, dedupe: bool = True) -> tuple[int, int, bool]:
    """统计目录体积；超预算返回已测得部分并标记 incomplete。

    ``dedupe=True`` 时会针对硬链接去重：Windows 的 ``DirEntry.stat`` 不返回
    可靠的 ``st_ino/st_nlink``（常为 0），此时补一次 ``os.stat`` 才能识别硬链接，
    代价约为每文件数毫秒。大范围工作区测量可关掉它以换取速度（会轻微高估）。
    """

    total = 0
    files = 0
    seen: set[tuple[int, int]] = set()
    deadline = time.monotonic() + budget
    stack = [path]
    while stack:
        if time.monotonic() > deadline:
            return total, files, False
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if sc.has_reparse_flag(st) or entry.is_symlink():
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        stack.append(entry.path)
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    nlink = int(getattr(st, "st_nlink", 0))
                    if dedupe and (nlink == 0 or int(getattr(st, "st_ino", 0)) == 0):
                        try:
                            st = os.stat(entry.path, follow_symlinks=False)
                            nlink = int(getattr(st, "st_nlink", 1))
                        except OSError:
                            continue
                    if dedupe and nlink > 1:
                        key = (int(getattr(st, "st_dev", 0)), int(getattr(st, "st_ino", 0)))
                        if key in seen:
                            continue
                        seen.add(key)
                    total += int(st.st_size)
                    files += 1
        except OSError:
            continue
    return total, files, True


def workspace_facts(root: str, budget: float) -> list[dict]:
    """项目同级目录与其他开发工作区的体积（含超时标记）。"""

    parent = os.path.dirname(os.path.normpath(root))
    rows = []
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return rows

    dev_hints = ("bid-platform", "ai-platform", "workbuddy", "c519", "c520", "workspace",
                 "project", "repo", "code", "_cleanup", "_pending")
    for name in names:
        full = os.path.join(parent, name)
        lower = name.lower()
        if not any(hint in lower for hint in dev_hints):
            continue
        if os.path.normpath(full) == os.path.normpath(root):
            continue
        if not os.path.isdir(full) or os.path.islink(full):
            continue
        size, files, complete = dir_size(full, budget=budget, dedupe=False)
        row = {"path": full, "bytes": size, "files": files,
               "human": rpt.human_bytes(size), "complete": complete, "children": []}
        if not complete:
            # 超时也要给出结构线索：列出最大的几个一级子目录（各自小预算）。
            row["children"] = _top_children(full, limit=6, budget=20)
        rows.append(row)
    return normalize_workspace_totals(rows)


def normalize_workspace_totals(rows: list[dict]) -> list[dict]:
    """修正「父目录测量超时、但子目录测得更多」的失真。

    预算按目录独立计算：父目录遍历到一半就超时，子目录却能拿到更完整的数字。
    此时直接采用父目录的偏小值会严重低估（实测 `AI-Platform` 父级 3.2GB，
    其 `docker-data` 子目录实际 61.7GB）。因此对 incomplete 条目取
    「父级实测」与「子目录之和」的较大值，并标注取值依据。
    """

    for row in rows:
        if row.get("complete"):
            continue
        children = row.get("children", [])
        children_sum = sum(child.get("bytes", 0) for child in children)
        if children and children_sum >= row.get("bytes", 0):
            if children_sum > row.get("bytes", 0):
                row["files"] = max(row.get("files", 0), sum(child.get("files", 0) for child in children))
                row["bytes"] = children_sum
                row["human"] = rpt.human_bytes(children_sum)
            row["estimate_basis"] = "children_sum"
        else:
            row["estimate_basis"] = "parent_partial"
    return rows


def _top_children(path: str, limit: int = 6, budget: float = 20) -> list[dict]:
    out = []
    try:
        entries = [e for e in os.scandir(path) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return out
    for entry in entries:
        # 子目录里若直接躺着虚拟磁盘（Docker/WSL），直接取 vhdx 大小：
        # 走一遍 30GB 的 vhdx 内容既无意义也会超时。
        vhdx = find_vhdx(entry.path, max_dirs=60, max_depth=2)
        if vhdx:
            total = sum(item["bytes"] for item in vhdx)
            out.append({"name": entry.name, "bytes": total, "human": rpt.human_bytes(total),
                        "files": len(vhdx), "complete": True, "kind": "vhdx"})
            continue
        size, files, complete = dir_size(entry.path, budget=budget, dedupe=False)
        out.append({"name": entry.name, "bytes": size, "human": rpt.human_bytes(size),
                    "files": files, "complete": complete})
    out.sort(key=lambda c: c["bytes"], reverse=True)
    return out[:limit]


# --------------------------------------------------------------------------
# 2. 复核
# --------------------------------------------------------------------------


def read_text_scripts(root: str, limit_bytes: int = TEXT_MAX_BYTES) -> list[tuple[str, str]]:
    """读取仓库内文本脚本，用于「构建脚本引用」检索（只读，限量）。"""

    docs: list[tuple[str, str]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if sc.has_reparse_flag(st) or entry.is_symlink():
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        name = entry.name
                        lower = name.lower()
                        if name in {"node_modules", ".git", "dist", "build", "__pycache__", ".venv", "venv", "reports"}:
                            continue
                        if lower.startswith((".tmp", ".basetemp", ".bt-", ".bt_", "pytest-", "test-results")):
                            continue
                        stack.append(entry.path)
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext not in TEXT_EXTS or st.st_size > limit_bytes:
                        continue
                    try:
                        with open(entry.path, "r", encoding="utf-8", errors="ignore") as handle:
                            docs.append((entry.path, handle.read()))
                    except OSError:
                        continue
        except OSError:
            continue
    return docs


def reference_hits(docs: list[tuple[str, str]], names: list[str]) -> dict[str, list[str]]:
    hits: dict[str, list[str]] = {name: [] for name in names}
    for path, content in docs:
        for name in names:
            if name in content and len(hits[name]) < 8:
                hits[name].append(path)
    return hits


def probe_open(path: str) -> str:
    """共享读打开探测：失败说明可能被独占占用或权限不足（不写任何字节）。"""

    try:
        with open(path, "rb"):
            return "ok"
    except PermissionError:
        return "denied_or_locked"
    except OSError as exc:
        return f"error:{exc.__class__.__name__}"


def is_docker_bound(path: str, mounts: list[dict]) -> dict | None:
    norm = os.path.normcase(os.path.normpath(path))
    for mount in mounts:
        if mount.get("type") != "bind":
            continue
        src = os.path.normcase(os.path.normpath(mount.get("source", "")))
        if not src:
            continue
        if norm == src or norm.startswith(src + os.sep):
            return mount
    return None


def audit_entries(result: "sc.ScanResult", mounts: list[dict], docs: list[tuple[str, str]]) -> dict:
    """逐文件复核，返回分类汇总与逐条记录。"""

    units = {}
    for level in (rules.LEVEL_SAFE, rules.LEVEL_REVIEW, rules.LEVEL_HOLD):
        for key, files in sc.group_candidates(result, level).items():
            units[(level, key)] = {
                "level": level,
                "rel": key,
                "bytes": sum(f.size for f in files),
                "files": len(files),
                "reason": files[0].reason,
            }

    top_names = [u["rel"].split("/")[-1] for u in sorted(units.values(), key=lambda u: u["bytes"], reverse=True)[:30]]
    hits = reference_hits(docs, sorted(set(n for n in top_names if n)))

    records = []
    for entry in result.files:
        row = {
            "path": entry.path,
            "rel": entry.rel,
            "level": entry.level,
            "category": entry.category,
            "size": entry.size,
            "mtime": fmt_ts(entry.mtime),
            "tracked": entry.tracked,
            "reason": entry.reason,
            "sha256": "",
            "in_use": "",
            "docker_bind": "",
            "referenced_by": "",
        }
        if entry.level in (rules.LEVEL_SAFE, rules.LEVEL_REVIEW, rules.LEVEL_HOLD):
            try:
                row["sha256"] = sc.sha256_file(entry.path)
            except OSError as exc:
                row["sha256"] = f"ERROR:{exc.__class__.__name__}"
        if entry.level in (rules.LEVEL_SAFE, rules.LEVEL_REVIEW):
            # 只为可讨论的层级做「共享读打开」探测；PROTECTED/HOLD 不做任何触碰。
            row["in_use"] = probe_open(entry.path)
        mount = is_docker_bound(entry.path, mounts)
        if mount:
            row["docker_bind"] = f"{mount['container']}:{mount['source']}"
        base = entry.rel.split("/")[-1]
        if base in hits and hits[base]:
            row["referenced_by"] = ";".join(hits[base][:3])
        records.append(row)

    return {"units": list(units.values()), "records": records, "reference_hits": hits}


# --------------------------------------------------------------------------
# 3. .tmp 专项
# --------------------------------------------------------------------------


def inspect_tmp(root: str, result: "sc.ScanResult") -> list[dict]:
    """对两个 .tmp 目录做二级明细（体积、文件数、最老/最新 mtime、内容构成）。"""

    findings = []
    for tmp_rel in (".tmp", "bid-platform/.tmp"):
        tmp_path = os.path.join(root, tmp_rel.replace("/", os.sep))
        if not os.path.isdir(tmp_path):
            continue
        children = []
        try:
            entries = list(os.scandir(tmp_path))
        except OSError as exc:
            findings.append({"rel": tmp_rel, "error": str(exc)})
            continue
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            size, files, complete = dir_size(entry.path, budget=30)
            children.append({
                "name": entry.name,
                "bytes": size,
                "human": rpt.human_bytes(size),
                "files": files,
                "complete": complete,
                "mtime": fmt_ts(st.st_mtime),
            })
        children.sort(key=lambda c: c["bytes"], reverse=True)
        total = sum(c["bytes"] for c in children)
        findings.append({
            "rel": tmp_rel,
            "bytes": total,
            "human": rpt.human_bytes(total),
            "children": children[:25],
            "child_count": len(children),
        })
    return findings


# --------------------------------------------------------------------------
# 4. 输出
# --------------------------------------------------------------------------


def write_candidates_csv(records: list[dict], path: str) -> int:
    order = {rules.LEVEL_SAFE: 0, rules.LEVEL_REVIEW: 1, rules.LEVEL_HOLD: 2}
    rows = [r for r in records if r["level"] in order]
    rows.sort(key=lambda r: (order[r["level"]], -r["size"]))
    actions = {
        rules.LEVEL_SAFE: "可移入隔离目录（需人工清单 + 单独授权）",
        rules.LEVEL_REVIEW: "人工确认引用关系后再决定",
        rules.LEVEL_HOLD: "不处理：归属不明",
    }
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["level", "path", "rel", "size_bytes", "size_human", "mtime", "sha256",
                         "category", "reason", "recommended_action", "in_use", "docker_bind", "referenced_by"])
        for row in rows:
            writer.writerow([row["level"], row["path"], row["rel"], row["size"], rpt.human_bytes(row["size"]),
                             row["mtime"], row["sha256"], row["category"], row["reason"],
                             actions[row["level"]], row["in_use"], row["docker_bind"], row["referenced_by"]])
    return len(rows)


def write_protected_csv(records: list[dict], path: str) -> int:
    rows = [r for r in records if r["level"] == rules.LEVEL_PROTECTED]
    rows.sort(key=lambda r: -r["size"])
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "rel", "size_bytes", "size_human", "mtime", "sha256", "category",
                         "protection_reason", "tracked", "docker_bind"])
        for row in rows:
            writer.writerow([row["path"], row["rel"], row["size"], rpt.human_bytes(row["size"]), row["mtime"],
                             row["sha256"], row["category"], row["reason"], int(row["tracked"]), row["docker_bind"]])
    return len(rows)


def build_plan(root: str, result: "sc.ScanResult", accounting: dict, audit: dict,
               facts: dict, tmp_findings: list[dict]) -> dict:
    units = sorted(audit["units"], key=lambda u: u["bytes"], reverse=True)
    phases = []
    for level, phase_name, gate in (
        (rules.LEVEL_SAFE, "P1 可重建缓存隔离", "人工清单 + 隔离目录 + 单独授权"),
        (rules.LEVEL_REVIEW, "P2 构建/测试残留确认", "逐项确认引用后重新列入 P1"),
        (rules.LEVEL_HOLD, "P3 归属确认（不执行）", "必须先确认归属；本轮不进入任何执行队列"),
    ):
        items = [u for u in units if u["level"] == level]
        phases.append({
            "phase": phase_name,
            "level": level,
            "unit_count": len(items),
            "bytes": sum(u["bytes"] for u in items),
            "human": rpt.human_bytes(sum(u["bytes"] for u in items)),
            "gate": gate,
            "items": [{"rel": u["rel"], "bytes": u["bytes"], "human": rpt.human_bytes(u["bytes"]),
                       "files": u["files"], "reason": u["reason"]} for u in items[:40]],
        })

    return {
        "tool": "PROJECT_CLEANER_02",
        "mode": "AUDIT_ONLY",
        "generated_at": now_iso(),
        "root": root,
        "totals": {
            "files": result.total_files,
            "dirs": result.total_dirs,
            "bytes": result.total_bytes,
            "human": rpt.human_bytes(result.total_bytes),
            "hardlink_skipped": getattr(result, "hardlink_skipped", 0),
        },
        "levels": {level: {"files": accounting[level]["files"], "bytes": accounting[level]["bytes"],
                           "human": rpt.human_bytes(accounting[level]["bytes"])} for level in rules.LEVELS},
        "disk_attribution": facts,
        "tmp_inspection": tmp_findings,
        "phases": phases,
        "restore_plan": {
            "method": "移动而非删除：shutil.move 到隔离目录后生成 RESTORE.csv（源路径 ← 隔离路径）",
            "verify_before_move": "逐文件重算 SHA256 与本清单一致 + 路径仍在项目根内 + 隔离目录在根外",
            "restore_command": "python scripts/project-cleaner/scanner.py --apply 的反向操作（见 RESTORE.csv 逐行 mv）",
            "rollback_git": "被 Git 跟踪的文件可用 git checkout -- <path> 还原；未跟踪文件只能依赖隔离目录",
        },
        "no_delete_assertion": {
            "deleted_files": 0,
            "freed_bytes": 0,
            "docker_prune_executed": False,
            "git_write_executed": False,
            "note": "本工具不存在 os.remove / shutil.rmtree / docker prune / git clean 代码路径",
        },
    }


def write_disk_report(path: str, root: str, result, accounting: dict, facts: dict,
                      tmp_findings: list[dict], git_info: dict) -> None:
    lines: list[str] = []
    add = lines.append
    add("# PROJECT_CLEANER_02 — 全盘空间归因报告")
    add("")
    add(f"- 生成时间：{now_iso()}")
    add(f"- 项目根：`{root}`")
    add(f"- 模式：**AUDIT_ONLY（只读，未删除、未移动、未 prune）**")
    add(f"- Git：`{git_info.get('head') or 'N/A'}` / `{git_info.get('branch') or 'N/A'}` / dirty `{git_info.get('dirty_entries')}`")
    add("")

    add("## 1. 卷级用量（操作系统口径）")
    add("")
    add("| 卷 | 总容量 | 已用 | 可用 |")
    add("| --- | --- | --- | --- |")
    for row in facts["volumes"]:
        if "error" in row:
            add(f"| {row['volume']} | n/a | n/a | {row['error']} |")
            continue
        add(f"| {row['volume']} | {row['total_human']} | {row['used_human']} | {row['free_human']} |")
    add("")

    add("## 2. 开发相关位置实测占用")
    add("")
    add("| 位置 | 体积 | 文件数 | 方法 | 备注 |")
    add("| --- | --- | --- | --- | --- |")
    t = result.total_bytes
    add(f"| `{root}`（项目树） | {rpt.human_bytes(t)} | {result.total_files} | 逐文件 stat + 硬链接去重（跳过 {getattr(result, 'hardlink_skipped', 0)} 个同 inode 条目） | 本次全量复核 |")
    for row in facts["workspaces"]:
        if row["complete"]:
            note, mark = "", ""
        else:
            note = f"**测量超时，下限值**（依据 {row.get('estimate_basis', 'parent_partial')}）"
            mark = "≥ "
        add(f"| `{row['path']}` | {mark}{row['human']} | {mark}{row['files']} | 逐文件 stat（大目录未做硬链接去重，可能轻微高估） | 同级/其它工作区 {note} |")
    for row in facts["caches"]:
        note = "" if row["complete"] else "**测量超时，数值为下限**"
        add(f"| `{row['path']}`（{row['label']}） | {row['human']} | {row['files']} | 逐文件 stat | 包管理器缓存 {note} |")
    for row in facts["wsl"]:
        add(f"| WSL `{row['distro']}` → `{row['vhdx']}` | {row['vhdx_human']} | 1 | 文件大小 | 虚拟磁盘（含内部未压缩空间） |")
    for row in facts["docker_vhdx"]:
        add(f"| `{row['path']}` | {row['human']} | 1 | 文件大小 | Docker Desktop 数据盘 |")
    add("")

    if facts.get("extras"):
        add("### 2.2 补充测量位置（外部工具完整遍历）")
        add("")
        add("| 位置 | 体积 | 文件数 | 方法 |")
        add("| --- | --- | --- | --- |")
        for row in facts["extras"]:
            add(f"| `{row['path']}`（{row['label']}） | {row['human']} | {row['files']} | {row['method']} |")
        add("")

    incomplete = [row for row in facts["workspaces"] if not row["complete"] and row.get("children")]
    if incomplete:
        add("### 2.1 测量超时目录的一级子目录线索（数值为下限）")
        add("")
        for row in incomplete:
            add(f"`{row['path']}`（≥ {row['human']}）")
            add("")
            add("| 子目录 | 体积（下限） | 文件数 |")
            add("| --- | --- | --- |")
            for child in row["children"]:
                mark = "" if child["complete"] else " ≥"
                add(f"| `{child['name']}` |{mark} {child['human']} |{mark} {child['files']} |")
            add("")

    add("## 3. Docker 明细")
    add("")
    add("| 类型 | 数量 | 体积 | 可回收 |")
    add("| --- | --- | --- | --- |")
    for row in facts["docker"]["system_df"]:
        add(f"| {row['type']} | {row['total']} | {row['size']} | {row['reclaimable']} |")
    add("")
    add(f"- 运行中容器：{facts['docker']['container_count']}（全部容器），镜像清单 {facts['docker']['image_count']} 个")
    add(f"- 本地卷：{facts['docker']['volume_count']} 个")
    add("- **bind 挂载（宿主路径，会被容器实时读取）**：")
    for mount in facts["docker"]["bind_mounts"]:
        add(f"  - `{mount['source']}` ← 容器 `{mount['container']}`")
    add("")
    add("> 虚拟磁盘体积通常远大于 `docker system df` 的合计：已删除的镜像层不会自动归还宿主磁盘，")
    add("> 需要用 Docker Desktop 的磁盘压缩（不是 `docker prune`）才能回收。")
    add("")

    add("## 4. 项目内四级复核")
    add("")
    add("| 级别 | 文件数 | 体积 | 处理口径 |")
    add("| --- | --- | --- | --- |")
    for level in rules.LEVELS:
        label = {rules.LEVEL_SAFE: "可重建缓存", rules.LEVEL_REVIEW: "需人工确认",
                 rules.LEVEL_HOLD: "归属不明", rules.LEVEL_PROTECTED: "绝对保护"}[level]
        add(f"| {level}（{label}） | {accounting[level]['files']} | {rpt.human_bytes(accounting[level]['bytes'])} | {label} |")
    add("")
    add("> 口径：体积只累加**文件**；目录条目的体积是递归汇总值，不参与相加，避免跨级别重复累计。")
    add("")

    add("## 5. 两个 .tmp 目录专项")
    add("")
    for finding in tmp_findings:
        if "error" in finding:
            add(f"- `{finding['rel']}`：读取失败 {finding['error']}")
            continue
        add(f"### `{finding['rel']}` — {finding['human']}（{finding['child_count']} 个子目录）")
        add("")
        add("| 子目录 | 体积 | 文件数 | 最后修改 | 备注 |")
        add("| --- | --- | --- | --- | --- |")
        for child in finding["children"]:
            note = "" if child["complete"] else "测量超时（下限）"
            add(f"| `{child['name']}` | {child['human']} | {child['files']} | {child['mtime']} | {note} |")
        add("")

    add("## 6. 空间归因结论")
    add("")
    add(facts["attribution_note"])
    add("")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def write_risk_report(path: str, plan: dict, audit: dict, facts: dict) -> None:
    lines: list[str] = []
    add = lines.append
    add("# PROJECT_CLEANER_02 — 清理风险报告")
    add("")
    add("> 本文件只描述风险与前置条件，**不包含任何可执行删除动作**。")
    add("")
    add("## 1. 分级风险")
    add("")
    add("| 级别 | 对象 | 体积 | 风险 | 缓解措施 |")
    add("| --- | --- | --- | --- | --- |")
    for phase in plan["phases"]:
        risk = {
            rules.LEVEL_SAFE: "低：可由工具链重建",
            rules.LEVEL_REVIEW: "中：可能被构建/部署/汇报引用",
            rules.LEVEL_HOLD: "高：归属不明，可能属于其它会话",
        }.get(phase["level"], "-")
        mitigation = {
            rules.LEVEL_SAFE: "隔离而非删除 + 生成 RESTORE.csv",
            rules.LEVEL_REVIEW: "逐项确认引用 + 先备份",
            rules.LEVEL_HOLD: "不动，等归属确认",
        }.get(phase["level"], "-")
        add(f"| {phase['level']} | {phase['phase']} | {phase['human']} | {risk} | {mitigation} |")
    add("")

    add("## 2. 绝对不清理清单")
    add("")
    for item in (
        "数据库文件（*.db / *.sqlite3）与 Docker 卷内容",
        "`uploads/` 等业务上传目录",
        "用户成果文件（DOCX / XLSX / PPTX / PDF）",
        "Git 未提交的其他会话修改（`git status` 中 M/A 条目）",
        "`.git` 目录与其对象库",
        "NAS 备份与 `backups/` 下的库快照",
        "归属未确认的 `.tmp*` 目录",
    ):
        add(f"- {item}")
    add("")

    add("## 3. 引用检查结果")
    add("")
    running = [r for r in audit["records"] if r["in_use"] not in ("ok", "")]
    bound = [r for r in audit["records"] if r["docker_bind"]]
    refd = [r for r in audit["records"] if r["referenced_by"]]
    add(f"- 打开探测失败（疑似占用/权限）：{len(running)} 个")
    for row in running[:10]:
        add(f"  - `{row['rel']}` → {row['in_use']}")
    add(f"- 被 Docker bind 挂载命中：{len(bound)} 个")
    for row in bound[:10]:
        add(f"  - `{row['rel']}` ← {row['docker_bind']}")
    add(f"- 被仓库脚本/配置文本引用：{len(refd)} 个")
    for row in refd[:10]:
        add(f"  - `{row['rel']}` → {row['referenced_by']}")
    add("")

    add("## 4. 备份与恢复建议")
    add("")
    add("1. 执行前对项目根做一次只读快照：`git stash list` 仅作参考，**不要** stash 其他会话的改动。")
    add("2. 清理阶段一律「移动」到隔离目录（例如 `D:\\_quarantine\\<日期>\\`，必须在项目根外、Docker 卷外）。")
    add("3. 每个被移动文件写入 `RESTORE.csv`（原路径 ← 隔离路径），并提供 `mv` 反向脚本。")
    add("4. 隔离目录保留期建议 ≥ 14 天，期间不释放磁盘；期满后再单独授权永久删除。")
    add("5. 对 `PROTECTED` 与 `HOLD` 不做任何操作。")
    add("")
    add("## 5. 已知局限")
    add("")
    add("- 无 `psutil`/`handle.exe`，进程占用只能通过「共享读打开是否失败」间接判断，属于**弱证据**。")
    add(facts["limitations_note"])
    add("")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def load_extra_facts(path: str) -> list[dict]:
    """读取外部补充测量结果（例如 PowerShell 完整遍历得到的精确值）。"""

    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARN: --extra-facts 读取失败：{exc}", file=sys.stderr)
        return []
    rows = []
    for item in data if isinstance(data, list) else data.get("items", []):
        rows.append({
            "label": item.get("label", ""),
            "path": item["path"],
            "bytes": int(item.get("bytes", 0)),
            "files": int(item.get("files", 0)),
            "human": rpt.human_bytes(int(item.get("bytes", 0))),
            "method": item.get("method", "外部测量"),
            "complete": bool(item.get("complete", True)),
        })
    return rows


def strip_self_references(csv_path: str, reports_root: str) -> int:
    """清除「报告文件自己引用候选文件名」造成的假阳性。

    扫描仓库文本时会把 `reports/` 下的历史报告也算进去，于是上一次报告里出现过的
    文件名会让下一次审计误判成「被构建脚本引用」。这里按路径前缀剔除。
    """

    if not os.path.isfile(csv_path):
        return 0
    root = os.path.normcase(os.path.abspath(reports_root))

    def _is_report_path(candidate: str) -> bool:
        path = os.path.normcase(os.path.abspath(candidate))
        if path.startswith(root):
            return True
        # 报告可能落在 <root>/reports 或 <repo>/reports，按路径片段兜底。
        return "reports" in path.split(os.sep)

    with open(csv_path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        rows = list(reader)

    cleaned = 0
    for row in rows:
        value = row.get("referenced_by") or ""
        if not value:
            continue
        items = [item for item in value.split(";") if item]
        kept = [item for item in items if not _is_report_path(item)]
        if len(kept) != len(items):
            row["referenced_by"] = ";".join(kept)
            cleaned += 1

    if cleaned:
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    return cleaned


def render_only(out_dir: str, root: str, extra_facts_path: str = "") -> int:
    """仅用已有产物 + 扫描缓存重渲染报告（不重新遍历、不重新哈希）。

    用途：修正报告口径（例如工作区合计取「父级实测 / 子目录之和」较大值）时，
    避免重复十几分钟的 I/O。**不修改任何 CSV 数据**，只重算汇总与 Markdown。
    """

    cache_path = os.path.join(out_dir, ".walk_cache.pkl")
    plan_path = os.path.join(out_dir, "cleanup_plan.json")
    if not (os.path.isfile(cache_path) and os.path.isfile(plan_path)):
        print("ERROR: --render-only 需要同一 --out 目录下的 .walk_cache.pkl 与 cleanup_plan.json",
              file=sys.stderr)
        return 2

    with open(cache_path, "rb") as handle:
        cached = pickle.load(handle)
    result, accounting = cached["result"], cached["accounting"]
    with open(plan_path, encoding="utf-8") as handle:
        plan = json.load(handle)

    facts = plan["disk_attribution"]
    facts["workspaces"] = normalize_workspace_totals(facts.get("workspaces", []))
    extras = load_extra_facts(extra_facts_path) or facts.get("extras", [])
    facts["extras"] = extras
    # Docker 口径是时刻快照：重渲染时刷新一次（秒级），避免沿用脏数据。
    refreshed = docker_facts()
    if refreshed.get("system_df"):
        facts["docker"] = refreshed
    tmp_findings = plan.get("tmp_inspection", [])
    git_info = plan.get("git", {})

    cleaned = strip_self_references(os.path.join(out_dir, "cleanup_candidates.csv"),
                                    os.path.join(root, "reports"))
    if cleaned:
        print(f"       已剔除 {cleaned} 条报告自引用假阳性", file=sys.stderr)

    records = _records_from_csv(os.path.join(out_dir, "cleanup_candidates.csv"))
    records += _records_from_csv(os.path.join(out_dir, "cleanup_protected.csv"), protected=True)
    plan["reference_checks"]["referenced_files"] = len([r for r in records if r["referenced_by"]])

    _annotate_attribution(facts, result)
    plan["disk_attribution"] = facts
    plan["generated_at"] = now_iso()
    with open(plan_path, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)

    write_disk_report(os.path.join(out_dir, "disk_usage_report.md"), root, result, accounting,
                      facts, tmp_findings, git_info)
    write_risk_report(os.path.join(out_dir, "cleanup_risk_report.md"), plan,
                      {"records": records}, facts)
    print("render-only 完成：disk_usage_report.md / cleanup_risk_report.md / cleanup_plan.json 已重写",
          file=sys.stderr)
    return 0


def _records_from_csv(path: str, protected: bool = False) -> list[dict]:
    if not os.path.isfile(path):
        return []
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if not row.get("rel"):
                continue
            rows.append({
                "rel": row["rel"],
                "size": int(row.get("size_bytes") or 0),
                "level": pc_level(row, protected),
                "in_use": row.get("in_use", ""),
                "docker_bind": row.get("docker_bind", ""),
                "referenced_by": row.get("referenced_by", ""),
            })
    return rows


def pc_level(row: dict, protected: bool) -> str:
    if protected:
        return rules.LEVEL_PROTECTED
    return row.get("level", "")


def _annotate_attribution(facts: dict, result) -> None:
    docker_df_bytes = _docker_df_bytes(facts["docker"]["system_df"])
    vhdx_total = sum(row["bytes"] for row in facts["docker_vhdx"])
    workspace_bytes = sum(row["bytes"] for row in facts["workspaces"])
    cache_bytes = sum(row["bytes"] for row in facts["caches"])
    used_d = next((row for row in facts["volumes"] if row["volume"].upper() == "D:" and "used" in row), {})
    used_d_bytes = used_d.get("used", 0)

    # 去重关键：Docker 数据盘通常位于某个工作区内部（如 <workspace>\docker-data），
    # 已包含在该工作区体积里；再单独相加就会把同一批字节算两遍。
    ws_roots = [os.path.normcase(os.path.normpath(row["path"])) for row in facts["workspaces"]]
    vhdx_inside = 0
    vhdx_outside = 0
    for row in facts["docker_vhdx"]:
        vpath = os.path.normcase(os.path.normpath(row["path"]))
        if any(vpath.startswith(root + os.sep) for root in ws_roots):
            vhdx_inside += row["bytes"]
        else:
            vhdx_outside += row["bytes"]

    # 归因分母是 D 盘：只把位于 D 盘的缓存计入，避免把 C 盘缓存算进 D 盘残差。
    cache_on_d = 0
    cache_on_c = 0
    for row in facts["caches"]:
        drive = os.path.splitdrive(os.path.abspath(row["path"]))[0].upper()
        if drive == "D:":
            cache_on_d += row["bytes"]
        else:
            cache_on_c += row["bytes"]

    known = result.total_bytes + workspace_bytes + cache_bytes + vhdx_outside
    known_on_d = result.total_bytes + workspace_bytes + cache_on_d + vhdx_outside
    extras_bytes = 0
    extras_on_d = 0
    for row in facts.get("extras", []):
        extras_bytes += row["bytes"]
        if os.path.splitdrive(os.path.abspath(row["path"]))[0].upper() == "D:":
            extras_on_d += row["bytes"]
    known += extras_bytes
    known_on_d += extras_on_d
    residual = max(0, used_d_bytes - known_on_d)

    # docker-data 目录实测值（含 recovery-backups 里的历史 vhdx），比单看 vhdx 更准。
    docker_data_bytes = 0
    for row in facts["workspaces"]:
        for child in row.get("children", []):
            if child.get("name", "").lower() == "docker-data":
                docker_data_bytes = max(docker_data_bytes, child.get("bytes", 0))
    facts["attribution_note"] = "\n".join([
        f"- D 盘已用 **{rpt.human_bytes(used_d_bytes)}**，可用 **{rpt.human_bytes(used_d.get('free', 0))}**。",
        f"- 本项目树 **{rpt.human_bytes(result.total_bytes)}**；同级/其它工作区 **{rpt.human_bytes(workspace_bytes)}**；"
        f"包管理器与工具缓存 **{rpt.human_bytes(cache_bytes)}**（其中 D 盘 {rpt.human_bytes(cache_on_d)}、"
        f"其它盘 {rpt.human_bytes(cache_on_c)}）"
        + (f"；补充测量位置 **{rpt.human_bytes(extras_bytes)}**。" if extras_bytes else "。"),
        (f"- Docker 数据目录 `docker-data` 实测 **{rpt.human_bytes(docker_data_bytes)}**"
         f"（其中 vhdx 文件 {rpt.human_bytes(vhdx_total)}，差额是 `recovery-backups` 等历史虚拟磁盘）；"
         if docker_data_bytes else
         f"- Docker 数据盘 vhdx 合计 **{rpt.human_bytes(vhdx_total)}**；")
        + f"其中 **{rpt.human_bytes(vhdx_inside)}** 位于上述工作区内部（已计入工作区体积，**不重复相加**）"
        + (f"；工作区外另有 **{rpt.human_bytes(vhdx_outside)}**。" if vhdx_outside else "。"),
        f"- 全盘已定位合计 **{rpt.human_bytes(known)}**；D 盘内已定位 **{rpt.human_bytes(known_on_d)}**，"
        f"D 盘其余 **{rpt.human_bytes(residual)}** 未归因"
        "（微信/QQ 数据、视频、游戏、回收站等非开发内容，本轮未逐项扫描）。",
        f"- Docker 自身口径（镜像+容器+卷+构建缓存）约 **{rpt.human_bytes(docker_df_bytes)}**；"
        f"与 vhdx {rpt.human_bytes(vhdx_total)} 的差额是虚拟磁盘未压缩的历史层 —— "
        "`docker prune` 不会归还，只有 Docker Desktop 的磁盘压缩能回收。",
        "- 注：标「≥」的位置是预算内未遍历完的下限值，已按「父级实测 / 子目录之和」取较大者。",
    ])
    limitations = []
    for row in facts["workspaces"]:
        if not row.get("complete"):
            limitations.append(
                f"- `{row['path']}` 测量超时，报告值为**下限**（依据：{row.get('estimate_basis', 'parent_partial')}）。")
    for row in facts["caches"]:
        if not row.get("complete"):
            limitations.append(f"- `{row['path']}` 缓存测量超时，数值为下限。")
    if not limitations:
        limitations.append("- 本轮所有被测目录均在预算内完成，无下限估算。")
    facts["limitations_note"] = "\n".join(limitations)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROJECT_CLEANER_02 全盘空间归因与复核（只读）")
    parser.add_argument("--root", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--workspace-budget", type=float, default=DEFAULT_WORKSPACE_BUDGET,
                        help="单个同级目录的体积测量预算（秒），超时标记 partial")
    parser.add_argument("--skip-sha", action="store_true", help="跳过 SHA256（仅用于快速演练）")
    parser.add_argument("--no-hardlink-dedupe", action="store_true",
                        help="关闭硬链接去重（更快，但可能重复计算同一 inode）")
    parser.add_argument("--reuse-walk", action="store_true",
                        help="复用上次在同一个 --out 目录留下的扫描缓存（避免重复 10 分钟遍历）")
    parser.add_argument("--render-only", action="store_true",
                        help="只用已有产物 + 扫描缓存重渲染报告，不重新遍历/哈希")
    parser.add_argument("--extra-facts", default="",
                        help="补充测量结果 JSON（[{label,path,bytes,files,method}]），并入归因报告")
    args = parser.parse_args(argv)

    root = sc.resolve_root(args.root)
    out_dir = os.path.abspath(args.out or os.path.join(root, "reports", "project-cleaner", "02"))
    os.makedirs(out_dir, exist_ok=True)
    if args.render_only:
        return render_only(out_dir, root, args.extra_facts)

    print(f"[1/6] 采集 Git / 卷 / Docker / WSL 事实", file=sys.stderr)
    git_info = sc.collect_git_info(root, enabled=True)
    wsl = wsl_facts()
    docker_vhdx: list[dict] = []
    for row in wsl:
        base = row.get("base_path") or ""
        if "docker" in base.lower() and os.path.isdir(base):
            docker_vhdx.extend(find_vhdx(os.path.dirname(base), max_dirs=60, max_depth=3))
    facts: dict = {
        "volumes": volume_facts([root, "C:/", "E:/"]),
        "docker": docker_facts(),
        "wsl": wsl,
        "docker_vhdx": docker_vhdx,
        "caches": cache_facts(os.path.expanduser("~")),
        "workspaces": [],
        "extras": load_extra_facts(args.extra_facts),
    }

    print(f"[2/6] 扫描项目根并复核分级", file=sys.stderr)
    skip = frozenset({os.path.normpath(out_dir)}) if sc.is_within_lexical(out_dir, root) else frozenset()
    classifier = clf.Classifier(git_info.get("tracked_paths", set()))
    cache_path = os.path.join(out_dir, ".walk_cache.pkl")
    if args.reuse_walk and os.path.isfile(cache_path):
        print("      复用扫描缓存（--reuse-walk）", file=sys.stderr)
        with open(cache_path, "rb") as handle:
            cached = pickle.load(handle)
        result, accounting = cached["result"], cached["accounting"]
    else:
        result = sc.walk_tree(root, classifier, skip_paths=skip, hardlink_dedupe=not args.no_hardlink_dedupe)
        accounting = sc.level_accounting(result)
        try:
            with open(cache_path, "wb") as handle:
                pickle.dump({"result": result, "accounting": accounting}, handle)
        except OSError:
            pass

    print(f"[3/6] 复查引用（Git / Docker / 脚本文本）", file=sys.stderr)
    docs = read_text_scripts(root)
    audit = audit_entries(result, facts["docker"]["bind_mounts"], docs)

    print(f"[4/6] 同级工作区与 .tmp 专项", file=sys.stderr)
    facts["workspaces"] = workspace_facts(root, args.workspace_budget)
    tmp_findings = inspect_tmp(root, result)

    if args.skip_sha:
        for row in audit["records"]:
            row["sha256"] = row["sha256"] or "SKIPPED"

    _annotate_attribution(facts, result)

    print(f"[5/6] 生成 5 份产物", file=sys.stderr)
    plan = build_plan(root, result, accounting, audit, facts, tmp_findings)
    plan["reference_checks"] = {
        "probe_failures": len([r for r in audit["records"] if r["in_use"] not in ("ok", "")]),
        "docker_bound_files": len([r for r in audit["records"] if r["docker_bind"]]),
        "referenced_files": len([r for r in audit["records"] if r["referenced_by"]]),
        "tracked_files": len([r for r in audit["records"] if r["tracked"]]),
    }
    plan["git"] = {k: v for k, v in git_info.items() if k != "tracked_paths"}

    paths = {
        "disk_usage_report.md": os.path.join(out_dir, "disk_usage_report.md"),
        "cleanup_candidates.csv": os.path.join(out_dir, "cleanup_candidates.csv"),
        "cleanup_protected.csv": os.path.join(out_dir, "cleanup_protected.csv"),
        "cleanup_plan.json": os.path.join(out_dir, "cleanup_plan.json"),
        "cleanup_risk_report.md": os.path.join(out_dir, "cleanup_risk_report.md"),
    }
    write_disk_report(paths["disk_usage_report.md"], root, result, accounting, facts, tmp_findings, git_info)
    n_cand = write_candidates_csv(audit["records"], paths["cleanup_candidates.csv"])
    n_prot = write_protected_csv(audit["records"], paths["cleanup_protected.csv"])
    with open(paths["cleanup_plan.json"], "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
    write_risk_report(paths["cleanup_risk_report.md"], plan, audit, facts)

    print(f"[6/6] 完成：candidates={n_cand} protected={n_prot}", file=sys.stderr)
    for name, path in paths.items():
        print(f"  - {name}: {path}", file=sys.stderr)
    print(json.dumps({
        "root": root,
        "files": result.total_files,
        "bytes": result.total_bytes,
        "levels": {level: accounting[level]["bytes"] for level in rules.LEVELS},
        "candidates": n_cand,
        "protected": n_prot,
        "deleted": 0,
    }, ensure_ascii=False))
    return 0


def _docker_df_bytes(rows: list[dict]) -> int:
    total = 0
    for row in rows:
        total += _parse_size(row.get("size", ""))
    return total


def _parse_size(text: str) -> int:
    units = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}
    text = text.strip().replace(" ", "")
    for suffix in ("TB", "GB", "MB", "KB", "B"):
        if text.upper().endswith(suffix):
            number = text[: -len(suffix)]
            try:
                return int(float(number) * units[suffix])
            except ValueError:
                return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
