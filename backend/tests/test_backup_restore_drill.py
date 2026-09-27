from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SCRIPT = REPO_ROOT / "scripts" / "ops" / "backup_restore_drill.py"

# 让 functional 测试能直接 import drill 模块（scripts/ops 不在默认 sys.path）。
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# CLI subprocess safety timeout。
#
# Phase 37.2.2（Architecture Controller 裁决）：CLI_SUBPROCESS_COVERAGE = PRESERVE。
# subprocess 路径覆盖的是「pytest → subprocess → script entrypoint → 环境初始化 →
# run_drill()」整条 CLI 执行链路，进程内直接调 run_drill() 不能完全替代，
# 故本测试**必须**保留 subprocess 形态（FUNCTIONAL_DRILL_TEST 只能作为补充，不得替代）。
#
# timeout 从 30 提到 90 的依据是**已完成的诊断证据**（不是「遇失败直接加超时」）：
#   - 脚本主体正常耗时约 4~8s（裸跑 5 次：4.07 / 4.01 / 5.59 / 4.07 + 一次尖峰）；
#   - Windows 安全软件对「Python 子进程冷启动 + site-packages 首次读取」的实时扫描
#     会产生约 23~27s 的间歇尖峰；
#   - 全量高负载（并发起 26+ 个 backend）时冷启动更慢，原 30s 余量不足导致间歇超时。
# 90s ≈ 27s 尖峰的 3.3 倍余量，且低于仓库既有同类 subprocess 测试
# （test_perf_baseline.py timeout=120）的上限；该 timeout 无业务 SLA 含义，
# 仅作 fail-safe。不为 Windows 做 skip / xfail / continue-on-error。
CLI_TIMEOUT_SECONDS = 90


def test_backup_restore_drill_real_sqlite(tmp_path):
    """CLI subprocess 路径（REQUIRED）：真实执行 scripts/ops/backup_restore_drill.py。

    覆盖链：pytest → subprocess → Python 解释器冷启动 → script entrypoint →
    环境初始化 → run_drill()。这是生产运维实际执行该脚本的方式，
    进程内调用 run_drill() 无法覆盖 interpreter/entrypoint/CLI 解析环节。
    """
    evidence = tmp_path / "restore-evidence.json"
    process = subprocess.run(
        [sys.executable, str(SCRIPT), "--evidence", str(evidence)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=CLI_TIMEOUT_SECONDS,
        check=False,
    )

    assert process.returncode == 0, process.stderr or process.stdout
    report = json.loads(process.stdout)
    assert report == json.loads(evidence.read_text(encoding="utf-8"))

    assert report["status"] == "PASS"
    assert report["scope"] == "isolated-non-production-sqlite"
    assert report["integrity_check"] == "ok"
    assert report["marker_verified"] is True
    assert report["source_snapshot_hash_match"] is True
    assert report["snapshot_restored_hash_match"] is True
    assert len(report["sha256"]) == 64


def test_backup_restore_drill_functional_inprocess(tmp_path):
    """Functional 补充（OPTIONAL）：在 pytest 进程内直接调 run_drill() 纯函数。

    目的：给 drill 业务逻辑一条**不受进程冷启动/杀软扫描影响**的确定性覆盖，
    便于在全量高负载下把「逻辑回归」与「Windows 冷启动环境抖动」区分开。
    它**不替代**上面的 CLI subprocess 测试（不覆盖 interpreter/entrypoint/CLI）。
    """
    import backup_restore_drill as drill

    report = drill.run_drill()

    evidence = tmp_path / "restore-evidence.json"
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    evidence.write_text(payload + "\n", encoding="utf-8")
    assert report == json.loads(evidence.read_text(encoding="utf-8"))

    assert report["status"] == "PASS"
    assert report["scope"] == "isolated-non-production-sqlite"
    assert report["integrity_check"] == "ok"
    assert report["marker_verified"] is True
    assert report["source_snapshot_hash_match"] is True
    assert report["snapshot_restored_hash_match"] is True
    assert len(report["sha256"]) == 64
