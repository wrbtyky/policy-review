from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPLOY_SCRIPT = ROOT / "ops" / "deploy" / "policy-review-deploy"
OLD_API = "ghcr.io/example/policy-review-api@sha256:" + "1" * 64
OLD_WEB = "ghcr.io/example/policy-review-web@sha256:" + "2" * 64
NEW_API = "ghcr.io/example/policy-review-api@sha256:" + "3" * 64
NEW_WEB = "ghcr.io/example/policy-review-web@sha256:" + "4" * 64


@pytest.mark.skipif(
    os.name == "nt" or shutil.which("flock") is None,
    reason="deployment script requires Linux flock (exercised by Linux CI)",
)
def test_failed_release_rolls_back_without_running_old_migration(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "docker-compose.yml").write_text("name: policy-review\n", encoding="utf-8")
    (app_dir / ".env.production").write_text(
        "\n".join(
            [
                "APP_DOMAIN=review.example.invalid",
                f"POLICY_REVIEW_API_IMAGE={OLD_API}",
                f"POLICY_REVIEW_WEB_IMAGE={OLD_WEB}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (app_dir / "pyproject.toml").write_text(
        '[project]\nversion = "0.6.0"\n', encoding="utf-8"
    )
    (app_dir / ".release-current").write_text(
        "\n".join(
            [
                "RELEASE_VERSION=v0.5.1",
                f"POLICY_REVIEW_API_IMAGE={OLD_API}",
                f"POLICY_REVIEW_WEB_IMAGE={OLD_WEB}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    curl_count = tmp_path / "curl.count"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        """#!/usr/bin/env bash
count=0
[[ -f $CURL_COUNT ]] && count=$(cat "$CURL_COUNT")
count=$((count + 1))
printf '%s' "$count" > "$CURL_COUNT"
[[ $count -ge 2 ]]
""",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    fake_backup = tmp_path / "backup"
    fake_backup.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    fake_backup.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "DOCKER_LOG": str(docker_log),
        "CURL_COUNT": str(curl_count),
        "POLICY_REVIEW_APP_DIR": str(app_dir),
        "POLICY_REVIEW_LOCK_FILE": str(tmp_path / "deploy.lock"),
        "POLICY_REVIEW_BACKUP_COMMAND": str(fake_backup),
        "POLICY_REVIEW_HEALTH_ATTEMPTS": "1",
        "POLICY_REVIEW_HEALTH_DELAY_SECONDS": "0",
    }
    result = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT), "v0.6.0", NEW_API, NEW_WEB],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "已回滚到：v0.5.1" in result.stdout
    docker_calls = docker_log.read_text(encoding="utf-8")
    assert docker_calls.count("compose --env-file .env.production run --rm migrate") == 1
    env_text = (app_dir / ".env.production").read_text(encoding="utf-8")
    assert f"POLICY_REVIEW_API_IMAGE={OLD_API}" in env_text
    assert f"POLICY_REVIEW_WEB_IMAGE={OLD_WEB}" in env_text
    state_text = (app_dir / ".release-current").read_text(encoding="utf-8")
    assert "RELEASE_VERSION=v0.5.1" in state_text


@pytest.mark.skipif(
    os.name == "nt" or shutil.which("flock") is None,
    reason="deployment script requires Linux flock (exercised by Linux CI)",
)
def test_failed_v063_release_never_rolls_back_across_tenant_migration(
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "docker-compose.yml").write_text(
        "name: policy-review\n", encoding="utf-8"
    )
    (app_dir / ".env.production").write_text(
        "\n".join(
            [
                "APP_DOMAIN=review.example.invalid",
                f"POLICY_REVIEW_API_IMAGE={OLD_API}",
                f"POLICY_REVIEW_WEB_IMAGE={OLD_WEB}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (app_dir / "pyproject.toml").write_text(
        '[project]\nversion = "0.6.3"\n', encoding="utf-8"
    )
    original_state = "\n".join(
        [
            "RELEASE_VERSION=v0.6.2",
            f"POLICY_REVIEW_API_IMAGE={OLD_API}",
            f"POLICY_REVIEW_WEB_IMAGE={OLD_WEB}",
        ]
    ) + "\n"
    (app_dir / ".release-current").write_text(original_state, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    fake_curl = fake_bin / "curl"
    fake_curl.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    fake_curl.chmod(0o755)

    fake_backup = tmp_path / "backup"
    fake_backup.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    fake_backup.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "DOCKER_LOG": str(docker_log),
        "POLICY_REVIEW_APP_DIR": str(app_dir),
        "POLICY_REVIEW_LOCK_FILE": str(tmp_path / "deploy.lock"),
        "POLICY_REVIEW_BACKUP_COMMAND": str(fake_backup),
        "POLICY_REVIEW_HEALTH_ATTEMPTS": "1",
        "POLICY_REVIEW_HEALTH_DELAY_SECONDS": "0",
    }
    result = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT), "v0.6.3", NEW_API, NEW_WEB],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 71
    assert "禁止仅回滚应用到 v0.6.2" in result.stderr
    docker_calls = docker_log.read_text(encoding="utf-8")
    assert docker_calls.count("compose --env-file .env.production run --rm migrate") == 1
    assert OLD_API not in docker_calls
    assert OLD_WEB not in docker_calls
    env_text = (app_dir / ".env.production").read_text(encoding="utf-8")
    assert f"POLICY_REVIEW_API_IMAGE={NEW_API}" in env_text
    assert f"POLICY_REVIEW_WEB_IMAGE={NEW_WEB}" in env_text
    assert (app_dir / ".release-current").read_text(encoding="utf-8") == original_state
