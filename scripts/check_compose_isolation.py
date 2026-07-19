"""Statically verify that production services receive only their required secrets."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.production.example",
            "config",
            "--format",
            "json",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    services = json.loads(result.stdout)["services"]
    environments = {
        name: set((service.get("environment") or {}).keys())
        for name, service in services.items()
    }

    assert "redis" not in services
    assert environments["caddy"] == {"APP_DOMAIN"}
    assert environments["migrate"] == {"ALEMBIC_DATABASE_URL"}

    worker_forbidden = {
        "APP_ADMIN_PASSWORD",
        "APP_SESSION_SECRET",
        "APP_TOTP_SECRET",
        "APP_AI_LICENSE_SECRET",
        "HERMES_SERVICE_TOKEN",
    }
    assert not environments["worker"] & worker_forbidden

    caddy_forbidden = {
        "POSTGRES_PASSWORD",
        "APP_ADMIN_PASSWORD",
        "APP_SESSION_SECRET",
        "HERMES_CRM_SERVICE_TOKEN",
        "HERMES_SERVICE_TOKEN",
    }
    assert not environments["caddy"] & caddy_forbidden

    web = services["web"]
    assert web.get("user") == "101:101"
    assert web.get("read_only") is True
    assert "ALL" in (web.get("cap_drop") or [])
    assert any("127.0.0.1:8080" in item for item in web["healthcheck"]["test"])
    print("Compose secret isolation check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
