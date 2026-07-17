"""Non-secret maintenance worker.

PDF passwords must never be serialized to Redis, so encrypted PDF parsing remains an
in-process background task. This worker is reserved for retryable Hermes sync and report
post-processing tasks that contain no PDF password.
"""

import logging
import time

from .config import get_settings
from .db import SessionLocal, create_schema
from .services import cleanup_expired_customer_data, cleanup_expired_jobs

LOGGER = logging.getLogger("policy-review-worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    create_schema()
    settings = get_settings()
    while True:
        db = SessionLocal()
        try:
            removed = cleanup_expired_jobs(db, settings)
            if removed:
                LOGGER.info("expired jobs cleaned: %s", removed)
            retention = cleanup_expired_customer_data(db, settings)
            if retention["customers"] or retention["audit_events"]:
                LOGGER.info("expired customer data cleaned: %s", retention)
        except Exception:
            LOGGER.exception("maintenance cycle failed")
        finally:
            db.close()
        time.sleep(60)


if __name__ == "__main__":
    main()
