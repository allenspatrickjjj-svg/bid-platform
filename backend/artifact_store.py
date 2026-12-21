"""Phase 36 artifact storage boundary."""
from __future__ import annotations

import hashlib
import os
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

from config import get_settings


class ArtifactStoreError(Exception):
    pass


class ArtifactStore(ABC):
    @abstractmethod
    def put_once(self, tenant_id: int, key: str, data: bytes) -> tuple[str, int]: ...

    @abstractmethod
    def read_verified(self, tenant_id: int, key: str, expected_sha256: str) -> bytes: ...


class LocalArtifactStore(ArtifactStore):
    def __init__(self, root: str | Path | None = None):
        # 构造只解析根路径，不创建目录：读取/删除路径与纯路径组合必须零副作用。
        # 目录只在真正写入时由 put_once() 按需创建（path.parent.mkdir(parents=True)）。
        self.root = Path(root or get_settings().bid_artifact_root).resolve()

    def _path(self, tenant_id: int, key: str) -> Path:
        if tenant_id <= 0 or Path(key).is_absolute() or ".." in Path(key).parts:
            raise ArtifactStoreError("invalid artifact key")
        tenant_root = (self.root / f"tenant-{tenant_id}").resolve()
        path = (tenant_root / key).resolve()
        if tenant_root != path and tenant_root not in path.parents:
            raise ArtifactStoreError("artifact path escapes tenant namespace")
        return path

    def put_once(self, tenant_id: int, key: str, data: bytes) -> tuple[str, int]:
        path = self._path(tenant_id, key)
        if path.exists():
            raise ArtifactStoreError("artifact already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        fd, tmp_name = tempfile.mkstemp(prefix=".artifact-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            path.unlink(missing_ok=True)
            raise ArtifactStoreError("artifact digest verification failed")
        return digest, len(data)

    def read_verified(self, tenant_id: int, key: str, expected_sha256: str) -> bytes:
        try:
            data = self._path(tenant_id, key).read_bytes()
        except FileNotFoundError as exc:
            # missing binary → fail closed as store error (no fabricated evidence)
            raise ArtifactStoreError("artifact binary missing") from exc
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ArtifactStoreError("artifact digest mismatch")
        return data

    def delete_if_exists(self, tenant_id: int, key: str) -> None:
        self._path(tenant_id, key).unlink(missing_ok=True)
