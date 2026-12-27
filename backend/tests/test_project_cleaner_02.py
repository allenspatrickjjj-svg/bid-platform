"""PROJECT_CLEANER_02（全盘归因与复核）专项测试。

全部使用 ``tmp_path`` 沙箱 + 桩数据，不访问真实 Docker / WSL / 家目录缓存，
确保 CI（Linux）可稳定运行。重点验证：

* 目录体积统计（跳过链接、硬链接不重复计数、超时标记）
* 容器 bind 挂载命中判定
* 共享读探测不写文件
* .tmp 专项明细
* 5 份产物的结构与只读性（扫描前后文件快照一致）
"""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path

import pytest

CLEANER_DIR = Path(__file__).resolve().parents[2] / "scripts" / "project-cleaner"
if str(CLEANER_DIR) not in sys.path:
    sys.path.insert(0, str(CLEANER_DIR))

import audit as pc_audit  # noqa: E402
import protected_rules as pc_rules  # noqa: E402
import scanner as pc_scanner  # noqa: E402

MIB = 1024 * 1024


def write_file(path: Path, content: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    state = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = os.path.join(dirpath, name)
            st = os.stat(full)
            state[os.path.relpath(full, root)] = (st.st_size, int(st.st_mtime_ns))
    return state


# --------------------------------------------------------------------------
# 基础度量
# --------------------------------------------------------------------------


def test_parse_size_units() -> None:
    assert pc_audit._parse_size("16.59GB") == int(16.59 * 1024 ** 3)
    assert pc_audit._parse_size("718.4MB") == int(718.4 * 1024 ** 2)
    assert pc_audit._parse_size("0B") == 0
    assert pc_audit._parse_size("n/a") == 0


def _make_dir_link(link: Path, target: Path) -> bool:
    """创建目录链接：优先 symlink，Windows 下退回 junction（无需管理员）。"""

    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        import subprocess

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


def test_dir_size_skips_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    write_file(root / "a.bin", b"a" * 100)
    write_file(outside / "big.bin", b"b" * 5000)

    link = root / "link"
    assert _make_dir_link(link, outside), "无法创建目录链接，测试环境异常"

    size, files, complete = pc_audit.dir_size(str(root), budget=10)
    assert (size, files, complete) == (100, 1, True)


def test_dir_size_counts_hardlink_once(tmp_path: Path) -> None:
    root = tmp_path / "root"
    first = write_file(root / "one.bin", b"z" * 1000)
    second = root / "two.bin"
    try:
        os.link(first, second)
    except (OSError, NotImplementedError):
        pytest.skip("当前文件系统不支持硬链接")

    size, files, _complete = pc_audit.dir_size(str(root), budget=10)
    assert size == 1000
    assert files == 1


def test_dir_size_respects_budget(tmp_path: Path) -> None:
    root = tmp_path / "root"
    for index in range(5):
        write_file(root / f"f{index}.bin", b"x" * 10)
    size, files, complete = pc_audit.dir_size(str(root), budget=0)
    assert complete is False
    assert size == 0 and files == 0


# --------------------------------------------------------------------------
# 引用检查
# --------------------------------------------------------------------------


def test_is_docker_bound_matches_bind_source(tmp_path: Path) -> None:
    mount = {"container": "/api", "type": "bind", "source": str(tmp_path / "app")}
    mounts = [mount]

    assert pc_audit.is_docker_bound(str(tmp_path / "app" / "main.py"), mounts) is mount
    assert pc_audit.is_docker_bound(str(tmp_path / "other.py"), mounts) is None


def test_is_docker_bound_ignores_volumes(tmp_path: Path) -> None:
    mounts = [{"container": "/pg", "type": "volume", "source": "/var/lib/docker/volumes/x/_data"}]
    assert pc_audit.is_docker_bound(str(tmp_path / "x"), mounts) is None


def test_probe_open_is_read_only(tmp_path: Path) -> None:
    target = write_file(tmp_path / "a.txt", b"hello")
    before = (target.stat().st_size, target.stat().st_mtime_ns)
    assert pc_audit.probe_open(str(target)) == "ok"
    after = (target.stat().st_size, target.stat().st_mtime_ns)
    assert before == after


def test_reference_hits_finds_script_usage(tmp_path: Path) -> None:
    docs = [(str(tmp_path / "build.sh"), "rm -rf backend/.tmp_c57_full && make")]
    hits = pc_audit.reference_hits(docs, ["backend", ".tmp_c57_full"])
    assert hits["backend"] == [str(tmp_path / "build.sh")]
    assert hits[".tmp_c57_full"] == [str(tmp_path / "build.sh")]


# --------------------------------------------------------------------------
# .tmp 专项
# --------------------------------------------------------------------------


def test_inspect_tmp_lists_children(tmp_path: Path) -> None:
    write_file(tmp_path / ".tmp" / "pt-wb" / "a.db", b"a" * 200)
    write_file(tmp_path / ".tmp" / "pt-ip3" / "b.db", b"b" * 100)
    write_file(tmp_path / "bid-platform" / ".tmp" / "c518" / "log.txt", b"c" * 50)

    result = pc_scanner.walk_tree(str(tmp_path), pc_audit.clf.Classifier(set()))
    findings = pc_audit.inspect_tmp(str(tmp_path), result)
    by_rel = {item["rel"]: item for item in findings}

    assert set(by_rel) == {".tmp", "bid-platform/.tmp"}
    assert by_rel[".tmp"]["bytes"] == 300
    assert [c["name"] for c in by_rel[".tmp"]["children"]] == ["pt-wb", "pt-ip3"]
    assert by_rel["bid-platform/.tmp"]["bytes"] == 50


# --------------------------------------------------------------------------
# 端到端：5 份产物
# --------------------------------------------------------------------------


@pytest.fixture()
def audit_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "proj"
    write_file(root / "backend" / "app.py", b"print('hi')\n")
    write_file(root / "backend" / "__pycache__" / "app.pyc", b"bytecode")
    write_file(root / "frontend" / "dist" / "index.js", b"bundle")
    write_file(root / ".tmp" / "pt-wb" / "scratch.db", b"db" * 100)
    write_file(root / "docs" / "招标文件.docx", b"PK\x03\x04")

    monkeypatch.setattr(pc_audit, "volume_facts", lambda paths: [
        {"volume": "D:", "total": 0, "used": 10 * MIB, "free": 0,
         "used_human": "10 MB", "free_human": "0 B", "total_human": "10 MB"}
    ])
    monkeypatch.setattr(pc_audit, "docker_facts", lambda: {
        "system_df": [{"type": "Images", "total": "1", "active": "1", "size": "1GB", "reclaimable": "0B"}],
        "bind_mounts": [{"container": "/api", "type": "bind", "source": str(root / "backend")}],
        "volume_count": 1,
        "volume_names": ["pgdata"],
        "container_count": 1,
        "image_count": 1,
    })
    monkeypatch.setattr(pc_audit, "wsl_facts", lambda: [])
    monkeypatch.setattr(pc_audit, "cache_facts", lambda home: [])
    monkeypatch.setattr(pc_audit, "workspace_facts", lambda root_arg, budget: [])
    return root


def test_audit_produces_all_five_artifacts(audit_sandbox: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    exit_code = pc_audit.main(["--root", str(audit_sandbox), "--out", str(out)])
    assert exit_code == 0

    for name in (
        "disk_usage_report.md",
        "cleanup_candidates.csv",
        "cleanup_protected.csv",
        "cleanup_plan.json",
        "cleanup_risk_report.md",
    ):
        assert (out / name).is_file(), name

    plan = json.loads((out / "cleanup_plan.json").read_text(encoding="utf-8"))
    assert plan["tool"] == "PROJECT_CLEANER_02"
    assert plan["mode"] == "AUDIT_ONLY"
    assert plan["no_delete_assertion"]["deleted_files"] == 0
    assert plan["no_delete_assertion"]["docker_prune_executed"] is False
    assert plan["no_delete_assertion"]["git_write_executed"] is False
    assert [p["level"] for p in plan["phases"]] == [
        pc_rules.LEVEL_SAFE, pc_rules.LEVEL_REVIEW, pc_rules.LEVEL_HOLD
    ]
    assert plan["reference_checks"]["docker_bound_files"] >= 1


def test_candidates_csv_has_traceable_columns(audit_sandbox: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert pc_audit.main(["--root", str(audit_sandbox), "--out", str(out)]) == 0

    with open(out / "cleanup_candidates.csv", newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    required = {"level", "path", "size_bytes", "mtime", "sha256", "reason", "recommended_action"}
    assert required.issubset(rows[0].keys())

    for row in rows:
        assert row["level"] in {pc_rules.LEVEL_SAFE, pc_rules.LEVEL_REVIEW, pc_rules.LEVEL_HOLD}
        assert row["sha256"] and not row["sha256"].startswith("ERROR")
        assert row["mtime"]
        assert row["reason"]

    with open(out / "cleanup_protected.csv", newline="", encoding="utf-8-sig") as handle:
        protected = list(csv.DictReader(handle))
    assert any("招标文件.docx" in row["rel"] or row["rel"] == "docs" for row in protected)


def test_audit_is_read_only(audit_sandbox: Path, tmp_path: Path) -> None:
    before = snapshot(audit_sandbox)
    out = tmp_path / "out"
    assert pc_audit.main(["--root", str(audit_sandbox), "--out", str(out)]) == 0
    assert snapshot(audit_sandbox) == before


def test_disk_report_contains_attribution(audit_sandbox: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert pc_audit.main(["--root", str(audit_sandbox), "--out", str(out)]) == 0
    text = (out / "disk_usage_report.md").read_text(encoding="utf-8")
    for expected in ("PROJECT_CLEANER_02", "卷级用量", "Docker 明细", "两个 .tmp 目录专项", "空间归因结论"):
        assert expected in text
