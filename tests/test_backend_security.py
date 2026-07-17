from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from app.config import get_settings
from app.db import Base
from app.health import readiness_status, record_worker_heartbeat
from app.models import Customer, Review, ReviewJob
from app.reports import render_pdf
from app.services import cleanup_expired_jobs, process_review_job, sweep_temp_storage
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def _engine():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_password_pdf_uses_aes_256() -> None:
    customer = Customer(name="测试客户")
    review = Review(
        customer=customer,
        created_at=datetime.now(UTC),
        summary_json={"policy_count": 0},
        policies_json=[],
        schedules_json=[],
        issues_json=[],
    )

    data = render_pdf(review, None, "strong-export-password")
    reader = PdfReader(BytesIO(data))
    encryption = reader.trailer["/Encrypt"]

    assert reader.is_encrypted
    assert encryption["/V"] == 5
    assert encryption["/R"] == 6
    assert encryption["/Length"] == 256
    assert reader.decrypt("wrong-password") == 0
    assert reader.decrypt("strong-export-password") != 0
    assert len(reader.pages) >= 1


def test_expired_job_row_is_preserved_until_files_are_deleted(tmp_path, monkeypatch) -> None:
    engine = _engine()
    settings = replace(get_settings(), temp_dir=tmp_path)
    job_id = "job-delete-failure"
    job_dir = tmp_path / job_id
    job_dir.mkdir()
    (job_dir / "file-1.pdf").write_bytes(b"private")

    with Session(engine) as db:
        db.add(
            ReviewJob(
                id=job_id,
                temp_dir=str(job_dir),
                files_json=[],
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        db.commit()
        monkeypatch.setattr("app.services._remove_path", lambda _: False)

        assert cleanup_expired_jobs(db, settings) == 0
        assert db.get(ReviewJob, job_id) is not None
        assert job_dir.exists()

    engine.dispose()


def test_temp_sweeper_removes_expired_and_orphaned_files_only(tmp_path) -> None:
    engine = _engine()
    settings = replace(get_settings(), temp_dir=tmp_path, orphan_grace_seconds=0)
    expired_id = "expired-job"
    tracked_id = "tracked-job"
    expired_dir = tmp_path / expired_id
    tracked_dir = tmp_path / tracked_id
    orphan_dir = tmp_path / "orphan-from-crash"
    for path in (expired_dir, tracked_dir, orphan_dir):
        path.mkdir()
        (path / "file-1.pdf").write_bytes(b"private")
        os.utime(path, (1, 1))

    with Session(engine) as db:
        db.add_all(
            [
                ReviewJob(
                    id=expired_id,
                    temp_dir=str(expired_dir),
                    files_json=[],
                    expires_at=datetime.now(UTC) - timedelta(seconds=1),
                ),
                ReviewJob(
                    id=tracked_id,
                    temp_dir=str(tracked_dir),
                    files_json=[],
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                ),
            ]
        )
        db.commit()

        result = sweep_temp_storage(db, settings, orphan_grace_seconds=0)

        assert result == {"expired_jobs": 1, "orphan_entries": 1}
        assert not expired_dir.exists()
        assert not orphan_dir.exists()
        assert tracked_dir.exists()
        assert db.get(ReviewJob, expired_id) is None
        assert db.get(ReviewJob, tracked_id) is not None

    engine.dispose()


def test_parser_failure_rolls_back_and_stores_only_safe_error_code(tmp_path, monkeypatch) -> None:
    engine = _engine()
    settings = replace(get_settings(), temp_dir=tmp_path)
    job_id = "failed-job"
    job_dir = tmp_path / job_id
    job_dir.mkdir()
    (job_dir / "file-1.pdf").write_bytes(b"private")

    with Session(engine) as db:
        db.add(
            ReviewJob(
                id=job_id,
                status="queued",
                temp_dir=str(job_dir),
                files_json=[{"id": "file-1", "name": "private.pdf", "size": 7}],
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            )
        )
        db.commit()
        monkeypatch.setattr("app.services.get_settings", lambda: settings)

        def fail_parse(*_args, **_kwargs):
            raise RuntimeError("customer secret must not be persisted")

        monkeypatch.setattr("app.services.parse_pdf", fail_parse)
        with pytest.raises(RuntimeError, match="customer secret"):
            process_review_job(db, job_id, {"file-1": "password"})

        db.expire_all()
        job = db.get(ReviewJob, job_id)
        assert job is not None
        assert job.status == "failed"
        assert job.error == "processing_error"
        assert not job_dir.exists()
        assert db.query(Customer).count() == 0

    engine.dispose()


def test_readiness_requires_recent_healthy_worker_heartbeat(tmp_path) -> None:
    engine = _engine()
    settings = replace(
        get_settings(),
        temp_dir=tmp_path,
        worker_heartbeat_timeout_seconds=180,
    )
    now = datetime.now(UTC)

    with Session(engine) as db:
        payload, ready = readiness_status(db, settings, now=now)
        assert ready is False
        assert payload["checks"]["worker"] == "error"

        record_worker_heartbeat(db, healthy=True, now=now)
        payload, ready = readiness_status(db, settings, now=now + timedelta(seconds=30))
        assert ready is True
        assert payload["status"] == "ok"

        payload, ready = readiness_status(db, settings, now=now + timedelta(minutes=4))
        assert ready is False
        assert payload["checks"]["worker"] == "error"

    engine.dispose()
