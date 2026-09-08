"""稳健 JSON 响应（V1.0-25）。

背景：真实浏览器回归发现 `GET /api/tenants/{tid}/jobs` 偶发 500：
`UnicodeEncodeError: 'utf-8' codec can't encode character '\\udca1'`。
外部 AI 回传 / 历史入库的结果文本中可能夹带孤立代理字符（lone surrogate，
U+D800–U+DFFF 未配对），标准 json.dumps(ensure_ascii=False) 在 UTF-8 编码阶段
直接抛错，导致整个接口 500、前端取不到数据。

策略：
- 正常路径与 FastAPI 默认完全一致（json.dumps + UTF-8），零额外开销；
- 仅当编码抛出 UnicodeEncodeError 时，递归把孤立代理替换为 U+FFFD
  （替换字符，不丢结构、不泄露、不伪造内容），重试编码。
- 对所有端点统一生效（在 FastAPI(default_response_class=) 配置）。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi.responses import JSONResponse

_REPLACEMENT = "\ufffd"


def _sanitize(obj: Any) -> Any:
    """递归把字符串里的孤立代理字符替换为 U+FFFD（仅回退路径调用）。"""
    if isinstance(obj, str):
        return obj.encode("utf-8", "replace").decode("utf-8", "replace")
    if isinstance(obj, dict):
        return {_sanitize(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    return obj


class SafeJSONResponse(JSONResponse):
    """JSON 响应：编码遇到孤立代理时自动净化重试，避免 500。"""

    def render(self, content: Any) -> bytes:
        try:
            # 正常路径：与 FastAPI 默认一致（ensure_ascii=False）
            return json.dumps(
                content,
                ensure_ascii=False,
                allow_nan=False,
                indent=None,
                separators=(",", ":"),
            ).encode("utf-8")
        except UnicodeEncodeError:
            # 极少数历史/外部数据夹带孤立代理：净化后重试（U+FFFD 替换）
            return json.dumps(
                _sanitize(content),
                ensure_ascii=False,
                allow_nan=False,
                indent=None,
                separators=(",", ":"),
            ).encode("utf-8", "replace")
