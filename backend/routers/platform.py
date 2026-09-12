"""Phase 13.3 — AI 平台管理界面 REST。

- ``GET /api/platform/ai-config``：AI 分层装配现状（Provider / Model / Routing /
  Adapter），仅 admin 可读。
- ``POST /api/platform/ai-config/{kind}``：把 AI 平台配置写回磁盘
  （providers / models / routing），仅 admin 可写；密钥永不入库。
- 密钥仅回报引用名与配置状态，**绝不返回密钥值**；本路由写回时同样拒绝任何
  明文密钥（键名 + 值启发式双重拦截），只允许 ``api_key_ref`` 引用字符串。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_admin
from platform_console import (
    SAVEABLE_KINDS,
    PlatformConsoleError,
    SecretWriteRejected,
    ai_platform_snapshot,
    save_ai_config,
)

router = APIRouter(prefix="/api/platform", tags=["platform"])


class AIConfigWriteRequest(BaseModel):
    """写回负载：整份配置文件内容（如 ``{"providers": [...]}``）。"""

    payload: dict = Field(..., description="整份配置文件内容")


@router.get("/ai-config")
def get_ai_platform_config(user=Depends(require_admin)):
    """只读返回 AI 平台装配快照（admin 门禁；配置缺失时 503 如实上报）。"""
    try:
        return ai_platform_snapshot()
    except PlatformConsoleError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/ai-config/{kind}")
def update_ai_platform_config(
    kind: str, body: AIConfigWriteRequest, user=Depends(require_admin)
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
        return save_ai_config(kind, body.payload)
    except SecretWriteRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PlatformConsoleError as e:
        raise HTTPException(status_code=422, detail=str(e))
