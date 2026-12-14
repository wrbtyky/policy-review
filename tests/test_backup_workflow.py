"""Execute the actual bash control flow with isolated fake external commands."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def linux_path(path: Path) -> str:
    absolute = path.resolve().as_posix()
    if os.name == "nt":
        return f"/mnt/{absolute[0].lower()}{absolute[2:]}"
    return absolute


def run_backup(tmp_path: Path, failure: str, *, cleanup=True):
    if os.name == "nt":
        if not shutil.which("wsl.exe"):
            pytest.skip("Bash/WSL required for the backup workflow contract")
        bash = ["wsl.exe", "--exec", "bash", "-c"]
    else:
        if not shutil.which("bash") or not shutil.which("flock"):
            pytest.skip("Linux bash and flock required for the backup workflow contract")
        bash = ["bash", "-c"]
    sandbox = linux_path(tmp_path)
    for name in ("bin", "state", "app"):
        (tmp_path / name).mkdir()
    (tmp_path / "app" / ".env.production").write_text("SYNTHETIC_CONFIG=1\n")
    (tmp_path / "app" / "docker-compose.yml").write_text("# synthetic only\n")
    (tmp_path / "password").write_text("not-a-real-repository-password")
    config = {
        "POLICY_REVIEW_DIR": f"{sandbox}/app",
        "HERMES_CUSTOMERS_DIR": f"{sandbox}/no-customers",
        "LOCAL_RESTIC_REPOSITORY": "local",
        "R2_RESTIC_REPOSITORY": "r2",
        "RESTIC_PASSWORD_FILE": f"{sandbox}/password",
        "AWS_ACCESS_KEY_ID": "synthetic",
        "AWS_SECRET_ACCESS_KEY": "synthetic",
    }
    (tmp_path / "config").write_text(
        "\n".join(f"{key}={shlex.quote(value)}" for key, value in config.items()),
        newline="\n",
    )
    original = (ROOT / "ops/backup/policy-review-backup").read_text(encoding="utf-8")
    original = original.replace("/etc/policy-review/backup.env", f"{sandbox}/config")
    original = original.replace("/var/lib/policy-review-backup", f"{sandbox}/state")
    original = original.replace(
        "/usr/local/lib/policy-review/snapshot_policy.py",
        linux_path(ROOT / "ops/backup/snapshot_policy.py"),
    )
    original = original.replace(
        "/usr/local/lib/policy-review/verify_dump.sh", f"{sandbox}/bin/verify-dump"
    )
    (tmp_path / "backup").write_text(original, encoding="utf-8", newline="\n")
    fake_source = (ROOT / "tests/fixtures/backup_commands.py").read_text(encoding="utf-8")
    for name in ("restic", "docker", "hostname", "verify-dump"):
        fake = tmp_path / "bin" / name
        fake.write_text("#!/usr/bin/env python3\n" + fake_source, encoding="utf-8", newline="\n")
        fake.chmod(0o700)
    command = (
        f"chmod 700 {shlex.quote(sandbox)}/bin/* && "
        f"env BACKUP_TEST_ROOT={shlex.quote(sandbox)} "
        f"BACKUP_TEST_FAILURE={shlex.quote(failure)} "
        f'PATH={shlex.quote(sandbox + "/bin")}:"$PATH" '
        f"bash {shlex.quote(sandbox + '/backup')} "
        + ("--cleanup-pre-deploy" if cleanup else "--reason scheduled")
    )
    result = subprocess.run(bash + [command], capture_output=True, timeout=30)
    events_file = tmp_path / "events.jsonl"
    events = (
        [json.loads(line) for line in events_file.read_text().splitlines()]
        if events_file.exists()
        else []
    )
    return result, events


@pytest.mark.parametrize("failure", ["r2:check", "r2:restore", "r2:manifest", "r2:verify"])
def test_failed_remote_verification_never_deletes_either_repository(tmp_path, failure):
    result, events = run_backup(tmp_path, failure)
    assert result.returncode != 0
    assert any(event["action"] == "verify" and event["repo"] == "local" for event in events)
    assert not any(event["action"] in {"forget", "prune"} for event in events)


def test_predeploy_cleanup_verifies_exact_rollback_snapshot_in_both_repositories_first(tmp_path):
    result, events = run_backup(tmp_path, "")
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    first_delete = next(index for index, event in enumerate(events) if event["action"] == "forget")
    for repository in ("local", "r2"):
        assert any(
            event["action"] == "verify" and event["repo"] == repository
            for event in events[:first_delete]
        )
        restored = [
            event["snapshot"]
            for event in events
            if event["action"] == "restore" and event["repo"] == repository
        ]
        assert restored == [f"{3:064x}"]
        deleted = [
            event["snapshot"]
            for event in events
            if event["action"] == "forget" and event["repo"] == repository
        ]
        assert deleted == [f"{1:064x}", f"{2:064x}"]


def test_failed_remote_upload_preserves_all_old_backups(tmp_path):
    result, events = run_backup(tmp_path, "r2:backup", cleanup=False)
    assert result.returncode != 0
    assert [event["repo"] for event in events if event["action"] == "backup"] == ["local", "r2"]
    assert not any(event["action"] in {"forget", "prune"} for event in events)


def test_scheduled_expiration_only_deletes_expired_ids_after_both_restores(tmp_path):
    result, events = run_backup(tmp_path, "", cleanup=False)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    deleted = [
        (event["repo"], event["snapshot"]) for event in events if event["action"] == "forget"
    ]
    assert deleted == [("local", f"{1:064x}"), ("r2", f"{1:064x}")]
    first_delete = next(index for index, event in enumerate(events) if event["action"] == "forget")
    assert {event["repo"] for event in events[:first_delete] if event["action"] == "verify"} == {
        "local",
        "r2",
    }
