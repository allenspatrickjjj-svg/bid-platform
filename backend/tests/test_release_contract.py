"""Phase 17.1 release automation contract tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "verify_release.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_release", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _minimal_repo(tmp_path: Path, *, version: str = "1.1.0") -> Path:
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{version}]\n", encoding="utf-8"
    )
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"version": version}), encoding="utf-8"
    )
    (tmp_path / "backend" / "main.py").write_text(
        f'app = FastAPI(version="{version}")\n', encoding="utf-8"
    )
    return tmp_path


def test_repository_release_contract_is_consistent():
    module = _load_module()
    # VERSION 已封印为 1.4.0（v1.4.0 标签）；断言须与 canonical 值一致，不得削弱校验。
    assert module.validate_release(REPO_ROOT, "v1.4.0") == "1.4.0"


@pytest.mark.parametrize("version", ["1", "1.0", "01.0.0", "1.0.0-rc1", "v1.0.0"])
def test_rejects_non_strict_semver(tmp_path, version):
    module = _load_module()
    repo = _minimal_repo(tmp_path, version=version)
    with pytest.raises(ValueError, match="strict SemVer"):
        module.validate_release(repo)


def test_rejects_frontend_version_drift(tmp_path):
    module = _load_module()
    repo = _minimal_repo(tmp_path)
    (repo / "frontend" / "package.json").write_text(
        json.dumps({"version": "1.0.1"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="package.json"):
        module.validate_release(repo)


def test_rejects_backend_version_drift(tmp_path):
    module = _load_module()
    repo = _minimal_repo(tmp_path)
    (repo / "backend" / "main.py").write_text(
        'app = FastAPI(version="1.0.1")\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="backend/main.py"):
        module.validate_release(repo)


def test_rejects_tag_version_drift(tmp_path):
    module = _load_module()
    repo = _minimal_repo(tmp_path)
    with pytest.raises(ValueError, match="release tag"):
        module.validate_release(repo, "v1.0.1")


def test_rejects_missing_changelog_version(tmp_path):
    module = _load_module()
    repo = _minimal_repo(tmp_path)
    (repo / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    with pytest.raises(ValueError, match="CHANGELOG"):
        module.validate_release(repo)
