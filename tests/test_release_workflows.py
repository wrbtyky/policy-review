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


def test_release_injects_version_and_release_timestamp_into_both_images() -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "APP_RELEASED_AT=${{ steps.release_meta.outputs.released_at }}" in workflow
    assert "VITE_APP_VERSION=${{ steps.release_meta.outputs.version }}" in workflow
    assert '"releasedAt": os.environ["RELEASED_AT"]' in workflow


def test_predeploy_backups_keep_only_latest_rollback_snapshot() -> None:
    backup = (ROOT / "ops/backup/policy-review-backup").read_text(encoding="utf-8")
    deploy = (ROOT / "ops/deploy/policy-review-deploy").read_text(encoding="utf-8")

    assert 'forget "$id"' in backup
    assert '--host "$HOST"' in backup
    assert 'python3 "$POLICY_HELPER"' in backup
    assert backup.index('verify_repository "$R2_RESTIC_REPOSITORY"') < backup.index(
        'cleanup_predeploy_repo "$LOCAL_RESTIC_REPOSITORY"'
    )
    assert "--cleanup-pre-deploy" in backup
    assert "if [[ $REASON != pre-deploy ]]" in backup
    assert '"$BACKUP_COMMAND" --cleanup-pre-deploy' in deploy
    assert "cleanup_old_manual_backups" in deploy
    assert "resolved_root == /var/backups/policy-review-manual ]] || return 64" in deploy
    assert r"\( -type d -o -type f \) -name" in deploy
    assert 'old_backup == "$resolved_root"/before-v* ]] || return 64' in deploy
    assert 'for old_backup in "${backups[@]:1}"' in deploy
    assert deploy.index("wait_ready; then") < deploy.index('"$BACKUP_COMMAND" --cleanup-pre-deploy')
