"""Verify a release tag matches both backend and frontend project versions."""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def validate_release_version(
    tag: str,
    pyproject_path: Path = ROOT / "pyproject.toml",
    package_path: Path = ROOT / "apps" / "web" / "package.json",
) -> str:
    with pyproject_path.open("rb") as source:
        backend_version = str(tomllib.load(source)["project"]["version"])
    frontend_version = str(json.loads(package_path.read_text(encoding="utf-8"))["version"])

    expected_tag = f"v{backend_version}"
    if tag != expected_tag:
        raise ValueError(f"release tag {tag!r} must equal {expected_tag!r}")
    if frontend_version != backend_version:
        raise ValueError(
            f"frontend version {frontend_version!r} must equal backend version {backend_version!r}"
        )
    return backend_version


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: check_release_version.py vX.Y.Z", file=sys.stderr)
        return 2
    try:
        version = validate_release_version(sys.argv[1])
    except (KeyError, OSError, ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"release version check failed: {exc}", file=sys.stderr)
        return 1
    print(f"release version check passed: v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
