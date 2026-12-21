#!/usr/bin/env python3
"""C3 兼容核对：旧业务文件落盘位置只读检查（C3-ARTIFACT-ROOT 后续）。

背景
----
C3 之前 ``template_library._root()`` / ``import_intel_service.artifact_root()``
读 ``BID_ARTIFACT_ROOT``（默认 ``/data``）作为业务文件根；某些旧部署
（例如只设 ``BID_ARTIFACT_ROOT=/data/bid-artifacts`` 且未设 ``BID_DATA_ROOT``
的 local-prod compose）可能把模板/导入原件落在：

    <BID_ARTIFACT_ROOT>/templates/<tenant>/...
    <BID_ARTIFACT_ROOT>/imports/<tenant>/...

C3 之后这两个模块改读 ``BID_DATA_ROOT``（默认 ``/data``），落点变为：

    <BID_DATA_ROOT>/templates/<tenant>/...
    <BID_DATA_ROOT>/imports/<tenant>/...

本脚本只读扫描这两个位置，回答部署前必须确认的问题：
* 旧位置是否真的存在模板/导入文件？
* 新位置是否已有文件？
* 是否需要先迁移、或把 BID_DATA_ROOT 指向旧位置再升级？

绝对只读：仅使用 exists/is_dir/os.scandir/os.stat 读取元数据，
不创建、不修改、不删除任何文件或目录，不连接数据库、不调用 Docker。

用法
----
    python scripts/ops/check_c3_business_data_layout.py \
        --artifact-root /data/bid-artifacts --data-root /data [--json] [--max-files 5000]

退出码
------
* 0 — 旧位置无文件（无需处理）
* 2 — 旧位置存在文件，或双根配置相同（需人工决策/修正后再部署）
* 1 — 参数或运行期 I/O 错误
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def scan_tree(root: Path, max_files: int = 5000) -> dict:
    """只读统计一棵目录树：文件数、总字节、第一层子目录名。"""
    result = {
        "path": str(root),
        "exists": root.exists(),
        "is_dir": root.is_dir(),
        "file_count": 0,
        "total_bytes": 0,
        "tenant_dirs": [],
        "truncated": False,
        "errors": [],
    }
    if not result["is_dir"]:
        return result

    try:
        for entry in sorted(os.scandir(root), key=lambda e: e.name):
            if entry.is_dir(follow_symlinks=False):
                result["tenant_dirs"].append(entry.name)
    except OSError as exc:  # 权限/竞态：如实记录，不猜测
        result["errors"].append(f"{root}: {exc}")
        return result

    stack = [root]
    while stack and result["file_count"] < max_files:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if result["file_count"] >= max_files:
                        result["truncated"] = True
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            result["file_count"] += 1
                            result["total_bytes"] += entry.stat(follow_symlinks=False).st_size
                    except OSError as exc:
                        result["errors"].append(f"{entry.path}: {exc}")
        except OSError as exc:
            result["errors"].append(f"{current}: {exc}")
    return result


def evaluate_layout(artifact_root: Path, data_root: Path, max_files: int = 5000) -> dict:
    """生成只读核对报告（纯函数，不写盘）。"""
    artifact_root = Path(artifact_root)
    data_root = Path(data_root)
    roots = {
        "artifact_root": str(artifact_root),
        "data_root": str(data_root),
        "resolved_artifact_root": str(artifact_root.resolve()),
        "resolved_data_root": str(data_root.resolve()),
        "roots_equal": artifact_root.resolve() == data_root.resolve(),
    }
    scans = {
        "legacy_templates": scan_tree(artifact_root / "templates", max_files),
        "legacy_imports": scan_tree(artifact_root / "imports", max_files),
        "current_templates": scan_tree(data_root / "templates", max_files),
        "current_imports": scan_tree(data_root / "imports", max_files),
    }
    legacy_files = scans["legacy_templates"]["file_count"] + scans["legacy_imports"]["file_count"]
    current_files = scans["current_templates"]["file_count"] + scans["current_imports"]["file_count"]

    if roots["roots_equal"]:
        verdict = "ROOTS_IDENTICAL"
        exit_code = 2
        message = (
            "BID_ARTIFACT_ROOT 与 BID_DATA_ROOT 解析后相同（C3 Settings 会拒绝启动）；"
            "请改为 /data/bid-artifacts 与 /data 后再部署。"
        )
    elif legacy_files > 0:
        verdict = "LEGACY_DATA_PRESENT"
        exit_code = 2
        message = (
            f"旧位置（<BID_ARTIFACT_ROOT>/templates|imports）存在 {legacy_files} 个文件"
            f"（新位置 {current_files} 个）。注意：把 BID_DATA_ROOT 直接设为 BID_ARTIFACT_ROOT "
            "会被 C3 配置校验拒绝（两值相同）。部署前请在停机窗口将旧位置文件复制到 "
            "<BID_DATA_ROOT>/templates|imports（或清点确认无需保留）后再升级；本脚本不执行任何迁移。"
        )
    else:
        verdict = "OK_NO_MIGRATION"
        exit_code = 0
        message = "旧位置（<BID_ARTIFACT_ROOT>/templates|imports）无文件，升级后按 BID_DATA_ROOT 读取无需迁移。"

    return {
        "verdict": verdict,
        "exit_code": exit_code,
        "message": message,
        "roots": roots,
        "summary": {
            "legacy_file_count": legacy_files,
            "current_file_count": current_files,
        },
        "scans": scans,
    }


def _render_text(report: dict) -> str:
    lines = ["== C3 业务文件落盘位置只读核对 =="]
    roots = report["roots"]
    lines.append(f"artifact_root: {roots['artifact_root']}  (resolved: {roots['resolved_artifact_root']})")
    lines.append(f"data_root    : {roots['data_root']}  (resolved: {roots['resolved_data_root']})")
    for key, label in (
        ("legacy_templates", "旧 <artifact_root>/templates"),
        ("legacy_imports", "旧 <artifact_root>/imports"),
        ("current_templates", "新 <data_root>/templates"),
        ("current_imports", "新 <data_root>/imports"),
    ):
        s = report["scans"][key]
        lines.append(
            f"- {label}: exists={s['exists']} dir={s['is_dir']} "
            f"files={s['file_count']} bytes={s['total_bytes']} "
            f"tenants={s['tenant_dirs']} truncated={s['truncated']}"
        )
        for err in s["errors"]:
            lines.append(f"  ! {err}")
    lines.append(f"VERDICT: {report['verdict']}")
    lines.append(report["message"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="C3 旧业务文件落盘位置只读核对（不写盘、不连库、不调用 Docker）"
    )
    parser.add_argument("--artifact-root", default="/data/bid-artifacts",
                        help="BID_ARTIFACT_ROOT（默认 /data/bid-artifacts）")
    parser.add_argument("--data-root", default="/data",
                        help="BID_DATA_ROOT（默认 /data）")
    parser.add_argument("--max-files", type=int, default=5000,
                        help="每棵树最多统计文件数（默认 5000，防大目录久等）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args(argv)
    if args.max_files <= 0:
        print("--max-files 必须为正整数", file=sys.stderr)
        return 1
    try:
        report = evaluate_layout(Path(args.artifact_root), Path(args.data_root), args.max_files)
    except OSError as exc:
        print(f"扫描失败: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_text(report))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
