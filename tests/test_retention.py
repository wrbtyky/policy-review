from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.db import Base
from app.models import (
    AIMessage,
    AISession,
    AuditEvent,
    Customer,
    IntegrationLink,
    Review,
    ReviewJob,
    SyncAttempt,
)
from app.services import cleanup_expired_customer_data, cleanup_expired_jobs
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session


def test_retention_deletes_expired_jobs_and_customer_data(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    settings = replace(get_settings(), data_retention_days=7, temp_dir=tmp_path)
    expired_job_dir = tmp_path / "expired-job"
    expired_job_dir.mkdir()

    with Session(engine) as db:
        expired = Customer(name="expired", created_at=now - timedelta(days=8))
        current = Customer(name="current", created_at=now - timedelta(days=6))
        db.add_all([expired, current])
        db.flush()
        expired_review = Review(customer_id=expired.id, created_at=now - timedelta(days=8))
        current_review = Review(customer_id=current.id, created_at=now - timedelta(days=6))
        db.add_all([expired_review, current_review])
        db.flush()
        ai_session = AISession(review_id=expired_review.id, model="disabled-test-model")
        db.add(ai_session)
        db.flush()
        db.add_all(
            [
                AIMessage(session_id=ai_session.id, role="assistant"),
                IntegrationLink(
                    customer_id=expired.id,
                    external_customer_id="expired-customer",
                ),
                SyncAttempt(
                    review_id=expired_review.id,
                    idempotency_key="expired-review",
                ),
            ]
        )
        db.add(
            AuditEvent(
                event_type="review.parsed",
                entity_id=expired_review.id,
                created_at=now - timedelta(days=1),
            )
        )
        db.add(
            ReviewJob(
                id="expired-job",
                temp_dir=str(expired_job_dir),
                files_json=[{"name": "private.pdf"}],
                expires_at=now - timedelta(minutes=1),
            )
        )
        db.commit()

        assert cleanup_expired_jobs(db, settings) == 1
        assert not expired_job_dir.exists()
        assert db.query(ReviewJob).count() == 0

        result = cleanup_expired_customer_data(db, settings)
        assert result == {"customers": 1, "audit_events": 1}
        assert [row.name for row in db.query(Customer).all()] == ["current"]
        assert [row.id for row in db.query(Review).all()] == [current_review.id]
        assert db.query(AuditEvent).count() == 0
        assert db.query(AISession).count() == 0
        assert db.query(AIMessage).count() == 0
        assert db.query(IntegrationLink).count() == 0
        assert db.query(SyncAttempt).count() == 0

    engine.dispose()
