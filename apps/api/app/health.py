from __future__ import annotations

import tempfile
from datetime import UTC, datetime

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .config import Settings
from .models import WorkerHeartbeat

MAINTENANCE_SERVICE = "maintenance"
EXPECTED_SCHEMA_REVISION = "0007_apple_sign_in"


def _schema_is_current(db: Session, settings: Settings) -> bool:
    schema = inspect(db.get_bind())
    required_columns = {
        "review_jobs": {"id", "status", "temp_dir", "expires_at"},
        "reviews": {"id", "schema_version", "revision"},
        "sync_attempts": {
            "id",
            "file_status",
            "memory_status",
            "withdrawal_status",
        },
        "deletion_jobs": {"id", "customer_id", "status"},
        "deletion_tombstones": {"id", "subject_hash", "retain_until"},
        "worker_heartbeats": {"service_name", "last_seen_at", "details_json"},
        "login_rate_limits": {"bucket_key", "attempts", "window_started_at"},
        "policy_deadlines": {"id", "account_id", "customer_id", "due_date", "status"},
        "clause_references": {"id", "account_id", "clause_code", "product_name"},
        "user_accounts": {"id", "username", "apple_sub", "role", "is_active"},
    }
    for table, columns in required_columns.items():
        if not schema.has_table(table):
            return False
        actual = {item["name"] for item in schema.get_columns(table)}
        if not columns <= actual:
            return False

    # Development schemas may be created directly from SQLAlchemy metadata.
    # Production must have run the exact Alembic release migration.
    if settings.env != "production":
        return True
    if not schema.has_table("alembic_version"):
        return False
    revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    return revision == EXPECTED_SCHEMA_REVISION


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
        if _schema_is_current(db, settings):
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
                0 <= age_seconds <= settings.worker_heartbeat_timeout_seconds
                and heartbeat.details_json.get("status") == "ok"
            ):
                checks["worker"] = "ok"
    except Exception:
        db.rollback()

    ready = all(value == "ok" for value in checks.values())
    return {"status": "ok" if ready else "unavailable", "checks": checks}, ready
