"""Phase 36.9 source-authority + artifact security focused regression tests.

§8  Source authority:  CONFIRMED/PASS vs DRAFT/DENY across all resolvers.
§6  Artifact store:   cross-tenant read/bind deny, missing binary fail-closed,
                      tamper/digest mismatch, absolute-path traversal.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import bid_assembly_service as svc
import main as app_main
import rbac as rbac_service
import seed as seed_mod
from artifact_store import ArtifactStoreError, LocalArtifactStore
from auth import hash_password
from database import Base, get_db
from models import (
    AnalysisItem, CommercialTerm, LegacyUserMembership, Membership, Organization, Quote, QuoteVersion,
    Role, Solution, SolutionContent, SolutionSection, Tender, TenderAnalysis,
    TenderAnalysisVersion, TenantUser, User,
)

PERMS = ("bid_assembly.read", "bid_assembly.write", "bid_assembly.review", "bid_assembly.freeze")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); Session = sessionmaker(bind=engine); db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session); seed_mod.ensure_default_users(); rbac_service.ensure_system_rbac(db)
    monkeypatch.setattr("artifact_store.get_settings", lambda: type("S", (), {"bid_artifact_root": str(tmp_path / "artifacts")})())
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db, tmp_path
    app_main.app.dependency_overrides.pop(get_db, None); db.close(); engine.dispose()


def setup(env):
    client, db, tmp = env
    auth = client.post("/api/auth/login", json={"username": "admin", "password": "123456"}).json()
    from tenant import create_tenant
    tenant = create_tenant(db, "src-auth", "SrcAuth")
    principal = TenantUser(tenant_id=tenant.id, username="sa", name="SA", password_hash=hash_password("pw"), status="active")
    db.add(principal); db.commit(); db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id, tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code="sa-ops", name="SA ops", is_system=False); db.add(role); db.commit(); db.refresh(role)
    for code in PERMS: rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code="sa-org", name="SA org"); db.add(org); db.commit(); db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id, user_id=principal.id, role_code=role.code)); db.commit()
    tender = Tender(tenant_id=tenant.id, title="源权威项目", status="analyzing"); db.add(tender); db.commit(); db.refresh(tender)
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": str(tenant.id)}
    a = client.post("/api/bid-assemblies", json={"tenant_id": tenant.id, "tender_id": tender.id}, headers=headers).json()
    v = client.post(f"/api/bid-assemblies/{a['id']}/versions", json={"tenant_id": tenant.id}, headers=headers).json()
    v = client.post(f"/api/bid-assembly-versions/{v['id']}/manifest", json={"tenant_id": tenant.id, "item_key": "k", "title": "章节", "category": "TECHNICAL", "sequence_no": 1}, headers=headers).json()
    item = v["items"][0]
    return client, db, tenant, tender, item, headers


def bind(client, item, tenant, headers, source_type, source_id, **extra):
    return client.post(
        f"/api/bid-manifest-items/{item['id']}/sources",
        json={"tenant_id": tenant.id, "source_type": source_type, "source_id": source_id, **extra},
        headers=headers)


# ---------------------------------------------------------------- analysis
def test_confirmed_analysis_passes_draft_denied(env):
    client, db, tenant, tender, item, headers = setup(env)
    ta = TenderAnalysis(tenant_id=tenant.id, tender_id=tender.id); db.add(ta); db.commit(); db.refresh(ta)
    confirmed = TenderAnalysisVersion(tenant_id=tenant.id, tender_analysis_id=ta.id, version_no=1, status="CONFIRMED", created_by="seed")
    draft = TenderAnalysisVersion(tenant_id=tenant.id, tender_analysis_id=ta.id, version_no=2, status="DRAFT", created_by="seed")
    db.add_all([confirmed, draft]); db.commit(); db.refresh(confirmed); db.refresh(draft)
    db.add(AnalysisItem(tenant_id=tenant.id, analysis_version_id=confirmed.id, domain="TECHNICAL", requirement="r", status="CONFIRMED", extraction_source="HUMAN")); db.commit()
    assert bind(client, item, tenant, headers, "CONFIRMED_ANALYSIS", confirmed.id).status_code == 200
    r = bind(client, item, tenant, headers, "CONFIRMED_ANALYSIS", draft.id)
    assert r.status_code == 400, r.text  # DRAFT → DENY


# ---------------------------------------------------------------- solution
def test_human_final_solution_passes_ai_only_denied(env):
    client, db, tenant, tender, item, headers = setup(env)
    from models import SolutionChapter
    sol = Solution(tenant_id=tenant.id, tender_id=tender.id, name="方案", status="active"); db.add(sol); db.commit(); db.refresh(sol)
    chap = SolutionChapter(tenant_id=tenant.id, solution_id=sol.id, title="章节", order_index=1); db.add(chap); db.commit(); db.refresh(chap)
    sec = SolutionSection(tenant_id=tenant.id, chapter_id=chap.id, title="概述", order_index=1); db.add(sec); db.commit(); db.refresh(sec)
    human = SolutionContent(tenant_id=tenant.id, section_id=sec.id, content_type="final", source="human", content="人工最终稿")
    ai = SolutionContent(tenant_id=tenant.id, section_id=sec.id, content_type="ai_draft", source="ai", content="AI 草稿")
    db.add_all([human, ai]); db.commit(); db.refresh(human); db.refresh(ai)
    assert bind(client, item, tenant, headers, "HUMAN_FINAL_SOLUTION", human.id).status_code == 200
    r = bind(client, item, tenant, headers, "HUMAN_FINAL_SOLUTION", ai.id)
    assert r.status_code == 400, r.text  # AI-only → DENY


# ---------------------------------------------------------------- selection snapshot
def test_confirmed_selection_snapshot_passes_draft_selection_denied(env):
    client, db, tenant, tender, item, headers = setup(env)
    from models import ProductSelection, ProductSelectionVersion, SelectionCandidate, SelectedProductSnapshot
    sel = ProductSelection(tenant_id=tenant.id, tender_id=tender.id, name="选型", created_by="seed"); db.add(sel); db.commit(); db.refresh(sel)
    cv = ProductSelectionVersion(tenant_id=tenant.id, product_selection_id=sel.id, version_no=1, status="CONFIRMED", created_by="seed")
    dv = ProductSelectionVersion(tenant_id=tenant.id, product_selection_id=sel.id, version_no=2, status="DRAFT", created_by="seed")
    db.add_all([cv, dv]); db.commit(); db.refresh(cv); db.refresh(dv)
    cand = SelectionCandidate(tenant_id=tenant.id, selection_version_id=cv.id, canonical_product_id=1, product_name="P", created_by="seed", created_at="t"); db.add(cand); db.commit(); db.refresh(cand)
    snap = SelectedProductSnapshot(tenant_id=tenant.id, snapshot_no=1, selection_version_id=cv.id, candidate_id=cand.id, canonical_product_id=1, product_name="P", selected_by="seed", selected_at="t", snapshot_digest="d" * 64, created_at="t")
    db.add(snap); db.commit(); db.refresh(snap)
    assert bind(client, item, tenant, headers, "SELECTED_PRODUCT_SNAPSHOT", snap.id).status_code == 200
    # DRAFT selection version has no snapshot → try binding a snapshot tied to DRAFT (construct invalid)
    dv_snap = SelectedProductSnapshot(tenant_id=tenant.id, snapshot_no=2, selection_version_id=dv.id, candidate_id=cand.id, canonical_product_id=1, product_name="P2", selected_by="seed", selected_at="t", snapshot_digest="e" * 64, created_at="t")
    db.add(dv_snap); db.commit(); db.refresh(dv_snap)
    r = bind(client, item, tenant, headers, "SELECTED_PRODUCT_SNAPSHOT", dv_snap.id)
    assert r.status_code == 400, r.text  # snapshot of DRAFT selection → DENY


# ---------------------------------------------------------------- quote
def test_locked_quote_passes_draft_quote_denied(env):
    client, db, tenant, tender, item, headers = setup(env)
    q = Quote(tenant_id=tenant.id, tender_id=tender.id, created_by="seed"); db.add(q); db.commit(); db.refresh(q)
    locked = QuoteVersion(tenant_id=tenant.id, quote_id=q.id, version_no=1, status="LOCKED", calculation_result_json=json.dumps({"total": 1}), calculation_digest="x" * 64, created_by="seed")
    draft = QuoteVersion(tenant_id=tenant.id, quote_id=q.id, version_no=2, status="DRAFT", created_by="seed")
    db.add_all([locked, draft]); db.commit(); db.refresh(locked); db.refresh(draft)
    assert bind(client, item, tenant, headers, "LOCKED_QUOTE_VERSION", locked.id).status_code == 200
    r = bind(client, item, tenant, headers, "LOCKED_QUOTE_VERSION", draft.id)
    assert r.status_code == 400, r.text  # DRAFT → DENY


# ---------------------------------------------------------------- commercial terms
def test_commercial_terms_approved_passes(env):
    """§4 APPROVAL RULE: an APPROVED commercial term may bind into the assembly."""
    client, db, tenant, tender, item, headers = setup(env)
    approved = CommercialTerm(tenant_id=tenant.id, tender_id=tender.id, name="商务条款", status="APPROVED",
                              payment="预付30%", delivery="30天", warranty="3年", risk="低", note="标准",
                              created_by="seed", approved_by="approver", created_at="t", approved_at="t", digest="a" * 64)
    db.add(approved); db.commit(); db.refresh(approved)
    assert bind(client, item, tenant, headers, "COMMERCIAL_TERMS", approved.id).status_code == 200


def test_commercial_terms_non_approved_denied(env):
    """§4 APPROVAL RULE: a non-APPROVED (DRAFT/SUBMITTED) term must be denied."""
    client, db, tenant, tender, item, headers = setup(env)
    draft = CommercialTerm(tenant_id=tenant.id, tender_id=tender.id, name="草稿", status="DRAFT",
                           created_by="seed", digest="b" * 64)
    db.add(draft); db.commit(); db.refresh(draft)
    r = bind(client, item, tenant, headers, "COMMERCIAL_TERMS", draft.id)
    assert r.status_code == 400, r.text  # non-APPROVED → DENY


def test_commercial_terms_cross_tenant_denied(env):
    """Cross-tenant commercial read must fail closed (no existence leakage)."""
    client, db, tenant, tender, item, headers = setup(env)
    from tenant import create_tenant
    other = create_tenant(db, "t3", "T3")
    ct = CommercialTerm(tenant_id=other.id, tender_id=tender.id, name="跨租户", status="APPROVED",
                        created_by="seed", approved_by="x", approved_at="t", digest="c" * 64)
    db.add(ct); db.commit(); db.refresh(ct)
    r = bind(client, item, tenant, headers, "COMMERCIAL_TERMS", ct.id)
    assert r.status_code in (400, 403, 404), r.text  # cross-tenant → DENY


# ---------------------------------------------------------------- client digest
def test_client_supplied_digest_is_ignored_server_computes(env):
    client, db, tenant, tender, item, headers = setup(env)
    q = Quote(tenant_id=tenant.id, tender_id=tender.id, created_by="seed"); db.add(q); db.commit(); db.refresh(q)
    locked = QuoteVersion(tenant_id=tenant.id, quote_id=q.id, version_no=1, status="LOCKED", calculation_result_json=json.dumps({"total": 1}), calculation_digest="y" * 64, created_by="seed")
    db.add(locked); db.commit(); db.refresh(locked)
    r = bind(client, item, tenant, headers, "LOCKED_QUOTE_VERSION", locked.id, source_digest="client-forged-digest")
    assert r.status_code == 200
    assert r.json()["source_digest"] != "client-forged-digest"  # client digest not authoritative


# ---------------------------------------------------------------- cross-tenant source binding
def test_cross_tenant_source_binding_denied(env):
    client, db, tenant, tender, item, headers = setup(env)
    from tenant import create_tenant
    other = create_tenant(db, "t2", "T2")
    q2 = Quote(tenant_id=other.id, tender_id=tender.id, created_by="seed"); db.add(q2); db.commit(); db.refresh(q2)
    qv2 = QuoteVersion(tenant_id=other.id, quote_id=q2.id, version_no=1, status="LOCKED", calculation_result_json=json.dumps({}), calculation_digest="z" * 64, created_by="seed")
    db.add(qv2); db.commit(); db.refresh(qv2)
    r = bind(client, item, tenant, headers, "LOCKED_QUOTE_VERSION", qv2.id)
    assert r.status_code in (400, 403, 404), r.text  # cross-tenant source → DENY


# ---------------------------------------------------------------- artifact store (§6 C/D/E/F/I/J)
def test_absolute_path_traversal_denied(tmp_path):
    store = LocalArtifactStore(tmp_path)
    with pytest.raises(ArtifactStoreError): store.put_once(1, "/abs/escape", b"x")
    with pytest.raises(ArtifactStoreError): store.put_once(1, "a/../../up", b"x")
    with pytest.raises(ArtifactStoreError): store.put_once(1, "a//..", b"x")


def test_cross_tenant_artifact_read_denied(tmp_path):
    store = LocalArtifactStore(tmp_path)
    sha, _ = store.put_once(1, "t1/file.docx", b"t1-bytes")
    # tenant 2 cannot read tenant 1's key (no such key in tenant-2 namespace)
    with pytest.raises(ArtifactStoreError): store.read_verified(2, "t1/file.docx", sha)
    # tenant 2 cannot write into tenant 1 namespace via traversal
    with pytest.raises(ArtifactStoreError): store.put_once(2, "../tenant-1/t1/file.docx", b"y")


def test_tampered_binary_digest_mismatch_fail_closed(tmp_path):
    store = LocalArtifactStore(tmp_path)
    sha, _ = store.put_once(1, "a.docx", b"original")
    # tamper on disk
    (Path(tmp_path) / "tenant-1" / "a.docx").write_bytes(b"tampered")
    with pytest.raises(ArtifactStoreError): store.read_verified(1, "a.docx", sha)


def test_no_ephemeral_absolute_path_as_authority(tmp_path):
    # put_once returns a digest + size, never an absolute filesystem path as authority
    digest, size = store_result = LocalArtifactStore(tmp_path).put_once(1, "x.docx", b"data")
    assert isinstance(digest, str) and len(digest) == 64  # sha256 hex
    assert not Path(digest).is_absolute()
