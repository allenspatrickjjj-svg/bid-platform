"""NEXT-05 发布来源契约：镜像 OCI labels / overlay 版本两件套 / CI build-args。

背景（C1/C2）：
- ``VERSION`` 与 ``frontend/package.json``、``backend/main.py`` 锁定在已封印的
  产品基线 ``1.4.0``（``scripts/verify_release.py`` 强制一致），不得用它反推
  部署版本。
- 部署候选版本以 ``BID_BUILD_VERSION`` 为唯一来源，镜像构建时通过 build-arg
  写入 OCI labels（``version`` / ``revision`` / ``created``），
  使「源码 commit → 镜像 digest → 实例 → DB revision」可追溯。
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"
OVERLAY = REPO_ROOT / "deploy" / "local-prod" / "compose.release.yml"
DOCKER_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docker-build.yml"


def test_dockerfile_declares_oci_provenance_labels():
    text = DOCKERFILE.read_text(encoding="utf-8")
    for arg in ("BID_BUILD_VERSION", "BID_BUILD_COMMIT", "BID_BUILD_CREATED"):
        assert re.search(rf"^ARG\s+{arg}=unknown\s*$", text, re.M), arg
    for label in (
        'org.opencontainers.image.version="${BID_BUILD_VERSION}"',
        'org.opencontainers.image.revision="${BID_BUILD_COMMIT}"',
        'org.opencontainers.image.created="${BID_BUILD_CREATED}"',
    ):
        assert label in text, label


def test_image_does_not_bundle_version_file():
    """镜像内不得带 VERSION，否则 platform_info 会回落到 1.4.0 而非 env。"""
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    copy_lines = [ln.strip() for ln in lines if ln.strip().upper().startswith("COPY")]
    assert not any(re.search(r"\bVERSION\b", ln) for ln in copy_lines)


def test_release_overlay_version_pair_is_well_formed():
    text = OVERLAY.read_text(encoding="utf-8")
    version = re.search(r'BID_BUILD_VERSION:\s*"([^"]+)"', text)
    commit = re.search(r'BID_BUILD_COMMIT:\s*"([^"]+)"', text)
    assert version is not None, "overlay 缺少 BID_BUILD_VERSION"
    assert commit is not None, "overlay 缺少 BID_BUILD_COMMIT"
    assert re.fullmatch(
        r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", version.group(1)
    ), version.group(1)
    assert re.fullmatch(r"[0-9a-f]{7,40}", commit.group(1)), commit.group(1)


def test_ci_docker_workflow_passes_provenance_build_args():
    text = DOCKER_WORKFLOW.read_text(encoding="utf-8")
    assert "BID_BUILD_VERSION=" in text
    assert "BID_BUILD_COMMIT=${{ github.sha }}" in text
