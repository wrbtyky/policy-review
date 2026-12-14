"""Contract tests for v0.8.0 Mac mini Linux VM, Cloudflare Tunnel, multi-arch, and monitoring."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_release_workflow_builds_multi_arch_and_slim_bridge() -> None:
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "docker/setup-qemu-action@v3" in workflow
    assert "platforms: linux/amd64,linux/arm64" in workflow
    assert "file: Dockerfile.bridge" in workflow
    assert "policy-review-bridge" in workflow
    assert "enable-cache: true" in workflow


def test_dependabot_groups_minor_patch_and_ignores_major() -> None:
    cfg = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
    assert "groups:" in cfg
    assert "version-update:semver-major" in cfg
    assert "open-pull-requests-limit:" in cfg


def test_caddy_splits_upload_vs_json_body_limits_and_redacts_logs() -> None:
    for name in ("Caddyfile", "Caddyfile.tunnel"):
        content = (ROOT / name).read_text(encoding="utf-8")
        assert "handle /api/v1/review-jobs" in content
        assert "max_size 210MB" in content
        assert "max_size 2MB" in content
        assert "request>uri_query delete" in content
        assert "request>headers>Cookie delete" in content
    tunnel = (ROOT / "Caddyfile.tunnel").read_text(encoding="utf-8")
    assert "auto_https off" in tunnel
    assert "CF-Connecting-IP" in tunnel


def test_tunnel_compose_exposes_no_public_ports_and_uses_secret_files() -> None:
    compose = (ROOT / "docker-compose.tunnel.yml").read_text(encoding="utf-8")
    assert "ports: !reset []" in compose
    assert "cloudflared:" in compose
    assert "TUNNEL_TOKEN_FILE: /run/secrets/cloudflare_tunnel_token" in compose
    assert "HERMES_CRM_SERVICE_TOKEN_FILE: /run/secrets/hermes_crm_service_token" in compose
    assert "network_mode: !reset null" in compose


def test_slim_bridge_dockerfile_is_non_root_and_decoupled_from_ocr() -> None:
    dockerfile = (ROOT / "Dockerfile.bridge").read_text(encoding="utf-8")
    assert "USER 10001:10001" in dockerfile
    assert "tesseract" not in dockerfile
    assert "PyMuPDF" not in dockerfile
    assert "app.crm_bridge:app" in dockerfile


def test_dockerignore_excludes_private_directories() -> None:
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for entry in (".tmp", "tests/private", "docs/private", ".vite"):
        assert entry in ignore


def test_monitor_script_disk_check_and_run_checks(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "check_health_telegram", ROOT / "ops/monitoring/check_health_telegram.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.check_disk_free(str(tmp_path), 0.001) == []
    assert len(module.check_disk_free(str(tmp_path), 999_999.0)) == 1
    assert (
        module.run_checks({"MONITOR_DISK_PATH": str(tmp_path), "MONITOR_MIN_DISK_GB": "0.001"})
        == []
    )
