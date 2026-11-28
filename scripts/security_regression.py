#!/usr/bin/env python3
"""BP-SEC-POLICY-18 — 统一安全回归入口（租户隔离 + 历史修复）。

按套件分组运行 pytest，输出机器可读 JSON；任一失败 → exit 1。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"

SUITES = {
    "tenant_isolation": [
        "tests/test_policy_12_read_idor.py",
        "tests/test_f2_11_workspace_authorization.py",
        "tests/test_f2_12_workspace_result_authorization.py",
        "tests/test_f2_05_cross_tenant_write_authorization.py",
        "tests/test_f2_06_tender_section_authorization.py",
        "tests/test_f2_07_tender_document_authorization.py",
        "tests/test_f2_08_opening_record_delete_authorization.py",
        "tests/test_security_tenant_isolation_regression.py",
        "tests/test_security_tenant_write_regression.py",
    ],
    "rbac_authorization": [
        "tests/test_policy_02_write_authorization.py",
        "tests/test_policy_08_ai_generation_authorization.py",
        "tests/test_policy_09_capability_strategy_authorization.py",
        "tests/test_security_authorize_regression.py",
        "tests/test_security_review_permission_regression.py",
        "tests/test_security_batch_authorization_regression.py",
    ],
    "mcp_executor": [
        "tests/test_external_dispatch_identity_boundary.py",
        "tests/test_policy_08_ai_generation_authorization.py",
    ],
    "scanner_rules": [
        "tests/test_security_scan_rules.py",
    ],
    # BP-SEC-CI-06：AI Review 列表接口回归（FIX-11）。
    # 独立成组，不改动既有分组，不引入 continue-on-error。
    "ai_review_persistence": [
        "tests/test_fix11_ai_reviews_endpoint.py",
    ],
    # BP-PRODUCT-RECOVERY-CI-07：C-5.8 三条核心性质进 CI。
    # 身份不可伪造 / 审批与事件持久化（含跨租户零副作用）
    "c58_identity_persistence": [
        "tests/test_c58b_identity_persistence.py",
    ],
    # 事务原子性：审计/flush/commit 失败必须整体回滚
    "c58_atomicity": [
        "tests/test_approval_audit_atomicity_contract.py",
    ],
    # 批量审批：user= 契约、partial 语义、RBAC/租户边界
    "c58_batch_review": [
        "tests/test_human_gate_batch_contract.py",
    ],
    # COMMIT-04C：Token 元数据持久化 + Service 执行元数据契约
    "c58_ai_metadata": [
        "tests/test_04c_token_metadata_persistence.py",
        "tests/test_04c_service_execution_metadata.py",
    ],
    # ALEMBIC-04：迁移链与升级/降级对称性（此前从未进入 CI）
    "alembic_migrations": [
        "tests/test_alembic_migration.py",
    ],
    # HISTORICAL-07：审批身份与 service 层信任边界（原未跟踪历史测试）
    "c58_service_identity": [
        "tests/test_ai_reviewer_identity_contract.py",
        "tests/test_review_service_security_contract.py",
    ],
    # APPLY-01A：AI 最终产出的服务端持久化（content_json 与 hash 同源）
    "apply_01a_content_persistence": [
        "tests/test_apply_01a_content_persistence.py",
    ],
    # APPLY-01C：strategy_suggest 业务 Handler（目标绑定 / 版本 / 事务）
    "apply_01c_strategy_handler": [
        "tests/test_apply_01c_strategy_handler.py",
    ],
    # DASHBOARD-PRINCIPAL-01：legacy 用户的 principal 引导绑定
    "dashboard_principal_binding": [
        "tests/test_dashboard_principal_01_binding.py",
    ],
    # MAPPING-02：Dashboard 仅返回经显式桥关联的评分项
    "dashboard_mapping": [
        "tests/test_dashboard_mapping_02.py",
    ],
    # MAPPING-03：项目映射管理 API（候选/建链/冲突/软失效）
    "project_mapping_api": [
        "tests/test_project_mapping_03.py",
    ],
    # BID-INTEL-01：招标文件结构化提取与人工确认
    "bid_intel": [
        "tests/test_bid_intel_01.py",
    ],
    # TP-01：技术方案章节正文写入与版本控制
    "proposal_module_apply": [
        "tests/test_proposal_01_module_apply.py",
    ],
    # BC-01：澄清问询函识别、编辑、确认、导出
    "clarification": [
        "tests/test_clarification_01.py",
    ],
    # BS-01：产品寻源（供应商、关联、偏差）
    "sourcing": [
        "tests/test_sourcing_01.py",
    ],
    # BS-02：寻源产品 → SelectionCandidate 桥接
    "sourcing_bridge": [
        "tests/test_sourcing_02_bridge.py",
    ],
    # BS-04：项目双平面映射解析
    "sourcing_project_bridge": [
        "tests/test_sourcing_04_project_bridge.py",
    ],
    # PR-01/02/03：供应商报价、选定、锁定
    "pricing_supplier": [
        "tests/test_pricing_01_supplier_quote.py",
    ],
    # DL-01：成果交付包冻结与导出
    "delivery": [
        "tests/test_delivery_01.py",
    ],
    # ACCEPTANCE-03：租户上下文 / 分值换算 / 身份初始化
    "productization": [
        "tests/test_productization_03.py",
        "tests/test_score_points_total.py",
    ],
}


def run(groups: list[str], basetemp: str, junit_dir: Path) -> dict:
    out = {}
    for g in groups:
        files = [str(BACKEND / f) for f in SUITES[g]]
        junit = junit_dir / f"junit-{g}.xml"
        junit.unlink(missing_ok=True)   # 防止读到上一轮残留的 junit
        cmd = [sys.executable, "-m", "pytest", *files, "-p", "no:cacheprovider",
               f"--basetemp={Path(basetemp) / g}", f"--junitxml={junit}", "-q"]
        proc = subprocess.run(cmd, cwd=str(BACKEND), capture_output=True, text=True)
        stats = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                 "exit_code": proc.returncode}
        if junit.exists():
            a = ET.parse(junit).getroot().find("testsuite").attrib
            t = int(a["tests"]); f_ = int(a["failures"]); e = int(a["errors"])
            stats.update({"tests": t, "passed": t - f_ - e, "failed": f_, "errors": e,
                          "skipped": int(a["skipped"])})
        # 没产出 junit（pytest 根本没跑起来）或一个用例都没收集到，
        # 必须算失败 —— 否则并行/环境冲突会伪造出一个 total=0 的 PASS。
        if not junit.exists() or stats["tests"] == 0:
            stats["failed"] += 1
            stats["missing_junit"] = not junit.exists()
        stats["junit"] = str(junit)
        out[g] = stats
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default=",".join(SUITES))
    ap.add_argument("--basetemp", default=".tmp/security-regression")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    groups = [g.strip() for g in args.groups.split(",") if g.strip()]
    # 必须绝对化：子进程 cwd=BACKEND，相对路径会写到别处，导致 junit 找不到
    junit_dir = (Path(args.basetemp) / "junit").resolve()
    basetemp = str(Path(args.basetemp).resolve())
    junit_dir.mkdir(parents=True, exist_ok=True)
    res = run(groups, basetemp, junit_dir)
    total_failed = sum(v["failed"] + v["errors"] for v in res.values())
    payload = {"suites": res, "total_tests": sum(v["tests"] for v in res.values()),
               "total_failed": total_failed,
               "verdict": "PASS" if total_failed == 0 else "FAIL"}
    if args.json:
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for g, v in res.items():
        print(f"[{g}] tests={v['tests']} passed={v['passed']} failed={v['failed']} errors={v['errors']}")
    print(f"[security-regression] {payload['verdict']} total={payload['total_tests']} failed={total_failed}")
    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
