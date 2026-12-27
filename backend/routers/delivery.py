"""投标成果交付包（DL-01）。

设计要点
--------
* 冻结 = 把每类成果**渲染成正文并落摘要**；导出只读冻结正文，绝不回查业务表。
  否则业务源一改，历史交付会静默变化（任务 §11 最后一条）。
* 权限复用既有码：读 project.read，写/冻结 project.write（不新增第 70 项权限）。
* 对外导出**不含**内部成本/供应商底价/毛利（最小披露）。
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from auth import require_password_current
from database import get_db
from legacy_tenant_http import require_legacy_tenant
from models import (BidAssemblyVersion, BidManifestItem, BizProject,
                    CanonicalEntityLink, ClarificationItem, ClarificationLetter,
                    DeliveryPackage,
                    DeliveryPackageItem, Product, ProductSelectionVersion,
                    Product, ProductSpec, QuoteItem, QuoteVersion,
                    SubmissionSnapshot,
                    SelectionCandidate, Tenant, TenantUser)

router = APIRouter(prefix="/api/delivery", tags=["delivery"])

SECTION_LABELS = {
    "basic": "一、项目与投标基本信息",
    "proposal": "二、技术方案",
    "deviation": "三、技术参数响应与偏差",
    "selection": "四、产品选型及供应商资料",
    "clarification": "五、澄清问询函",
    "quote": "六、报价汇总",
}
SOURCE_TYPES = ("proposal", "deviation", "selection", "clarification", "quote", "manual")


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _principal(db: Session, user, tenant_id: int):
    """身份桥解析主体（与其它模块同一口径），失败返回 None。"""
    from identity_bridge import resolve_principal

    return resolve_principal(db, user.id, tenant_id)


def _require(db: Session, user, tenant_id: int, code: str) -> str:
    """权限：优先走 RBAC 主体；未绑定主体时按 legacy 角色 fail closed 回退。"""
    from rbac import has_permission

    principal = _principal(db, user, tenant_id)
    if principal is not None:
        if not has_permission(db, tenant_id, principal.id, code):
            raise HTTPException(status_code=403, detail=f"缺少 {code} 权限")
        return f"user:{user.id}"
    if str(getattr(user, "role", "")) not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail=f"缺少 {code} 权限")
    return f"user:{user.id}"


def _pkg(db: Session, tenant_id: int, package_id: int) -> DeliveryPackage:
    row = db.query(DeliveryPackage).filter(
        DeliveryPackage.id == package_id,
        DeliveryPackage.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="成果包不存在")
    return row


def _project(db: Session, tenant_id: int, project_id: int) -> BizProject:
    row = db.query(BizProject).filter(BizProject.id == project_id,
                                      BizProject.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return row


# ---------------------------------------------------------------- 渲染（冻结用）

def _render_clarification(db: Session, tenant_id: int, letter_id: int) -> tuple[str, str]:
    letter = db.query(ClarificationLetter).filter(
        ClarificationLetter.id == letter_id,
        ClarificationLetter.tenant_id == tenant_id).first()
    if letter is None:
        raise HTTPException(status_code=404, detail="澄清函不存在")
    if str(letter.status) != "CONFIRMED":
        raise HTTPException(status_code=409, detail="澄清函尚未确认，不能纳入正式成果")
    items = (db.query(ClarificationItem)
             .filter(ClarificationItem.letter_id == letter.id,
                     ClarificationItem.tenant_id == tenant_id)
             .order_by(ClarificationItem.item_order).all())
    lines = [f"澄清问询函：{letter.title}（版本 v{letter.version}）", ""]
    for idx, item in enumerate(items, start=1):
        lines.append(f"{idx}. {item.title}")
        lines.append(f"   问题：{item.question}")
        if item.source_quote:
            lines.append(f"   依据：{item.source_quote}（{item.source_locator}）")
        lines.append("")
    return "\n".join(lines), f"clarification:{letter.id}:v{letter.version}"


def _render_selection(db: Session, tenant_id: int, version_id: int) -> tuple[str, str]:
    ver = db.query(ProductSelectionVersion).filter(
        ProductSelectionVersion.id == version_id,
        ProductSelectionVersion.tenant_id == tenant_id).first()
    if ver is None:
        raise HTTPException(status_code=404, detail="选型版本不存在")
    if str(ver.status) != "CONFIRMED":
        raise HTTPException(status_code=409, detail="选型版本尚未确认，不能纳入正式成果")
    cands = db.query(SelectionCandidate).filter(
        SelectionCandidate.selection_version_id == ver.id,
        SelectionCandidate.tenant_id == tenant_id).all()
    lines = [f"产品选型确认（版本 v{ver.version_no}）", ""]
    for c in cands:
        lines.append(f"- {c.product_name} / {c.brand or '—'} / {c.model or '—'}"
                     f"（来源：{c.source}）")
    return "\n".join(lines), f"selection:{ver.id}:v{ver.version_no}"


def _render_quote(db: Session, tenant_id: int, version_id: int) -> tuple[str, str]:
    ver = db.query(QuoteVersion).filter(
        QuoteVersion.id == version_id,
        QuoteVersion.tenant_id == tenant_id).first()
    if ver is None:
        raise HTTPException(status_code=404, detail="报价版本不存在")
    if str(ver.status) != "LOCKED":
        raise HTTPException(status_code=409, detail="报价尚未锁定，不能作为正式报价依据")

    # ---- 正式依据必须可复算：必须存在正式快照，且 digest 重算一致 ----
    from quote_service import QuoteError, verify_snapshot

    snap = (db.query(SubmissionSnapshot)
            .filter(SubmissionSnapshot.tenant_id == tenant_id,
                    SubmissionSnapshot.quote_version_id == ver.id)
            .order_by(SubmissionSnapshot.snapshot_no.desc()).first())
    if snap is None:
        raise HTTPException(status_code=409,
                            detail="该报价版本缺少正式快照，不能作为交付依据")
    try:
        verified = verify_snapshot(db, tenant_id, snap.id)
    except QuoteError as exc:
        raise HTTPException(status_code=409,
                            detail=f"快照校验异常，拒绝纳入正式成果：{exc}") from exc
    if not verified.get("reproducible"):
        raise HTTPException(status_code=409, detail={
            "code": "QUOTE_SNAPSHOT_UNTRUSTED",
            "message": "报价快照摘要重算不一致，内容可能已被篡改",
            "stored_digest": verified.get("stored_digest"),
            "recomputed_digest": verified.get("recomputed_digest"),
        })
    if ver.chosen_item_id:
        chosen = (db.query(QuoteItem)
                  .filter(QuoteItem.id == ver.chosen_item_id,
                          QuoteItem.quote_version_id == ver.id,
                          QuoteItem.tenant_id == tenant_id).first())
        if chosen is None:
            raise HTTPException(status_code=409,
                                detail="已选定报价不属于该版本，拒绝作为正式依据")
    items = db.query(QuoteItem).filter(
        QuoteItem.quote_version_id == ver.id,
        QuoteItem.tenant_id == tenant_id).order_by(QuoteItem.line_no).all()
    total = sum((i.quantity or 0) * (i.unit_bid_price or 0) for i in items)
    lines = [f"报价汇总（版本 v{ver.version_no}，{ver.currency}）", "",
             "行号 | 分项 | 数量 | 投标单价 | 小计"]
    for i in items:
        sub = (i.quantity or 0) * (i.unit_bid_price or 0)
        # 最小披露：只出投标单价，内部成本与供应商一律不出现
        lines.append(f"{i.line_no} | {i.name} | {i.quantity} | {i.unit_bid_price or 0} | {sub}")
    lines += ["", f"合计：{total:.2f} {ver.currency}"]
    return "\n".join(lines), f"quote:{ver.id}:v{ver.version_no}:snap{snap.id}:{snap.digest[:12]}"


def _render_proposal(db: Session, tenant_id: int, version_id: int) -> tuple[str, str]:
    """技术方案：只接受已冻结的 BidAssemblyVersion（草稿不得冒充正式成果）。"""
    ver = db.query(BidAssemblyVersion).filter(
        BidAssemblyVersion.id == version_id,
        BidAssemblyVersion.tenant_id == tenant_id).first()
    if ver is None:
        raise HTTPException(status_code=404, detail="技术方案版本不存在")
    if str(ver.status) != "FROZEN":
        raise HTTPException(status_code=409, detail="技术方案尚未冻结，不能纳入正式成果")
    items = (db.query(BidManifestItem)
             .filter(BidManifestItem.assembly_version_id == ver.id,
                     BidManifestItem.tenant_id == tenant_id)
             .order_by(BidManifestItem.sequence_no).all())
    lines = [f"技术方案（版本 v{ver.version_no}，已冻结）", ""]
    for it in items:
        lines.append(f"【{it.title}】")
        if it.manual_content:
            lines.append(it.manual_content)
        lines.append("")
    return "\n".join(lines), f"proposal:{ver.id}:v{ver.version_no}"


def _render_deviation(db: Session, tenant_id: int, project_id: int) -> tuple[str, str]:
    """技术响应与偏差：按显式项目映射取 legacy 产品参数，未知状态归待确认。"""
    link = (db.query(CanonicalEntityLink)
            .filter(CanonicalEntityLink.tenant_id == tenant_id,
                    CanonicalEntityLink.legacy_type == "project",
                    CanonicalEntityLink.canonical_type == "biz_project",
                    CanonicalEntityLink.canonical_id == project_id).first())
    if link is None:
        raise HTTPException(status_code=409, detail="项目尚未建立 legacy 映射，无法取技术偏差")
    products = (db.query(Product)
                .filter(Product.tenant_id == tenant_id,
                        Product.project_id == link.legacy_id).all())
    lines = ["技术参数响应与偏差", ""]
    if not products:
        lines.append("（该项目暂无产品参数记录）")
    for prod in products:
        lines.append(f"产品：{prod.name} / {prod.brand or '—'} / {prod.model or '—'}")
        specs = (db.query(ProductSpec)
                 .filter(ProductSpec.tenant_id == tenant_id,
                         ProductSpec.product_id == prod.id).all())
        for spec in specs:
            status = spec.match_status or "待确认"
            if status not in ("满足", "优于", "偏差", "不满足", "未提供", "待确认"):
                status = "待确认"
            lines.append(f"  · {spec.spec_name}：要求 {spec.requirement_value or '—'}"
                         f" / 响应 {spec.our_value or '未提供'} / {status}")
        lines.append("")
    return "\n".join(lines), f"deviation:{project_id}:{link.legacy_id}"


RENDERERS = {
    "proposal": _render_proposal,
    "clarification": _render_clarification,
    "selection": _render_selection,
    "quote": _render_quote,
}


# ---------------------------------------------------------------- API

@router.post("/packages")
def create_package(payload: dict = Body(...),
                   tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    actor = _require(db, user, tenant_id, "project.write")
    project_id = int(payload.get("project_id") or 0)
    _project(db, tenant_id, project_id)
    title = (payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="成果包标题必填")
    last = (db.query(DeliveryPackage)
            .filter(DeliveryPackage.tenant_id == tenant_id,
                    DeliveryPackage.biz_project_id == project_id,
                    DeliveryPackage.title == title)
            .order_by(DeliveryPackage.version_no.desc()).first())
    row = DeliveryPackage(tenant_id=tenant_id, biz_project_id=project_id, title=title[:120],
                          version_no=(last.version_no + 1) if last else 1,
                          status="DRAFT", created_by=actor, created_at=_now())
    db.add(row); db.commit()
    return _pkg_dict(row)


@router.get("/packages")
def list_packages(project_id: int | None = None,
                  tenant_id: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    _require(db, user, tenant_id, "project.read")
    q = db.query(DeliveryPackage).filter(DeliveryPackage.tenant_id == tenant_id)
    if project_id:
        q = q.filter(DeliveryPackage.biz_project_id == project_id)
    rows = q.order_by(DeliveryPackage.id.desc()).all()
    return {"packages": [_pkg_dict(r) for r in rows]}


def _pkg_dict(row: DeliveryPackage) -> dict:
    return {"id": row.id, "project_id": row.biz_project_id, "title": row.title,
            "version_no": row.version_no, "status": row.status,
            "created_by": row.created_by, "confirmed_by": row.confirmed_by,
            "created_at": row.created_at, "confirmed_at": row.confirmed_at,
            "export_digest": row.export_digest}


@router.get("/packages/{package_id}")
def get_package(package_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    _require(db, user, tenant_id, "project.read")
    row = _pkg(db, tenant_id, package_id)
    items = (db.query(DeliveryPackageItem)
             .filter(DeliveryPackageItem.package_id == row.id)
             .order_by(DeliveryPackageItem.order_no).all())
    return {**_pkg_dict(row),
            "items": [{"id": i.id, "section_key": i.section_key,
                       "section_label": SECTION_LABELS.get(i.section_key, i.section_key),
                       "source_type": i.source_type, "source_id": i.source_id,
                       "source_label": i.source_label, "included": bool(i.included),
                       "excluded_reason": i.excluded_reason,
                       "content_digest": i.content_digest,
                       "content": i.content_text} for i in items]}


@router.post("/packages/{package_id}/items")
def upsert_item(package_id: int, payload: dict = Body(...),
                tenant_id: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    _require(db, user, tenant_id, "project.write")
    row = _pkg(db, tenant_id, package_id)
    if str(row.status) == "FROZEN":
        raise HTTPException(status_code=409, detail="成果包已冻结，变更须派生新版本")
    section = payload.get("section_key") or ""
    if section not in SECTION_LABELS:
        raise HTTPException(status_code=400, detail="未知章节")
    source_type = payload.get("source_type") or "manual"
    if source_type not in SOURCE_TYPES:
        raise HTTPException(status_code=400, detail="未知来源类型")
    source_id = payload.get("source_id")
    existing = (db.query(DeliveryPackageItem)
                .filter(DeliveryPackageItem.package_id == row.id,
                        DeliveryPackageItem.section_key == section)
                .first())
    item = existing or DeliveryPackageItem(
        tenant_id=tenant_id, package_id=row.id, section_key=section,
        source_type=source_type, order_no=len(SECTION_LABELS))
    item.source_type = source_type
    item.source_id = int(source_id) if source_id else None
    item.source_label = SECTION_LABELS.get(section)
    item.included = bool(payload.get("included", True))
    item.excluded_reason = (payload.get("excluded_reason") or None)
    if not item.included and not item.excluded_reason:
        raise HTTPException(status_code=400, detail="排除成果必须填写原因")
    item.content_text = (payload.get("manual_text") or None)
    db.add(item); db.commit()
    return {"id": item.id, "section_key": item.section_key}


@router.post("/packages/{package_id}/freeze")
def freeze_package(package_id: int, payload: dict = Body(default=None),
                   tenant_id: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """冻结：逐项校验业务状态 → 渲染正文 → 落摘要。任何一项不合法即整体拒绝。"""
    actor = _require(db, user, tenant_id, "project.write")
    row = _pkg(db, tenant_id, package_id)
    if str(row.status) == "FROZEN":
        return {"id": row.id, "status": row.status, "idempotent": True}

    items = db.query(DeliveryPackageItem).filter(
        DeliveryPackageItem.package_id == row.id).all()
    if not items:
        raise HTTPException(status_code=409, detail="成果包没有任何内容")

    frozen_items = []
    for item in items:
        if not item.included:
            continue
        if item.source_type == "manual" or item.content_text:
            text = item.content_text or ""
            label = item.source_label or "手工内容"
        else:
            if item.source_type == "deviation":
                text, label = _render_deviation(db, tenant_id, row.biz_project_id)
                item.content_text = text
                item.content_digest = _sha(text)
                item.source_label = label
                frozen_items.append(item)
                continue
            render = RENDERERS.get(item.source_type)
            if render is None:
                raise HTTPException(status_code=400,
                                    detail=f"暂不支持的来源：{item.source_type}")
            if not item.source_id:
                raise HTTPException(status_code=409, detail="缺少来源业务 ID")
            text, label = render(db, tenant_id, item.source_id)
        item.content_text = text
        item.content_digest = _sha(text)
        item.source_label = label
        frozen_items.append(item)

    if not frozen_items:
        raise HTTPException(status_code=409, detail="没有任何纳入的成果")

    row.status = "FROZEN"
    row.confirmed_by = actor
    row.confirmed_at = _now()
    row.excluded_json = json.dumps(
        [{"section": i.section_key, "reason": i.excluded_reason}
         for i in items if not i.included], ensure_ascii=False)
    db.commit()
    return {"id": row.id, "status": row.status,
            "content_digest": _sha("".join(i.content_digest or "" for i in frozen_items)),
            "items": len(frozen_items)}


@router.get("/packages/{package_id}/export.zip")
def export_zip(package_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    """导出：只读冻结正文；未冻结一律拒绝（不得把草稿当正式成果）。"""
    _require(db, user, tenant_id, "project.read")
    row = _pkg(db, tenant_id, package_id)
    if str(row.status) != "FROZEN":
        raise HTTPException(status_code=409, detail="成果包未冻结，不能导出")

    items = (db.query(DeliveryPackageItem)
             .filter(DeliveryPackageItem.package_id == row.id,
                     DeliveryPackageItem.included.is_(True))
             .order_by(DeliveryPackageItem.order_no).all())

    files: dict[str, bytes] = {}
    manifest_files = []
    for idx, item in enumerate(items, start=1):
        name = f"{idx:02d}_{item.section_key}.docx"
        data = _docx_bytes(SECTION_LABELS.get(item.section_key, item.section_key),
                           item.content_text or "", row.confirmed_at)
        files[name] = data
        manifest_files.append({
            "file": name, "section": item.section_key,
            "source_type": item.source_type, "source_id": item.source_id,
            "source_label": item.source_label,
            "sha256": hashlib.sha256(data).hexdigest(),
            "content_digest": item.content_digest,
        })

    # 确定性：已导出过的冻结包复用原导出时刻，保证重复导出 manifest 字节一致
    exported_at = row.exported_at or _now()
    manifest = {
        "package_id": row.id, "title": row.title, "version_no": row.version_no,
        "project_id": row.biz_project_id, "tenant_id": row.tenant_id,
        "exported_at": exported_at, "confirmed_by": row.confirmed_by,
        "files": manifest_files,
        "file_count": len(manifest_files),
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    files["manifest.json"] = manifest_bytes
    digest = hashlib.sha256(manifest_bytes).hexdigest()

    row.export_digest = digest
    row.exported_at = exported_at
    db.commit()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            # 固定条目时间戳：同内容 → 同字节，manifest SHA256 才能当凭据
            info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition":
                             f'attachment; filename="delivery-{row.id}-v{row.version_no}.zip"'})


_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def _docx_bytes(title: str, body: str, stamp: str | None = None) -> bytes:
    """确定性导出：同一冻结版本多次导出必须字节一致。

    python-docx 默认把「当前时间」写进 docProps/core.xml，导致同一版本两次导出
    SHA256 不同 —— manifest 就无法作为可复现凭据。这里把创建/修改时间固定为
    冻结时刻，并固定 zip 条目时间戳。
    """
    import datetime as _dt

    from docx import Document

    doc = Document()
    doc.add_heading(title, level=1)
    for line in (body or "").splitlines():
        doc.add_paragraph(line)
    fixed = _dt.datetime(1980, 1, 1, 0, 0, 0)
    if stamp:
        try:
            fixed = _dt.datetime.fromisoformat(stamp)
        except ValueError:
            pass
    doc.core_properties.created = fixed
    doc.core_properties.modified = fixed
    doc.core_properties.last_modified_by = "delivery"
    doc.core_properties.revision = 1

    raw = io.BytesIO()
    doc.save(raw)
    raw.seek(0)
    out = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=_ZIP_EPOCH)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            dst.writestr(zi, data)
    return out.getvalue()
