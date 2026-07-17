from __future__ import annotations

import tempfile
from datetime import UTC, datetime

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .config import Settings
from .models import WorkerHeartbeat

MAINTENANCE_SERVICE = "maintenance"


def liveness_status() -> dict[str, str]:
    """Process-only liveness check; it deliberately performs no I/O."""
    return {"status": "ok"}


def record_worker_heartbeat(
    db: Session,
    *,
    healthy: bool,
    now: datetime | None = None,
) -> None:
    current = now or datetime.now(UTC)
    heartbeat = db.get(WorkerHeartbeat, MAINTENANCE_SERVICE)
    if heartbeat is None:
        heartbeat = WorkerHeartbeat(service_name=MAINTENANCE_SERVICE)
        db.add(heartbeat)
    heartbeat.last_seen_at = current
    heartbeat.details_json = {"status": "ok" if healthy else "error"}
    db.commit()


def readiness_status(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> tuple[dict[str, object], bool]:
    """Return a minimal readiness payload and whether all required checks passed."""
    checks: dict[str, str] = {
        "database": "error",
        "schema": "error",
        "temporaryStorage": "error",
        "worker": "error",
    }
    current = now or datetime.now(UTC)

    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
        schema = inspect(db.get_bind())
        required = {"review_jobs", "worker_heartbeats"}
        if all(schema.has_table(table) for table in required):
            checks["schema"] = "ok"
    except Exception:
        db.rollback()

    try:
        settings.temp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".readiness-", dir=settings.temp_dir, delete=True
        ) as probe:
            probe.write(b"ok")
            probe.flush()
        checks["temporaryStorage"] = "ok"
    except OSError:
        pass

    try:
        heartbeat = db.get(WorkerHeartbeat, MAINTENANCE_SERVICE)
        if heartbeat is not None:
            last_seen = heartbeat.last_seen_at
            if last_seen.tzinfo is None:
                last_seen = last_seen.replace(tzinfo=UTC)
            age_seconds = (current - last_seen).total_seconds()
            if (
                age_seconds <= settings.worker_heartbeat_timeout_seconds
                and heartbeat.details_json.get("status") == "ok"
            ):
                checks["worker"] = "ok"
    except Exception:
        db.rollback()

    ready = all(value == "ok" for value in checks.values())
    return {"status": "ok" if ready else "unavailable", "checks": checks}, ready
