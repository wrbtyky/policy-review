from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from .config import Settings
from .models import AuditEvent, Customer, Review, ReviewJob
from .parser import PDFPasswordError, merge_reports, parse_pdf
from .report_view import build_report_view


def create_review_job(db: Session, uploads: list[UploadFile], settings: Settings) -> ReviewJob:
    job_id = str(uuid4())
    job_dir = settings.temp_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=False)
    files: list[dict] = []
    try:
        for index, upload in enumerate(uploads):
            if not upload.filename or not upload.filename.lower().endswith(".pdf"):
                raise ValueError("只允许上传 PDF 文件")
            file_id = f"file-{index + 1}"
            target = job_dir / f"{file_id}.pdf"
            size = 0
            with target.open("wb") as handle:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 50 * 1024 * 1024:
                        raise ValueError("单个 PDF 不得超过 50 MB")
                    handle.write(chunk)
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
    job = db.get(ReviewJob, job_id)
    if not job:
        raise LookupError("任务不存在")
    job.status = "processing"
    job.progress = 10
    job.message = "正在解密并读取报告"
    db.commit()
    job_dir = Path(job.temp_dir)
    try:
        reports = []
        for index, item in enumerate(job.files_json):
            password = passwords.get(item["id"], "")
            reports.append(parse_pdf(job_dir / f"{item['id']}.pdf", password, item["id"]))
            job.progress = 15 + int((index + 1) / len(job.files_json) * 65)
            job.message = f"已解析 {index + 1}/{len(job.files_json)} 份报告"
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
        job.status = "awaiting_password"
        job.progress = 0
        job.message = "密码错误，请重新输入"
        job.error = None
        db.commit()
        raise exc
    except Exception as exc:
        job.status = "failed"
        job.message = "解析失败"
        job.error = str(exc)[:1000]
        db.commit()
        raise
    finally:
        if job.status in {"completed", "failed"}:
            shutil.rmtree(job_dir, ignore_errors=True)


def cleanup_expired_jobs(db: Session, settings: Settings) -> int:
    now = datetime.now(UTC)
    jobs = db.query(ReviewJob).filter(ReviewJob.expires_at < now).all()
    for job in jobs:
        shutil.rmtree(job.temp_dir, ignore_errors=True)
        db.delete(job)
    db.commit()
    return len(jobs)


def cleanup_expired_customer_data(db: Session, settings: Settings) -> dict[str, int]:
    """Delete customer-derived server data no later than the configured retention window."""
    cutoff = datetime.now(UTC) - timedelta(days=settings.data_retention_days)
    customers = db.query(Customer).filter(Customer.created_at < cutoff).all()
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
        "snapshot_id": review.snapshot_id,
        "external_review_id": review.external_review_id,
        "created_at": review.created_at,
        "updated_at": review.updated_at,
    }
