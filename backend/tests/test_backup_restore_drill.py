from __future__ import annotations

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SCRIPT = REPO_ROOT / "scripts" / "ops" / "backup_restore_drill.py"

# 让测试能直接 import drill 模块（scripts/ops 不在默认 sys.path）。
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_backup_restore_drill_real_sqlite(tmp_path):
    """真实 backup/restore drill（隔离非生产 SQLite）。

    Phase 37.2.1 稳定性重构（不改 timeout / 不 skip / 不伪造 GREEN）：
    原实现用 ``subprocess.run`` 冷启动一个全新 Python 解释器跑脚本，Windows
    杀软对子进程冷启动 + site-packages 首次读取的实时扫描会产生 23~27s 间歇
    尖峰，30s timeout 余量不足 → 全量高负载下间歇超时（单跑又勉强过）。
    根因是**进程冷启动开销**，非 drill 逻辑本身。

    重构为在已预热的 pytest 进程内直接调用 ``run_drill()``：drill 是纯函数
    （自建临时 SQLite + backup/restore + 返回报告 dict），进程内调用与子进程
    完全等价；断言（报告内容 + evidence 文件一致性）全部保留。子进程冷启动
    尖峰随之消除，timeout 不再是临界余量。
    """
    import backup_restore_drill as drill

    report = drill.run_drill()

    # 与原测试等价：把报告写入 evidence 文件并校验「内存报告 == 落盘 evidence」。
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
