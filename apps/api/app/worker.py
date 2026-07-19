"""Non-secret maintenance worker.

PDF passwords must never be serialized to Redis, so encrypted PDF parsing remains an
in-process background task. This worker is reserved for retryable Hermes sync and report
post-processing tasks that contain no PDF password.
"""

import logging
import time

from .config import get_settings, prepare_runtime_directories
from .db import SessionLocal, create_schema
from .deletions import (
    cleanup_expired_tombstones,
    finalize_deleted_accounts,
    process_pending_deletions,
)
from .health import record_worker_heartbeat
from .services import cleanup_expired_customer_data

LOGGER = logging.getLogger("policy-review-worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    settings.validate_for_startup(component="worker")
    prepare_runtime_directories(settings)
    if settings.env != "production":
        create_schema()
    while True:
        healthy = False
        db = SessionLocal()
        try:
            retention = cleanup_expired_customer_data(db, settings)
            if retention["queued_deletions"] or retention["audit_events"]:
                LOGGER.info("expired customer data cleaned: %s", retention)
            deletions = process_pending_deletions(db, settings)
            if deletions:
                LOGGER.info("pending customer deletions processed: %s", deletions)
            deleted_accounts = finalize_deleted_accounts(db)
            if deleted_accounts:
                LOGGER.info("deleted accounts scrubbed: %s", deleted_accounts)
            tombstones = cleanup_expired_tombstones(db)
            if tombstones:
                LOGGER.info("expired deletion tombstones cleaned: %s", tombstones)
            healthy = True
        except Exception:
            db.rollback()
            LOGGER.exception("maintenance cycle failed")
        finally:
            db.close()

        heartbeat_db = SessionLocal()
        try:
            record_worker_heartbeat(heartbeat_db, healthy=healthy)
        except Exception:
            heartbeat_db.rollback()
            LOGGER.exception("worker heartbeat failed")
        finally:
            heartbeat_db.close()
        time.sleep(settings.worker_interval_seconds)


if __name__ == "__main__":
    main()
