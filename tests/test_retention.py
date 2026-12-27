from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.db import Base
from app.deletions import process_pending_deletions
from app.models import (
    AIMessage,
    AISession,
    AuditEvent,
    Customer,
    DeletionJob,
    DeletionTombstone,
    IntegrationLink,
    Review,
    ReviewJob,
    SyncAttempt,
    UserAccount,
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
        db.add(
            UserAccount(
                id="00000000-0000-4000-8000-000000000001",
                username="admin",
                display_name="管理员",
                password_hash="test",
                role="admin",
            )
        )
        db.flush()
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
        assert result == {"customers": 0, "queued_deletions": 1, "audit_events": 0}
        assert db.get(Customer, expired.id) is not None
        assert db.query(DeletionJob).filter_by(customer_id=expired.id).count() == 1

        assert process_pending_deletions(db, settings) == 1
        assert [row.name for row in db.query(Customer).all()] == ["current"]
        assert [row.id for row in db.query(Review).all()] == [current_review.id]
        deletion_audits = db.query(AuditEvent).all()
        assert len(deletion_audits) == 1
        assert deletion_audits[0].event_type == "review.customer.deleted"
        assert deletion_audits[0].entity_id not in {expired.id, expired_review.id}
        assert db.query(DeletionTombstone).count() == 1
        assert db.query(AISession).count() == 0
        assert db.query(AIMessage).count() == 0
        assert db.query(IntegrationLink).count() == 0
        assert db.query(SyncAttempt).count() == 0

    engine.dispose()


def test_retention_queues_external_withdrawal_once_before_local_delete(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    settings = replace(
        get_settings(),
        data_retention_days=7,
        temp_dir=tmp_path,
        integration_enabled=False,
    )

    with Session(engine) as db:
        customer = Customer(name="expired-with-external-copy", created_at=now - timedelta(days=8))
        db.add(customer)
        db.flush()
        review = Review(
            customer_id=customer.id,
            created_at=now - timedelta(days=8),
            external_review_id="external-review-1",
        )
        db.add(review)
        db.commit()
        customer_id = customer.id

        first = cleanup_expired_customer_data(db, settings)
        second = cleanup_expired_customer_data(db, settings)

        assert first["queued_deletions"] == 1
        assert second["queued_deletions"] == 0
        job = db.query(DeletionJob).filter_by(customer_id=customer_id).one()
        assert job.external_review_ids_json == ["external-review-1"]

        assert process_pending_deletions(db, settings) == 1
        db.refresh(job)
        assert job.status == "needs_attention"
        assert db.get(Customer, customer_id) is not None

    engine.dispose()


def test_retention_does_not_requeue_an_already_withdrawn_external_copy(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    settings = replace(
        get_settings(),
        data_retention_days=7,
        temp_dir=tmp_path,
        integration_enabled=False,
    )

    with Session(engine) as db:
        customer = Customer(name="expired-after-withdrawal", created_at=now - timedelta(days=8))
        db.add(customer)
        db.flush()
        review = Review(
            customer_id=customer.id,
            created_at=now - timedelta(days=8),
            external_review_id="already-withdrawn-review",
        )
        db.add(review)
        db.flush()
        db.add(
            SyncAttempt(
                review_id=review.id,
                idempotency_key="already-withdrawn-snapshot",
                status="withdrawn",
                file_status="withdrawn",
                memory_status="withdrawn",
                withdrawal_status="withdrawn",
                external_review_id="already-withdrawn-review",
            )
        )
        db.commit()
        customer_id = customer.id

        result = cleanup_expired_customer_data(db, settings)

        assert result["queued_deletions"] == 1
        job = db.query(DeletionJob).filter_by(customer_id=customer_id).one()
        assert job.external_review_ids_json == []
        assert process_pending_deletions(db, settings) == 1
        db.refresh(job)
        assert job.status == "completed"
        assert db.get(Customer, customer_id) is None

    engine.dispose()


def test_retention_skips_exempt_demo_accounts(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    settings = replace(
        get_settings(),
        data_retention_days=7,
        temp_dir=tmp_path,
        retention_exempt_usernames=("apple_review_demo", "apple_reviewer"),
    )

    with Session(engine) as db:
        demo_account = UserAccount(
            id="demo-account-1",
            username="apple_review_demo",
            display_name="审核演示",
            password_hash="test",
            role="tester",
        )
        alias_account = UserAccount(
            id="demo-account-2",
            username="Apple_Reviewer",
            display_name="审核演示别名",
            password_hash="test",
            role="tester",
        )
        regular_account = UserAccount(
            id="regular-account-1",
            username="regular_tester",
            display_name="普通用户",
            password_hash="test",
            role="tester",
        )
        db.add_all([demo_account, alias_account, regular_account])
        db.flush()

        demo_customer = Customer(
            account_id=demo_account.id,
            name="演示客户",
            created_at=now - timedelta(days=15),
        )
        alias_customer = Customer(
            account_id=alias_account.id,
            name="别名演示客户",
            created_at=now - timedelta(days=15),
        )
        regular_customer = Customer(
            account_id=regular_account.id,
            name="过期普通客户",
            created_at=now - timedelta(days=15),
        )
        db.add_all([demo_customer, alias_customer, regular_customer])
        db.flush()
        db.add_all(
            [
                Review(
                    customer_id=demo_customer.id,
                    created_at=now - timedelta(days=15),
                ),
                Review(
                    customer_id=alias_customer.id,
                    created_at=now - timedelta(days=15),
                ),
                Review(
                    customer_id=regular_customer.id,
                    created_at=now - timedelta(days=15),
                ),
            ]
        )
        db.commit()

        result = cleanup_expired_customer_data(db, settings)
        assert result["queued_deletions"] == 1
        assert process_pending_deletions(db, settings) == 1

        remaining_names = sorted(row.name for row in db.query(Customer).all())
        assert remaining_names == ["别名演示客户", "演示客户"]
        assert db.query(Review).count() == 2

    engine.dispose()
