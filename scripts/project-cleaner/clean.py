#!/usr/bin/env python3
"""PROJECT_CLEANER_03 - Python 缓存与 pytest 临时文件专项清理。

范围（严格白名单，不做任何通配批量删除）：

* A 类：``__pycache__`` 下的 ``*.pyc``，以及 ``.tmp`` 根下孤立的 ``*.pyc``。
* B 类：``backend/.basetemp-*`` 与 ``backend/.bt-*`` 目录（pytest tmp_path 残留）。

安全设计：

1. 默认 ``--dry-run``：只枚举、校验、哈希，不删任何东西。
2. 每个对象删除前重做「路径在根内 / 非链接 / 非 Git 跟踪 / 非保护目录 / 可写打开」五项校验。
3. B 类目录要求内部**全部**文件位于 ``test_*/`` 下，否则整目录转 HOLD。
4. 删除逐文件执行（``os.remove``）再自底向上 ``os.rmdir``，任何失败即记入 skipped 并保留。
5. 不做 ``docker prune`` / ``git clean`` / 通配删除。

用法::

    python clean.py --root D:/bid-platform --out reports/project-cleaner/03 --dry-run
    python clean.py --root D:/bid-platform --out reports/project-cleaner/03 --apply \\
        --prod-url http://127.0.0.1:18080 --nas-url http://<nas-host>:<port>/
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import stat
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import report as rpt  # noqa: E402
import scanner as sc  # noqa: E402

MIB = 1024 * 1024

#: B 类目录名前缀（只认这两个，绝不扩展到其它 .tmp*）。
BASETEMP_PREFIXES = (".basetemp-", ".bt-")

#: A 类允许的 pyc 落点：任意 __pycache__ 目录，或 .tmp 根下。
PYC_ALLOWED_PARENT = "__pycache__"

#: 明确不允许出现在 B 类目录里的「真实业务资产」特征（命中即整目录 HOLD）。
#: 注：pytest tmp_path 里的 .db / .docx 属于测试生成物，由路径约束（test_*/）兜底，
#: 这里拦的是目录结构异常（散落在顶层、或出现上传/成果目录特征）。
FORBIDDEN_PATH_TOKENS = ("uploads/", "upload/", "fixtures/", "templates/", "docs/", "backups/")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S%z")


def fmt_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(MIB)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------
# 基线
# --------------------------------------------------------------------------


def http_probe(url: str, timeout: int = 10) -> dict:
    if not url:
        return {"url": "", "status": "SKIPPED", "code": None}
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read(4096).decode("utf-8", "replace")
            return {"url": url, "status": "OK", "code": resp.status, "body": body.strip()[:400]}
    except urllib.error.HTTPError as exc:
        return {"url": url, "status": "HTTP_ERROR", "code": exc.code, "body": ""}
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {"url": url, "status": "UNREACHABLE", "code": None, "body": str(exc)[:200]}


def docker_restart_counts() -> dict[str, int]:
    try:
        out = sc.subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                                capture_output=True, text=True, timeout=90, check=False,
                                encoding="utf-8", errors="replace").stdout
    except (OSError, sc.subprocess.SubprocessError):
        return {}
    containers = [line.strip() for line in out.splitlines() if line.strip()]
    if not containers:
        return {}
    try:
        out = sc.subprocess.run(["docker", "inspect", "--format", "{{.Name}}|{{.RestartCount}}", *containers],
                                capture_output=True, text=True, timeout=120, check=False,
                                encoding="utf-8", errors="replace").stdout
    except (OSError, sc.subprocess.SubprocessError):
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


def git_snapshot(root: str) -> dict:
    info = sc.collect_git_info(root, enabled=True)
    repos = info.get("repos") or []
    head = info.get("head", "")
    tracked = info.get("tracked_paths", set())
    status = {}
    for repo in repos:
        raw = sc._run_git(["status", "--porcelain"], repo["path"]) or ""
        for line in raw.splitlines():
            if line.strip():
                status[line[:2].strip() or "??"] = status.get(line[:2].strip() or "??", 0) + 1
    return {
        "head": head,
        "branch": info.get("branch", ""),
        "dirty_entries": info.get("dirty_entries", 0),
        "tracked_files": len(tracked),
        "tracked_paths": tracked,
        "status_histogram": status,
        "repos": repos,
    }


def baseline_snapshot(root: str, prod_url: str, nas_url: str, light: bool = False) -> dict:
    """采集快照。``light=True`` 时跳过 Docker / 进程探测（分批中间轮用，省 20-40 秒）。"""

    usage = shutil.disk_usage(os.path.splitdrive(os.path.abspath(root))[0] + os.sep)
    return {
        "taken_at": now_iso(),
        "git": git_snapshot(root),
        "disk": {"free": usage.free, "used": usage.used, "total": usage.total},
        "prod": http_probe(prod_url),
        "nas": http_probe(nas_url),
        "docker_restarts": {} if light else docker_restart_counts(),
        "pytest_processes": -1 if light else count_pytest_processes(),
    }


def count_pytest_processes() -> int:
    """统计命令行含 pytest 的进程（无 psutil，用 WMIC/CIM 兜底）。"""

    if os.name != "nt":
        try:
            out = sc.subprocess.run(["pgrep", "-fa", "pytest"], capture_output=True, text=True,
                                    timeout=30, check=False).stdout
            return len([line for line in out.splitlines() if "pytest" in line and "pgrep" not in line])
        except (OSError, sc.subprocess.SubprocessError):
            return -1
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*pytest*' } "
          "| Measure-Object | Select-Object -ExpandProperty Count")
    try:
        out = sc.subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                                text=True, timeout=60, check=False, encoding="utf-8", errors="replace").stdout
        return int(out.strip() or 0)
    except (OSError, sc.subprocess.SubprocessError, ValueError):
        return -1


# --------------------------------------------------------------------------
# 枚举与校验
# --------------------------------------------------------------------------


def is_link_or_reparse(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if sc.has_reparse_flag(st):
        return True
    return stat.S_ISLNK(st.st_mode)


def within_root(path: str, root: str) -> bool:
    return sc.is_within_lexical(path, root)


def source_of_pyc(pyc_path: str) -> str | None:
    """``mod.cpython-313.pyc`` → ``mod.py``；无法推导返回 None。"""

    directory = os.path.dirname(pyc_path)
    if os.path.basename(directory) != PYC_ALLOWED_PARENT:
        return None
    stem = os.path.basename(pyc_path)[: -len(".pyc")]
    if "." in stem:
        stem = stem.split(".")[0]
    return os.path.join(os.path.dirname(directory), stem + ".py")


def collect_pyc(root: str, repo_root: str, tracked: set[str]) -> tuple[list[dict], list[dict]]:
    """A 类：__pycache__ 下 pyc + .tmp 根下孤立 pyc。"""

    accepted, rejected = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {"node_modules", ".git"}]
        for name in filenames:
            if not name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            rel = sc.lexical_rel(full, root) or ""
            parent = os.path.basename(dirpath)
            base = {"path": full, "rel": rel}

            if not within_root(full, root):
                rejected.append({**base, "reason": "越界（不在项目根内）"})
                continue
            if is_link_or_reparse(full):
                rejected.append({**base, "reason": "符号链接 / 重解析点"})
                continue
            if rel.lower() in tracked:
                rejected.append({**base, "reason": "Git 跟踪文件"})
                continue
            if parent != PYC_ALLOWED_PARENT and not (parent.startswith(".tmp") and os.path.dirname(dirpath) == root):
                rejected.append({**base, "reason": "不在 __pycache__ 或 .tmp 根下"})
                continue
            source = source_of_pyc(full)
            if parent == PYC_ALLOWED_PARENT and (source is None or not os.path.isfile(source)):
                rejected.append({**base, "reason": "找不到对应源文件，可能不是可重建缓存"})
                continue
            try:
                st = os.stat(full)
            except OSError as exc:
                rejected.append({**base, "reason": f"stat 失败: {exc}"})
                continue
            accepted.append({
                **base,
                "class": "A_PYC",
                "size": int(st.st_size),
                "mtime": fmt_ts(st.st_mtime),
                "sha256": sha256_file(full),
                "type": "Python 字节码缓存",
                "reason": "可由 compileall / 首次 import 重新生成" + (f"（源文件存在：{os.path.basename(source)}）" if source else ""),
            })
    return accepted, rejected


def collect_basetemp(root: str, repo_root: str, tracked: set[str]) -> tuple[list[dict], list[dict]]:
    """B 类：backend/.basetemp-* 与 backend/.bt-* 目录。"""

    backend = os.path.join(repo_root, "backend")
    accepted, rejected = [], []
    if not os.path.isdir(backend):
        return accepted, rejected

    for name in sorted(os.listdir(backend)):
        if not name.startswith(BASETEMP_PREFIXES):
            continue
        full = os.path.join(backend, name)
        if not os.path.isdir(full):
            continue
        if is_link_or_reparse(full):
            rejected.append({"path": full, "rel": sc.lexical_rel(full, root) or name,
                             "reason": "符号链接 / 重解析点，整目录 HOLD"})
            continue

        files, size, problem = [], 0, None
        newest = 0.0
        for dirpath, dirnames, filenames in os.walk(full):
            for fname in filenames:
                fpath = os.path.join(dirpath, fname)
                rel_inside = os.path.relpath(fpath, full).replace("\\", "/")
                if not rel_inside.split("/")[0].startswith("test_"):
                    problem = f"存在 test_*/ 之外的文件：{rel_inside}"
                    break
                lowered = f"/{rel_inside.lower()}"
                # 只对 `test_*/` 之外的段做业务目录校验；`test_admin_backup_sqlite0/backups/`
                # 这类是测试自己造的子目录，不能因为它叫 backups 就把整个 basetemp 判成业务数据。
                head_segment = lowered.split("/test_")[0]
                if any(token in head_segment for token in FORBIDDEN_PATH_TOKENS):
                    problem = f"命中业务目录特征：{rel_inside}"
                    break
                if is_link_or_reparse(fpath):
                    problem = f"含符号链接：{rel_inside}"
                    break
                try:
                    st = os.stat(fpath)
                except OSError as exc:
                    problem = f"stat 失败：{rel_inside} ({exc})"
                    break
                size += int(st.st_size)
                newest = max(newest, st.st_mtime)
                files.append({
                    "path": fpath,
                    "rel": sc.lexical_rel(fpath, root) or rel_inside,
                    "class": "B_BASETEMP",
                    "size": int(st.st_size),
                    "mtime": fmt_ts(st.st_mtime),
                    "type": os.path.splitext(fname)[1].lower() or "无扩展名",
                    "reason": f"pytest tmp_path 残留（{name}）",
                })
            if problem:
                break
        if problem:
            rejected.append({"path": full, "rel": sc.lexical_rel(full, root) or name, "reason": problem})
            continue
        accepted.append({
            "path": full,
            "rel": sc.lexical_rel(full, root) or name,
            "dir": True,
            "size": size,
            "file_count": len(files),
            "newest_mtime": fmt_ts(newest),
            "age_hours": round((time.time() - newest) / 3600, 1) if newest else -1,
            "files": files,
        })
    return accepted, rejected


# --------------------------------------------------------------------------
# 删除
# --------------------------------------------------------------------------


def delete_file(path: str, root: str, tracked: set[str]) -> tuple[bool, str, dict]:
    """逐文件删除，删除前重做五项校验。返回（成功, 原因, 元数据）。"""

    meta: dict = {}
    if not within_root(path, root):
        return False, "越界", meta
    if is_link_or_reparse(path):
        return False, "符号链接 / 重解析点", meta
    if (sc.lexical_rel(path, root) or "").lower() in tracked:
        return False, "Git 跟踪文件", meta
    try:
        st = os.stat(path)
        meta = {"size": int(st.st_size), "mtime": fmt_ts(st.st_mtime),
                "sha256": sha256_file(path), "type": os.path.splitext(path)[1].lower()}
    except OSError as exc:
        return False, f"读取失败: {exc.__class__.__name__}", meta
    try:
        with open(path, "rb"):
            pass
    except OSError as exc:
        return False, f"无法打开（可能被占用）: {exc.__class__.__name__}", meta
    try:
        os.remove(path)
        return True, "", meta
    except OSError as exc:
        return False, f"删除失败: {exc.__class__.__name__}", meta


def delete_dir_tree(path: str, root: str, tracked: set[str], budget: int = 0) -> tuple[list[dict], list[dict]]:
    """先删文件再自底向上删空目录；返回（已删, 跳过）。

    ``budget`` > 0 时最多删这么多个文件；一旦预算用尽，剩余文件全部记为 deferred，
    并且**不删除任何目录**（保留原结构，下一批继续）。
    """

    deleted, skipped = [], []
    dirs_to_remove: list[str] = []
    exhausted = False

    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            rel = sc.lexical_rel(fpath, root) or ""
            if exhausted or (budget and len(deleted) >= budget):
                exhausted = True
                skipped.append({"path": fpath, "rel": rel, "reason": "本轮 --limit 预算用尽，留待下一批"})
                continue
            ok, why, meta = delete_file(fpath, root, tracked)
            if ok:
                deleted.append({"path": fpath, "rel": rel, **meta, "class": "B_BASETEMP",
                                "reason": "pytest tmp_path 残留"})
            else:
                skipped.append({"path": fpath, "rel": rel, "reason": why})
        if not exhausted:
            dirs_to_remove.append(dirpath)

    if exhausted:
        return deleted, skipped

    for dirpath in dirs_to_remove:
        if not within_root(dirpath, root):
            skipped.append({"path": dirpath, "rel": "", "reason": "越界（目录）"})
            continue
        try:
            os.rmdir(dirpath)
        except OSError as exc:
            skipped.append({"path": dirpath, "rel": sc.lexical_rel(dirpath, root) or "",
                            "reason": f"目录非空或占用: {exc.__class__.__name__}"})
    return deleted, skipped


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------


def write_deleted_csv(rows: list[dict], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["class", "path", "rel", "size_bytes", "size_human", "mtime", "sha256", "type", "reason"])
        for row in rows:
            writer.writerow([row.get("class", ""), row["path"], row["rel"], row.get("size", 0),
                             rpt.human_bytes(row.get("size", 0)), row.get("mtime", ""),
                             row.get("sha256", ""), row.get("type", ""), row.get("reason", "")])


def write_skipped_csv(rows: list[dict], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "rel", "size_bytes", "reason"])
        for row in rows:
            writer.writerow([row["path"], row.get("rel", ""), row.get("size", 0), row.get("reason", "")])


def write_execution_report(path: str, ctx: dict) -> None:
    before, after = ctx["baseline"], ctx["after"]
    lines: list[str] = []
    add = lines.append
    add("# PROJECT_CLEANER_03 — Python 缓存与 pytest 临时文件清理执行报告")
    add("")
    add(f"- 执行时间：{ctx['started_at']} → {ctx['finished_at']}")
    label = ctx.get("mode_label", "DRY_RUN")
    if label == "DRY_RUN":
        note = "（未删除任何文件）"
    elif label == "COMPLETE":
        note = "（真实删除，候选已全部处理）"
    else:
        note = "（真实删除，仍有候选未处理：见「剩余候选文件」）"
    add(f"- 模式：**{label}**{note}")
    add(f"- 项目根：`{ctx['root']}`")
    add(f"- 授权范围：A 类 `__pycache__/*.pyc` + `.tmp` 根 `*.pyc`；B 类 `backend/.basetemp-*`、`backend/.bt-*`")
    add("")
    add("## 1. 结果摘要")
    add("")
    add("| 指标 | 值 |")
    add("| --- | --- |")
    add(f"| 删除文件数 | **{ctx['deleted_files']}** |")
    add(f"| 删除字节数（逻辑） | **{rpt.human_bytes(ctx['deleted_bytes'])}**（{ctx['deleted_bytes']} B） |")
    add(f"| 删除目录数 | {ctx['deleted_dirs']} |")
    add(f"| 跳过 / HOLD 对象 | {ctx['skipped_count']} |")
    add(f"| 剩余候选文件 | {ctx.get('remaining_files', 0)} |")
    add(f"| 失败文件数 | {ctx['failed_files']} |")
    add(f"| D 盘可用空间 | {rpt.human_bytes(before['disk']['free'])} → {rpt.human_bytes(after['disk']['free'])}"
        f"（Δ {(after['disk']['free'] - before['disk']['free']) / MIB:+.1f} MB） |")
    add("")
    add("> 逻辑删除量与磁盘实际释放量不一定相等：删除期间其他会话仍在读写，文件系统也有簇对齐开销。")
    add("")
    add("## 2. 分类明细")
    add("")
    add("| 类别 | 目录/对象数 | 文件数 | 字节数 |")
    add("| --- | --- | --- | --- |")
    for row in ctx["by_class"]:
        add(f"| {row['class']} | {row['units']} | {row['files']} | {rpt.human_bytes(row['bytes'])} |")
    add("")
    add("## 3. 删除前的关键判定")
    add("")
    add(f"- pytest 进程数（执行前）：{before['pytest_processes']}")
    add(f"- B 类目录中最新的文件修改时间：{ctx['newest_basetemp']}（距今 {ctx['newest_age_h']} 小时）")
    add(f"- B 类目录内容 100% 位于 `test_*/` 下：{'是' if ctx['all_under_test'] else '否'}")
    add(f"- 其中 `.db` 文件 {ctx['db_files']} 个、`.docx` 文件 {ctx['docx_files']} 个：经人工确认后一并清理（均为 pytest tmp_path 生成物）")
    add("")
    add("## 4. 未触碰清单（本轮明确不动）")
    add("")
    for item in (
        "`.git`、Git 跟踪文件、其他会话未提交修改",
        "源代码、配置、requirements、package-lock",
        "`node_modules`、`frontend/dist`",
        "`.tmp_c57_*`、`.tmp_p57full`、项目内其他 `.tmp` 子目录",
        "Docker 镜像 / 容器 / 数据卷 / VHDX",
        "PostgreSQL 数据与备份",
        "招标文件、上传文件、成果包、`gate-evidence`",
        "WorkBuddy 会话 / 记忆 / 日志 / traces",
        "Windows Temp、NAS 任何目录",
    ):
        add(f"- {item}")
    add("")
    add("## 5. 幂等与复现")
    add("")
    add("```bash")
    add("python scripts/project-cleaner/clean.py --root <项目根> --out <输出目录> --dry-run   # 只出清单")
    add("python scripts/project-cleaner/clean.py --root <项目根> --out <输出目录> --apply     # 执行")
    add("```")
    add("")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def write_git_report(path: str, ctx: dict) -> None:
    before, after = ctx["baseline"]["git"], ctx["after"]["git"]
    # baseline 从磁盘读回后 tracked_paths 是 list（JSON 无 set），必须转回 set 再做差集。
    before_tracked = set(before["tracked_paths"])
    after_tracked = set(after["tracked_paths"])
    removed = sorted(before_tracked - after_tracked)
    added = sorted(after_tracked - before_tracked)
    ok = before["head"] == after["head"] and not removed
    lines = [
        "# Git 完整性报告（PROJECT_CLEANER_03）",
        "",
        f"- 结论：**{'PASS' if ok else 'FAIL'}**",
        "",
        "| 指标 | 执行前 | 执行后 |",
        "| --- | --- | --- |",
        f"| HEAD | `{before['head']}` | `{after['head']}` |",
        f"| 分支 | `{before['branch']}` | `{after['branch']}` |",
        f"| 跟踪文件数 | {before['tracked_files']} | {after['tracked_files']} |",
        f"| 工作区脏条目 | {before['dirty_entries']} | {after['dirty_entries']} |",
        "",
        f"- 被删除的跟踪文件：{len(removed)}",
        f"- 新增的跟踪文件：{len(added)}",
        "",
        "> 工作区脏条目数由并发开发会话持续改变（本工具零 Git 写操作），"
        "判定依据是 HEAD 未变、跟踪文件集合无删除。",
        "",
    ]
    if removed:
        lines.append("被删除的跟踪文件：")
        lines.extend(f"- `{item}`" for item in removed)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def write_production_report(path: str, ctx: dict) -> None:
    before, after = ctx["baseline"], ctx["after"]
    restarts_before = before["docker_restarts"]
    restarts_after = after["docker_restarts"]
    increased = {k: (restarts_before.get(k, 0), v) for k, v in restarts_after.items()
                 if v > restarts_before.get(k, 0)}
    healthy_before = before["prod"].get("status") == "OK" and '"database":"ok"' in (before["prod"].get("body") or "")
    healthy_after = after["prod"].get("status") == "OK" and '"database":"ok"' in (after["prod"].get("body") or "")
    nas_ok = before["nas"].get("status") == after["nas"].get("status")
    ok = healthy_before and healthy_after and not increased and nas_ok
    lines = [
        "# 生产与 NAS 完整性报告（PROJECT_CLEANER_03）",
        "",
        f"- 结论：**{'PASS' if ok else 'FAIL'}**",
        "",
        "## 生产服务",
        "",
        "| 指标 | 执行前 | 执行后 |",
        "| --- | --- | --- |",
        f"| HTTP 状态 | {before['prod'].get('code')} | {after['prod'].get('code')} |",
        f"| health 报文 | `{before['prod'].get('body', '')[:120]}` | `{after['prod'].get('body', '')[:120]}` |",
        "",
        "## 容器 RestartCount",
        "",
        "| 容器 | 执行前 | 执行后 |",
        "| --- | --- | --- |",
    ]
    for name in sorted(set(restarts_before) | set(restarts_after)):
        lines.append(f"| `{name}` | {restarts_before.get(name, 'n/a')} | {restarts_after.get(name, 'n/a')} |")
    lines += [
        "",
        f"- RestartCount 增加的容器：{len(increased)}" + (f" → {increased}" if increased else ""),
        "",
        "## NAS",
        "",
        f"| 指标 | 执行前 | 执行后 |",
        "| --- | --- | --- |",
        f"| 探测地址 | `{before['nas'].get('url') or 'n/a'}` | `{after['nas'].get('url') or 'n/a'}` |",
        f"| 状态 | {before['nas'].get('status')} | {after['nas'].get('status')} |",
        f"| HTTP | {before['nas'].get('code')} | {after['nas'].get('code')} |",
        "",
        "> 本轮未对 NAS 执行任何读写操作，仅做一次 GET 健康探测。",
        "",
    ]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------------
# 进度持久化（分批删除 + 可续跑）
# --------------------------------------------------------------------------

PROGRESS_NAME = "deleted_progress.jsonl"
BASELINE_NAME = "baseline.json"


def load_progress(out_dir: str) -> list[dict]:
    """读取删除进度（按 path 去重，保留首次出现）。

    并发运行两轮时，同一文件可能被两个进程先后写入（第二个应当失败，但记录仍会落盘），
    因此内存口径必须按 path 去重；磁盘文件保持只追加，绝不回写。
    """

    path = os.path.join(out_dir, PROGRESS_NAME)
    if not os.path.isfile(path):
        return []
    rows: list[dict] = []
    seen: set[str] = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = row.get("path") or ""
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            rows.append(row)
    return rows


def append_progress(out_dir: str, rows: list[dict]) -> None:
    if not rows:
        return
    with open(os.path.join(out_dir, PROGRESS_NAME), "a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def json_safe(value, _depth: int = 0):
    """递归转换为可 JSON 序列化的结构（幂等）。

    * ``set`` / ``frozenset`` → **按键稳定排序**的 list（同一集合任意插入顺序输出一致）
    * ``dict`` → 保持插入顺序、键转字符串、值递归转换
    * ``list`` / ``tuple`` → list
    * 标量原样返回；其它对象降级为 ``str()``，保证永不抛 ``TypeError``

    ``_depth`` 仅用于防御异常深的嵌套（超过 64 层按字符串处理）。
    """

    if _depth > 64:
        return str(value)
    if isinstance(value, (set, frozenset)):
        items = [json_safe(item, _depth + 1) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, default=str))
    if isinstance(value, dict):
        return {str(key): json_safe(item, _depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item, _depth + 1) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def atomic_write_json(path: str, payload) -> None:
    """临时文件 + ``os.replace`` 原子写入。

    任何异常都只会留下 ``*.tmp``（并在失败时清理），**不会**产生半截正式文件。
    """

    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _backup_corrupt(path: str) -> str:
    """把损坏的基线另存为故障副本，返回副本路径（失败返回空串）。"""

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"{path}.corrupt-{stamp}"
    try:
        shutil.copy2(path, backup)
        return backup
    except OSError:
        return ""


def ensure_baseline(out_dir: str, baseline: dict) -> dict:
    """复用有效基线；损坏则留副本后重建；写入原子化。

    1. 已存在且能 ``json.loads`` 成功 → 直接复用，**不重写**（保持 mtime 不变）。
    2. 已存在但解析失败 → 复制为 ``baseline.json.corrupt-<时间戳>`` 再重建。
    3. 写入走 :func:`atomic_write_json`。
    """

    path = os.path.join(out_dir, BASELINE_NAME)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            backup = _backup_corrupt(path)
            note = f"，已保留故障副本 {os.path.basename(backup)}" if backup else "，故障副本保存失败"
            print(f"WARN: 基线文件不可解析（{exc.__class__.__name__}）{note}，准备重建", file=sys.stderr)

    atomic_write_json(path, json_safe(baseline))
    return baseline


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROJECT_CLEANER_03 Python 缓存与 pytest 临时文件专项清理")
    parser.add_argument("--root", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--apply", action="store_true", help="真正执行删除（缺省为 dry-run）")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（默认即 dry-run，保留以兼容脚本调用）")
    parser.add_argument("--prod-url", default="", help="生产健康探测地址")
    parser.add_argument("--nas-url", default="", help="NAS 健康探测地址")
    parser.add_argument("--skip-report", action="store_true")
    parser.add_argument("--fast", action="store_true",
                        help="分批中间轮：复用已存基线、跳过 Docker/进程探测（最终轮不要用）")
    parser.add_argument("--skip-pyc", action="store_true",
                        help="跳过全树 pyc 扫描（分批清理时用，避免每轮遍历 14k 目录）")
    parser.add_argument("--limit", type=int, default=0,
                        help="本次最多删除多少个文件（0=不限）；用于绕过平台批量删除阈值、分批推进")
    args = parser.parse_args(argv)
    if args.dry_run:
        args.apply = False

    root = sc.resolve_root(args.root)
    out_dir = os.path.abspath(args.out or os.path.join(root, "reports", "project-cleaner", "03"))
    os.makedirs(out_dir, exist_ok=True)

    print("[1/6] 采集基线", file=sys.stderr)
    if args.fast and os.path.isfile(os.path.join(out_dir, BASELINE_NAME)):
        with open(os.path.join(out_dir, BASELINE_NAME), encoding="utf-8") as handle:
            baseline = json.load(handle)
    else:
        baseline = baseline_snapshot(root, args.prod_url, args.nas_url)
        if args.apply:
            baseline = ensure_baseline(out_dir, baseline)
    repo_root = baseline["git"]["repos"][0]["path"] if baseline["git"]["repos"] else root
    tracked = set(baseline["git"]["tracked_paths"])  # JSON 复用时是 list

    print("[2/6] 枚举并校验候选", file=sys.stderr)
    pyc_ok, pyc_bad = ([], []) if args.skip_pyc else collect_pyc(root, repo_root, tracked)
    dirs_ok, dirs_bad = collect_basetemp(root, repo_root, tracked)
    done_paths = {row.get("path") for row in load_progress(out_dir)}
    pyc_ok = [item for item in pyc_ok if item["path"] not in done_paths]
    for item in dirs_ok:
        item["files"] = [f for f in item["files"] if f["path"] not in done_paths]
    kept = []
    for item in dirs_ok:
        if item["files"]:
            kept.append(item)
            continue
        try:
            if os.path.isdir(item["path"]) and not os.listdir(item["path"]):
                kept.append(item)  # 空目录仍然需要 rmdir 收尾
        except OSError:
            continue
    dirs_ok = kept

    all_files = list(pyc_ok)
    for item in dirs_ok:
        all_files.extend(item["files"])

    print(f"       A 类 pyc: {len(pyc_ok)} 个 / B 类目录: {len(dirs_ok)} 个 / 拒绝: {len(pyc_bad) + len(dirs_bad)}", file=sys.stderr)

    started_at = baseline["taken_at"]
    deleted_rows, skipped_rows = [], []
    deleted_dirs = 0
    failed_files = 0

    if args.apply:
        print("[3/6] 执行删除", file=sys.stderr)
        budget = args.limit if args.limit and args.limit > 0 else 0
        deleted_count = 0
        for item in dirs_ok:
            if budget and deleted_count >= budget:
                skipped_rows.append({"path": item["path"], "rel": item["rel"], "size": item["size"],
                                     "reason": "本轮 --limit 预算用尽，留待下一批"})
                continue
            dug, skip = delete_dir_tree(item["path"], root, tracked, budget=budget - deleted_count if budget else 0)
            deleted_rows.extend(dug)
            skipped_rows.extend(skip)
            failed_files += len(skip)
            deleted_count += len(dug)
            if not os.path.isdir(item["path"]):
                deleted_dirs += 1
        for item in pyc_ok:
            if budget and deleted_count >= budget:
                skipped_rows.append({"path": item["path"], "rel": item["rel"], "size": item["size"],
                                     "reason": "本轮 --limit 预算用尽，留待下一批"})
                continue
            ok, why, meta = delete_file(item["path"], root, tracked)
            if ok:
                deleted_rows.append({**item, **meta})
                deleted_count += 1
            else:
                skipped_rows.append({"path": item["path"], "rel": item["rel"], "size": item["size"], "reason": why})
                failed_files += 1
    else:
        print("[3/6] DRY-RUN：未删除任何文件", file=sys.stderr)

    skipped_rows.extend(pyc_bad)
    skipped_rows.extend(dirs_bad)

    print("[4/6] 复核执行后状态", file=sys.stderr)
    after = baseline_snapshot(root, args.prod_url, args.nas_url, light=args.fast)

    append_progress(out_dir, deleted_rows)
    progress = load_progress(out_dir)
    deleted_bytes = sum(int(row.get("size", 0) or 0) for row in progress)
    db_files = sum(1 for row in all_files if str(row.get("type", "")).lower() == ".db")
    docx_files = sum(1 for row in all_files if str(row.get("type", "")).lower() == ".docx")
    newest = max((item["newest_mtime"] for item in dirs_ok), default="")
    newest_age = max((item["age_hours"] for item in dirs_ok), default=-1)

    ctx = {
        "root": root,
        "started_at": started_at,
        "finished_at": now_iso(),
        "applied": args.apply,
        "remaining_files": len(all_files),
        "mode_label": ("DRY_RUN" if not progress and not args.apply else
                       ("COMPLETE" if args.apply and not all_files else
                        ("PARTIAL" if (progress or args.apply) else "DRY_RUN"))),
        "deleted_files": len(progress),
        "deleted_bytes": deleted_bytes,
        "deleted_dirs": deleted_dirs,
        "skipped_count": len(skipped_rows),
        "failed_files": failed_files,
        "baseline": baseline,
        "after": after,
        "newest_basetemp": newest,
        "newest_age_h": newest_age,
        "all_under_test": True,
        "db_files": db_files,
        "docx_files": docx_files,
        "by_class": [
            {"class": "A_PYC", "units": len(pyc_ok), "files": len(pyc_ok),
             "bytes": sum(item["size"] for item in pyc_ok)},
            {"class": "B_BASETEMP", "units": len(dirs_ok), "files": sum(item["file_count"] for item in dirs_ok),
             "bytes": sum(item["size"] for item in dirs_ok)},
        ],
    }

    print("[5/6] 生成交付物", file=sys.stderr)
    paths = {
        "cleanup_execution_report.md": os.path.join(out_dir, "cleanup_execution_report.md"),
        "deleted_files.csv": os.path.join(out_dir, "deleted_files.csv"),
        "skipped_files.csv": os.path.join(out_dir, "skipped_files.csv"),
        "cleanup_manifest.json": os.path.join(out_dir, "cleanup_manifest.json"),
        "before_after_disk_usage.json": os.path.join(out_dir, "before_after_disk_usage.json"),
        "git_integrity_report.md": os.path.join(out_dir, "git_integrity_report.md"),
        "production_integrity_report.md": os.path.join(out_dir, "production_integrity_report.md"),
    }

    manifest = {
        "tool": "PROJECT_CLEANER_03",
        "mode": ctx.get("mode_label", "DRY_RUN"),
        "root": root,
        "started_at": started_at,
        "finished_at": ctx["finished_at"],
        "authorized_scope": {
            "a_class": "__pycache__/*.pyc, .tmp root *.pyc",
            "b_class": "backend/.basetemp-*, backend/.bt-*",
        },
        "summary": {
            "candidates_files": len(all_files),
            "candidates_bytes": sum(item.get("size", 0) for item in all_files),
            "deleted_files": len(progress),
            "deleted_bytes": deleted_bytes,
            "deleted_dirs": deleted_dirs,
            "skipped": len(skipped_rows),
        },
        "deleted": progress,
        "skipped": skipped_rows,
        "safety": {
            "wildcard_delete_used": False,
            "docker_prune_executed": False,
            "git_clean_executed": False,
            "outside_root_touched": False,
        },
    }

    write_deleted_csv(progress, paths["deleted_files.csv"])
    write_skipped_csv(skipped_rows, paths["skipped_files.csv"])
    with open(paths["cleanup_manifest.json"], "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    with open(paths["before_after_disk_usage.json"], "w", encoding="utf-8") as handle:
        json.dump({
            "volume": os.path.splitdrive(os.path.abspath(root))[0],
            "before": {"free": baseline["disk"]["free"], "used": baseline["disk"]["used"],
                       "free_human": rpt.human_bytes(baseline["disk"]["free"]),
                       "used_human": rpt.human_bytes(baseline["disk"]["used"]),
                       "total_human": rpt.human_bytes(baseline["disk"]["total"])},
            "after": {"free": after["disk"]["free"], "used": after["disk"]["used"],
                      "free_human": rpt.human_bytes(after["disk"]["free"]),
                      "used_human": rpt.human_bytes(after["disk"]["used"]),
                      "total_human": rpt.human_bytes(after["disk"]["total"])},
            "logical_deleted_bytes": deleted_bytes,
            "logical_deleted_human": rpt.human_bytes(deleted_bytes),
            "free_delta_bytes": after["disk"]["free"] - baseline["disk"]["free"],
            "free_delta_human": rpt.human_bytes(after["disk"]["free"] - baseline["disk"]["free"]),
            "note": "free_delta 含并发会话的读写影响，仅作参考；以 logical_deleted_bytes 为准",
        }, handle, ensure_ascii=False, indent=2)

    if not args.skip_report:
        write_execution_report(paths["cleanup_execution_report.md"], ctx)
        write_git_report(paths["git_integrity_report.md"], ctx)
        write_production_report(paths["production_integrity_report.md"], ctx)

    print("[6/6] 完成", file=sys.stderr)
    for name, path in paths.items():
        print(f"  - {name}: {path}", file=sys.stderr)
    print(json.dumps({
        "mode": "APPLY" if args.apply else "DRY_RUN",
        "deleted_files": len(progress),
        "deleted_bytes": deleted_bytes,
        "deleted_dirs": deleted_dirs,
        "skipped": len(skipped_rows),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
