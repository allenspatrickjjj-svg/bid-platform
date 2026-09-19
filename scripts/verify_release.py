"""Validate the repository version and an optional release tag.

This script uses only the Python standard library so GitHub Actions can run it
before installing project dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
API_VERSION = re.compile(r'\bversion\s*=\s*["\']([^"\']+)["\']')


def validate_release(repo_root: Path, tag: str | None = None) -> str:
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    if not SEMVER.fullmatch(version):
        raise ValueError(f"VERSION must be strict SemVer (x.y.z), got: {version!r}")

    package = json.loads(
        (repo_root / "frontend" / "package.json").read_text(encoding="utf-8")
    )
    frontend_version = str(package.get("version", "")).strip()
    if frontend_version != version:
        raise ValueError(
            f"frontend/package.json version {frontend_version!r} != VERSION {version!r}"
        )

    main_source = (repo_root / "backend" / "main.py").read_text(encoding="utf-8")
    match = API_VERSION.search(main_source)
    if match is None:
        raise ValueError("backend/main.py FastAPI version was not found")
    if match.group(1) != version:
        raise ValueError(
            f"backend/main.py version {match.group(1)!r} != VERSION {version!r}"
        )

    if tag is not None and tag != f"v{version}":
        raise ValueError(f"release tag {tag!r} must equal 'v{version}'")

    changelog = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{version}]" not in changelog:
        raise ValueError(f"CHANGELOG.md has no section for version {version}")

    return version


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Tag to validate, for example v1.0.0")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root (defaults to the parent of scripts/)",
    )
    args = parser.parse_args()

    try:
        version = validate_release(args.repo_root.resolve(), args.tag)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    print(f"release contract valid: v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
