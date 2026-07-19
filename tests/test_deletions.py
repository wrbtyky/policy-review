from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from app.config import get_settings
from app.db import Base
from app.deletions import process_deletion_job, process_pending_deletions
from app.models import Customer, DeletionJob, DeletionTombstone
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def _engine():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_stale_syncing_deletion_is_recovered_but_fresh_job_is_not() -> None:
    engine = _engine()
    now = datetime.now(UTC)
    settings = replace(get_settings(), integration_enabled=False)

    with Session(engine) as db:
        stale_customer = Customer(name="陈旧任务客户")
        fresh_customer = Customer(name="进行中任务客户")
        db.add_all([stale_customer, fresh_customer])
        db.flush()
        stale = DeletionJob(
            customer_id=stale_customer.id,
            status="syncing",
            updated_at=now - timedelta(minutes=6),
        )
        fresh = DeletionJob(
            customer_id=fresh_customer.id,
            status="syncing",
            updated_at=now - timedelta(minutes=4),
        )
        db.add_all([stale, fresh])
        db.commit()
        stale_customer_id = stale_customer.id
        fresh_customer_id = fresh_customer.id

        assert process_pending_deletions(db, settings) == 1

        db.refresh(stale)
        db.refresh(fresh)
        assert stale.status == "completed"
        assert stale.customer_id.startswith("deleted-")
        assert fresh.status == "syncing"
        assert db.get(Customer, stale_customer_id) is None
        assert db.get(Customer, fresh_customer_id) is not None

    engine.dispose()


def test_completed_deletion_job_drops_customer_and_operator_identifiers() -> None:
    engine = _engine()
    settings = replace(get_settings(), integration_enabled=False)

    with Session(engine) as db:
        customer = Customer(name="应删除客户")
        db.add(customer)
        db.flush()
        original_customer_id = customer.id
        job = DeletionJob(
            customer_id=original_customer_id,
            requested_by="named-operator",
            status="pending",
        )
        db.add(job)
        db.commit()

        result = process_deletion_job(db, job, settings)

        assert result.status == "completed"
        assert result.customer_id.startswith("deleted-")
        assert result.customer_id != original_customer_id
        assert result.requested_by == "system"
        assert result.external_review_ids_json == []
        assert result.withdrawn_review_ids_json == []
        assert db.get(Customer, original_customer_id) is None
        assert db.query(DeletionTombstone).count() == 1

    engine.dispose()


class _LegacyWithdrawalConnector:
    def __init__(self) -> None:
        self.withdrawn: list[str] = []

    def withdraw_review(self, external_review_id: str) -> None:
        self.withdrawn.append(external_review_id)


def test_missing_local_customer_still_withdraws_external_copy() -> None:
    engine = _engine()
    settings = replace(get_settings(), integration_enabled=True)
    connector = _LegacyWithdrawalConnector()

    with Session(engine) as db, patch("app.deletions.get_connector", return_value=connector):
        job = DeletionJob(
            customer_id="already-missing-customer-id",
            requested_by="admin",
            status="pending",
            external_review_ids_json=["external-review-1"],
        )
        db.add(job)
        db.commit()

        result = process_deletion_job(db, job, settings)

        assert connector.withdrawn == ["external-review-1"]
        assert result.status == "completed"
        assert result.customer_id.startswith("deleted-")
        assert result.external_review_ids_json == []
        assert db.query(DeletionTombstone).count() == 1

    engine.dispose()


class _DetailedWithdrawalConnector:
    def __init__(self) -> None:
        self.complete = False
        self.withdraw_calls = 0

    def withdraw_review(self, _external_review_id: str) -> None:
        self.withdraw_calls += 1

    def get_sync_details(self, _external_review_id: str):
        return SimpleNamespace(
            withdrawal_status="withdrawn" if self.complete else "needs_attention"
        )


def test_local_customer_waits_for_nowledge_withdrawal_confirmation() -> None:
    engine = _engine()
    settings = replace(get_settings(), integration_enabled=True)
    connector = _DetailedWithdrawalConnector()

    with Session(engine) as db, patch("app.deletions.get_connector", return_value=connector):
        customer = Customer(name="等待外部撤回客户")
        db.add(customer)
        db.flush()
        customer_id = customer.id
        job = DeletionJob(
            customer_id=customer_id,
            status="pending",
            external_review_ids_json=["external-review-1"],
        )
        db.add(job)
        db.commit()

        first = process_deletion_job(db, job, settings)
        assert first.status == "needs_attention"
        assert first.error_code == "EXTERNAL_WITHDRAWAL_PENDING"
        assert first.withdrawn_review_ids_json == []
        assert db.get(Customer, customer_id) is not None

        connector.complete = True
        second = process_deletion_job(db, first, settings)
        assert second.status == "completed"
        assert db.get(Customer, customer_id) is None
        assert connector.withdraw_calls == 2

    engine.dispose()
