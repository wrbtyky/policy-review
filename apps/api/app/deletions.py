from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from .config import Settings
from .integrations import IntegrationUnavailable, get_connector
from .models import (
    AuditEvent,
    Customer,
    DeletionJob,
    DeletionTombstone,
    Review,
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def process_deletion_job(db: Session, job: DeletionJob, settings: Settings) -> DeletionJob:
    """Withdraw connected copies first, then irreversibly remove local PII.

    The job itself contains identifiers only while work is pending. After completion
    they are replaced by hashes in a short-lived tombstone, so restoring a backup
    cannot silently resurrect a customer that was explicitly deleted.
    """

    if job.status == "completed":
        return job
    customer = db.get(Customer, job.customer_id)
    if not customer:
        job.status = "completed"
        job.completed_at = datetime.now(UTC)
        job.external_review_ids_json = []
        job.withdrawn_review_ids_json = []
        db.commit()
        return job

    job.status = "syncing"
    job.error_code = None
    db.commit()

    withdrawn = set(job.withdrawn_review_ids_json or [])
    try:
        connector = get_connector(settings) if job.external_review_ids_json else None
        for external_review_id in job.external_review_ids_json:
            if external_review_id in withdrawn:
                continue
            assert connector is not None
            connector.withdraw_review(external_review_id)
            withdrawn.add(external_review_id)
            job.withdrawn_review_ids_json = sorted(withdrawn)
            db.commit()
    except IntegrationUnavailable:
        db.rollback()
        job = db.get(DeletionJob, job.id)
        assert job is not None
        job.status = "needs_attention"
        job.retries += 1
        job.error_code = "CONNECTOR_UNAVAILABLE"
        job.withdrawn_review_ids_json = sorted(withdrawn)
        db.commit()
        return job

    review_ids = [item.id for item in db.query(Review).filter_by(customer_id=customer.id).all()]
    linked_entity_ids = [customer.id, *review_ids]
    if linked_entity_ids:
        db.query(AuditEvent).filter(AuditEvent.entity_id.in_(linked_entity_ids)).delete(
            synchronize_session=False
        )

    subject_hash = _digest(customer.id)
    external_hashes = sorted(_digest(value) for value in job.external_review_ids_json)
    tombstone = (
        db.query(DeletionTombstone).filter_by(subject_hash=subject_hash).one_or_none()
        or DeletionTombstone(
            subject_hash=subject_hash,
            external_review_hashes_json=external_hashes,
            retain_until=datetime.now(UTC)
            + timedelta(days=max(settings.data_retention_days + 1, 8)),
        )
    )
    tombstone.external_review_hashes_json = external_hashes
    db.add(tombstone)
    db.delete(customer)
    job.status = "completed"
    job.error_code = None
    job.completed_at = datetime.now(UTC)
    job.external_review_ids_json = []
    job.withdrawn_review_ids_json = []
    db.add(
        AuditEvent(
            event_type="review.customer.deleted",
            actor=job.requested_by,
            entity_id=subject_hash,
            payload_json={"deletion_job_id": job.id, "external_copy_count": len(external_hashes)},
        )
    )
    db.commit()
    db.refresh(job)
    return job


def process_pending_deletions(db: Session, settings: Settings, limit: int = 10) -> int:
    jobs = (
        db.query(DeletionJob)
        .filter(DeletionJob.status.in_(("pending", "needs_attention")))
        .order_by(DeletionJob.created_at.asc())
        .limit(limit)
        .all()
    )
    for job in jobs:
        process_deletion_job(db, job, settings)
    return len(jobs)


def cleanup_expired_tombstones(db: Session) -> int:
    count = (
        db.query(DeletionTombstone)
        .filter(DeletionTombstone.retain_until < datetime.now(UTC))
        .delete(synchronize_session=False)
    )
    db.commit()
    return count
