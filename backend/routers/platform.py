"""Phase 13.3 — AI 平台管理界面 REST（只读）。

- ``GET /api/platform/ai-config``：AI 分层装配现状（Provider / Model / Routing /
  Adapter），仅 admin 可读。
- 密钥仅回报引用名与配置状态，**绝不返回密钥值**；本路由不写任何状态。
"""
from fastapi import APIRouter, Depends, HTTPException

from auth import require_admin
from platform_console import PlatformConsoleError, ai_platform_snapshot

router = APIRouter(prefix="/api/platform", tags=["platform"])


@router.get("/ai-config")
def get_ai_platform_config(user=Depends(require_admin)):
    """只读返回 AI 平台装配快照（admin 门禁；配置缺失时 503 如实上报）。"""
    try:
        return ai_platform_snapshot()
    except PlatformConsoleError as e:
        raise HTTPException(status_code=503, detail=str(e))
