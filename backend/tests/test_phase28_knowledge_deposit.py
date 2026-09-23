"""Phase 28 — Knowledge Deposit 门禁 / 溯源 / 去重 回归测试。

核心断言（对应 PHASE 28 FINAL CLOSURE 授权）：
- Knowledge Gate fail closed：未确认 External Result / 仅有 Review / 仅有
  Simulation / 被 reject / 跨租户 → 一律 DENY；确认 Human Final → PASS。
- 沉淀只允许来自【已确认终稿】，绝不来自 External Result 直采 / Review /
  Simulation / 旧 Review。
- 溯源链完整：tenant / solution / final_version / originating job /
  accepted human principal / 权威 digest / 完整链路。
- 去重/幂等：同一 (tenant, solution, accepted final version) 首存 CREATED、
  重放返回既有（idempotent）、同键 digest 冲突 DENY（防篡改）。
- AI / MCP / WorkBuddy 执行体不得绕过：缺 principal / 未绑定 / 缺
  knowledge.deposit 权限一律 DENY。
"""
from __future__ import annotations

import json
import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import job as job_service
import result_pipeline as rp
import flywheel as fw_service
from flywheel import KnowledgeGateError
from models import SolutionContent, KnowledgeDocument, ResultReview
from enterprise import CrossTenantError
from identity_bridge import IdentityNotBoundError
from rbac import PermissionDeniedError
from human_principal import (
    make_human_principal,
    grant_knowledge_deposit_permission,
)


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_solution(db, t, title="方案A"):
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, title)
    ch = solution_service.add_chapter(db, t.id, sol.id, "章")
    sec = solution_service.add_section(db, t.id, ch.id, "节")
    return tdr, sol, ch, sec


def _make_job_awaiting(db, t, sol, sec, content="AI 生成的方案内容"):
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"solution_id": sol.id})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": content})
    db.commit()
    return job


def _digest(result):
    return hashlib.sha256(json.dumps(result, ensure_ascii=False,
                          sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# =====================================================================
# 正向：已确认 Human Final → 沉淀 PASS + 溯源完整
# =====================================================================
class TestAcceptedFinalDeposit:

    def test_confirmed_final_deposit_pass_with_provenance(self, db):
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        rp.process_result(db, t.id, job.id)          # ReviewResult + Simulation

        uid, tu = make_human_principal(db, t, username="acceptor")
        grant_knowledge_deposit_permission(db, t.id, tu)

        rr = rp.human_review(db, t.id, job.id, "accept",
                             principal_user_id=uid)
        assert rr.decision == "accept"
        assert rr.final_version == 1

        out = fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                               principal_user_id=uid)
        assert out["created"] is True
        assert out["idempotent"] is False

        doc = db.query(KnowledgeDocument).filter_by(id=out["knowledge_document_id"]).first()
        assert doc is not None
        # 溯源完整性
        assert doc.tenant_id == t.id
        assert doc.solution_id == sol.id
        assert doc.final_version == 1
        assert doc.originating_job_id == job.id
        assert doc.accepted_by == tu.username
        assert doc.source_digest == _digest({"content": "AI 生成的方案内容"})
        assert doc.source == "accepted-final"
        prov = json.loads(doc.provenance)
        assert prov["chain"]
        assert prov["accepted_by_principal_user_id"] == uid

        # 沉淀内容来自终稿（human final），而非 External Result 直采
        fin = (db.query(SolutionContent)
               .filter(SolutionContent.section_id == sec.id,
                       SolutionContent.content_type == "final").first())
        assert doc.content_hash == hashlib.sha256(fin.content.encode()).hexdigest()

    def test_deposit_requires_actual_final_not_review_or_simulation(self, db):
        """仅有 Review / Simulation（无 Human Accept 终稿）→ DENY。"""
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        rp.process_result(db, t.id, job.id)   # ReviewResult + Simulation，但无 accept
        uid, tu = make_human_principal(db, t, username="noaccept")
        grant_knowledge_deposit_permission(db, t.id, tu)
        with pytest.raises(KnowledgeGateError):
            fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                             principal_user_id=uid)


# =====================================================================
# 负向：Knowledge Gate fail closed
# =====================================================================
class TestKnowledgeGateDeny:

    def test_external_result_without_human_accept_denied(self, db):
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)   # 仅 External Result，无 accept
        uid, tu = make_human_principal(db, t, username="x1")
        grant_knowledge_deposit_permission(db, t.id, tu)
        with pytest.raises(KnowledgeGateError):
            fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                             principal_user_id=uid)
        assert db.query(KnowledgeDocument).count() == 0

    def test_rejected_result_denied(self, db):
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        uid, tu = make_human_principal(db, t, username="x2")
        grant_knowledge_deposit_permission(db, t.id, tu)
        rp.human_review(db, t.id, job.id, "reject", principal_user_id=uid)
        with pytest.raises(KnowledgeGateError):
            fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                             principal_user_id=uid)
        assert db.query(KnowledgeDocument).count() == 0

    def test_cross_tenant_final_denied(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, sol_a, _, sec_a = _make_solution(db, ta)
        job_a = _make_job_awaiting(db, ta, sol_a, sec_a)
        rp.process_result(db, ta.id, job_a.id)
        uid_a, tu_a = make_human_principal(db, ta, username="accA")
        grant_knowledge_deposit_permission(db, ta.id, tu_a)
        rp.human_review(db, ta.id, job_a.id, "accept", principal_user_id=uid_a)
        # tb 主体尝试沉淀 ta 的终稿
        uid_b, _ = make_human_principal(db, tb, username="accB")
        grant_knowledge_deposit_permission(db, tb.id, _)
        with pytest.raises((CrossTenantError, KnowledgeGateError)):
            fw_service.deposit_accepted_final(db, tb.id, sol_a.id, 1,
                                             principal_user_id=uid_b)

    def test_insufficient_rbac_denied(self, db):
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        rp.process_result(db, t.id, job.id)
        # 只绑定但【不授予】knowledge.deposit
        uid, tu = make_human_principal(db, t, username="noright",
                                      bind=True, grant=False)
        with pytest.raises(PermissionDeniedError):
            fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                             principal_user_id=uid)

    def test_unauthenticated_denied(self, db):
        t = _make_tenant(db)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        rp.process_result(db, t.id, job.id)
        # 合法 accept 创建终稿（先有可沉淀对象）
        uid, tu = make_human_principal(db, t, username="acc")
        grant_knowledge_deposit_permission(db, t.id, tu)
        rp.human_review(db, t.id, job.id, "accept", principal_user_id=uid)
        # 无 principal 的 deposit → DENY（缺服务端身份，绝不沉淀）
        for bad in (None, 0, -1, "x", True):
            with pytest.raises((rp.HumanPrincipalRequiredError,
                               KnowledgeGateError)):
                fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                                 principal_user_id=bad)
        assert db.query(KnowledgeDocument).count() == 0


# =====================================================================
# 去重 / 幂等
# =====================================================================
class TestDuplicateProtection:

    def _accepted_state(self, db, code="t1"):
        t = _make_tenant(db, code)
        _, sol, _, sec = _make_solution(db, t)
        job = _make_job_awaiting(db, t, sol, sec)
        rp.process_result(db, t.id, job.id)
        uid, tu = make_human_principal(db, t, username=f"dep{code}")
        grant_knowledge_deposit_permission(db, t.id, tu)
        rp.human_review(db, t.id, job.id, "accept", principal_user_id=uid)
        return t, sol, uid

    def test_first_deposit_created_exactly_one(self, db):
        t, sol, uid = self._accepted_state(db)
        out = fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                               principal_user_id=uid)
        assert out["created"] is True
        assert db.query(KnowledgeDocument).filter_by(
            tenant_id=t.id, solution_id=sol.id, final_version=1).count() == 1

    def test_exact_replay_is_idempotent(self, db):
        t, sol, uid = self._accepted_state(db)
        fw_service.deposit_accepted_final(db, t.id, sol.id, 1, principal_user_id=uid)
        out2 = fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                                principal_user_id=uid)
        assert out2["created"] is False
        assert out2["idempotent"] is True
        assert db.query(KnowledgeDocument).filter_by(
            tenant_id=t.id, solution_id=sol.id, final_version=1).count() == 1

    def test_conflicting_replay_denied(self, db):
        t, sol, uid = self._accepted_state(db)
        out = fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                               principal_user_id=uid)
        doc = db.query(KnowledgeDocument).filter_by(id=out["knowledge_document_id"]).first()
        # 模拟同键但 digest 被篡改
        doc.source_digest = "tampered-digest"
        db.commit()
        with pytest.raises(KnowledgeGateError):
            fw_service.deposit_accepted_final(db, t.id, sol.id, 1,
                                             principal_user_id=uid)
        assert db.query(KnowledgeDocument).filter_by(
            tenant_id=t.id, solution_id=sol.id, final_version=1).count() == 1
