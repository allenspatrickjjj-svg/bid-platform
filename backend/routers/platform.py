"""Phase 13.3 — AI 平台管理界面 REST。

- ``GET /api/platform/ai-config``：AI 分层装配现状（Provider / Model / Routing /
  Adapter），仅 admin 可读。
- ``POST /api/platform/ai-config/{kind}``：把 AI 平台配置写回磁盘
  （providers / models / routing），仅 admin 可写；密钥永不入库。
- 密钥仅回报引用名与配置状态，**绝不返回密钥值**；本路由写回时同样拒绝任何
  明文密钥（键名 + 值启发式双重拦截），只允许 ``api_key_ref`` 引用字符串。
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_admin
from database import get_db
from sqlalchemy.orm import Session
from platform_console import (
    SAVEABLE_KINDS,
    PlatformConsoleError,
    SecretWriteRejected,
    ai_platform_snapshot,
    probe_provider_connectivity,
    save_ai_config,
)

router = APIRouter(prefix="/api/platform", tags=["platform"])


class AIConfigWriteRequest(BaseModel):
    """写回负载：整份配置文件内容（如 ``{"providers": [...]}``）。"""

    payload: dict = Field(..., description="整份配置文件内容")


class ProviderProbeRequest(BaseModel):
    """Provider 连通性探测请求。

    ``api_key`` 为**一次性**密钥：仅用于本次探测，绝不写回任何配置文件
    （平台红线：密钥永不入库）。省略时按 provider 的 ``api_key_ref`` 解析。
    """

    provider_id: str = Field(..., description="待探测的 Provider id")
    model: Optional[str] = Field(None, description="同时校验该模型名是否在可用列表中")
    base_url: Optional[str] = Field(None, description="临时覆盖 Base URL（不落盘）")
    api_key: Optional[str] = Field(None, description="一次性密钥，仅本次探测，绝不保存")


@router.get("/ai-config")
def get_ai_platform_config(user=Depends(require_admin)):
    """只读返回 AI 平台装配快照（admin 门禁；配置缺失时 503 如实上报）。"""
    try:
        return ai_platform_snapshot()
    except PlatformConsoleError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/ai-config/test-provider")
def test_provider_connection(
    body: ProviderProbeRequest, user=Depends(require_admin)
):
    """对指定 Provider 做一次真实连通性探测（不写任何配置）。

    一次探测同时验证 **Base URL / 密钥 / 模型名** 三者是否成立，解决
    「配置看着对但连不上」的排查盲区。密钥永不回显；``api_key`` 仅本次有效。
    """
    return probe_provider_connectivity(
        provider_id=body.provider_id,
        model=body.model,
        base_url=body.base_url,
        api_key=body.api_key,
    )


@router.post("/ai-config/{kind}")
def update_ai_platform_config(
    kind: str, body: AIConfigWriteRequest, user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """把指定种类的 AI 平台配置写回磁盘并热重载运行时。

    - 未知种类 → 404；
    - 含疑似明文密钥 → 400（密钥永不入库）；
    - 配置 Schema / 实体校验失败 → 422（不落盘）；
    - 成功 → 200 + 刷新后的快照。
    """
    if kind not in SAVEABLE_KINDS:
        raise HTTPException(status_code=404, detail=f"未知配置种类: {kind}")
    try:
        out = save_ai_config(kind, body.payload)
        # Phase 48：平台 AI 配置写回属安全相关操作 → 治理事件留痕。
        # **只记种类与载荷键名**；密钥在本路由已被拒绝入库，此处仍按字段名脱敏。
        from governance import _event
        _event(db, "platform.ai_config_updated", user.id, tenant=None,
               reason=f"kind={kind} keys={','.join(sorted(body.payload))[:200]}")
        db.commit()
        return out
    except SecretWriteRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PlatformConsoleError as e:
        raise HTTPException(status_code=422, detail=str(e))
