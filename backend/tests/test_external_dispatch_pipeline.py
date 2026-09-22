"""Phases 25-27 contract tests; no real external executor is used."""
from human_principal import make_human_principal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant, tender, solution, job, task_package, result_pipeline
from routers import external_dispatch as api

def _hp(db, t, username="rv1"):
    """测试装置：构造【已认证 + 已绑定 Identity Bridge + 已授权】的人类主体。

    返回 principal_user_id（已认证 User.id）。负向用例请直接调用
    make_human_principal(..., bind=False/grant=False) 自定义。
    """
    uid, _ = make_human_principal(db, t, username)
    return uid


@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng); session = sessionmaker(bind=eng)()
    yield session
    session.close(); eng.dispose()

def setup_chain(db):
    ten = tenant.create_tenant(db, "ext", "External")
    bid = tender.create_tender(db, ten.id, "External tender")
    sol = solution.create_solution(db, ten.id, bid.id, "External solution")
    chapter = solution.add_chapter(db, ten.id, sol.id, "Chapter")
    solution.add_section(db, ten.id, chapter.id, "Section")
    work = job.create_job(db, ten.id, "external_task", input_data={"solution_id": sol.id})
    pkg = task_package.create_task_package(db, ten.id, task_id="task_external", input_data={"job_id": work.id, "solution_id": sol.id})
    created = api.create_dispatch({"tenant_id": ten.id, "task_id": pkg.task_id, "requested_by": "human"}, db)
    attempt = api.claim(created["dispatch"]["id"], {"tenant_id": ten.id, "executor": "contract-runner"}, db)
    return ten, bid, sol, work, attempt

def test_external_submission_review_accept_and_deposit(db):
    ten, bid, sol, work, attempt = setup_chain(db)
    submitted = api.submit(attempt["id"], {"tenant_id": ten.id, "executor": "contract-runner", "result": {"content": "external recommendation"}}, db)
    assert submitted["external_result_is_final"] is False
    assert job.get_job(db, work.id).status == "awaiting_review"
    processed = api.process_submitted(attempt["id"], {"tenant_id": ten.id}, db)
    assert processed["review_id"] and processed["simulation_id"]
    assert processed["human_accept_required"] is True and processed["final_created"] is False
    with pytest.raises(Exception):
        api.deposit_accepted(attempt["id"], {"tenant_id": ten.id}, db)
    accepted = result_pipeline.human_review(db, ten.id, work.id, "accept", reviewed_by="human", principal_user_id=_hp(db, ten))
    assert accepted.final_version
    deposited = api.deposit_accepted(attempt["id"], {"tenant_id": ten.id, "review_id": processed["review_id"], "simulation_id": processed["simulation_id"]}, db)
    assert deposited["deposited"] is True
    assert api.deposit_accepted(attempt["id"], {"tenant_id": ten.id}, db)["idempotent"] is True

def test_submission_idempotency_and_conflict(db):
    ten, _, _, _, attempt = setup_chain(db)
    payload = {"tenant_id": ten.id, "executor": "contract-runner", "result": {"content": "same"}}
    first = api.submit(attempt["id"], payload, db); second = api.submit(attempt["id"], payload, db)
    assert first["submission_digest"] == second["submission_digest"]
    with pytest.raises(Exception):
        api.submit(attempt["id"], {**payload, "result": {"content": "different"}}, db)

def test_submitted_external_result_cannot_be_accepted_before_assessment(db):
    ten, _, _, work, attempt = setup_chain(db)
    api.submit(attempt["id"], {"tenant_id": ten.id, "executor": "contract-runner",
                                "result": {"content": "unassessed recommendation"}}, db)
    uid = _hp(db, ten)
    with pytest.raises(result_pipeline.ResultNotReadyError, match="缺少对应评审"):
        result_pipeline.human_review(db, ten.id, work.id, "accept", principal_user_id=uid)
    assert job.get_job(db, work.id).status == "awaiting_review"
    processed = api.process_submitted(attempt["id"], {"tenant_id": ten.id}, db)
    assert processed["review_id"] and processed["simulation_id"]
