"""Offline contracts for the reusable Provider recovery acceptance runner.

No real Provider is called: all subprocesses inherit a socket-denying guard and
use controlled in-memory Transports with a deliberately unknown Provider key.
"""
from __future__ import annotations

import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from helpers import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "verify" / "provider_recovery_acceptance.py"
SPEC = importlib.util.spec_from_file_location("provider_recovery_acceptance", SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def _claim_process(ledger, run_id, queue):
    try:
        runner.consume_authorization(
            Path(ledger), run_id=run_id, provider_id="controlled-provider",
            model_id="controlled-model", authorization_reference="controlled-grant",
            max_tokens=3000,
        )
    except runner.AcceptanceError as exc:
        queue.put(str(exc))
    else:
        queue.put("CONSUMED")


def _subprocess_environment():
    env = dict(os.environ)
    env["TEST_AI_API_KEY"] = "controlled-offline-not-a-secret"
    env["PYTHONPATH"] = os.pathsep.join([
        str(REPO_ROOT / "backend"), str(REPO_ROOT / "backend" / "tests"),
    ])
    return env


def _offline_command(work_root, run_id, failure=None):
    command = [
        sys.executable, str(SCRIPT), "--work-root", str(work_root),
        "--run-id", run_id,
    ]
    if failure:
        command.extend(["--offline-failure", failure])
    return command


def test_cross_process_authorization_has_exactly_one_winner(tmp_path):
    ledger = tmp_path / "ledger.sqlite3"
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    processes = [
        ctx.Process(target=_claim_process, args=(str(ledger), "c518-race-proof", queue))
        for _ in range(4)
    ]
    for process in processes:
        process.start()
    outcomes = [queue.get(timeout=20) for _ in processes]
    for process in processes:
        process.join(timeout=20)
        assert process.exitcode == 0
    assert outcomes.count("CONSUMED") == 1
    assert outcomes.count("AUTHORIZATION_ALREADY_CONSUMED") == 3
    assert sqlite3.connect(ledger).execute(
        "SELECT COUNT(*) FROM provider_call_ledger",
    ).fetchone()[0] == 1


@pytest.mark.parametrize("run_id", ["", "../escape", "UPPERCASE", "short"])
def test_invalid_or_empty_run_id_is_rejected_before_transport(tmp_path, run_id):
    with pytest.raises(runner.AcceptanceError, match="RUN_ID_INVALID"):
        runner.consume_authorization(
            tmp_path / "ledger.sqlite3", run_id=run_id, provider_id="p",
            model_id="m", authorization_reference="grant", max_tokens=3000,
        )
    assert not (tmp_path / "ledger.sqlite3").exists()


def test_missing_authorization_never_creates_a_ledger(tmp_path):
    with pytest.raises(runner.AcceptanceError, match="CONTROLLER_AUTHORIZATION_REQUIRED"):
        runner.consume_authorization(
            tmp_path / "ledger.sqlite3", run_id="c518-missing-grant",
            provider_id="p", model_id="m", authorization_reference=" ",
            max_tokens=3000,
        )
    assert not (tmp_path / "ledger.sqlite3").exists()


def test_single_attempt_guard_blocks_second_entry_before_delegate():
    class Delegate:
        def __init__(self):
            self.calls = 0

        def post(self, url, headers, json_payload, timeout_seconds):
            self.calls += 1
            raise AssertionError("controlled delegate boundary")

    delegate = Delegate()
    transport = runner.SingleAttemptTransport(delegate)
    with pytest.raises(AssertionError):
        transport.post("controlled", {}, {"max_tokens": 3000, "temperature": 0}, 1)
    with pytest.raises(runner.AcceptanceError, match="TRANSPORT_ATTEMPT_EXCEEDED"):
        transport.post("controlled", {}, {"max_tokens": 3000, "temperature": 0}, 1)
    assert delegate.calls == 1
    assert len(transport.calls) == 1


def test_offline_success_persists_review_and_same_file_cleanup(tmp_path):
    run_id = "c518-offline-success"
    completed = subprocess.run(
        _offline_command(tmp_path, run_id), capture_output=True, text=True,
        env=_subprocess_environment(), timeout=120,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["outcome"] == "PASS"
    assert report["transport_calls"] == 1
    assert report["real_provider_calls"] == 0
    assert report["review_lifecycle"] == "VERIFIED"
    assert report["diagnostics"]["input_tokens"] == 10
    workspace = tmp_path / run_id
    duplicate = subprocess.run(
        _offline_command(tmp_path, run_id), capture_output=True, text=True,
        env=_subprocess_environment(), timeout=30,
    )
    assert duplicate.returncode == 64, duplicate.stdout + duplicate.stderr
    assert json.loads(duplicate.stderr)["error"] == "RUN_ID_ALREADY_CLAIMED"
    preserved = json.loads((workspace / "result.json").read_text(encoding="utf-8"))
    assert preserved["transport_calls"] == 1

    verify = subprocess.run([
        sys.executable, str(SCRIPT), "--work-root", str(tmp_path),
        "--run-id", run_id, "--verify-only",
    ], capture_output=True, text=True, env=_subprocess_environment(), timeout=30)
    assert verify.returncode == 0, verify.stdout + verify.stderr
    residue = json.loads(verify.stdout)
    assert residue["same_database"] is True
    assert residue["clean"] is False
    assert residue["residue"]["ai_executions"] == 1
    assert residue["residue"]["ai_execution_reviews"] == 1

    cleanup = subprocess.run(
        _offline_command(tmp_path, run_id) + ["--cleanup"],
        capture_output=True, text=True, env=_subprocess_environment(), timeout=30,
    )
    assert cleanup.returncode == 0, cleanup.stdout + cleanup.stderr
    cleaned = json.loads(cleanup.stdout)
    assert cleaned["clean"] is True
    assert cleaned["temporary_files_removed"] is True
    assert not workspace.exists()

    replay = subprocess.run(
        _offline_command(tmp_path, run_id), capture_output=True, text=True,
        env=_subprocess_environment(), timeout=120,
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr
    assert json.loads(replay.stdout)["transport_calls"] == 1
    assert (workspace / "acceptance.sqlite3").is_file()


def test_offline_schema_failure_is_precise_and_has_no_review(tmp_path):
    run_id = "c518-offline-failure"
    completed = subprocess.run(
        _offline_command(tmp_path, run_id, failure="schema"),
        capture_output=True, text=True, env=_subprocess_environment(), timeout=90,
    )
    assert completed.returncode == 2, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["outcome"] == "FAIL"
    assert report["failure_stage"] == "RESPONSE_SCHEMA_VALIDATION"
    assert report["failure"]["error_code"] == "AI_EXECUTION_FAILED"
    assert report["transport_calls"] == 1
    assert report["real_provider_calls"] == 0
    assert report["review_lifecycle"] == "NOT_EXECUTED"
    assert report["diagnostics"]["finish_reason"] == "stop"
    assert "estimated_input_tokens" not in report["diagnostics"]


def test_offline_provider_failure_is_precise_and_has_no_retry(tmp_path):
    run_id = "c518-provider-failure"
    completed = subprocess.run(
        _offline_command(tmp_path, run_id, failure="provider"),
        capture_output=True, text=True, env=_subprocess_environment(), timeout=120,
    )
    assert completed.returncode == 2, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["outcome"] == "FAIL"
    assert report["failure_stage"] == "PROVIDER_EXECUTION"
    assert report["failure"]["cause_http_status"] == 503
    assert report["failure"]["cause_error_code"] == "AI_SERVICE_UNAVAILABLE"
    assert report["transport_calls"] == 1
    assert report["real_provider_calls"] == 0
    assert report["review_lifecycle"] == "NOT_EXECUTED"
    assert report["diagnostics"]["finish_reason"] is None
    connection = sqlite3.connect(tmp_path / run_id / "acceptance.sqlite3")
    try:
        assert connection.execute(
            "SELECT status, error_code FROM ai_executions WHERE request_id=?", (run_id,),
        ).fetchone() == ("FAILED", "AI_EXECUTION_FAILED")
        assert connection.execute(
            "SELECT COUNT(*) FROM ai_execution_reviews WHERE request_id=?", (run_id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM ai_execution_events WHERE execution_id=? "
            "AND event_type='EXECUTION_FAILED'", (run_id,),
        ).fetchone()[0] == 1
    finally:
        connection.close()


def test_duplicate_authorization_never_enters_transport(tmp_path):
    ledger = tmp_path / "ledger.sqlite3"
    arguments = dict(
        run_id="c518-duplicate-grant", provider_id="controlled-provider",
        model_id="controlled-model", authorization_reference="controlled-grant",
        max_tokens=3000,
    )
    runner.consume_authorization(ledger, **arguments)
    with pytest.raises(runner.AcceptanceError, match="AUTHORIZATION_ALREADY_CONSUMED"):
        runner.consume_authorization(ledger, **arguments)
    # The duplicate exception propagates before run_acceptance is called;
    # therefore no Transport exists and no Provider attempt can be made.
    assert sqlite3.connect(ledger).execute(
        "SELECT COUNT(*) FROM provider_call_ledger",
    ).fetchone()[0] == 1


def test_real_mode_missing_grant_fails_before_provider_preparation(tmp_path):
    completed = subprocess.run([
        sys.executable, str(SCRIPT), "--work-root", str(tmp_path),
        "--run-id", "c518-no-real-grant", "--execute-real-provider",
        "--expected-provider", "unconfigured-provider",
        "--expected-model", "unconfigured-model",
    ], capture_output=True, text=True, env=_subprocess_environment(), timeout=30)
    assert completed.returncode == 64
    assert json.loads(completed.stderr)["error"] == "CONTROLLER_AUTHORIZATION_REQUIRED"
    assert not (tmp_path / "c518-no-real-grant" / "authorization.sqlite3").exists()


def test_consumed_real_run_id_cannot_be_reused_offline_after_cleanup(tmp_path):
    run_id = "c518-consumed-no-replay"
    ledger = tmp_path / "authorization.sqlite3"
    runner.consume_authorization(
        ledger, run_id=run_id, provider_id="controlled-provider",
        model_id="controlled-model", authorization_reference="controlled-grant",
        max_tokens=3000,
    )
    runner.complete_authorization(ledger, run_id)
    workspace = tmp_path / run_id
    workspace.mkdir()
    (workspace / "result.json").write_text("controlled placeholder", encoding="utf-8")
    completed = subprocess.run(
        _offline_command(tmp_path, run_id), capture_output=True, text=True,
        env=_subprocess_environment(), timeout=30,
    )
    assert completed.returncode == 64, completed.stdout + completed.stderr
    assert json.loads(completed.stderr)["error"] in {
        "RUN_ID_ALREADY_CLAIMED", "AUTHORIZATION_ALREADY_CONSUMED",
    }
    assert (workspace / "result.json").read_text(encoding="utf-8") == "controlled placeholder"


def test_consumed_real_run_id_is_rejected_without_a_run_directory(tmp_path):
    run_id = "c518-ledger-no-directory"
    ledger = tmp_path / "authorization.sqlite3"
    runner.consume_authorization(
        ledger, run_id=run_id, provider_id="controlled-provider",
        model_id="controlled-model", authorization_reference="controlled-grant",
        max_tokens=3000,
    )
    runner.complete_authorization(ledger, run_id)
    completed = subprocess.run(
        _offline_command(tmp_path, run_id), capture_output=True, text=True,
        env=_subprocess_environment(), timeout=30,
    )
    assert completed.returncode == 64, completed.stdout + completed.stderr
    assert json.loads(completed.stderr)["error"] == "AUTHORIZATION_ALREADY_CONSUMED"
    assert (tmp_path / run_id / "acceptance.sqlite3").exists() is False
    assert (tmp_path / run_id / "result.json").exists() is False


def test_direct_real_service_without_consumed_grant_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_AI_API_KEY", "controlled-offline-not-a-secret")
    monkeypatch.setattr(
        runner, "_new_session",
        lambda path: (_ for _ in ()).throw(AssertionError("database preparation entered")),
    )
    monkeypatch.setattr(
        runner, "_seed_identities",
        lambda db, run_id: (_ for _ in ()).throw(AssertionError("fixture entered")),
    )
    from routers import ai as route
    monkeypatch.setattr(
        route, "get_service",
        lambda: (_ for _ in ()).throw(AssertionError("service preparation entered")),
    )
    with pytest.raises(
        runner.AcceptanceError, match="REAL_SERVICE_REQUIRES_CONSUMED_AUTHORIZATION",
    ):
        runner.run_acceptance(
            tmp_path, run_id="c518-direct-real-guard",
            provider_id="unconfigured-provider", model_id="unconfigured-model",
        )
    assert not (tmp_path / "acceptance.sqlite3").exists()
