"""Phase 36 assembly lifecycle, provenance, artifact and tenancy gates."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from docx import Document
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
from models import LegacyUserMembership, Membership, Organization, Role, ScoreCard, Tender, TenantUser, User

PERMS = ("bid_assembly.read", "bid_assembly.write", "bid_assembly.review", "bid_assembly.freeze")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine); Session = sessionmaker(bind=engine); db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session); seed_mod.ensure_default_users(); rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db, tmp_path
    app_main.app.dependency_overrides.pop(get_db, None); db.close(); engine.dispose()


def setup(env, perms=PERMS):
    client, db, tmp = env
    auth = client.post("/api/auth/login", json={"username": "admin", "password": "123456"}).json()
    from tenant import create_tenant
    tenant = create_tenant(db, "assembly", "Assembly")
    principal = TenantUser(tenant_id=tenant.id, username="assembler", name="Assembler", password_hash=hash_password("pw"), status="active")
    db.add(principal); db.commit(); db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id, tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code="assembly-ops", name="Assembly ops", is_system=False); db.add(role); db.commit(); db.refresh(role)
    for code in perms: rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code="assembly-org", name="Assembly org"); db.add(org); db.commit(); db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id, user_id=principal.id, role_code=role.code)); db.commit()
    tender = Tender(tenant_id=tenant.id, title="投标项目", status="analyzing"); db.add(tender); db.commit(); db.refresh(tender)
    score = ScoreCard(tenant_id=tenant.id, tender_id=tender.id, name="正式评分卡", status="active"); db.add(score); db.commit(); db.refresh(score)
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": str(tenant.id)}
    return client, db, tmp, tenant, tender, score, headers


def create_ready(client, tenant, tender, score, headers):
    a = client.post("/api/bid-assemblies", json={"tenant_id": tenant.id, "tender_id": tender.id}, headers=headers).json()
    v = client.post(f"/api/bid-assemblies/{a['id']}/versions", json={"tenant_id": tenant.id}, headers=headers).json()
    v = client.post(f"/api/bid-assembly-versions/{v['id']}/manifest", json={"tenant_id": tenant.id, "item_key": "score", "title": "评分响应", "category": "TECHNICAL", "sequence_no": 1}, headers=headers).json()
    item = v["items"][0]
    bound = client.post(f"/api/bid-manifest-items/{item['id']}/sources", json={"tenant_id": tenant.id, "source_type": "SCORECARD", "source_id": score.id, "source_digest": "client-forged"}, headers=headers)
    assert bound.status_code == 200, bound.text
    assert bound.json()["source_digest"] != "client-forged"
    return a, v


def test_full_freeze_download_and_revision_authority(env, monkeypatch):
    client, db, tmp, tenant, tender, score, headers = setup(env)
    monkeypatch.setattr("artifact_store.get_settings", lambda: type("S", (), {"bid_artifact_root": str(tmp / "artifacts")})())
    a, v = create_ready(client, tenant, tender, score, headers)
    assert client.post(f"/api/bid-assembly-versions/{v['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers).status_code == 200
    frozen = client.post(f"/api/bid-assembly-versions/{v['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers)
    assert frozen.status_code == 200, frozen.text
    body = frozen.json(); assert body["version"]["status"] == "FROZEN"
    download = client.get(f"/api/bid-artifacts/{body['artifact']['id']}/download?tenant_id={tenant.id}", headers=headers)
    assert download.status_code == 200
    assert hashlib.sha256(download.content).hexdigest() == body["artifact"]["sha256"]
    doc = Document(io.BytesIO(download.content)); assert "正式评分卡" in "\n".join(p.text for p in doc.paragraphs)
    rev = client.post(f"/api/bid-assembly-versions/{v['id']}/revision", json={"tenant_id": tenant.id}, headers=headers)
    assert rev.status_code == 200 and rev.json()["status"] == "DRAFT"
    current = client.get(f"/api/bid-assemblies/{a['id']}?tenant_id={tenant.id}", headers=headers).json()
    assert [x["status"] for x in current["versions"]] == ["FROZEN", "DRAFT"]


def test_blocker_denies_freeze_and_no_override(env, monkeypatch):
    client, db, tmp, tenant, tender, score, headers = setup(env)
    monkeypatch.setattr("artifact_store.get_settings", lambda: type("S", (), {"bid_artifact_root": str(tmp / "artifacts")})())
    a = client.post("/api/bid-assemblies", json={"tenant_id": tenant.id, "tender_id": tender.id}, headers=headers).json()
    v = client.post(f"/api/bid-assemblies/{a['id']}/versions", json={"tenant_id": tenant.id}, headers=headers).json()
    client.post(f"/api/bid-assembly-versions/{v['id']}/manifest", json={"tenant_id": tenant.id, "item_key": "required", "title": "必选章节", "category": "BUSINESS", "sequence_no": 1}, headers=headers)
    client.post(f"/api/bid-assembly-versions/{v['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    denied = client.post(f"/api/bid-assembly-versions/{v['id']}/freeze", json={"tenant_id": tenant.id, "override": True}, headers=headers)
    assert denied.status_code == 409
    assert not list((tmp / "artifacts").rglob("*.docx")) if (tmp / "artifacts").exists() else True


def test_wrong_tender_source_and_cross_tenant_denied(env):
    client, db, tmp, tenant, tender, score, headers = setup(env)
    a, v = create_ready(client, tenant, tender, score, headers)
    other_tender = Tender(tenant_id=tenant.id, title="另一个项目", status="analyzing")
    db.add(other_tender); db.commit(); db.refresh(other_tender)
    score.tender_id = other_tender.id; db.commit()
    item = v["items"][0]
    rejected = client.post(f"/api/bid-manifest-items/{item['id']}/sources", json={"tenant_id": tenant.id, "source_type": "SCORECARD", "source_id": score.id}, headers=headers)
    assert rejected.status_code == 400
    from tenant import create_tenant
    other = create_tenant(db, "other", "Other")
    assert client.get(f"/api/bid-assemblies/{a['id']}?tenant_id={other.id}", headers={**headers, "X-Tenant-ID": str(other.id)}).status_code in (403, 404)


def test_artifact_store_path_traversal_no_overwrite_and_digest(tmp_path):
    store = LocalArtifactStore(tmp_path)
    with pytest.raises(ArtifactStoreError): store.put_once(1, "../escape", b"x")
    sha, _ = store.put_once(1, "a/file.docx", b"safe")
    with pytest.raises(ArtifactStoreError): store.put_once(1, "a/file.docx", b"overwrite")
    assert store.read_verified(1, "a/file.docx", sha) == b"safe"
    with pytest.raises(ArtifactStoreError): store.read_verified(1, "a/file.docx", "0" * 64)


def test_missing_freeze_permission_denied(env):
    client, db, tmp, tenant, tender, score, headers = setup(env, perms=("bid_assembly.read", "bid_assembly.write", "bid_assembly.review"))
    _, v = create_ready(client, tenant, tender, score, headers)
    client.post(f"/api/bid-assembly-versions/{v['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    assert client.post(f"/api/bid-assembly-versions/{v['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers).status_code == 403


def test_v2_artifact_generation_failure_keeps_v1_frozen(env, monkeypatch):
    """§9: v1 FROZEN → v2 DRAFT; v2 freeze with artifact write failure → freeze not successful, v1 stays FROZEN."""
    client, db, tmp, tenant, tender, score, headers = setup(env)
    monkeypatch.setattr("artifact_store.get_settings", lambda: type("S", (), {"bid_artifact_root": str(tmp / "artifacts")})())
    a, v = create_ready(client, tenant, tender, score, headers)
    client.post(f"/api/bid-assembly-versions/{v['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    assert client.post(f"/api/bid-assembly-versions/{v['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers).status_code == 200
    rev = client.post(f"/api/bid-assembly-versions/{v['id']}/revision", json={"tenant_id": tenant.id}, headers=headers).json()
    assert rev["status"] == "DRAFT"
    # bind source on v2 (revision copies bindings); submit-review then freeze with a failing store
    client.post(f"/api/bid-assembly-versions/{rev['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    import artifact_store as astore
    monkeypatch.setattr(astore.LocalArtifactStore, "put_once", lambda self, t, k, d: (_ for _ in ()).throw(ArtifactStoreError("disk full")))
    failed = client.post(f"/api/bid-assembly-versions/{rev['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers)
    assert failed.status_code in (400, 409, 500), failed.text  # freeze NOT reported successful
    # v1 remains FROZEN (no authority gap)
    cur = client.get(f"/api/bid-assemblies/{a['id']}?tenant_id={tenant.id}", headers=headers).json()
    statuses = {x["version_no"]: x["status"] for x in cur["versions"]}
    assert statuses[1] == "FROZEN"
    assert statuses[2] != "FROZEN"


def test_v2_successful_freeze_supersedes_v1(env, monkeypatch):
    """§9: v2 successful freeze → v1 SUPERSEDED, v2 FROZEN (authoritative = current FROZEN)."""
    client, db, tmp, tenant, tender, score, headers = setup(env)
    monkeypatch.setattr("artifact_store.get_settings", lambda: type("S", (), {"bid_artifact_root": str(tmp / "artifacts")})())
    a, v = create_ready(client, tenant, tender, score, headers)
    client.post(f"/api/bid-assembly-versions/{v['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    assert client.post(f"/api/bid-assembly-versions/{v['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers).status_code == 200
    rev = client.post(f"/api/bid-assembly-versions/{v['id']}/revision", json={"tenant_id": tenant.id}, headers=headers).json()
    client.post(f"/api/bid-assembly-versions/{rev['id']}/submit-review", json={"tenant_id": tenant.id}, headers=headers)
    ok = client.post(f"/api/bid-assembly-versions/{rev['id']}/freeze", json={"tenant_id": tenant.id}, headers=headers)
    assert ok.status_code == 200, ok.text
    cur = client.get(f"/api/bid-assemblies/{a['id']}?tenant_id={tenant.id}", headers=headers).json()
    statuses = {x["version_no"]: x["status"] for x in cur["versions"]}
    assert statuses[1] == "SUPERSEDED"
    assert statuses[2] == "FROZEN"
