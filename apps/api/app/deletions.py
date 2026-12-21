from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from .config import Settings
from .integrations import IntegrationUnavailable, get_connector
from .models import (
    DELETED_USERNAME_PREFIX,
    AccountInvitation,
    AgentProfile,
    AIAccessGrant,
    AuditEvent,
    ClauseReference,
    Customer,
    DeletionJob,
    DeletionTombstone,
    PolicyDeadline,
    Review,
    ReviewJob,
    UserAccount,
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
    original_customer_id = job.customer_id
    requested_by = job.requested_by
    customer = db.get(Customer, original_customer_id)

    job.status = "syncing"
    job.error_code = None
    db.commit()

    withdrawn = set(job.withdrawn_review_ids_json or [])
    try:
        connector = (
            get_connector(settings, db, job.account_id)
            if job.external_review_ids_json
            else None
        )
        for external_review_id in job.external_review_ids_json:
            if external_review_id in withdrawn:
                continue
            assert connector is not None
            connector.withdraw_review(external_review_id)
            if hasattr(connector, "get_sync_details"):
                details = connector.get_sync_details(external_review_id)
                if details.withdrawal_status != "withdrawn":
                    # The bridge removes the managed file synchronously, but its
                    # Nowledge deletion can still be pending. Keep local data until
                    # every connected copy confirms the complete withdrawal.
                    job.status = "needs_attention"
                    job.retries += 1
                    job.error_code = "EXTERNAL_WITHDRAWAL_PENDING"
                    job.withdrawn_review_ids_json = sorted(withdrawn)
                    db.commit()
                    return job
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
    except Exception:
        db.rollback()
        job = db.get(DeletionJob, job.id)
        assert job is not None
        job.status = "needs_attention"
        job.retries += 1
        job.error_code = "EXTERNAL_SYNC_ERROR"
        job.withdrawn_review_ids_json = sorted(withdrawn)
        db.commit()
        return job

    review_ids = (
        [item.id for item in db.query(Review).filter_by(customer_id=customer.id).all()]
        if customer
        else []
    )
    linked_entity_ids = [original_customer_id, *review_ids]
    if linked_entity_ids:
        db.query(AuditEvent).filter(AuditEvent.entity_id.in_(linked_entity_ids)).delete(
            synchronize_session=False
        )

    subject_hash = _digest(original_customer_id)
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
    if customer:
        db.delete(customer)
    job.status = "completed"
    job.error_code = None
    job.completed_at = datetime.now(UTC)
    job.external_review_ids_json = []
    job.withdrawn_review_ids_json = []
    # Keep the short-lived job queryable by its job ID without retaining the
    # original local customer identifier or operator name indefinitely.
    job.customer_id = f"deleted-{subject_hash[:28]}"
    job.requested_by = "system"
    db.add(
        AuditEvent(
            account_id=job.account_id,
            event_type="review.customer.deleted",
            actor=requested_by,
            entity_id=subject_hash,
            payload_json={"deletion_job_id": job.id, "external_copy_count": len(external_hashes)},
        )
    )
    db.commit()
    db.refresh(job)
    return job


def finalize_deleted_accounts(db: Session) -> int:
    """Scrub disabled accounts only after every owned customer and upload is gone."""
    accounts = (
        db.query(UserAccount)
        .filter(
            UserAccount.deletion_requested_at.is_not(None),
            UserAccount.deleted_at.is_(None),
        )
        .all()
    )
    completed = 0
    for account in accounts:
        if db.query(Customer).filter_by(account_id=account.id).first():
            continue
        if db.query(ReviewJob).filter_by(account_id=account.id).first():
            continue
        old_username = account.username
        db.query(AgentProfile).filter_by(account_id=account.id).delete(
            synchronize_session=False
        )
        db.query(PolicyDeadline).filter_by(account_id=account.id).delete(
            synchronize_session=False
        )
        db.query(ClauseReference).filter_by(account_id=account.id).delete(
            synchronize_session=False
        )
        db.query(AIAccessGrant).filter_by(username=old_username).delete(
            synchronize_session=False
        )
        db.query(AccountInvitation).filter(
            or_(
                AccountInvitation.used_by_id == account.id,
                AccountInvitation.target_account_id == account.id,
            )
        ).delete(synchronize_session=False)
        db.query(AuditEvent).filter(
            or_(AuditEvent.account_id == account.id, AuditEvent.actor == old_username)
        ).delete(synchronize_session=False)
        # username is VARCHAR(40): a reserved prefix plus 128 random bits. The
        # value is intentionally not derived from the public account ID, so a
        # pre-existing account cannot reserve the final tombstone username.
        account.username = f"{DELETED_USERNAME_PREFIX}{secrets.token_hex(16)}"
        account.display_name = "已删除账号"
        account.password_hash = "deleted"
        account.recovery_key_hash = None
        account.apple_sub = None
        account.role = "deleted"
        account.is_active = False
        account.created_by_id = None
        account.hermes_connector_key = None
        account.last_login_at = None
        account.deleted_at = datetime.now(UTC)
        completed += 1
    if completed:
        db.commit()
    return completed


def process_pending_deletions(db: Session, settings: Settings, limit: int = 10) -> int:
    stale_cutoff = datetime.now(UTC) - timedelta(minutes=5)
    jobs = (
        db.query(DeletionJob)
        .filter(
            or_(
                DeletionJob.status.in_(("pending", "needs_attention")),
                and_(
                    DeletionJob.status == "syncing",
                    DeletionJob.updated_at < stale_cutoff,
                ),
            )
        )
        .order_by(DeletionJob.retries.asc(), DeletionJob.created_at.asc())
        .limit(limit)
        .all()
    )
    processed = 0
    for job in jobs:
        job_id = job.id
        try:
            process_deletion_job(db, job, settings)
            processed += 1
        except Exception:
            db.rollback()
            stuck = db.get(DeletionJob, job_id)
            if stuck and stuck.status != "completed":
                stuck.status = "needs_attention"
                stuck.retries += 1
                stuck.error_code = "DELETION_ERROR"
                db.commit()
    return processed


def cleanup_expired_tombstones(db: Session) -> int:
    now = datetime.now(UTC)
    tombstone_count = (
        db.query(DeletionTombstone)
        .filter(DeletionTombstone.retain_until < now)
        .delete(synchronize_session=False)
    )
    # The tombstone is the durable audit marker. Once it has outlived the
    # seven-day backup window, completed operational jobs no longer add value.
    db.query(DeletionJob).filter(
        DeletionJob.status == "completed",
        DeletionJob.completed_at.is_not(None),
        DeletionJob.completed_at < now - timedelta(days=8),
    ).delete(synchronize_session=False)
    db.commit()
    return tombstone_count
