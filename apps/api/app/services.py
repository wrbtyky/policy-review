from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import update
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .models import AuditEvent, Customer, DeletionJob, Review, ReviewJob
from .parser import PDFPasswordError, merge_reports, parse_pdf
from .report_view import build_report_view

LOGGER = logging.getLogger("policy-review-services")


def create_review_job(db: Session, uploads: list[UploadFile], settings: Settings) -> ReviewJob:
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
            with target.open("xb") as handle:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    total_size += len(chunk)
                    if size > settings.max_pdf_bytes:
                        limit_mb = settings.max_pdf_bytes // (1024 * 1024)
                        raise ValueError(f"单个 PDF 不得超过 {limit_mb} MB")
                    if total_size > settings.max_upload_total_bytes:
                        limit_mb = settings.max_upload_total_bytes // (1024 * 1024)
                        raise ValueError(f"本次上传总大小不得超过 {limit_mb} MB")
                    handle.write(chunk)
            target.chmod(0o600)
            files.append({"id": file_id, "name": Path(upload.filename).name, "size": size})
        job = ReviewJob(
            id=job_id,
            temp_dir=str(job_dir),
            files_json=files,
            expires_at=datetime.now(UTC) + timedelta(minutes=settings.job_ttl_minutes),
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job
    except Exception:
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
        customer = Customer(name=result.summary.get("customer_name") or "待确认客户")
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
        )
        db.add(review)
        db.flush()
        db.add(
            AuditEvent(
                event_type="review.parsed",
                entity_id=review.id,
                payload_json={
                    "source_count": result.source_count,
                    "policy_count": len(result.policies),
                    "parser_version": result.parser_version,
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


async def run_temp_storage_sweeper(settings: Settings) -> None:
    """Continuously sweep API-local temporary storage from the app lifespan."""
    from .db import SessionLocal

    while True:
        db = SessionLocal()
        try:
            result = sweep_temp_storage(db, settings)
            if result["expired_jobs"] or result["orphan_entries"]:
                LOGGER.info("temporary upload cleanup completed: %s", result)
        except Exception:
            db.rollback()
            LOGGER.error("temporary upload cleanup cycle failed")
        finally:
            db.close()
        await asyncio.sleep(settings.api_sweep_interval_seconds)


def cleanup_expired_customer_data(db: Session, settings: Settings) -> dict[str, int]:
    """Delete customer-derived server data no later than the configured retention window."""
    cutoff = datetime.now(UTC) - timedelta(days=settings.data_retention_days)
    pending_deletions = db.query(DeletionJob.customer_id).filter(
        DeletionJob.status.in_(("pending", "syncing", "needs_attention"))
    )
    customers = (
        db.query(Customer)
        .filter(Customer.created_at < cutoff, ~Customer.id.in_(pending_deletions))
        .all()
    )
    entity_ids: set[str] = set()
    for customer in customers:
        entity_ids.add(customer.id)
        entity_ids.update(review.id for review in customer.reviews)

    linked_audits = 0
    if entity_ids:
        linked_audits = (
            db.query(AuditEvent)
            .filter(AuditEvent.entity_id.in_(entity_ids))
            .delete(synchronize_session=False)
        )
    for customer in customers:
        db.delete(customer)
    aged_audits = (
        db.query(AuditEvent)
        .filter(AuditEvent.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "customers": len(customers),
        "audit_events": linked_audits + aged_audits,
    }


def serialize_review(review: Review) -> dict:
    view = build_report_view(
        {
            "summary": review.summary_json,
            "policies": review.policies_json,
            "schedules": review.schedules_json,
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
