"""Secret Resolution 边界 — 只负责「取得 Secret」（TASK-005）。

当前唯一实现：EnvSecretResolver（env:NAME）。
vault: / file: 引用显式抛 SecretResolutionError（backend 未实现），
禁止读取任意文件 / 访问 Vault。

安全规则：
- Secret 值只存在于 Adapter → Transport 的 Authorization header 路径上，
  不进入日志 / 错误消息 / AIResponse / metadata；
- 错误消息只含引用前缀与变量名，绝不含解析出的值；
- 明文 API Key 在 Provider 实体层已被 TASK-002 校验拒绝。
"""
from __future__ import annotations

import os
from typing import Protocol

from ..entities import SECRET_REF_PATTERN
from ..errors import SecretResolutionError


class SecretResolver(Protocol):
    """Secret 解析协议：reference（env:/vault:/file:）→ Secret 值。"""

    def resolve(self, reference: str) -> str:
        ...  # pragma: no cover


class EnvSecretResolver:
    """环境变量 Secret Resolver（当前唯一安全的最小实现）。

    - env:NAME → os.environ[NAME]（缺失 → SecretResolutionError）
    - vault:* / file:* → SecretResolutionError（backend 未实现）
    - 非法格式 → SecretResolutionError
    """

    def resolve(self, reference: str) -> str:
        if not isinstance(reference, str) or not SECRET_REF_PATTERN.match(reference):
            raise SecretResolutionError(
                "invalid secret reference format; expected "
                "'env:<VAR>' / 'vault:<path>' / 'file:<path>'"
            )
        backend, _, name = reference.partition(":")
        if backend != "env":
            raise SecretResolutionError(
                f"secret backend {backend!r} is not implemented "
                "(only 'env:' references are supported in the current "
                "Secret Resolver)"
            )
        value = os.environ.get(name)
        if not value:
            raise SecretResolutionError(
                f"environment variable {name!r} is not set or empty"
            )
        return value
