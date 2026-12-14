"""Production-container smoke test using only synthetic invalid PDF bytes."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from app.config import get_settings
from app.db import SessionLocal
from app.models import ReviewJob
from app.services import sweep_temp_storage

BASE_URL = "http://127.0.0.1:8000"


def _upload(client: httpx.Client) -> dict:
    response = client.post(
        f"{BASE_URL}/api/v1/review-jobs",
        headers={"X-Policy-Review-Consent": "privacy-v4"},
        files={"files": ("synthetic-invalid.pdf", b"%PDF-1.7\ninvalid", "application/pdf")},
    )
    response.raise_for_status()
    return response.json()


def main() -> int:
    settings = get_settings()
    with httpx.Client(timeout=30) as client:
        login = client.post(
            f"{BASE_URL}/api/v1/auth/login",
            json={
                "username": os.environ["APP_ADMIN_USERNAME"],
                "password": os.environ["APP_ADMIN_PASSWORD"],
            },
        )
        login.raise_for_status()
        # Production cookies are Secure. The smoke test reaches the container's
        # private HTTP socket directly, so forward the signed cookie explicitly.
        client.headers["Cookie"] = login.headers["set-cookie"].split(";", 1)[0]

        failed_job = _upload(client)
        file_id = failed_job["files"][0]["id"]
        unlock = client.post(
            f"{BASE_URL}/api/v1/review-jobs/{failed_job['id']}/unlock",
            json={"passwords": {file_id: ""}},
        )
        unlock.raise_for_status()
        state = unlock.json()
        for _ in range(30):
            if state["status"] in {"failed", "completed", "awaiting_password"}:
                break
            time.sleep(0.2)
            state = client.get(
                f"{BASE_URL}/api/v1/review-jobs/{failed_job['id']}"
            ).json()
        assert state["status"] == "failed", state
        assert not (settings.temp_dir / failed_job["id"]).exists()

        abandoned_job = _upload(client)
        abandoned_dir = settings.temp_dir / abandoned_job["id"]
        assert abandoned_dir.exists()

    with SessionLocal() as db:
        row = db.get(ReviewJob, abandoned_job["id"])
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        result = sweep_temp_storage(db, settings)
        assert result["expired_jobs"] == 1
        assert db.get(ReviewJob, abandoned_job["id"]) is None

    assert not Path(abandoned_dir).exists()
    print("Production API container smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
