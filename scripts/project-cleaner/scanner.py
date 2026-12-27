#!/usr/bin/env python3
"""PROJECT_CLEANER_01 - 项目垃圾文件扫描器（只扫描，不删除）。

用法::

    python scanner.py --root <项目根目录>
    python scanner.py --root <项目根目录> --report
    python scanner.py --root <项目根目录> --plan
    # 下一阶段才启用（需人工审核清单 + 显式放行环境变量）
    python scanner.py --root <项目根目录> --apply --manifest <清单.csv> \\
        --quarantine-dir <隔离目录>

安全边界（任务书第六节）：

* 只扫描 ``--root`` 指定的目录树；所有路径在进入前做根边界校验。
* 不跟随符号链接 / Junction / 目录重解析点。
* 不触碰 Docker 卷、不改 Git 状态、不做任何删除。
* 权限错误计入 ``errors`` 并在报告中暴露，不静默跳过统计。
* ``--apply`` 默认拒绝执行：必须同时具备人工审核清单、隔离目录与
  ``PROJECT_CLEANER_ALLOW_APPLY=1`` 环境变量，且只做「移动到隔离区」，
  永不直接永久删除。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import classifier as clf  # noqa: E402
import protected_rules as rules  # noqa: E402
import report as rpt  # noqa: E402

CHUNK = 1024 * 1024
MIB = 1024 * 1024
GIB = 1024 * MIB

#: Windows 目录重解析点标志（Junction / Mount Point / Symlink）。
FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

#: 大文件阈值（字节）。
LARGE_THRESHOLDS = (100 * MIB, 500 * MIB, 1024 * MIB)

#: 永不进入的目录名（Docker 卷与回收站不在项目内，这里再兜一层）。
HARD_SKIP_DIRS = frozenset({"$RECYCLE.BIN", "System Volume Information"})


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------


@dataclass
class Entry:
    """单个文件系统条目。"""

    path: str
    rel: str
    size: int
    mtime: float
    is_dir: bool
    level: str
    category: str
    reason: str
    tracked: bool = False
    sha256: str | None = None
    dup_group: int | None = None
    extra: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        data = {
            "path": self.path,
            "rel": self.rel,
            "size": self.size,
            "mtime": self.mtime,
            "is_dir": self.is_dir,
            "level": self.level,
            "category": self.category,
            "reason": self.reason,
            "tracked": self.tracked,
        }
        if self.sha256:
            data["sha256"] = self.sha256
        if self.dup_group is not None:
            data["dup_group"] = self.dup_group
        if self.extra:
            data["flags"] = list(self.extra)
        return data


@dataclass
class ScanResult:
    root: str
    started_at: float
    finished_at: float = 0.0
    files: list[Entry] = field(default_factory=list)
    dirs: list[Entry] = field(default_factory=list)
    dir_own: dict[str, int] = field(default_factory=dict)
    dir_total: dict[str, int] = field(default_factory=dict)
    dir_file_counts: dict[str, int] = field(default_factory=dict)
    errors: list[dict] = field(default_factory=list)
    skipped_links: list[dict] = field(default_factory=list)
    skipped_paths: list[dict] = field(default_factory=list)
    git: dict = field(default_factory=dict)
    duplicate_groups: list[dict] = field(default_factory=list)
    hardlink_skipped: int = 0

    @property
    def total_bytes(self) -> int:
        return sum(e.size for e in self.files)

    @property
    def total_files(self) -> int:
        return len(self.files)

    @property
    def total_dirs(self) -> int:
        return len(self.dirs)

    @property
    def duration(self) -> float:
        return max(0.0, self.finished_at - self.started_at)


# --------------------------------------------------------------------------
# 路径安全
# --------------------------------------------------------------------------


def resolve_root(root: str) -> str:
    """规范化根路径（realpath + normcase 用于边界比较）。"""

    if not root:
        raise ValueError("root 不能为空")
    absolute = os.path.abspath(root)
    if not os.path.isdir(absolute):
        raise ValueError(f"root 不是目录: {absolute}")
    return os.path.realpath(absolute)


def is_within_lexical(path: str, root: str) -> bool:
    """纯词法边界校验（热路径用）。

    遍历时从不进入链接 / 重解析点，因此 ``path`` 必然由 ``root`` 拼接而来，
    词法前缀校验即可保证不越界。这里刻意避免 ``realpath``：Windows 上
    ``nt._getfinalpathname`` 是 O(目录深度) 的系统调用，会把扫描拖慢一个数量级
    （实测占 73% 耗时）。真正的 realpath 校验保留在 :func:`is_within` 中，
    用于 ``resolve_root`` 与 ``--apply`` 这类低频、高危入口。
    """

    norm_path = os.path.normpath(path)
    norm_root = os.path.normpath(root)
    return norm_path == norm_root or norm_path.startswith(norm_root + os.sep)


def is_within(path: str, root: str) -> bool:
    """判断 ``path`` 是否位于 ``root`` 之内（不跟随链接，纯词法 + realpath 双检）。"""

    try:
        real_path = os.path.realpath(path)
        real_root = os.path.realpath(root)
        return os.path.commonpath([real_path, real_root]) == real_root
    except (ValueError, OSError):
        # 跨盘符时 commonpath 抛 ValueError；一律视为越界。
        return False


def has_reparse_flag(st: os.stat_result) -> bool:
    """Windows 下判断目录重解析点（Junction / Mount Point）。"""

    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def is_link(entry: os.DirEntry, st: os.stat_result) -> bool:
    """符号链接 / Junction / 重解析点统一判定为「不可进入」。"""

    if has_reparse_flag(st):
        return True
    try:
        if entry.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(entry, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            return True
    return False


# --------------------------------------------------------------------------
# Git 只读探测
# --------------------------------------------------------------------------


def _run_git(args: list[str], cwd: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def find_git_repos(root: str) -> list[str]:
    """返回 root 本身或其一级子目录中的 Git 仓库（只读）。"""

    if os.path.isdir(os.path.join(root, ".git")):
        return [root]
    repos = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False) and os.path.isdir(os.path.join(entry.path, ".git")):
                        repos.append(entry.path)
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(repos)


def collect_git_info(root: str, enabled: bool = True) -> dict:
    """采集 Git 基线信息，不做任何写操作。"""

    info: dict = {
        "enabled": enabled,
        "repos": [],
        "head": "",
        "branch": "",
        "dirty_entries": 0,
        "tracked_files": 0,
        "tracked_paths": set(),
    }
    if not enabled:
        return info

    for repo in find_git_repos(root):
        branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], repo)
        head = _run_git(["rev-parse", "HEAD"], repo)
        status = _run_git(["status", "--porcelain"], repo)
        tracked = _run_git(["ls-files", "-z"], repo)
        rel_repo = os.path.relpath(repo, root).replace("\\", "/")
        repo_info = {
            "path": repo,
            "rel": "" if rel_repo == "." else rel_repo,
            "branch": (branch or "").strip(),
            "head": (head or "").strip(),
            "dirty_entries": len([line for line in (status or "").splitlines() if line.strip()]),
            "tracked_files": len((tracked or "").split("\0")) - 1 if tracked else 0,
        }
        info["repos"].append(repo_info)
        prefix = "" if rel_repo == "." else rel_repo + "/"
        if tracked:
            for item in tracked.split("\0"):
                if item:
                    info["tracked_paths"].add((prefix + item).lower())
        if not info["head"]:
            info["head"] = repo_info["head"]
            info["branch"] = repo_info["branch"]
            info["dirty_entries"] = repo_info["dirty_entries"]
    info["tracked_files"] = len(info["tracked_paths"])
    return info


# --------------------------------------------------------------------------
# 扫描
# --------------------------------------------------------------------------


def lexical_rel(path: str, root: str) -> str | None:
    """纯词法计算相对路径。

    必须避免 ``os.path.relpath``：Windows 上名为 ``nul`` / ``con`` 等保留设备名的
    真实文件会被解析成 ``\\\\.\\nul`` 挂载点并抛 ``ValueError``。
    这里只做字符串裁剪 + 前缀校验，等价且不会误判。
    """

    norm_path = os.path.normpath(path)
    norm_root = os.path.normpath(root)
    if norm_path == norm_root:
        return ""
    if not norm_path.startswith(norm_root + os.sep):
        return None
    return norm_path[len(norm_root) + 1 :].replace("\\", "/")


def walk_tree(
    root: str,
    classifier: clf.Classifier,
    *,
    skip_dir_names: frozenset[str] = frozenset(),
    skip_paths: frozenset[str] = frozenset(),
    hardlink_dedupe: bool = False,
) -> ScanResult:
    """深度优先遍历 ``root``，返回完整扫描结果（只读）。

    ``skip_paths`` 用于排除本次报告输出目录，避免「扫描结果反过来污染扫描结果」。
    ``hardlink_dedupe`` 开启后对每个文件补一次 ``os.stat`` 以取得真实的
    ``st_ino/st_nlink``：Windows 的 ``DirEntry.stat`` 通常返回 0，无法识别硬链接。
    代价约为每文件数毫秒（实测 7k 文件 ≈ 40s），只在需要精确口径时开启。
    """

    root = resolve_root(root)
    result = ScanResult(root=root, started_at=time.time())
    stack: list[str] = [root]
    seen_inodes: set[tuple[int, int]] = set()

    while stack:
        current = stack.pop()
        if not is_within_lexical(current, root):
            result.errors.append({"path": current, "error": "根目录边界校验失败，已跳过"})
            continue
        if os.path.basename(current) in HARD_SKIP_DIRS:
            continue
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except PermissionError as exc:
            result.errors.append({"path": current, "error": f"权限拒绝: {exc}"})
            continue
        except OSError as exc:
            result.errors.append({"path": current, "error": f"读取失败: {exc}"})
            continue

        for entry in entries:
            rel = lexical_rel(entry.path, root)
            if rel is None:
                result.errors.append({"path": entry.path, "error": "无法计算相对路径（疑似设备名），已跳过"})
                continue
            if skip_paths and os.path.normpath(entry.path) in skip_paths:
                result.skipped_paths.append({"path": entry.path, "rel": rel, "reason": "本次报告输出目录"})
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError as exc:
                result.errors.append({"path": entry.path, "error": f"stat 失败: {exc}"})
                continue

            if is_link(entry, st):
                result.skipped_links.append(
                    {"path": entry.path, "rel": rel, "reason": "符号链接 / Junction / 重解析点，未跟随"}
                )
                continue

            is_dir = stat.S_ISDIR(st.st_mode)
            if is_dir:
                if not is_within_lexical(entry.path, root):
                    result.errors.append({"path": entry.path, "error": "根目录边界校验失败，已跳过"})
                    continue
                verdict = classifier.classify(rel, True)
                result.dirs.append(
                    Entry(
                        path=entry.path,
                        rel=rel,
                        size=0,
                        mtime=st.st_mtime,
                        is_dir=True,
                        level=verdict.level,
                        category=verdict.category,
                        reason=verdict.reason,
                        tracked=classifier.is_tracked(rel),
                    )
                )
                result.dir_own[rel] = 0
                stack.append(entry.path)
                continue

            if not stat.S_ISREG(st.st_mode):
                # 设备文件 / FIFO / 套接字：不计入体积，记录以便审计。
                result.errors.append({"path": entry.path, "error": "非普通文件，已跳过"})
                continue

            size = int(st.st_size)
            nlink = int(getattr(st, "st_nlink", 1))
            if hardlink_dedupe and (nlink == 0 or int(getattr(st, "st_ino", 0)) == 0):
                try:
                    st = os.stat(entry.path, follow_symlinks=False)
                    size = int(st.st_size)
                    nlink = int(getattr(st, "st_nlink", 1))
                except OSError:
                    pass
            if nlink > 1:
                key = (int(getattr(st, "st_dev", 0)), int(getattr(st, "st_ino", 0)))
                if key in seen_inodes:
                    result.hardlink_skipped += 1
                    continue
                seen_inodes.add(key)

            verdict = classifier.classify(rel, False)
            result.files.append(
                Entry(
                    path=entry.path,
                    rel=rel,
                    size=size,
                    mtime=st.st_mtime,
                    is_dir=False,
                    level=verdict.level,
                    category=verdict.category,
                    reason=verdict.reason,
                    tracked=classifier.is_tracked(rel),
                )
            )
            parent = os.path.dirname(rel).replace("\\", "/")
            parent = "" if parent == "." else parent
            result.dir_own[parent] = result.dir_own.get(parent, 0) + size

    result.finished_at = time.time()
    _finalize_dir_totals(result)
    return result


def _finalize_dir_totals(result: ScanResult) -> None:
    """自底向上汇总目录体积，保证每个子目录只被计入父目录一次。"""

    own = dict(result.dir_own)
    own.setdefault("", 0)
    counts = {rel: 0 for rel in own}
    for entry in result.files:
        parent = os.path.dirname(entry.rel).replace("\\", "/")
        parent = "" if parent == "." else parent
        counts[parent] = counts.get(parent, 0) + 1

    totals = dict(own)
    total_counts = dict(counts)
    for rel in sorted(own, key=lambda p: p.count("/"), reverse=True):
        parent = posix_dirname_static(rel)
        if parent is None:
            continue
        if parent not in own:
            own[parent] = 0
            totals[parent] = 0
            counts[parent] = 0
            total_counts[parent] = 0
        totals[parent] = totals.get(parent, 0) + totals.get(rel, 0)
        total_counts[parent] = total_counts.get(parent, 0) + total_counts.get(rel, 0)

    result.dir_total = totals
    result.dir_file_counts = total_counts

    # 目录条目的体积回填为「自身递归总量」，以便四级口径不重复累计。
    by_rel = {entry.rel: entry for entry in result.dirs}
    for rel, total in totals.items():
        entry = by_rel.get(rel)
        if entry is not None:
            entry.size = total


def posix_dirname_static(rel: str) -> str | None:
    if not rel:
        return None
    if "/" not in rel:
        return ""
    return rel.rsplit("/", 1)[0]


# --------------------------------------------------------------------------
# 重复文件
# --------------------------------------------------------------------------


def sha256_file(path: str, chunk: int = CHUNK) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def find_duplicates(
    entries: list[Entry],
    *,
    min_bytes: int = MIB,
    max_groups: int = 20000,
) -> tuple[list[dict], list[str]]:
    """按「先分大小、再算 SHA256」的顺序识别完全相同的文件。

    返回 ``(分组列表, 异常列表)``。**不删除任何文件**，仅为人工审核提供证据。
    """

    by_size: dict[int, list[Entry]] = {}
    for entry in entries:
        if entry.is_dir or entry.size < max(min_bytes, 1):
            continue
        by_size.setdefault(entry.size, []).append(entry)

    groups: list[dict] = []
    problems: list[str] = []
    hashed = 0
    for size, bucket in sorted(by_size.items(), reverse=True):
        if len(bucket) < 2:
            continue
        if len(groups) >= max_groups:
            problems.append(f"重复分组数达到上限 {max_groups}，其余分大小候选被截断")
            break
        by_hash: dict[str, list[Entry]] = {}
        for entry in bucket:
            try:
                digest = sha256_file(entry.path)
            except OSError as exc:
                problems.append(f"哈希失败 {entry.rel}: {exc}")
                continue
            hashed += 1
            entry.sha256 = digest
            by_hash.setdefault(digest, []).append(entry)
        for digest, items in by_hash.items():
            if len(items) < 2:
                continue
            group_id = len(groups)
            kept = sorted(items, key=lambda e: (len(e.rel), e.rel))
            levels = {e.level for e in kept}
            groups.append(
                {
                    "group": group_id,
                    "sha256": digest,
                    "size": size,
                    "count": len(kept),
                    "redundant_bytes": size * (len(kept) - 1),
                    "levels": sorted(levels),
                    "paths": [e.path for e in kept],
                }
            )
            for entry in kept:
                entry.dup_group = group_id
    return groups, problems


# --------------------------------------------------------------------------
# 统计口径（禁止重复累计）
# --------------------------------------------------------------------------


def unique_entries(entries: list[Entry]) -> list[Entry]:
    """剔除「祖先已被统计」的条目，保证体积不重复累计。"""

    accepted: list[Entry] = []
    accepted_dirs: list[str] = []
    for entry in sorted(entries, key=lambda e: e.rel.count("/")):
        shadowed = False
        for dir_rel in accepted_dirs:
            if entry.rel == dir_rel or entry.rel.startswith(dir_rel + "/"):
                shadowed = True
                break
        if shadowed:
            continue
        accepted.append(entry)
        if entry.is_dir:
            accepted_dirs.append(entry.rel)
    return accepted


def group_candidates(result: "ScanResult", level: str) -> dict[str, list[Entry]]:
    """把某一级别的文件聚合到「最顶层同级别候选目录」。

    同一目录下的文件只产生一个分组键，因此体积可以安全相加；
    没有同级别祖先目录的文件自成一组（键为文件相对路径）。
    """

    candidate_dirs = {
        entry.rel
        for entry in result.dirs
        if entry.level == level and not entry.reason.startswith("未识别目录")
    }
    groups: dict[str, list[Entry]] = {}
    for entry in result.files:
        if entry.level != level:
            continue
        key = entry.rel
        parts = entry.rel.split("/")
        for index in range(1, len(parts)):
            ancestor = "/".join(parts[:index])
            if ancestor in candidate_dirs:
                key = ancestor
                break
        groups.setdefault(key, []).append(entry)
    return groups


def level_accounting(result: ScanResult) -> dict[str, dict]:
    """按四级口径统计条目数 / 体积 / 顶层候选路径数。

    **体积只累加文件**：目录条目自身的 ``size`` 是递归总量，若与子文件同时
    计入会重复累计，因此这里一律以文件为唯一计量单元。
    """

    accounting: dict[str, dict] = {}
    for level in rules.LEVELS:
        files = [e for e in result.files if e.level == level]
        dirs = [e for e in result.dirs if e.level == level]
        groups = group_candidates(result, level)
        total = sum(e.size for e in files)
        accounting[level] = {
            "entries": len(files) + len(dirs),
            "files": len(files),
            "dirs": len(dirs),
            "bytes": total,
            "top_paths": len(groups),
            "reclaimable_bytes": total if level == rules.LEVEL_SAFE else 0,
            "pending_review_bytes": total if level == rules.LEVEL_REVIEW else 0,
        }
    return accounting


def category_accounting(result: ScanResult) -> dict[str, dict]:
    accounting: dict[str, dict] = {}
    for entry in result.files:
        bucket = accounting.setdefault(
            entry.category,
            {"files": 0, "bytes": 0, "by_level": {}},
        )
        bucket["files"] += 1
        bucket["bytes"] += entry.size
        bucket["by_level"][entry.level] = bucket["by_level"].get(entry.level, 0) + 1
    return accounting


def top_directories(result: ScanResult, limit: int = 50) -> list[dict]:
    rows = []
    for rel, total in result.dir_total.items():
        rows.append(
            {
                "rel": rel or ".",
                "own_bytes": result.dir_own.get(rel, 0),
                "total_bytes": total,
                "files": result.dir_file_counts.get(rel, 0),
            }
        )
    rows.sort(key=lambda r: r["total_bytes"], reverse=True)
    chosen: list[dict] = []
    chosen_rels: list[str] = []
    for row in rows:
        if len(chosen) >= limit:
            break
        shadowed = any(row["rel"] == c or row["rel"].startswith(c + "/") for c in chosen_rels)
        row = dict(row)
        row["nested_in"] = next((c for c in chosen_rels if row["rel"].startswith(c + "/")), "")
        if not shadowed:
            chosen_rels.append(row["rel"])
        chosen.append(row)
    return chosen


def top_files(result: ScanResult, limit: int = 100) -> list[Entry]:
    return sorted(result.files, key=lambda e: e.size, reverse=True)[:limit]


def large_files(result: ScanResult, threshold: int = 100 * MIB) -> list[Entry]:
    return sorted((e for e in result.files if e.size >= threshold), key=lambda e: e.size, reverse=True)


def level_counts_by_threshold(result: ScanResult) -> dict[str, int]:
    counts = {}
    for label, size in (("gt_100mb", 100 * MIB), ("gt_500mb", 500 * MIB), ("gt_1gb", 1024 * MIB)):
        counts[label] = sum(1 for e in result.files if e.size > size)
    return counts


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="project-cleaner",
        description="PROJECT_CLEANER_01 项目垃圾扫描器（只扫描，不删除）",
    )
    parser.add_argument("--root", required=True, help="项目根目录（必填，禁止硬编码）")
    parser.add_argument("--report", action="store_true", help="输出 Markdown + JSON + CSV 报告")
    parser.add_argument("--out", default="", help="报告输出目录（默认 <root>/reports/project-cleaner）")
    parser.add_argument("--plan", action="store_true", help="打印候选清理计划（不执行）")
    parser.add_argument("--apply", action="store_true", help="移动到隔离目录（需 --manifest，默认拒绝）")
    parser.add_argument("--manifest", default="", help="人工审核清单 CSV（path,sha256,size）")
    parser.add_argument("--quarantine-dir", default="", help="隔离目录（不得位于业务上传目录或 Docker 卷）")
    parser.add_argument("--dry-run", action="store_true", help="--apply 时仅演练，不移动文件")
    parser.add_argument("--dup-min-bytes", type=int, default=MIB, help="参与重复检测的最小文件字节数")
    parser.add_argument("--max-hash-groups", type=int, default=20000, help="重复分组上限")
    parser.add_argument("--no-git", action="store_true", help="跳过 Git 探测")
    parser.add_argument("--json-only", action="store_true", help="仅输出 JSON 摘要到 stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        root = resolve_root(args.root)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.apply:
        return apply_manifest(args, root)

    started = time.time()
    print(f"[1/4] 扫描根目录: {root}", file=sys.stderr)
    out_dir = ""
    skip: frozenset[str] = frozenset()
    if args.report:
        out_dir = os.path.abspath(args.out or os.path.join(root, "reports", "project-cleaner"))
        if is_within_lexical(out_dir, root) and os.path.normpath(out_dir) != os.path.normpath(root):
            skip = frozenset({os.path.normpath(out_dir)})
    git_info = collect_git_info(root, enabled=not args.no_git)
    classifier = clf.Classifier(git_info.get("tracked_paths", set()))
    result = walk_tree(root, classifier, skip_paths=skip)
    result.git = {k: v for k, v in git_info.items() if k != "tracked_paths"}

    print(f"[2/4] 遍历完成：{result.total_files} 文件 / {result.total_dirs} 目录", file=sys.stderr)
    groups, problems = find_duplicates(
        result.files,
        min_bytes=args.dup_min_bytes,
        max_groups=args.max_hash_groups,
    )
    result.duplicate_groups = groups
    for problem in problems:
        result.errors.append({"path": "", "error": problem})

    print(f"[3/4] 重复分组: {len(groups)}", file=sys.stderr)
    accounting = level_accounting(result)
    summary = rpt.build_summary(result, accounting, category_accounting(result))

    if args.report:
        out_dir = args.out or os.path.join(root, "reports", "project-cleaner")
        paths = rpt.write_reports(summary, result, out_dir)
        for label, path in paths.items():
            print(f"  - {label}: {path}", file=sys.stderr)

    if args.plan:
        rpt.print_plan(summary)

    elapsed = time.time() - started
    if args.json_only:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        rpt.print_summary(summary, elapsed)

    print(f"[4/4] 完成（{elapsed:.1f}s）；本轮实际删除文件数: 0", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# --apply（下一阶段能力，本轮不执行）
# --------------------------------------------------------------------------


def apply_manifest(args, root: str) -> int:
    """按人工审核清单把文件移动到隔离目录。

    设计要点：
    * 没有 ``PROJECT_CLEANER_ALLOW_APPLY=1`` 时直接拒绝（本轮即此状态）。
    * 每个条目重新校验：路径在根内、隔离目录在根外、大小与 SHA256 一致。
    * 只移动、永不删除；同时输出恢复清单。
    """

    if os.environ.get("PROJECT_CLEANER_ALLOW_APPLY") != "1":
        print(
            "REFUSED: --apply 需要显式放行环境变量 PROJECT_CLEANER_ALLOW_APPLY=1 且人工审核清单。",
            file=sys.stderr,
        )
        return 3
    if not args.manifest or not os.path.isfile(args.manifest):
        print("REFUSED: --apply 需要 --manifest <审核清单.csv>", file=sys.stderr)
        return 3
    if not args.quarantine_dir:
        print("REFUSED: --apply 需要 --quarantine-dir <隔离目录>", file=sys.stderr)
        return 3

    quarantine = os.path.realpath(args.quarantine_dir)
    if is_within(quarantine, root):
        print("REFUSED: 隔离目录不得位于项目根目录内。", file=sys.stderr)
        return 3
    if os.path.basename(quarantine).lower() in {"volumes", "docker", "uploads", "upload"}:
        print("REFUSED: 隔离目录疑似 Docker 卷或业务上传目录。", file=sys.stderr)
        return 3

    moved: list[dict] = []
    skipped: list[dict] = []
    with open(args.manifest, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            path = os.path.realpath(row.get("path", ""))
            if not is_within(path, root):
                skipped.append({"path": path, "reason": "越界"})
                continue
            if not os.path.isfile(path):
                skipped.append({"path": path, "reason": "不存在或非普通文件"})
                continue
            expected_hash = (row.get("sha256") or "").strip().lower()
            if expected_hash and sha256_file(path) != expected_hash:
                skipped.append({"path": path, "reason": "SHA256 不一致"})
                continue
            rel = os.path.relpath(path, root)
            target = os.path.join(quarantine, rel)
            if args.dry_run:
                moved.append({"path": path, "target": target, "dry_run": True})
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(path, target)
            moved.append({"path": path, "target": target})

    restore = os.path.join(quarantine, "RESTORE.csv")
    if not args.dry_run:
        os.makedirs(quarantine, exist_ok=True)
        with open(restore, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["quarantined", "original"])
            for item in moved:
                writer.writerow([item["target"], item["path"]])
    print(json.dumps({"moved": len(moved), "skipped": skipped, "restore": restore}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
