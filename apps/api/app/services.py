from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .models import (
    LEGACY_ADMIN_ID,
    AuditEvent,
    Customer,
    DeletionJob,
    Review,
    ReviewJob,
    SyncAttempt,
    UserAccount,
)
from .parser import PDFPasswordError, merge_reports, parse_pdf
from .report_view import build_report_view

LOGGER = logging.getLogger("policy-review-services")


class AccountUnavailableError(RuntimeError):
    """The job owner was disabled or entered deletion while parsing."""


def external_review_ids_requiring_withdrawal(
    reviews: list[Review], attempts: list[SyncAttempt]
) -> set[str]:
    """Return external copies that have not already been withdrawn.

    ``Review.external_review_id`` is retained as audit history after a successful
    withdrawal.  A withdrawn ``SyncAttempt`` is therefore authoritative and must
    suppress that stale review-level fallback during customer/account deletion.
    """

    withdrawn_ids = {
        attempt.external_review_id
        for attempt in attempts
        if attempt.external_review_id and attempt.status == "withdrawn"
    }
    pending_ids = {
        attempt.external_review_id
        for attempt in attempts
        if attempt.external_review_id and attempt.status != "withdrawn"
    }
    pending_ids.update(
        review.external_review_id
        for review in reviews
        if review.external_review_id and review.external_review_id not in withdrawn_ids
    )
    return pending_ids


def create_review_job(
    db: Session,
    uploads: list[UploadFile],
    settings: Settings,
    account_id: str = LEGACY_ADMIN_ID,
) -> ReviewJob:
    if not uploads:
        raise ValueError("请至少上传一份 PDF 文件")
    if len(uploads) > settings.max_upload_files:
        raise ValueError(f"每次最多上传 {settings.max_upload_files} 份 PDF 文件")
    job_id = str(uuid4())
    job_dir = settings.temp_dir / job_id
    job_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    files: list[dict] = []
    total_size = 0
    try:
        for index, upload in enumerate(uploads):
            if not upload.filename or not upload.filename.lower().endswith(".pdf"):
                raise ValueError("只允许上传 PDF 文件")
            file_id = f"file-{index + 1}"
            target = job_dir / f"{file_id}.pdf"
            size = 0
            header = b""
            with target.open("xb") as handle:
                while chunk := upload.file.read(1024 * 1024):
                    if len(header) < 5:
                        header += chunk[: 5 - len(header)]
                    size += len(chunk)
                    total_size += len(chunk)
                    if size > settings.max_pdf_bytes:
                        limit_mb = settings.max_pdf_bytes // (1024 * 1024)
                        raise ValueError(f"单个 PDF 不得超过 {limit_mb} MB")
                    if total_size > settings.max_upload_total_bytes:
                        limit_mb = settings.max_upload_total_bytes // (1024 * 1024)
                        raise ValueError(f"本次上传总大小不得超过 {limit_mb} MB")
                    handle.write(chunk)
            if not header.startswith(b"%PDF-"):
                raise ValueError("文件内容不是有效的 PDF 文档")
            target.chmod(0o600)
            files.append({"id": file_id, "name": Path(upload.filename).name, "size": size})
        job = ReviewJob(
            id=job_id,
            account_id=account_id,
            temp_dir=str(job_dir),
            files_json=files,
            expires_at=datetime.now(UTC) + timedelta(minutes=settings.job_ttl_minutes),
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job
    except Exception:
        db.rollback()
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


def process_review_job(db: Session, job_id: str, passwords: dict[str, str]) -> ReviewJob:
    settings = get_settings()
    now = datetime.now(UTC)
    claimed = db.execute(
        update(ReviewJob)
        .where(ReviewJob.id == job_id, ReviewJob.status == "queued")
        .values(
            status="processing",
            progress=10,
            message="正在解密并读取报告",
            error=None,
            expires_at=now + timedelta(minutes=settings.job_ttl_minutes),
        )
    ).rowcount
    db.commit()
    if claimed != 1:
        if db.get(ReviewJob, job_id) is None:
            raise LookupError("任务不存在")
        raise RuntimeError("任务当前状态不允许重复解析")
    job = db.get(ReviewJob, job_id)
    assert job is not None
    job_dir = Path(job.temp_dir)
    try:
        reports = []
        for index, item in enumerate(job.files_json):
            password = passwords.get(item["id"], "")
            reports.append(parse_pdf(job_dir / f"{item['id']}.pdf", password, item["id"]))
            job.progress = 15 + int((index + 1) / len(job.files_json) * 65)
            job.message = f"已解析 {index + 1}/{len(job.files_json)} 份报告"
            job.expires_at = datetime.now(UTC) + timedelta(minutes=settings.job_ttl_minutes)
            db.commit()
        result = merge_reports(reports)
        # Serialize the final write with account deletion. If parsing wins the
        # lock, deletion sees and queues the new customer. If deletion wins,
        # this job is discarded without recreating customer data afterward.
        account = db.execute(
            select(UserAccount)
            .where(UserAccount.id == job.account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (
            account is None
            or not account.is_active
            or account.deletion_requested_at is not None
            or account.deleted_at is not None
        ):
            raise AccountUnavailableError("review job owner is unavailable")
        customer = Customer(
            account_id=job.account_id,
            name=result.summary.get("customer_name") or "待确认客户",
        )
        db.add(customer)
        db.flush()
        review = Review(
            customer_id=customer.id,
            status="draft",
            summary_json=result.summary,
            policies_json=result.policies,
            schedules_json=result.schedules,
            issues_json=result.issues,
            source_count=result.source_count,
            parser_version=result.parser_version,
            schema_version=2,
        )
        db.add(review)
        db.flush()
        db.add(
            AuditEvent(
                account_id=job.account_id,
                event_type="review.parsed",
                entity_id=review.id,
                payload_json={
                    "source_count": result.source_count,
                    "policy_count": len(result.policies),
                    "parser_version": result.parser_version,
                    "schema_version": 2,
                },
            )
        )
        job.review_id = review.id
        job.status = "completed"
        job.progress = 100
        job.message = "解析完成，等待人工校验"
        db.commit()
        db.refresh(job)
        return job
    except AccountUnavailableError:
        db.rollback()
        current_job = db.get(ReviewJob, job_id)
        if current_job is not None:
            if _remove_job_directory(current_job, settings):
                db.delete(current_job)
            else:
                current_job.status = "failed"
                current_job.progress = 0
                current_job.message = "账号已停用，解析结果未保存"
                current_job.error = "account_unavailable"
                current_job.expires_at = datetime.now(UTC)
            db.commit()
        raise
    except PDFPasswordError as exc:
        db.rollback()
        job = db.get(ReviewJob, job_id)
        if job is None:
            raise LookupError("任务不存在") from exc
        job.status = "awaiting_password"
        job.progress = 0
        job.message = "密码错误，请重新输入"
        job.error = None
        db.commit()
        raise exc
    except Exception as exc:
        db.rollback()
        job = db.get(ReviewJob, job_id)
        if job is None:
            raise
        job.status = "failed"
        job.message = "解析失败"
        job.error = "processing_error"
        db.commit()
        LOGGER.error("review job failed: job_id=%s error_type=%s", job_id, type(exc).__name__)
        raise
    finally:
        terminal_job = db.get(ReviewJob, job_id)
        if terminal_job and terminal_job.status in {"completed", "failed"}:
            _remove_job_directory(terminal_job, settings)


def cleanup_expired_jobs(db: Session, settings: Settings) -> int:
    now = datetime.now(UTC)
    jobs = db.query(ReviewJob).filter(ReviewJob.expires_at < now).all()
    removed = 0
    for job in jobs:
        if _remove_job_directory(job, settings):
            db.delete(job)
            removed += 1
    if removed:
        db.commit()
    return removed


def _managed_job_path(job: ReviewJob, settings: Settings) -> Path | None:
    """Return this job's path only when it is a direct child of the temp root."""
    root = settings.temp_dir.resolve()
    candidate = Path(job.temp_dir)
    try:
        if candidate.parent.resolve() != root or candidate.name != job.id:
            return None
    except OSError:
        return None
    return candidate


def _remove_path(path: Path) -> bool:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
        elif path.exists():
            shutil.rmtree(path)
        return not path.exists()
    except OSError:
        return False


def _remove_job_directory(job: ReviewJob, settings: Settings) -> bool:
    candidate = _managed_job_path(job, settings)
    if candidate is None:
        LOGGER.error("refusing unsafe review job path: job_id=%s", job.id)
        return False
    if not _remove_path(candidate):
        LOGGER.warning("review job files could not be deleted: job_id=%s", job.id)
        return False
    return True


def expire_account_review_jobs(
    db: Session, account_id: str, settings: Settings
) -> dict[str, int]:
    """Remove an account's pending uploads without ever following an unsafe path."""
    removed = 0
    pending = 0
    now = datetime.now(UTC)
    for job in db.query(ReviewJob).filter_by(account_id=account_id).all():
        if _remove_job_directory(job, settings):
            db.delete(job)
            removed += 1
        else:
            # The API sweeper owns the tmpfs and will retry this row immediately.
            job.expires_at = now
            pending += 1
    db.flush()
    return {"removed": removed, "pending": pending}


def sweep_temp_storage(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
    orphan_grace_seconds: int | None = None,
) -> dict[str, int]:
    """Delete expired jobs and old untracked entries from the API-local tmpfs.

    A database row is removed only after its physical directory is gone. Orphans
    are limited to direct children of ``APP_TEMP_DIR`` and receive a grace period
    so an upload in progress cannot be mistaken for crash debris.
    """
    current = now or datetime.now(UTC)
    expired_jobs = cleanup_expired_jobs(db, settings)
    known_job_ids = {row[0] for row in db.query(ReviewJob.id).all()}
    grace = settings.orphan_grace_seconds if orphan_grace_seconds is None else max(
        0, orphan_grace_seconds
    )
    cutoff = current - timedelta(seconds=grace)
    removed_orphans = 0
    try:
        children = list(settings.temp_dir.iterdir())
    except OSError:
        LOGGER.error("temporary upload root cannot be scanned")
        return {"expired_jobs": expired_jobs, "orphan_entries": 0}

    for child in children:
        if child.name in known_job_ids:
            continue
        try:
            modified_at = datetime.fromtimestamp(child.lstat().st_mtime, UTC)
        except OSError:
            continue
        if modified_at <= cutoff and _remove_path(child):
            removed_orphans += 1
    return {"expired_jobs": expired_jobs, "orphan_entries": removed_orphans}


def _run_temp_storage_sweep_cycle(settings: Settings) -> dict[str, int]:
    """Run one sweep in a worker thread so filesystem deletion cannot block HTTP."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        return sweep_temp_storage(db, settings)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def run_temp_storage_sweeper(settings: Settings) -> None:
    """Continuously sweep API-local temporary storage from the app lifespan."""
    while True:
        try:
            result = await asyncio.to_thread(_run_temp_storage_sweep_cycle, settings)
            if result["expired_jobs"] or result["orphan_entries"]:
                LOGGER.info("temporary upload cleanup completed: %s", result)
        except Exception:
            LOGGER.error("temporary upload cleanup cycle failed")
        await asyncio.sleep(settings.api_sweep_interval_seconds)


def cleanup_expired_customer_data(db: Session, settings: Settings) -> dict[str, int]:
    """Queue expired customers for the same durable deletion path as manual deletion.

    Retention must not cascade-delete a local customer before connected Hermes/
    Nowledge copies are withdrawn.  The maintenance worker processes the queued
    jobs immediately after this function and retries unavailable connectors.
    """
    cutoff = datetime.now(UTC) - timedelta(days=settings.data_retention_days)
    active_deletions = db.query(DeletionJob.customer_id).filter(
        DeletionJob.status.in_(("pending", "syncing", "needs_attention"))
    )
    exempt_usernames = {
        username.strip().lower()
        for username in settings.retention_exempt_usernames
        if username.strip()
    }
    customer_query = db.query(Customer).filter(
        Customer.created_at < cutoff, ~Customer.id.in_(active_deletions)
    )
    if exempt_usernames:
        exempt_account_ids = [
            row[0]
            for row in db.query(UserAccount.id)
            .filter(func.lower(UserAccount.username).in_(exempt_usernames))
            .all()
        ]
        if exempt_account_ids:
            customer_query = customer_query.filter(
                ~Customer.account_id.in_(exempt_account_ids)
            )
    customers = customer_query.all()

    queued = 0
    for customer in customers:
        review_ids = [review.id for review in customer.reviews]
        attempts = (
            db.query(SyncAttempt).filter(SyncAttempt.review_id.in_(review_ids)).all()
            if review_ids
            else []
        )
        external_review_ids = external_review_ids_requiring_withdrawal(
            list(customer.reviews), attempts
        )
        job = DeletionJob(
            account_id=customer.account_id,
            customer_id=customer.id,
            requested_by="retention-worker",
            status="pending",
            external_review_ids_json=sorted(external_review_ids),
        )
        db.add(job)
        db.flush()
        db.add(
            AuditEvent(
                account_id=customer.account_id,
                event_type="review.customer.deletion.requested",
                actor="retention-worker",
                entity_id=customer.id,
                payload_json={
                    "deletion_job_id": job.id,
                    "external_copy_count": len(external_review_ids),
                    "reason": "retention_expired",
                },
            )
        )
        queued += 1

    # Unlinked historical audit records follow the same public retention promise.
    # Newly queued events are timestamped after the cutoff and remain available
    # until the deletion worker replaces customer data with a PII-free tombstone.
    aged_audits = (
        db.query(AuditEvent)
        .filter(AuditEvent.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "customers": 0,
        "queued_deletions": queued,
        "audit_events": aged_audits,
    }


def serialize_review(review: Review) -> dict:
    view = build_report_view(
        {
            "summary": review.summary_json,
            "policies": review.policies_json,
            "schedules": review.schedules_json,
            "issues": review.issues_json,
        }
    )
    return {
        "id": review.id,
        "customer_id": review.customer_id,
        "customer_name": review.customer.name,
        "status": review.status,
        "summary": review.summary_json,
        "policies": review.policies_json,
        "schedules": review.schedules_json,
        "issues": review.issues_json,
        "view": view,
        "source_count": review.source_count,
        "parser_version": review.parser_version,
        "schema_version": review.schema_version,
        "revision": review.revision,
        "snapshot_id": review.snapshot_id,
        "external_review_id": review.external_review_id,
        "created_at": review.created_at,
        "updated_at": review.updated_at,
    }
