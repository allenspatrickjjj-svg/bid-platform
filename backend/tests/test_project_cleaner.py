"""PROJECT_CLEANER_01 专项测试。

覆盖任务书第九节要求：

* 正常目录扫描 / 大文件识别 / 重复文件 SHA256 检测
* 四级分类正确性 / 受保护目录识别 / HOLD 文件识别
* 符号链接防护 / 路径越界防护 / 权限异常处理
* 报告 JSON 完整性 / 空间统计不重复
* dry-run（只扫描）不修改任何文件

测试全部使用 ``tmp_path`` 自建沙箱，不触碰真实项目目录。
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CLEANER_DIR = Path(__file__).resolve().parents[2] / "scripts" / "project-cleaner"
if str(CLEANER_DIR) not in sys.path:
    sys.path.insert(0, str(CLEANER_DIR))

import classifier as pc_classifier  # noqa: E402
import clean as pc_clean  # noqa: E402
import protected_rules as pc_rules  # noqa: E402
import report as pc_report  # noqa: E402
import scanner as pc_scanner  # noqa: E402

MIB = 1024 * 1024


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def write_file(path: Path, content: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def scan(root: Path, **kwargs) -> "pc_scanner.ScanResult":
    classifier = pc_classifier.Classifier(kwargs.pop("tracked_paths", set()))
    return pc_scanner.walk_tree(str(root), classifier, **kwargs)


def build_basic_tree(root: Path) -> None:
    write_file(root / "backend" / "app.py", b"print('hi')\n")
    write_file(root / "backend" / "__pycache__" / "app.cpython-313.pyc", b"bytecode")
    write_file(root / "backend" / ".pytest_cache" / "v" / "cache" / "nodeids", b"ids")
    write_file(root / "frontend" / "dist" / "assets" / "index.js", b"bundled")
    write_file(root / "test-results" / "report.json", b"{}")
    write_file(root / "docs" / "招标文件.docx", b"PK\x03\x04docx")
    write_file(root / ".tmp_c57_c2" / "scratch.txt", b"scratch")
    write_file(root / "WORK_HANDOFF.md", b"handoff")
    write_file(root / "build.log", b"log line")


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    state: dict[str, tuple[int, int]] = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = os.path.join(dirpath, name)
            st = os.stat(full)
            state[os.path.relpath(full, root)] = (st.st_size, int(st.st_mtime_ns))
    return state


def make_dir_link(link: Path, target: Path) -> bool:
    """尽量创建目录链接（POSIX symlink / Windows junction），失败返回 False。"""

    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return completed.returncode == 0 and link.exists()
    return False


# --------------------------------------------------------------------------
# 1. 正常扫描
# --------------------------------------------------------------------------


def test_normal_scan_counts_files_and_dirs(tmp_path: Path) -> None:
    build_basic_tree(tmp_path)
    result = scan(tmp_path)

    assert result.total_files == 9
    expected_dirs = sum(len(dirnames) for _root, dirnames, _files in os.walk(tmp_path))
    assert result.total_dirs == expected_dirs
    assert result.total_bytes == sum(
        [
            len(b"print('hi')\n"),
            len(b"bytecode"),
            len(b"ids"),
            len(b"bundled"),
            len(b"{}"),
            len(b"PK\x03\x04docx"),
            len(b"scratch"),
            len(b"handoff"),
            len(b"log line"),
        ]
    )
    assert result.errors == []


def test_root_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        pc_scanner.resolve_root(str(tmp_path / "missing"))


# --------------------------------------------------------------------------
# 2. 四级分类
# --------------------------------------------------------------------------


def test_classification_levels(tmp_path: Path) -> None:
    build_basic_tree(tmp_path)
    result = scan(tmp_path)
    by_rel = {entry.rel: entry for entry in result.files}

    assert by_rel["backend/__pycache__/app.cpython-313.pyc"].level == pc_rules.LEVEL_SAFE
    assert by_rel["backend/.pytest_cache/v/cache/nodeids"].level == pc_rules.LEVEL_SAFE
    assert by_rel["frontend/dist/assets/index.js"].level == pc_rules.LEVEL_REVIEW
    assert by_rel["test-results/report.json"].level == pc_rules.LEVEL_REVIEW
    assert by_rel["build.log"].level == pc_rules.LEVEL_REVIEW
    assert by_rel["docs/招标文件.docx"].level == pc_rules.LEVEL_PROTECTED
    assert by_rel[".tmp_c57_c2/scratch.txt"].level == pc_rules.LEVEL_HOLD
    assert by_rel["WORK_HANDOFF.md"].level == pc_rules.LEVEL_HOLD


def test_cache_dir_entry_is_safe_candidate(tmp_path: Path) -> None:
    write_file(tmp_path / "pkg" / "__pycache__" / "mod.pyc", b"abc")
    result = scan(tmp_path)
    dirs = {entry.rel: entry for entry in result.dirs}
    assert dirs["pkg/__pycache__"].level == pc_rules.LEVEL_SAFE
    assert dirs["pkg/__pycache__"].size == 3  # 目录条目回填递归总量


def test_protected_paths(tmp_path: Path) -> None:
    write_file(tmp_path / ".env", b"SECRET=1")
    write_file(tmp_path / "backend" / "requirements.txt", b"fastapi\n")
    write_file(tmp_path / "deploy" / "docker-compose.yml", b"services: {}\n")
    write_file(tmp_path / "backend" / "alembic" / "versions" / "001_init.py", b"pass\n")
    write_file(tmp_path / ".git" / "HEAD", b"ref: refs/heads/master\n")
    write_file(tmp_path / "data.sqlite3", b"SQLite format 3\x00")

    result = scan(tmp_path)
    for entry in result.files:
        assert entry.level == pc_rules.LEVEL_PROTECTED, entry.rel


def test_tracked_source_is_protected(tmp_path: Path) -> None:
    write_file(tmp_path / "backend" / "service.py", b"pass\n")
    result = scan(tmp_path, tracked_paths={"backend/service.py"})
    entry = next(e for e in result.files if e.rel == "backend/service.py")
    assert entry.level == pc_rules.LEVEL_PROTECTED
    assert entry.reason == "Git 跟踪文件"


def test_pytest_basetemp_is_test_residue(tmp_path: Path) -> None:
    write_file(tmp_path / "backend" / ".basetemp-final" / "test_x0" / "tmp.db", b"x" * 10)
    write_file(tmp_path / "backend" / ".bt-g37" / "test_y0" / "out.txt", b"y" * 10)
    result = scan(tmp_path)
    by_rel = {entry.rel: entry for entry in result.files}

    assert by_rel["backend/.basetemp-final/test_x0/tmp.db"].level == pc_rules.LEVEL_REVIEW
    assert by_rel["backend/.bt-g37/test_y0/out.txt"].level == pc_rules.LEVEL_REVIEW


def test_gate_evidence_is_protected(tmp_path: Path) -> None:
    write_file(tmp_path / "gate-evidence" / "r1" / "pytest.log", b"evidence")
    result = scan(tmp_path)
    entry = next(e for e in result.files if e.rel == "gate-evidence/r1/pytest.log")
    assert entry.level == pc_rules.LEVEL_PROTECTED


def test_unknown_file_falls_back_to_hold(tmp_path: Path) -> None:
    write_file(tmp_path / "mystery.bin", b"\x00\x01")
    result = scan(tmp_path)
    entry = next(e for e in result.files if e.rel == "mystery.bin")
    assert entry.level == pc_rules.LEVEL_HOLD


# --------------------------------------------------------------------------
# 3. 大文件 / 重复文件
# --------------------------------------------------------------------------


def test_large_file_detection(tmp_path: Path) -> None:
    big = tmp_path / "big.tar"
    big.parent.mkdir(parents=True, exist_ok=True)
    with open(big, "wb") as handle:
        handle.truncate(101 * MIB)
    write_file(tmp_path / "small.txt", b"small")

    result = scan(tmp_path)
    large = pc_scanner.large_files(result)
    assert [entry.rel for entry in large] == ["big.tar"]
    assert pc_scanner.level_counts_by_threshold(result)["gt_100mb"] == 1
    assert pc_scanner.level_counts_by_threshold(result)["gt_1gb"] == 0


def test_duplicate_detection_by_sha256(tmp_path: Path) -> None:
    payload = b"A" * (2 * MIB)
    write_file(tmp_path / "a" / "one.bin", payload)
    write_file(tmp_path / "b" / "two.bin", payload)
    write_file(tmp_path / "c" / "other.bin", b"B" * (2 * MIB))

    result = scan(tmp_path)
    groups, problems = pc_scanner.find_duplicates(result.files, min_bytes=1)

    assert problems == []
    assert len(groups) == 1
    group = groups[0]
    assert group["count"] == 2
    assert group["redundant_bytes"] == 2 * MIB
    assert group["sha256"] == hashlib.sha256(payload).hexdigest()
    assert {Path(p).name for p in group["paths"]} == {"one.bin", "two.bin"}


def test_duplicate_scan_ignores_files_below_threshold(tmp_path: Path) -> None:
    write_file(tmp_path / "x.txt", b"same")
    write_file(tmp_path / "y.txt", b"same")
    result = scan(tmp_path)
    groups, _ = pc_scanner.find_duplicates(result.files, min_bytes=MIB)
    assert groups == []


# --------------------------------------------------------------------------
# 4. 安全边界
# --------------------------------------------------------------------------


def test_path_boundary_rejects_outside_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    write_file(outside / "secret.txt", b"nope")

    assert pc_scanner.is_within(str(root / "sub"), str(root)) is True
    assert pc_scanner.is_within(str(outside / "secret.txt"), str(root)) is False
    assert pc_scanner.is_within(str(tmp_path), str(root)) is False


def test_symlink_is_not_followed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    write_file(outside / "secret.txt", b"do not read")
    write_file(root / "inside.txt", b"ok")

    link = root / "link_to_outside"
    if not make_dir_link(link, outside):
        pytest.skip("当前平台不支持创建目录链接，符号链接防护由 is_link 单测覆盖")

    result = scan(root)
    rels = {entry.rel for entry in result.files}
    assert rels == {"inside.txt"}
    assert [item["rel"] for item in result.skipped_links] == ["link_to_outside"]


def test_reparse_flag_detection() -> None:
    class FakeStat:
        st_file_attributes = pc_scanner.FILE_ATTRIBUTE_REPARSE_POINT

    class PlainStat:
        st_file_attributes = 0

    assert pc_scanner.has_reparse_flag(FakeStat()) is True
    assert pc_scanner.has_reparse_flag(PlainStat()) is False


def test_permission_error_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    blocked = root / "blocked"
    root.mkdir()
    write_file(root / "ok.txt", b"ok")
    blocked.mkdir()
    write_file(blocked / "hidden.txt", b"hidden")

    real_scandir = os.scandir

    def fake_scandir(path):
        if os.path.abspath(str(path)) == os.path.abspath(str(blocked)):
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(pc_scanner.os, "scandir", fake_scandir)
    result = scan(root)

    assert any("权限拒绝" in item["error"] for item in result.errors)
    # 异常被记录，但其它目录仍完整统计（不静默跳过）。
    assert {entry.rel for entry in result.files} == {"ok.txt"}


# --------------------------------------------------------------------------
# 5. 统计口径
# --------------------------------------------------------------------------


def test_accounting_does_not_double_count(tmp_path: Path) -> None:
    write_file(tmp_path / "pkg" / "__pycache__" / "a.pyc", b"1" * 4096)
    result = scan(tmp_path)
    accounting = pc_scanner.level_accounting(result)

    assert accounting[pc_rules.LEVEL_SAFE]["bytes"] == 4096
    assert accounting[pc_rules.LEVEL_SAFE]["entries"] == 2  # 目录 + 文件
    assert accounting[pc_rules.LEVEL_SAFE]["top_paths"] == 1


def test_dir_totals_exclude_duplicate_children(tmp_path: Path) -> None:
    write_file(tmp_path / "a" / "b" / "c.bin", b"x" * 100)
    write_file(tmp_path / "a" / "d.bin", b"y" * 50)
    result = scan(tmp_path)

    assert result.dir_total["a"] == 150
    assert result.dir_total["a/b"] == 100
    assert result.dir_own["a"] == 50
    assert result.dir_file_counts["a"] == 2


# --------------------------------------------------------------------------
# 6. 报告
# --------------------------------------------------------------------------


def _build_reports(tmp_path: Path) -> tuple[dict, Path]:
    build_basic_tree(tmp_path / "root")
    root = tmp_path / "root"
    result = scan(root)
    groups, problems = pc_scanner.find_duplicates(result.files, min_bytes=1)
    result.duplicate_groups = groups
    accounting = pc_scanner.level_accounting(result)
    summary = pc_report.build_summary(result, accounting, pc_scanner.category_accounting(result))
    out = tmp_path / "reports"
    pc_report.write_reports(summary, result, str(out))
    with open(out / "scan_summary.json", encoding="utf-8") as handle:
        return json.load(handle), out


def test_report_json_completeness(tmp_path: Path) -> None:
    data, out = _build_reports(tmp_path)

    for key in (
        "tool",
        "root",
        "scanned_at",
        "git",
        "totals",
        "levels",
        "categories",
        "estimated_reclaimable",
        "pending_manual_confirmation",
        "hold",
        "protected",
        "duplicates",
        "large_files",
        "top_dirs",
        "top_files",
        "errors",
        "actual_deleted_files",
        "actual_freed_bytes",
    ):
        assert key in data, key

    assert data["tool"] == "PROJECT_CLEANER_01"
    assert data["actual_deleted_files"] == 0
    assert data["actual_freed_bytes"] == 0
    assert set(data["levels"]) == set(pc_rules.LEVELS)
    assert data["totals"]["files"] == 9

    for name in (
        "scan_summary.md",
        "large_files.csv",
        "duplicate_candidates.csv",
        "protected_files.csv",
        "review_files.csv",
    ):
        assert (out / name).is_file(), name


def test_report_markdown_contains_required_sections(tmp_path: Path) -> None:
    _data, out = _build_reports(tmp_path)
    text = (out / "scan_summary.md").read_text(encoding="utf-8")
    for expected in ("PROJECT_CLEANER_01", "四级安全分类", "实际删除文件数 | 0", "清理建议", "重复文件"):
        assert expected in text


def test_report_estimates_are_non_overlapping(tmp_path: Path) -> None:
    data, _out = _build_reports(tmp_path)
    total = data["totals"]["bytes"]
    summed = sum(bucket["bytes"] for bucket in data["levels"].values())
    # 四级体积以文件为唯一计量单元，应严格等于实际占用（既不遗漏也不重复）。
    assert summed == total


def test_protected_csv_lists_paths(tmp_path: Path) -> None:
    _data, out = _build_reports(tmp_path)
    with open(out / "protected_files.csv", newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert any(row["rel"] == "docs" for row in rows)
    rels = [row["rel"] for row in rows if row["rel"]]
    # 折叠后的候选单元不允许重复，否则人工审核会重复计数。
    assert len(rels) == len(set(rels))


def test_scratch_db_in_test_context_is_not_protected(tmp_path: Path) -> None:
    write_file(tmp_path / ".tmp" / "pt-wb" / "test_x_0" / "mig.db", b"SQLite format 3\x00")
    write_file(tmp_path / "backend" / "bid_platform.db", b"SQLite format 3\x00")
    result = scan(tmp_path)
    by_rel = {entry.rel: entry for entry in result.files}

    assert by_rel[".tmp/pt-wb/test_x_0/mig.db"].level == pc_rules.LEVEL_HOLD
    assert by_rel["backend/bid_platform.db"].level == pc_rules.LEVEL_PROTECTED


# --------------------------------------------------------------------------
# 7. 只扫描，不改文件
# --------------------------------------------------------------------------


def test_scan_is_read_only(tmp_path: Path) -> None:
    root = tmp_path / "root"
    build_basic_tree(root)
    before = snapshot(root)
    out = tmp_path / "reports"

    exit_code = pc_scanner.main(["--root", str(root), "--report", "--out", str(out)])
    assert exit_code == 0
    assert snapshot(root) == before


def test_apply_is_refused_without_explicit_optin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    write_file(root / "junk.log", b"junk")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("path,sha256,size\n", encoding="utf-8")
    quarantine = tmp_path / "quarantine"

    monkeypatch.delenv("PROJECT_CLEANER_ALLOW_APPLY", raising=False)
    exit_code = pc_scanner.main(
        [
            "--root",
            str(root),
            "--apply",
            "--manifest",
            str(manifest),
            "--quarantine-dir",
            str(quarantine),
        ]
    )
    assert exit_code == 3
    assert (root / "junk.log").is_file()


def test_apply_rejects_quarantine_inside_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    write_file(root / "junk.log", b"junk")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("path,sha256,size\n", encoding="utf-8")

    monkeypatch.setenv("PROJECT_CLEANER_ALLOW_APPLY", "1")
    exit_code = pc_scanner.main(
        [
            "--root",
            str(root),
            "--apply",
            "--manifest",
            str(manifest),
            "--quarantine-dir",
            str(root / "quarantine"),
        ]
    )
    assert exit_code == 3


def test_lexical_rel_handles_device_like_names() -> None:
    # Windows 上名为 nul 的真实文件会被 os.path.relpath 解析成设备挂载而抛错。
    root = os.path.normpath("C:/proj")
    assert pc_scanner.lexical_rel(os.path.join(root, "nul"), root) == "nul"
    assert pc_scanner.lexical_rel("C:/other/x", root) is None


# --------------------------------------------------------------------------
# 8. PROJECT_CLEANER_03_FIX_01 —— 基线 JSON 序列化故障
# --------------------------------------------------------------------------


def test_json_safe_plain_set() -> None:
    assert pc_clean.json_safe({"b", "a", "c"}) == ["a", "b", "c"]
    assert pc_clean.json_safe(set()) == []


def test_json_safe_frozenset() -> None:
    assert pc_clean.json_safe(frozenset({"z", "y"})) == ["y", "z"]


def test_json_safe_nested_structures() -> None:
    payload = {
        "git": {"tracked_paths": {"pkg/b.py", "pkg/a.py"}, "count": 2},
        "items": [{"tags": {"x"}}, (1, {2, 1})],
        "mixed": ("a", frozenset({"c", "b"})),
    }
    safe = pc_clean.json_safe(payload)

    assert safe["git"]["tracked_paths"] == ["pkg/a.py", "pkg/b.py"]
    assert isinstance(safe["git"]["tracked_paths"], list)
    assert safe["items"][0]["tags"] == ["x"]
    assert safe["items"][1] == [1, [1, 2]]
    assert safe["mixed"] == ["a", ["b", "c"]]
    # 必须真的可序列化，而不是靠 default= 兜底
    json.dumps(safe)


def test_json_safe_is_order_stable() -> None:
    first = pc_clean.json_safe({"s": {"3", "1", "2", "10"}})
    second = pc_clean.json_safe({"s": set(reversed(["1", "2", "3", "10"]))})
    assert first == second
    assert json.dumps(first, ensure_ascii=False) == json.dumps(second, ensure_ascii=False)
    assert first["s"] == ["1", "10", "2", "3"]  # 字符串排序，非数值排序


def test_json_safe_passthrough_and_fallback() -> None:
    assert pc_clean.json_safe(None) is None
    assert pc_clean.json_safe(3) == 3
    assert pc_clean.json_safe(True) is True

    class Weird:
        def __str__(self) -> str:
            return "weird"

    assert pc_clean.json_safe(Weird()) == "weird"


def test_ensure_baseline_reuses_valid_file(tmp_path: Path) -> None:
    payload = {"git": {"head": "abc", "tracked_paths": ["a", "b"]}}
    target = tmp_path / "baseline.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    before = target.stat().st_mtime_ns

    loaded = pc_clean.ensure_baseline(str(tmp_path), {"git": {"head": "different"}})

    assert loaded == payload
    assert target.stat().st_mtime_ns == before  # 有效基线不得被重写


def test_ensure_baseline_recovers_corrupt_file(tmp_path: Path) -> None:
    target = tmp_path / "baseline.json"
    broken = '{\n  "taken_at": "x",\n  "git": {\n    "tracked_paths": '
    target.write_text(broken, encoding="utf-8")

    result = pc_clean.ensure_baseline(str(tmp_path), {"git": {"tracked_paths": {"b", "a"}}})

    assert result["git"]["tracked_paths"] == {"b", "a"}  # 内存版本原样返回
    # 新文件可解析，且 set 已转成有序 list
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["git"]["tracked_paths"] == ["a", "b"]
    # 故障副本必须保留原字节
    backups = sorted(tmp_path.glob("baseline.json.corrupt-*"))
    assert backups, "损坏基线未留副本"
    assert backups[-1].read_text(encoding="utf-8") == broken


def test_atomic_write_leaves_no_partial_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "baseline.json"
    target.write_text("OLD", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise TypeError("Object of type set is not JSON serializable")

    monkeypatch.setattr(pc_clean.json, "dump", boom)
    with pytest.raises(TypeError):
        pc_clean.atomic_write_json(str(target), {"a": 1})

    assert target.read_text(encoding="utf-8") == "OLD"       # 正式文件未被破坏
    assert not list(tmp_path.glob("*.tmp"))                  # 临时文件已清理


def test_progress_records_survive_baseline_write(tmp_path: Path) -> None:
    """既有追加式进度文件不得被基线写入影响。

    原实现读取仓库根 ``reports/project-cleaner/03/deleted_progress.jsonl``（本机清理产物，
    44MB、含本机绝对路径，不入库）。改为同构临时文件：生成 52 条历史记录作为“既有进度”，
    断言基线写入前后字节完全不变 —— 保留原安全契约，不依赖本机产物。
    """
    progress_dir = tmp_path / "reports" / "project-cleaner" / "03"
    progress_dir.mkdir(parents=True)
    progress = progress_dir / "deleted_progress.jsonl"
    rows = [
        {"path": f"D:////archive////deleted-{i}.bin", "rel": f"deleted-{i}.bin",
         "size": 1024 + i, "sha256": f"{i:064x}"}
        for i in range(52)
    ]
    progress.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )
    before = progress.read_bytes()
    lines = [line for line in before.decode("utf-8").splitlines() if line.strip()]
    assert len(lines) >= 52, f"既有进度记录不足 52 条，实际 {len(lines)}"

    pc_clean.ensure_baseline(str(tmp_path), {"git": {"tracked_paths": {"x"}}})

    after = progress.read_bytes()
    assert after == before, "写基线不得影响删除进度文件"
    for line in after.decode("utf-8").splitlines():
        row = json.loads(line)
        assert row["path"] and row["sha256"]
