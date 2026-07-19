from pathlib import Path

import pytest

from scripts.check_release_version import validate_release_version


def _write_versions(root: Path, backend: str, frontend: str) -> tuple[Path, Path]:
    pyproject = root / "pyproject.toml"
    package = root / "package.json"
    pyproject.write_text(f'[project]\nversion = "{backend}"\n', encoding="utf-8")
    package.write_text(f'{{"version":"{frontend}"}}', encoding="utf-8")
    return pyproject, package


def test_release_version_requires_matching_tag_and_projects(tmp_path: Path) -> None:
    pyproject, package = _write_versions(tmp_path, "0.6.1", "0.6.1")

    assert validate_release_version("v0.6.1", pyproject, package) == "0.6.1"

    with pytest.raises(ValueError, match="release tag"):
        validate_release_version("v0.6.0", pyproject, package)


def test_release_version_rejects_frontend_drift(tmp_path: Path) -> None:
    pyproject, package = _write_versions(tmp_path, "0.6.1", "0.6.0")

    with pytest.raises(ValueError, match="frontend version"):
        validate_release_version("v0.6.1", pyproject, package)
