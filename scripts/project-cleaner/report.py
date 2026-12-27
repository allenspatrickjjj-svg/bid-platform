"""PROJECT_CLEANER_01 - 报告生成（Markdown / JSON / CSV）。

所有体积口径均来自 ``scanner.level_accounting``：同名路径只计一次，
目录体积取递归总量，子条目不再重复计入。
"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone

import protected_rules as rules

TOOL_NAME = "PROJECT_CLEANER_01"

#: CSV 明细行数上限（超出部分在报告中显式标注，体积统计不受影响）。
CSV_LIMITS = {
    "protected_files": 50000,
    "review_files": 20000,
    "large_files": 5000,
    "duplicate_candidates": 20000,
}

LEVEL_LABELS_ZH = {
    rules.LEVEL_SAFE: "SAFE_CANDIDATE（可重建缓存）",
    rules.LEVEL_REVIEW: "REVIEW（需人工确认）",
    rules.LEVEL_HOLD: "HOLD（归属不明，禁止自动处理）",
    rules.LEVEL_PROTECTED: "PROTECTED（绝对保护）",
}


def human_bytes(size: float) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} TB"


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S%z")


def build_summary(result, accounting: dict, categories: dict) -> dict:
    """构造 JSON 摘要（同时是 Markdown 报告的数据源）。"""

    from scanner import (  # 延迟导入避免循环
        level_counts_by_threshold,
        large_files,
        top_directories,
        top_files,
    )

    large = large_files(result)
    tops = top_files(result)
    dirs = top_directories(result)

    safe = accounting[rules.LEVEL_SAFE]
    review = accounting[rules.LEVEL_REVIEW]
    hold = accounting[rules.LEVEL_HOLD]
    protected = accounting[rules.LEVEL_PROTECTED]

    dup_redundant = sum(g["redundant_bytes"] for g in result.duplicate_groups)
    dup_top = sorted(result.duplicate_groups, key=lambda g: g["redundant_bytes"], reverse=True)[:50]

    summary = {
        "tool": TOOL_NAME,
        "mode": "SCAN_ONLY",
        "root": result.root,
        "scanned_at": _iso(result.started_at),
        "duration_s": round(result.duration, 2),
        "git": result.git,
        "totals": {
            "dirs": result.total_dirs,
            "files": result.total_files,
            "bytes": result.total_bytes,
            "human": human_bytes(result.total_bytes),
        },
        "levels": {
            level: {
                "entries": accounting[level]["entries"],
                "files": accounting[level]["files"],
                "dirs": accounting[level]["dirs"],
                "bytes": accounting[level]["bytes"],
                "human": human_bytes(accounting[level]["bytes"]),
                "top_paths": accounting[level]["top_paths"],
            }
            for level in rules.LEVELS
        },
        "categories": {
            name: {
                "files": bucket["files"],
                "bytes": bucket["bytes"],
                "human": human_bytes(bucket["bytes"]),
                "by_level": bucket["by_level"],
            }
            for name, bucket in sorted(categories.items(), key=lambda kv: kv[1]["bytes"], reverse=True)
        },
        "estimated_reclaimable": {
            "files": len([e for e in result.files if e.level == rules.LEVEL_SAFE]),
            "bytes": safe["bytes"],
            "human": human_bytes(safe["bytes"]),
        },
        "pending_manual_confirmation": {
            "files": len([e for e in result.files if e.level == rules.LEVEL_REVIEW]),
            "bytes": review["bytes"],
            "human": human_bytes(review["bytes"]),
        },
        "hold": {"files": hold["files"], "bytes": hold["bytes"], "human": human_bytes(hold["bytes"])},
        "protected": {
            "files": protected["files"],
            "bytes": protected["bytes"],
            "human": human_bytes(protected["bytes"]),
        },
        "duplicates": {
            "groups": len(result.duplicate_groups),
            "files": sum(g["count"] for g in result.duplicate_groups),
            "redundant_bytes": dup_redundant,
            "redundant_human": human_bytes(dup_redundant),
            "top": dup_top,
        },
        "large_files": {
            "thresholds": {
                ">100MB": level_counts_by_threshold(result)["gt_100mb"],
                ">500MB": level_counts_by_threshold(result)["gt_500mb"],
                ">1GB": level_counts_by_threshold(result)["gt_1gb"],
            },
            "total_bytes": sum(e.size for e in large),
        },
        "top_dirs": dirs,
        "top_files": [
            {
                "rel": e.rel,
                "size": e.size,
                "human": human_bytes(e.size),
                "level": e.level,
                "category": e.category,
                "reason": e.reason,
            }
            for e in tops
        ],
        "errors": result.errors[:500],        "error_count": len(result.errors),
        "skipped_links": result.skipped_links[:200],
        "skipped_link_count": len(result.skipped_links),
        "skipped_paths": result.skipped_paths,
        "skipped_path_count": len(result.skipped_paths),
        "actual_deleted_files": 0,
        "actual_freed_bytes": 0,
    }

    # 口径自检：四级体积之和必须严格等于实际占用（既无遗漏也无重复累计）。
    levels_sum = sum(bucket["bytes"] for bucket in accounting.values())
    conflicts = len({e.rel for e in result.files} & {d.rel for d in result.dirs})
    summary["integrity"] = {
        "levels_sum_bytes": levels_sum,
        "total_bytes": result.total_bytes,
        "levels_sum_matches_total": levels_sum == result.total_bytes,
        "file_dir_rel_conflicts": conflicts,
        "double_count_detected": levels_sum != result.total_bytes or conflicts > 0,
    }
    summary["plan"] = build_plan(result, limit=25)
    return summary


def build_plan(result, limit: int = 25) -> list[dict]:
    """按「预计释放空间」排序的候选清理计划。

    覆盖 SAFE_CANDIDATE / REVIEW / HOLD 三个可讨论层级；PROTECTED 永不进入计划。
    HOLD 虽然占用最大，但计划里明确标注「需先确认归属」，不给出可执行动作。
    """

    from scanner import group_candidates

    actions = {
        rules.LEVEL_SAFE: "人工审核后可移入隔离目录（PROJECT_CLEANER_02）",
        rules.LEVEL_REVIEW: "先确认构建 / 部署 / 报告引用关系，再决定是否清理",
        rules.LEVEL_HOLD: "归属不明，需先确认是否属于其它会话 WIP",
    }
    rows = []
    for level in (rules.LEVEL_SAFE, rules.LEVEL_REVIEW, rules.LEVEL_HOLD):
        for key, files in group_candidates(result, level).items():
            size = sum(entry.size for entry in files)
            if size <= 0:
                continue
            is_dir = len(files) > 1 or key != files[0].rel
            rows.append(
                {
                    "rel": key,
                    "level": level,
                    "category": files[0].category,
                    "bytes": size,
                    "human": human_bytes(size),
                    "is_dir": is_dir,
                    "file_count": len(files),
                    "reason": files[0].reason,
                    "planned_action": actions[level],
                }
            )
    rows.sort(key=lambda r: r["bytes"], reverse=True)
    return rows[:limit]


# --------------------------------------------------------------------------
# 写出
# --------------------------------------------------------------------------


def write_reports(summary: dict, result, out_dir: str) -> dict[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    paths: dict[str, str] = {}

    json_path = os.path.join(out_dir, "scan_summary.json")
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2, default=str)
    paths["scan_summary.json"] = json_path

    md_path = os.path.join(out_dir, "scan_summary.md")
    with open(md_path, "w", encoding="utf-8") as handle:
        handle.write(render_markdown(summary, result))
    paths["scan_summary.md"] = md_path

    paths["large_files.csv"] = _write_large_csv(result, os.path.join(out_dir, "large_files.csv"))
    paths["duplicate_candidates.csv"] = _write_dup_csv(result, os.path.join(out_dir, "duplicate_candidates.csv"))
    paths["protected_files.csv"] = _write_level_csv(
        result, os.path.join(out_dir, "protected_files.csv"), rules.LEVEL_PROTECTED, CSV_LIMITS["protected_files"]
    )
    paths["review_files.csv"] = _write_level_csv(
        result, os.path.join(out_dir, "review_files.csv"), rules.LEVEL_REVIEW, CSV_LIMITS["review_files"]
    )
    return paths


def _write_level_csv(result, path: str, level: str, limit: int) -> str:
    """按「顶层候选单元」输出明细。

    目录与其子文件会被折叠成一行（体积取递归之和），避免同一批字节在 CSV 里
    重复出现——否则人工审核时很容易把 `.git` 和 `.git/objects` 当成两份。
    """

    from scanner import group_candidates

    rows = []
    for key, files in group_candidates(result, level).items():
        is_dir = len(files) > 1 or key != files[0].rel
        rows.append(
            {
                "rel": key,
                "path": os.path.join(result.root, key.replace("/", os.sep)),
                "is_dir": is_dir,
                "bytes": sum(entry.size for entry in files),
                "category": files[0].category,
                "file_count": len(files),
                "reason": files[0].reason,
            }
        )
    rows.sort(key=lambda r: r["bytes"], reverse=True)
    omitted = max(0, len(rows) - limit)
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["path", "rel", "is_dir", "size_bytes", "size_human", "level", "category", "file_count", "reason"]
        )
        for row in rows[:limit]:
            writer.writerow(
                [
                    row["path"],
                    row["rel"],
                    int(row["is_dir"]),
                    row["bytes"],
                    human_bytes(row["bytes"]),
                    level,
                    row["category"],
                    row["file_count"],
                    row["reason"],
                ]
            )
        if omitted:
            writer.writerow(["", "", "", "", "", "", "", "", f"# 明细截断：另有 {omitted} 组未列出（统计口径不受影响）"])
    return path


def _write_large_csv(result, path: str) -> str:
    from scanner import large_files

    rows = large_files(result)
    omitted = max(0, len(rows) - CSV_LIMITS["large_files"])
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "rel", "size_bytes", "size_human", "level", "category", "dup_group", "reason"])
        for entry in rows[: CSV_LIMITS["large_files"]]:
            writer.writerow(
                [
                    entry.path,
                    entry.rel,
                    entry.size,
                    human_bytes(entry.size),
                    entry.level,
                    entry.category,
                    "" if entry.dup_group is None else entry.dup_group,
                    entry.reason,
                ]
            )
        if omitted:
            writer.writerow(["", "", "", "", "", "", "", f"# 明细截断：另有 {omitted} 条未列出"])
    return path


def _write_dup_csv(result, path: str) -> str:
    rows = []
    for group in result.duplicate_groups:
        for item in group["paths"]:
            rows.append((group, item))
    omitted = max(0, len(rows) - CSV_LIMITS["duplicate_candidates"])
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["group", "sha256", "size_bytes", "size_human", "count", "path", "level", "keep_hint"])
        for group, item in rows[: CSV_LIMITS["duplicate_candidates"]]:
            writer.writerow(
                [
                    group["group"],
                    group["sha256"],
                    group["size"],
                    human_bytes(group["size"]),
                    group["count"],
                    item,
                    "参见 scan_summary.json",
                    "保留最早/最权威路径，其余待人工确认",
                ]
            )
        if omitted:
            writer.writerow(["", "", "", "", "", f"# 明细截断：另有 {omitted} 条未列出", "", ""])
    return path


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------


def render_markdown(summary: dict, result) -> str:
    git = summary.get("git") or {}
    lines: list[str] = []
    add = lines.append

    add(f"# {TOOL_NAME} — 项目扫描报告")
    add("")
    add("> 本轮为**只扫描**阶段：`actual_deleted_files = 0`，`actual_freed_bytes = 0`。")
    add("> 未执行任何删除、移动、`git clean`、`docker prune` 或工作区清理。")
    add("")
    add("## 1. 基线")
    add("")
    add("| 项目 | 值 |")
    add("| --- | --- |")
    add(f"| 项目根目录 | `{summary['root']}` |")
    add(f"| 扫描时间 | {summary['scanned_at']} |")
    add(f"| 扫描耗时 | {summary['duration_s']} s |")
    add(f"| 当前 Git HEAD | `{git.get('head') or 'N/A'}` |")
    add(f"| 当前分支 | `{git.get('branch') or 'N/A'}` |")
    add(f"| 工作区脏条目 | {git.get('dirty_entries', 'N/A')} |")
    add(f"| Git 跟踪文件数 | {git.get('tracked_files', 'N/A')} |")
    add("")
    if git.get("repos"):
        add("Git 仓库：")
        for repo in git["repos"]:
            add(f"- `{repo.get('rel') or '.'}` → branch `{repo.get('branch')}`, HEAD `{repo.get('head')}`, dirty `{repo.get('dirty_entries')}`")
        add("")

    add("## 2. 总量")
    add("")
    add("| 指标 | 值 |")
    add("| --- | --- |")
    add(f"| 目录总数 | {summary['totals']['dirs']} |")
    add(f"| 文件总数 | {summary['totals']['files']} |")
    add(f"| 项目实际占用 | {summary['totals']['human']} ({summary['totals']['bytes']} B) |")
    add("")

    add("## 3. 分类占用")
    add("")
    add("| 分类 | 文件数 | 占用 |")
    add("| --- | --- | --- |")
    for name, bucket in summary["categories"].items():
        label = {
            "python_cache": "Python 缓存",
            "node_cache": "Node 缓存",
            "test_residue": "测试残留",
            "build_artifact": "构建产物",
            "temp_file": "临时文件",
            "log_file": "日志文件",
            "business_doc": "业务文档",
            "source": "源码 / 配置",
            "data": "数据 / 备份",
            "dependency": "依赖目录",
            "archive": "压缩包",
            "other": "其它",
        }.get(name, name)
        add(f"| {label} | {bucket['files']} | {bucket['human']} |")
    add("")

    add("## 4. 四级安全分类")
    add("")
    add("| 级别 | 条目数 | 文件数 | 目录数 | 占用 |")
    add("| --- | --- | --- | --- | --- |")
    for level in rules.LEVELS:
        bucket = summary["levels"][level]
        add(f"| {LEVEL_LABELS_ZH[level]} | {bucket['entries']} | {bucket['files']} | {bucket['dirs']} | {bucket['human']} |")
    add("")
    add(f"- 预计可清理文件数量（SAFE_CANDIDATE）：**{summary['estimated_reclaimable']['files']}**")
    add(f"- 预计可释放空间（SAFE_CANDIDATE，互不重叠）：**{summary['estimated_reclaimable']['human']}**")
    add(f"- 待人工确认空间（REVIEW）：**{summary['pending_manual_confirmation']['human']}**")
    add(f"- HOLD 占用：**{summary['hold']['human']}**")
    add(f"- 保护文件占用空间（PROTECTED）：**{summary['protected']['human']}**")
    integrity = summary.get("integrity") or {}
    if integrity:
        status = "一致" if integrity.get("levels_sum_matches_total") else "不一致（需排查）"
        add(
            f"- 口径自检：四级体积之和 {human_bytes(integrity.get('levels_sum_bytes', 0))} "
            f"与实际占用 {human_bytes(integrity.get('total_bytes', 0))} **{status}**；"
            f"重复累计检测：{'未发现' if not integrity.get('double_count_detected') else '发现异常'}"
        )
    add("")

    add("## 5. 最大目录 TOP 50")
    add("")
    add("| # | 目录 | 递归占用 | 自身文件占用 | 文件数 | 说明 |")
    add("| --- | --- | --- | --- | --- | --- |")
    for idx, row in enumerate(summary["top_dirs"], 1):
        note = f"含于 `{row['nested_in']}`" if row.get("nested_in") else ""
        add(f"| {idx} | `{row['rel']}` | {human_bytes(row['total_bytes'])} | {human_bytes(row['own_bytes'])} | {row['files']} | {note} |")
    add("")

    add("## 6. 最大文件 TOP 100（前 30 行）")
    add("")
    add("| # | 文件 | 大小 | 级别 | 分类 |")
    add("| --- | --- | --- | --- | --- |")
    for idx, row in enumerate(summary["top_files"][:30], 1):
        add(f"| {idx} | `{row['rel']}` | {row['human']} | {row['level']} | {row['category']} |")
    add("")
    add(f"完整 TOP 100 见 `scan_summary.json` → `top_files`。")
    add("")

    add("## 7. 超大文件")
    add("")
    add("| 阈值 | 文件数 |")
    add("| --- | --- |")
    for label, count in summary["large_files"]["thresholds"].items():
        add(f"| {label} | {count} |")
    add("")
    add(f"大文件合计占用：{human_bytes(summary['large_files']['total_bytes'])}（明细见 `large_files.csv`）")
    add("")

    add("## 8. 重复文件")
    add("")
    add(
        f"共 **{summary['duplicates']['groups']}** 组、涉及 **{summary['duplicates']['files']}** 个文件，"
        f"冗余占用 **{summary['duplicates']['redundant_human']}**（按 SHA256 完全相同、保留一份计算）。"
    )
    add("")
    if summary["duplicates"]["top"]:
        add("| 组 | 大小 | 份数 | 冗余占用 | SHA256（前 12 位） | 路径 |")
        add("| --- | --- | --- | --- | --- | --- |")
        for group in summary["duplicates"]["top"][:15]:
            paths = "<br>".join(f"`{p}`" for p in group["paths"][:4])
            add(
                f"| {group['group']} | {human_bytes(group['size'])} | {group['count']} | "
                f"{human_bytes(group['redundant_bytes'])} | `{group['sha256'][:12]}` | {paths} |"
            )
        add("")
    add("重复文件**不会因 SHA256 相同而自动删除**；需人工确认原件、备份与业务资料的归属。")
    add("")

    add("## 9. 清理建议（按预计释放空间排序）")
    add("")
    add("| # | 路径 | 级别 | 分类 | 预计释放 | 建议动作 |")
    add("| --- | --- | --- | --- | --- | --- |")
    for idx, row in enumerate(summary["plan"], 1):
        add(
            f"| {idx} | `{row['rel']}` | {row['level']} | {row['category']} | {row['human']} | {row['planned_action']} |"
        )
    add("")

    add("## 10. HOLD 与异常")
    add("")
    add(f"- HOLD 条目数：{summary['levels'][rules.LEVEL_HOLD]['entries']}，占用 {summary['hold']['human']}")
    add(f"- 未跟随的符号链接 / Junction：{summary['skipped_link_count']}")
    add(f"- 报告输出目录（自身排除）：{summary.get('skipped_path_count', 0)}")
    add(f"- 扫描异常（权限 / stat 失败等）：{summary['error_count']}")
    add("")
    if summary["errors"]:
        add("| 路径 | 异常 |")
        add("| --- | --- |")
        for err in summary["errors"][:40]:
            add(f"| `{err.get('path', '')}` | {err.get('error', '')} |")
        add("")
    if summary["skipped_links"]:
        add("未跟随的链接（前 20 条）：")
        for item in summary["skipped_links"][:20]:
            add(f"- `{item.get('rel')}` — {item.get('reason')}")
        add("")

    add("## 11. 本轮动作统计")
    add("")
    add("| 指标 | 值 |")
    add("| --- | --- |")
    add("| 实际删除文件数 | 0 |")
    add("| 实际释放空间 | 0 |")
    add("| 是否修改 Git 状态 | 否 |")
    add("| 是否触碰 Docker 卷 / 数据库 | 否 |")
    add("")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# stdout
# --------------------------------------------------------------------------


def print_summary(summary: dict, elapsed: float) -> None:
    t = summary["totals"]
    print("")
    print(f"== {TOOL_NAME} ==")
    print(f"root            : {summary['root']}")
    print(f"scanned_at      : {summary['scanned_at']}")
    print(f"git HEAD        : {(summary.get('git') or {}).get('head') or 'N/A'}")
    print(f"branch          : {(summary.get('git') or {}).get('branch') or 'N/A'}")
    print(f"dirs / files    : {t['dirs']} / {t['files']}")
    print(f"total size      : {t['human']}")
    print("-- levels --")
    for level in rules.LEVELS:
        bucket = summary["levels"][level]
        print(f"{level:<16}: entries={bucket['entries']:<7} bytes={bucket['human']}")
    print("-- candidates --")
    print(f"reclaimable     : {summary['estimated_reclaimable']['files']} files / {summary['estimated_reclaimable']['human']}")
    print(f"pending review  : {summary['pending_manual_confirmation']['human']}")
    print(f"duplicates      : {summary['duplicates']['groups']} groups / {summary['duplicates']['redundant_human']} redundant")
    print(f"errors          : {summary['error_count']}  skipped_links: {summary['skipped_link_count']}")
    print(f"deleted / freed : 0 / 0")
    print(f"elapsed         : {elapsed:.1f}s")


def print_plan(summary: dict) -> None:
    print("")
    print("== 候选清理计划（不执行，仅建议；按预计释放空间排序） ==")
    print(f"{'LEVEL':<15} {'SIZE':>12}  {'TYPE':<5} PATH")
    for row in summary["plan"]:
        kind = "dir" if row["is_dir"] else "file"
        print(f"{row['level']:<15} {row['human']:>12}  {kind:<5} {row['rel']}")
    print("")
    print("执行前置条件：人工审核清单 + 隔离目录 + PROJECT_CLEANER_ALLOW_APPLY=1 + 单独授权。")
