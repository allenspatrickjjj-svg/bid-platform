"""第三方 AI 直连编写（AI_PROVIDER_AUTHORING_01）。

安全边界（必须保持）：
* 密钥 Fernet 加密存库，接口只回显掩码；任何日志不打印正文或密钥。
* base_url 做 SSRF 校验：默认只允许 https；仅当 ALLOW_PRIVATE_PROVIDER=1 时放行
  回环/内网地址（供隔离 mock 测试）。云元数据地址永远拒绝。
* 两段式调用：preview 落库并算 payload_hash → run 必须带同一 request_id 且
  内容未变，用户显式 confirmed=True 才真正发请求。
* 结果只写为新版本草稿，绝不覆盖已审核版本。
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import socket
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from models import (AiAuthoringProvider, AiAuthoringRequest, BizProject,
                    BizScoreItem, Requirement, Tender, WorkbenchTask,
                    WorkbenchTaskVersion)
import template_library as tlib

MAX_PAYLOAD = int(os.environ.get("AI_AUTHORING_MAX_CHARS", "12000"))
EXPIRES_MIN = 15
BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal", "100.100.100.200"}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _fernet() -> Fernet:
    secret = os.environ.get("SECRET_KEY", "dev-secret")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def encrypt_key(raw: str) -> str:
    return _fernet().encrypt((raw or "").encode()).decode()


def decrypt_key(enc: str) -> str:
    try:
        return _fernet().decrypt((enc or "").encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def mask_key(enc: str) -> str:
    raw = decrypt_key(enc)
    if not raw:
        return "（未配置）"
    if len(raw) <= 8:
        return "****"
    return f"{raw[:4]}…{raw[-4:]}"


def _private_allowed() -> bool:
    return os.environ.get("ALLOW_PRIVATE_PROVIDER", "0") == "1"


def validate_base_url(url: str) -> Tuple[bool, str]:
    """SSRF 校验：协议、主机、解析后的 IP。"""
    try:
        p = urlparse(url)
    except ValueError:
        return False, "URL 不合法"
    if p.scheme not in ("https", "http"):
        return False, "只允许 https（隔离测试可用 http）"
    host = (p.hostname or "").strip().lower()
    if not host:
        return False, "缺少主机名"
    if host in BLOCKED_HOSTS:
        return False, "禁止访问云元数据地址"
    if p.scheme == "http" and not _private_allowed():
        return False, "http 仅允许在隔离测试模式（ALLOW_PRIVATE_PROVIDER=1）下使用"
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False, "域名无法解析"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_private or ip.is_link_local:
            if not _private_allowed():
                return False, "禁止访问内网/回环地址"
    return True, ""


def _score_item(db: Session, tenant_id: int, item_id: int) -> BizScoreItem:
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    return item


def build_payload(db: Session, tenant_id: int, project_id: int, score_item_id: int,
                  template_id: Optional[int]) -> Dict[str, Any]:
    """只拼必要文本：项目基信息 + 评分要求 + 模板框架（不含原始招标全文/资质/报价）。"""
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")
    item = _score_item(db, tenant_id, score_item_id)
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == project_id).first())
    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""

    tpl_block = ""
    if template_id:
        detail = tlib.template_detail(db, tenant_id, template_id)
        usable = [s for s in detail["sections"] if s["generic"]][:4]
        tpl_block = "\n".join(f"【{s['title']}】\n{(s['body'] or '')[:400]}" for s in usable)

    system = ("你是投标方案编写助手。只依据用户提供的评分要求与模板框架写作，"
              "不得编造企业资质、证书、检测数据、设备型号、业绩或服务时限；"
              "缺失信息写「待确认」。输出中文商务书面语，分章节并标注与评分点的对应关系。")
    user = "\n".join([
        f"项目：{project.name}（编号 {project.code or '待确认'}）",
        f"评分项：{item.name}，满分 {float(item.max_score or 0)} 分",
        "评分要求原文：",
        req_text or "（未提供，需按招标原文核对）",
        "",
        "可参考的模板框架（只学结构与表达，不得照搬事实）：",
        tpl_block or "（未选模板）",
        "",
        "输出要求：给出章节标题、每章编写目标、主要内容、与评分点的对应关系、"
        "需要补充的真实材料清单、以及待人工确认项。",
    ])
    payload = f"[SYSTEM]\n{system}\n[USER]\n{user}"
    if len(payload) > MAX_PAYLOAD:
        payload = payload[:MAX_PAYLOAD] + "\n…（已截断）"

    flags = []
    if req_text:
        flags.append("含评分要求原文（非整份招标文件）")
    if tpl_block:
        flags.append("含历史模板片段（仅通用章节）")
    for word in ("营业执照", "审计报告", "身份证", "报价单", "银行账号"):
        if word in payload:
            flags.append(f"疑似含敏感词：{word}")
    return {"payload": payload, "system": system, "user": user,
            "flags": flags, "chars": len(payload)}


def _flags_for(text: str) -> List[str]:
    flags = []
    checks = [("整份招标文件", ("招标文件", "投标人须知", "评标办法")),
              ("企业资质材料", ("营业执照", "资质证书", "审计报告", "开户许可")),
              ("供应商报价", ("报价单", "报价明细", "成本价")),
              ("个人身份信息", ("身份证", "手机号", "社保")),
              ("历史项目专有信息", ("合同编号", "项目编号", "业绩"))]
    for label, words in checks:
        if any(w in text for w in words):
            flags.append(f"疑似包含：{label}")
    if "评分要求原文" in text or "评分项：" in text:
        flags.append("含评分要求（非整份招标文件）")
    if "可参考的模板框架" in text:
        flags.append("含历史模板片段（仅通用章节）")
    return flags


def create_preview(db: Session, tenant_id: int, *, project_id: int, score_item_id: int,
                   provider_id: int, template_id: Optional[int], user,
                   payload_text: Optional[str] = None,
                   model: Optional[str] = None) -> Dict[str, Any]:
    provider = (db.query(AiAuthoringProvider)
                .filter(AiAuthoringProvider.id == provider_id,
                        AiAuthoringProvider.tenant_id == tenant_id).first())
    if provider is None:
        raise LookupError("Provider 不存在或不属于当前租户")
    if not provider.enabled:
        raise ValueError("该 Provider 已停用")
    ok, why = validate_base_url(provider.base_url)
    if not ok:
        raise ValueError(f"Provider 地址未通过安全校验：{why}")

    built = build_payload(db, tenant_id, project_id, score_item_id, template_id)
    if payload_text is not None and payload_text.strip():
        # 用户在预览里编辑过正文：以编辑后的文本为准，重新计算哈希
        text = payload_text.strip()
        built = {"payload": text[:MAX_PAYLOAD], "chars": len(text),
                 "flags": _flags_for(text), "system": "", "user": ""}
    rid = uuid.uuid4().hex
    row = AiAuthoringRequest(
        request_id=rid, tenant_id=tenant_id, project_id=project_id,
        score_item_id=score_item_id, template_id=template_id,
        provider_id=provider_id, model=(model or provider.model),
        payload=built["payload"],
        payload_hash=hashlib.sha256(built["payload"].encode()).hexdigest(),
        status="pending", created_by=getattr(user, "username", ""),
        created_at=_now(),
        expires_at=(datetime.now() + timedelta(minutes=EXPIRES_MIN)).strftime("%Y-%m-%d %H:%M"))
    db.add(row)
    db.commit()
    return {"request_id": rid, "provider": provider.name, "model": provider.model,
            "payload": built["payload"], "chars": built["chars"],
            "flags": built["flags"], "expires_at": row.expires_at,
            "note": "确认后才会发送；取消不产生任何外部调用。"}


def cancel_request(db: Session, tenant_id: int, request_id: str) -> Dict[str, Any]:
    row = (db.query(AiAuthoringRequest)
           .filter(AiAuthoringRequest.request_id == request_id,
                   AiAuthoringRequest.tenant_id == tenant_id).first())
    if row is None:
        raise LookupError("请求不存在")
    if row.status == "pending":
        row.status = "cancelled"
        db.commit()
    return {"request_id": request_id, "status": row.status,
            "external_called": False}


def _call_provider(provider: AiAuthoringProvider, payload: str,
                   model: str) -> Tuple[bool, str, str]:
    api_key = decrypt_key(provider.api_key_enc)
    url = provider.base_url.rstrip("/") + "/chat/completions"
    parts = payload.split("[USER]", 1)
    system = parts[0].replace("[SYSTEM]", "").strip()
    user = parts[1].strip() if len(parts) > 1 else payload
    body = {"model": model, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": user}], "temperature": 0.3}
    try:
        with httpx.Client(timeout=provider.timeout_s or 60) as client:
            r = client.post(url, json=body, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"})
        if r.status_code in (401, 403):
            return False, "", "API Key 无效或无权限（401/403）"
        if r.status_code == 429:
            return False, "", "Provider 限流（429），请稍后重试"
        if r.status_code >= 500:
            return False, "", f"Provider 服务异常（{r.status_code}）"
        if r.status_code >= 400:
            return False, "", f"Provider 返回 {r.status_code}"
        try:
            data = r.json()
        except ValueError:
            return False, "", "Provider 响应不是合法 JSON"
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        if not text:
            return False, "", "Provider 返回为空或格式异常"
        return True, text, ""
    except httpx.TimeoutException:
        return False, "", "Provider 调用超时"
    except Exception as exc:  # noqa: BLE001
        return False, "", f"Provider 调用失败：{type(exc).__name__}"


def run_request(db: Session, tenant_id: int, *, request_id: str, confirmed: bool,
                user, model: Optional[str] = None,
                payload_text: Optional[str] = None) -> Dict[str, Any]:
    row = (db.query(AiAuthoringRequest)
           .filter(AiAuthoringRequest.request_id == request_id,
                   AiAuthoringRequest.tenant_id == tenant_id).first())
    if row is None:
        raise LookupError("请求不存在")
    if not confirmed:
        raise ValueError("必须显式确认后才能发送")
    if row.status != "pending":
        raise ValueError(f"该请求已处理（{row.status}），请重新预览")
    if row.expires_at and datetime.strptime(row.expires_at, "%Y-%m-%d %H:%M") < datetime.now():
        row.status = "cancelled"
        db.commit()
        raise ValueError("授权已过期，请重新预览")

    # 服务端校验：模型与授权时一致；若前端提交了正文，必须与授权哈希一致
    if model and model != row.model:
        raise ValueError("模型与授权时不一致，请重新生成预览并获得授权")
    if payload_text is not None:
        sent_hash = hashlib.sha256(payload_text.encode()).hexdigest()
        if sent_hash != row.payload_hash:
            raise ValueError("发送正文与授权内容不一致，请重新预览并确认")

    provider = (db.query(AiAuthoringProvider)
                .filter(AiAuthoringProvider.id == row.provider_id,
                        AiAuthoringProvider.tenant_id == tenant_id).first())
    if provider is None:
        raise LookupError("Provider 已被删除")
    # REPAIR-43：预览时校验过 enabled，但"预览后停用、再点执行"会绕过它。
    # 发送前必须重新校验，否则停用的 Provider 仍会被调用。
    if not provider.enabled:
        raise ValueError("该 Provider 已停用，无法发送请求")
    ok2, why = validate_base_url(provider.base_url)
    if not ok2:
        raise ValueError(f"Provider 地址未通过安全校验：{why}")

    ok, text, err = _call_provider(provider, row.payload, row.model or provider.model)
    if not ok:
        row.status = "failed"
        row.error = err
        db.commit()
        raise ValueError(err)

    # 结果只写新版本草稿，不覆盖已审核内容
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.tenant_id == tenant_id,
                    WorkbenchTask.biz_project_id == row.project_id,
                    WorkbenchTask.score_item_id == row.score_item_id).first())
    if task is None:
        task = WorkbenchTask(tenant_id=tenant_id, biz_project_id=row.project_id,
                             score_item_id=row.score_item_id, title="AI 生成草稿",
                             status="draft", version=1,
                             created_at=_now(), updated_at=_now())
        db.add(task)
        db.flush()
    task.content = text
    task.status = "draft"
    task.version = int(task.version or 1) + 1
    task.updated_at = _now()
    db.add(WorkbenchTaskVersion(tenant_id=tenant_id, task_id=task.id,
                                version=task.version, content=text,
                                status="draft",
                                saved_by=getattr(user, "username", ""),
                                saved_at=_now()))
    row.status = "sent"
    row.result_chars = len(text)
    db.commit()

    gate = {}
    try:
        import quality_analysis as qa

        gate = qa.gate(db, tenant_id, task.id)
    except Exception:  # noqa: BLE001
        gate = {}

    return {"status": "sent", "task_id": task.id, "version": task.version,
            "content": text, "chars": len(text),
            "provider": provider.name, "model": row.model,
            "quality": gate.get("quality"), "needs_rewrite": gate.get("needs_rewrite", False),
            "quality_hint": gate.get("hint", ""),
            "note": "AI 结果为新草稿，需人工核对后提交审核"}
