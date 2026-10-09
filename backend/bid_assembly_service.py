"""Phase 36 canonical bid package assembly service."""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import uuid
from typing import Any

from docx import Document
from sqlalchemy.orm import Session

from artifact_store import LocalArtifactStore
from models import (
    AnalysisItem, BidArtifact, BidAssembly, BidAssemblyReview, BidDocumentArtifact,
    BidAssemblyVersion, BidManifestItem, BidPackageArtifact, CommercialTerm,
    BidPackageSnapshot, BidSectionSourceBinding, BidValidationFinding,
    BidValidationRun, BizScoreItem, ProductSelection, ProductSelectionVersion,
    Quote, QuoteVersion, ScoreCard, SelectedProductSnapshot, Solution, SubmissionSnapshot,
    SolutionChapter, SolutionContent, SolutionSection, Tender, TenderAnalysis,
    TenderAnalysisVersion, TenderStrategy, TenderStrategyVersion,
)

SOURCE_TYPES = frozenset({
    "HUMAN_FINAL_SOLUTION", "CONFIRMED_ANALYSIS", "SCORECARD",
    "TENDER_STRATEGY", "SELECTED_PRODUCT_SNAPSHOT", "LOCKED_QUOTE_VERSION",
    "PRICE_SUBMISSION_SNAPSHOT", "VERIFIED_ATTACHMENT", "MANUAL_REVIEWED_CONTENT",
    "COMMERCIAL_TERMS",
})
EDITABLE = frozenset({"DRAFT", "REVIEWING"})


class AssemblyError(Exception): pass
class AssemblyNotFound(AssemblyError): pass
class AssemblyTenancyError(AssemblyError): pass
class AssemblyValidationError(AssemblyError): pass
class AssemblyLifecycleError(AssemblyError): pass


def now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value: Any) -> str:
    raw = value if isinstance(value, bytes) else canonical_json(value).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    row = db.query(Tender).filter(Tender.id == tender_id, Tender.tenant_id == tenant_id).first()
    if row is None: raise AssemblyTenancyError("tender not found")
    return row


def get_assembly(db: Session, tenant_id: int, assembly_id: int) -> BidAssembly:
    row = db.query(BidAssembly).filter(BidAssembly.id == assembly_id, BidAssembly.tenant_id == tenant_id).first()
    if row is None: raise AssemblyTenancyError("assembly not found")
    return row


def get_version(db: Session, tenant_id: int, version_id: int) -> BidAssemblyVersion:
    row = db.query(BidAssemblyVersion).filter(BidAssemblyVersion.id == version_id, BidAssemblyVersion.tenant_id == tenant_id).first()
    if row is None: raise AssemblyTenancyError("assembly version not found")
    return row


def ensure_assembly(db: Session, tenant_id: int, tender_id: int, actor: str, name: str | None = None):
    tender = get_tender(db, tenant_id, tender_id)
    row = db.query(BidAssembly).filter_by(tenant_id=tenant_id, tender_id=tender_id).first()
    if row is None:
        row = BidAssembly(tenant_id=tenant_id, tender_id=tender_id, name=name or f"{tender.title}-投标文件包", created_by=actor, created_at=now())
        db.add(row); db.flush()
    return row


def create_version(db: Session, tenant_id: int, assembly_id: int, actor: str, note: str = ""):
    assembly = get_assembly(db, tenant_id, assembly_id)
    number = (db.query(BidAssemblyVersion).filter_by(tenant_id=tenant_id, bid_assembly_id=assembly.id).count() + 1)
    row = BidAssemblyVersion(tenant_id=tenant_id, bid_assembly_id=assembly.id, version_no=number, status="DRAFT", created_by=actor, created_at=now(), note=note)
    db.add(row); db.flush(); return row


def create_revision(db: Session, tenant_id: int, version_id: int, actor: str):
    source = get_version(db, tenant_id, version_id)
    if source.status != "FROZEN": raise AssemblyLifecycleError("only FROZEN versions can be revised")
    new = create_version(db, tenant_id, source.bid_assembly_id, actor, f"revision of v{source.version_no}")
    for item in db.query(BidManifestItem).filter_by(tenant_id=tenant_id, assembly_version_id=source.id).order_by(BidManifestItem.sequence_no):
        copy = BidManifestItem(tenant_id=tenant_id, assembly_version_id=new.id, item_key=item.item_key, title=item.title, category=item.category, sequence_no=item.sequence_no, required=item.required, manual_content=item.manual_content, created_at=now())
        db.add(copy); db.flush()
        for binding in db.query(BidSectionSourceBinding).filter_by(tenant_id=tenant_id, manifest_item_id=item.id):
            db.add(BidSectionSourceBinding(tenant_id=tenant_id, manifest_item_id=copy.id, source_type=binding.source_type, source_id=binding.source_id, source_version=binding.source_version, source_digest=binding.source_digest, resolved_payload_json=binding.resolved_payload_json, resolved_at=now()))
    return new


def add_manifest_item(db: Session, tenant_id: int, version_id: int, *, item_key: str, title: str, category: str, sequence_no: int, required: bool = True, manual_content: str | None = None):
    version = get_version(db, tenant_id, version_id)
    if version.status not in EDITABLE: raise AssemblyLifecycleError("version is immutable")
    if not item_key.strip() or not title.strip(): raise AssemblyValidationError("item_key and title required")
    row = BidManifestItem(tenant_id=tenant_id, assembly_version_id=version.id, item_key=item_key.strip(), title=title.strip(), category=category.strip().upper(), sequence_no=sequence_no, required=required, manual_content=manual_content, created_at=now())
    db.add(row); db.flush(); return row


def _resolve_source(db: Session, tenant_id: int, tender_id: int, source_type: str, source_id: int) -> dict:
    if source_type not in SOURCE_TYPES: raise AssemblyValidationError("unsupported source type")
    payload: dict[str, Any]
    version: str
    if source_type == "CONFIRMED_ANALYSIS":
        row = db.query(TenderAnalysisVersion).filter_by(id=source_id, tenant_id=tenant_id, status="CONFIRMED").first()
        if row is None: raise AssemblyValidationError("analysis must be CONFIRMED")
        analysis = db.query(TenderAnalysis).filter_by(id=row.tender_analysis_id, tenant_id=tenant_id, tender_id=tender_id).first()
        if analysis is None: raise AssemblyTenancyError("analysis not in tender")
        items = db.query(AnalysisItem).filter_by(tenant_id=tenant_id, analysis_version_id=row.id, status="CONFIRMED").all()
        payload = {"kind": source_type, "items": [{"domain": i.domain, "requirement": i.requirement, "risk": i.risk, "response_strategy": i.response_strategy} for i in items]}
        version = str(row.version_no)
    elif source_type == "HUMAN_FINAL_SOLUTION":
        content = db.query(SolutionContent).filter_by(id=source_id, tenant_id=tenant_id, content_type="final", source="human").first()
        if content is None: raise AssemblyValidationError("solution source must be human final")
        section = db.query(SolutionSection).filter_by(id=content.section_id, tenant_id=tenant_id).first()
        chapter = db.query(SolutionChapter).filter_by(id=section.chapter_id, tenant_id=tenant_id).first() if section else None
        solution = db.query(Solution).filter_by(id=chapter.solution_id, tenant_id=tenant_id, tender_id=tender_id).first() if chapter else None
        if solution is None: raise AssemblyTenancyError("solution not in tender")
        payload = {"kind": source_type, "solution": solution.name, "section": section.title, "content": content.content}
        version = str(content.version_no)
    elif source_type == "SCORECARD":
        row = db.query(ScoreCard).filter_by(id=source_id, tenant_id=tenant_id, tender_id=tender_id).first()
        if row is None: raise AssemblyValidationError("scorecard is not in this tender")
        items = db.query(BizScoreItem).filter_by(tenant_id=tenant_id, score_card_id=row.id).all()
        payload = {"kind": source_type, "name": row.name, "status": row.status, "items": [{"name": i.name, "weight": i.weight, "max_score": i.max_score} for i in items]}
        version = str(row.id)
    elif source_type == "TENDER_STRATEGY":
        row = db.query(TenderStrategyVersion).filter_by(id=source_id, tenant_id=tenant_id, status="approved").first()
        strategy = db.query(TenderStrategy).filter_by(id=row.strategy_id, tenant_id=tenant_id, tender_id=tender_id).first() if row else None
        if strategy is None: raise AssemblyValidationError("strategy version must be approved")
        payload = json.loads(row.payload_json); payload["kind"] = source_type
        version = str(row.version_no)
    elif source_type == "SELECTED_PRODUCT_SNAPSHOT":
        row = db.query(SelectedProductSnapshot).filter_by(id=source_id, tenant_id=tenant_id).first()
        selection_version = db.query(ProductSelectionVersion).filter_by(id=row.selection_version_id, tenant_id=tenant_id, status="CONFIRMED").first() if row else None
        selection = db.query(ProductSelection).filter_by(id=selection_version.product_selection_id, tenant_id=tenant_id, tender_id=tender_id).first() if selection_version else None
        if selection is None: raise AssemblyValidationError("selection snapshot is not authoritative")
        payload = {"kind": source_type, "product_name": row.product_name, "brand": row.brand, "model": row.model, "manufacturer": row.manufacturer, "snapshot_digest": row.snapshot_digest}
        version = str(row.snapshot_no)
    elif source_type == "LOCKED_QUOTE_VERSION":
        row = db.query(QuoteVersion).filter_by(id=source_id, tenant_id=tenant_id, status="LOCKED").first()
        quote = db.query(Quote).filter_by(id=row.quote_id, tenant_id=tenant_id, tender_id=tender_id).first() if row else None
        if quote is None or not row.calculation_digest: raise AssemblyValidationError("quote must be LOCKED and calculated")
        payload = {"kind": source_type, "currency": row.currency, "calculation": json.loads(row.calculation_result_json or "{}"), "calculation_digest": row.calculation_digest}
        version = str(row.version_no)
    elif source_type == "PRICE_SUBMISSION_SNAPSHOT":
        row = db.query(SubmissionSnapshot).filter_by(id=source_id, tenant_id=tenant_id).first()
        quote_version = db.query(QuoteVersion).filter_by(id=row.quote_version_id, tenant_id=tenant_id, status="LOCKED").first() if row and row.quote_version_id else None
        quote = db.query(Quote).filter_by(id=quote_version.quote_id, tenant_id=tenant_id, tender_id=tender_id).first() if quote_version else None
        if quote is None or digest(json.loads(row.payload_json)) != row.digest:
            raise AssemblyValidationError("price submission snapshot is not authoritative")
        payload = {"kind": source_type, "snapshot_no": row.snapshot_no, "payload": json.loads(row.payload_json), "digest": row.digest}
        version = str(row.snapshot_no)
    elif source_type == "VERIFIED_ATTACHMENT":
        row = db.query(BidDocumentArtifact).filter_by(id=source_id, tenant_id=tenant_id, status="verified").first()
        solution = db.query(Solution).filter_by(id=row.solution_id, tenant_id=tenant_id, tender_id=tender_id).first() if row and row.solution_id else None
        if solution is None or not (row.content_ref or row.source_ref):
            raise AssemblyValidationError("attachment must be verified and linked to this tender")
        payload = {"kind": source_type, "title": row.title, "version_no": row.version_no, "content_ref": row.content_ref, "source_ref": row.source_ref}
        version = str(row.version_no)
    elif source_type == "COMMERCIAL_TERMS":
        # Canonical Commercial resolver — mirrors the established resolver
        # convention: tenant-guarded read, tender-scoped, approval-gated.
        # No client-supplied tenant authority is trusted; tenant_id is the
        # resolved assembly tenant. Cross-tenant reads fail closed (404).
        term = (db.query(CommercialTerm)
                .filter(CommercialTerm.id == source_id,
                        CommercialTerm.tenant_id == tenant_id)
                .first())
        if term is None:
            raise AssemblyTenancyError("commercial term not found or not in tenant")
        if term.tender_id != tender_id:
            raise AssemblyTenancyError("commercial term not in this tender")
        # §4 APPROVAL RULE: only APPROVED commercial content may enter a
        # finalized bid document. Approval is human-triggered and the actor is
        # server-derived (commercial_service.approve_term) — never bypassed here.
        if term.status != "APPROVED":
            raise AssemblyValidationError(
                "commercial term must be APPROVED before it may enter a finalized bid")
        payload = {
            "kind": source_type,
            "name": term.name,
            "status": term.status,
            "payment": term.payment,
            "delivery": term.delivery,
            "warranty": term.warranty,
            "risk": term.risk,
            "note": term.note,
            "approved_by": term.approved_by,
            "approved_at": term.approved_at,
            "content_digest": term.digest,
            "provenance": "commercial_service.approve_term(APPROVED,tender-scoped,server-derived-actor)",
        }
        version = str(term.id)
    else:
        raise AssemblyValidationError(f"{source_type} resolver requires a verified canonical source")
    return {"source_type": source_type, "source_id": source_id, "source_version": version, "payload": payload, "source_digest": digest(payload)}


def bind_source(db: Session, tenant_id: int, item_id: int, source_type: str, source_id: int):
    item = db.query(BidManifestItem).filter_by(id=item_id, tenant_id=tenant_id).first()
    if item is None: raise AssemblyTenancyError("manifest item not found")
    version = get_version(db, tenant_id, item.assembly_version_id)
    if version.status not in EDITABLE: raise AssemblyLifecycleError("version is immutable")
    assembly = get_assembly(db, tenant_id, version.bid_assembly_id)
    resolved = _resolve_source(db, tenant_id, assembly.tender_id, source_type, source_id)
    row = BidSectionSourceBinding(tenant_id=tenant_id, manifest_item_id=item.id, source_type=source_type, source_id=source_id, source_version=resolved["source_version"], source_digest=resolved["source_digest"], resolved_payload_json=canonical_json(resolved["payload"]), resolved_at=now())
    db.add(row); db.flush(); return row


def validate(db: Session, tenant_id: int, version_id: int, actor: str):
    version = get_version(db, tenant_id, version_id)
    items = db.query(BidManifestItem).filter_by(tenant_id=tenant_id, assembly_version_id=version.id).all()
    run = BidValidationRun(tenant_id=tenant_id, assembly_version_id=version.id, status="PASS", created_by=actor, created_at=now())
    db.add(run); db.flush()
    if not items:
        db.add(BidValidationFinding(tenant_id=tenant_id, validation_run_id=run.id, severity="BLOCKER", code="EMPTY_MANIFEST", message="文件清单为空")); run.status = "FAIL"
    for item in items:
        bindings = db.query(BidSectionSourceBinding).filter_by(tenant_id=tenant_id, manifest_item_id=item.id).count()
        if item.required and not bindings and not (item.manual_content or "").strip():
            db.add(BidValidationFinding(tenant_id=tenant_id, validation_run_id=run.id, severity="BLOCKER", code="REQUIRED_SOURCE_MISSING", message=f"{item.title} 缺少权威来源", manifest_item_id=item.id)); run.status = "FAIL"
    db.flush(); return run


def acknowledge_warning(db: Session, tenant_id: int, finding_id: int, actor: str, reason: str):
    row = db.query(BidValidationFinding).filter_by(id=finding_id, tenant_id=tenant_id).first()
    if row is None: raise AssemblyTenancyError("finding not found")
    if row.severity != "WARNING": raise AssemblyValidationError("only WARNING can be acknowledged")
    if not reason.strip(): raise AssemblyValidationError("acknowledgement reason required")
    row.acknowledged_by, row.acknowledged_reason, row.acknowledged_at = actor, reason.strip(), now()
    return row


def submit_review(db: Session, tenant_id: int, version_id: int, actor: str):
    version = get_version(db, tenant_id, version_id)
    if version.status != "DRAFT": raise AssemblyLifecycleError("only DRAFT can enter review")
    version.status = "REVIEWING"
    row = BidAssemblyReview(tenant_id=tenant_id, assembly_version_id=version.id, decision="SUBMITTED", reviewed_by=actor, reviewed_at=now())
    db.add(row); return row


def _snapshot(db: Session, tenant_id: int, version: BidAssemblyVersion) -> dict:
    items_out, sources_out = [], []
    items = db.query(BidManifestItem).filter_by(tenant_id=tenant_id, assembly_version_id=version.id).order_by(BidManifestItem.sequence_no).all()
    for item in items:
        entry = {"item_key": item.item_key, "title": item.title, "category": item.category, "sequence_no": item.sequence_no, "required": item.required, "manual_content": item.manual_content}
        items_out.append(entry)
        bindings = db.query(BidSectionSourceBinding).filter_by(tenant_id=tenant_id, manifest_item_id=item.id).all()
        sources_out.extend([{"item_key": item.item_key, "source_type": b.source_type, "source_id": b.source_id, "source_version": b.source_version, "source_digest": b.source_digest, "payload": json.loads(b.resolved_payload_json)} for b in bindings])
    return {"manifest": items_out, "sources": sources_out}


def _render_docx(assembly: BidAssembly, version: BidAssemblyVersion, snapshot: dict) -> bytes:
    doc = Document(); doc.add_heading(assembly.name, 0); doc.add_paragraph(f"投标文件包 v{version.version_no}")
    for item in snapshot["manifest"]:
        doc.add_heading(item["title"], level=1)
        if item.get("manual_content"): doc.add_paragraph(item["manual_content"])
        for source in [s for s in snapshot["sources"] if s["item_key"] == item["item_key"]]:
            doc.add_heading(source["source_type"], level=2)
            doc.add_paragraph(json.dumps(source["payload"], ensure_ascii=False, indent=2))
    out = io.BytesIO(); doc.save(out); return out.getvalue()


def freeze(db: Session, tenant_id: int, version_id: int, actor: str, store: LocalArtifactStore | None = None):
    version = get_version(db, tenant_id, version_id)
    if version.status != "REVIEWING": raise AssemblyLifecycleError("only REVIEWING can be frozen")
    run = validate(db, tenant_id, version.id, actor)
    db.flush()
    findings = db.query(BidValidationFinding).filter_by(tenant_id=tenant_id, validation_run_id=run.id).all()
    if any(f.severity == "BLOCKER" for f in findings): raise AssemblyLifecycleError("validation blockers remain")
    if any(f.severity == "WARNING" and not f.acknowledged_by for f in findings): raise AssemblyLifecycleError("warnings require acknowledgement")
    assembly = get_assembly(db, tenant_id, version.bid_assembly_id)
    content = _snapshot(db, tenant_id, version)
    package = {"assembly_id": assembly.id, "tender_id": assembly.tender_id, "version_no": version.version_no, **content}
    docx = _render_docx(assembly, version, content)
    key = f"assembly-{assembly.id}/v{version.version_no}/{uuid.uuid4().hex}.docx"
    store = store or LocalArtifactStore()
    try:
        sha, size = store.put_once(tenant_id, key, docx)
        artifact = BidArtifact(tenant_id=tenant_id, assembly_version_id=version.id, artifact_type="FORMAL_DOCX", file_name=f"bid-package-v{version.version_no}.docx", storage_key=key, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", size_bytes=size, sha256=sha, created_by=actor, created_at=now())
        snap = BidPackageSnapshot(tenant_id=tenant_id, assembly_version_id=version.id, manifest_json=canonical_json(content["manifest"]), sources_json=canonical_json(content["sources"]), snapshot_digest=digest(package), created_at=now())
        db.add_all([artifact, snap]); db.flush()
        db.add(BidPackageArtifact(tenant_id=tenant_id, package_snapshot_id=snap.id, artifact_id=artifact.id))
        db.add(BidAssemblyReview(tenant_id=tenant_id, assembly_version_id=version.id, decision="FROZEN", reviewed_by=actor, reviewed_at=now()))
        old = db.query(BidAssemblyVersion).filter(BidAssemblyVersion.tenant_id == tenant_id, BidAssemblyVersion.bid_assembly_id == assembly.id, BidAssemblyVersion.status == "FROZEN", BidAssemblyVersion.id != version.id).all()
        for prior in old: prior.status, prior.superseded_at = "SUPERSEDED", now()
        version.status, version.frozen_by, version.frozen_at = "FROZEN", actor, now()
        return snap, artifact
    except Exception:
        store.delete_if_exists(tenant_id, key)
        raise


def assembly_dict(db: Session, row: BidAssembly) -> dict:
    versions = db.query(BidAssemblyVersion).filter_by(tenant_id=row.tenant_id, bid_assembly_id=row.id).order_by(BidAssemblyVersion.version_no).all()
    return {"id": row.id, "tenant_id": row.tenant_id, "tender_id": row.tender_id, "name": row.name, "versions": [version_dict(db, v) for v in versions]}


def version_dict(db: Session, row: BidAssemblyVersion) -> dict:
    items = db.query(BidManifestItem).filter_by(tenant_id=row.tenant_id, assembly_version_id=row.id).order_by(BidManifestItem.sequence_no).all()
    return {"id": row.id, "assembly_id": row.bid_assembly_id, "version_no": row.version_no, "status": row.status, "created_by": row.created_by, "frozen_by": row.frozen_by, "items": [{"id": i.id, "item_key": i.item_key, "title": i.title, "category": i.category, "sequence_no": i.sequence_no, "required": i.required, "manual_content": i.manual_content, "sources": [{"id": b.id, "source_type": b.source_type, "source_id": b.source_id, "source_version": b.source_version, "source_digest": b.source_digest} for b in db.query(BidSectionSourceBinding).filter_by(tenant_id=row.tenant_id, manifest_item_id=i.id).all()]} for i in items]}
