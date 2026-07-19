from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_release_attaches_verifiable_source_archive() -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "git archive --format=zip" in workflow
    assert 'sha256sum "$ARCHIVE"' in workflow
    assert '"policy-review-${GITHUB_REF_NAME}-source.zip"' in workflow
    assert '"policy-review-${GITHUB_REF_NAME}-source.zip.sha256"' in workflow
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" "origin/main"' in workflow


def test_deploy_requires_matching_source_files_to_be_installed_first() -> None:
    workflow = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")

    assert "source_files_installed:" in workflow
    assert '[[ "$SOURCE_FILES_INSTALLED" == "true" ]]' in workflow

    deploy_script = (ROOT / "ops/deploy/policy-review-deploy").read_text(encoding="utf-8")
    assert 'SOURCE_VERSION != "$EXPECTED_SOURCE_VERSION"' in deploy_script
