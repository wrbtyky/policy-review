from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from app.config import get_settings
from app.db import Base
from app.health import EXPECTED_SCHEMA_REVISION, readiness_status, record_worker_heartbeat
from app.models import Customer, Review, ReviewJob, UserAccount
from app.parser import ParsedReport
from app.reports import render_pdf
from app.services import (
    AccountUnavailableError,
    cleanup_expired_jobs,
    create_review_job,
    process_review_job,
    sweep_temp_storage,
)
from fastapi import UploadFile
from pypdf import PdfReader
from sqlalchemy import create_engine, text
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


def _upload(name: str, content: bytes) -> UploadFile:
    return UploadFile(BytesIO(content), filename=name, size=len(content))


def test_upload_limits_are_enforced_and_partial_files_are_removed(tmp_path) -> None:
    engine = _engine()
    settings = replace(
        get_settings(),
        temp_dir=tmp_path,
        max_upload_files=2,
        max_pdf_bytes=5,
        max_upload_total_bytes=8,
    )

    with Session(engine) as db:
        with pytest.raises(ValueError, match="最多上传"):
            create_review_job(
                db,
                [_upload("1.pdf", b"1"), _upload("2.pdf", b"2"), _upload("3.pdf", b"3")],
                settings,
            )
        with pytest.raises(ValueError, match="单个 PDF"):
            create_review_job(db, [_upload("large.pdf", b"%PDF-1")], settings)
        with pytest.raises(ValueError, match="总大小"):
            create_review_job(
                db,
                [_upload("first.pdf", b"%PDF-"), _upload("second.pdf", b"%PDF-")],
                settings,
            )

        assert db.query(ReviewJob).count() == 0
        assert list(tmp_path.iterdir()) == []

    engine.dispose()


def test_cleanup_refuses_job_directory_outside_managed_root(tmp_path) -> None:
    engine = _engine()
    managed_root = tmp_path / "managed"
    outside = tmp_path / "outside-job"
    outside.mkdir()
    private_file = outside / "private.pdf"
    private_file.write_bytes(b"private")
    settings = replace(get_settings(), temp_dir=managed_root)

    with Session(engine) as db:
        job = ReviewJob(
            id="outside-job",
            temp_dir=str(outside),
            files_json=[],
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        db.add(job)
        db.commit()

        assert cleanup_expired_jobs(db, settings) == 0
        assert db.get(ReviewJob, job.id) is not None
        assert private_file.read_bytes() == b"private"

    engine.dispose()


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


def test_parser_discards_result_when_account_deletion_starts_mid_job(
    tmp_path, monkeypatch
) -> None:
    engine = _engine()
    settings = replace(get_settings(), temp_dir=tmp_path)
    account_id = "10000000-0000-4000-8000-000000000001"
    job_id = "deleting-account-job"
    job_dir = tmp_path / job_id
    job_dir.mkdir()
    (job_dir / "file-1.pdf").write_bytes(b"private")

    with Session(engine) as db:
        account = UserAccount(
            id=account_id,
            username="deleting-tester",
            display_name="待删除测试账号",
            password_hash="test",
            role="tester",
            is_active=True,
        )
        db.add_all(
            [
                account,
                ReviewJob(
                    id=job_id,
                    account_id=account_id,
                    status="queued",
                    temp_dir=str(job_dir),
                    files_json=[{"id": "file-1", "name": "private.pdf", "size": 7}],
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                ),
            ]
        )
        db.commit()
        monkeypatch.setattr("app.services.get_settings", lambda: settings)

        def parse_after_deletion_started(*_args, **_kwargs):
            account.is_active = False
            account.deletion_requested_at = datetime.now(UTC)
            db.commit()
            return ParsedReport(
                summary={"customer_name": "不应落库", "policy_count": 0},
                policies=[],
                schedules=[],
            )

        monkeypatch.setattr("app.services.parse_pdf", parse_after_deletion_started)
        with pytest.raises(AccountUnavailableError, match="owner is unavailable"):
            process_review_job(db, job_id, {"file-1": "password"})

        assert db.get(ReviewJob, job_id) is None
        assert db.query(Customer).filter_by(account_id=account_id).count() == 0
        assert not job_dir.exists()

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

        record_worker_heartbeat(db, healthy=True, now=now + timedelta(minutes=5))
        payload, ready = readiness_status(db, settings, now=now)
        assert ready is False
        assert payload["checks"]["worker"] == "error"

    engine.dispose()


def test_production_readiness_requires_alembic_release_revision(tmp_path) -> None:
    engine = _engine()
    settings = replace(get_settings(), env="production", temp_dir=tmp_path)
    now = datetime.now(UTC)

    with Session(engine) as db:
        record_worker_heartbeat(db, healthy=True, now=now)
        payload, ready = readiness_status(db, settings, now=now)

        assert ready is False
        assert payload["checks"]["database"] == "ok"
        assert payload["checks"]["schema"] == "error"

        db.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        db.execute(
            text("INSERT INTO alembic_version (version_num) VALUES ('0003_reliability')")
        )
        db.commit()
        payload, ready = readiness_status(db, settings, now=now)
        assert ready is False
        assert payload["checks"]["schema"] == "error"

        db.execute(
            text(
                "UPDATE alembic_version "
                "SET version_num = :version_num"
            ),
            {"version_num": EXPECTED_SCHEMA_REVISION},
        )
        db.commit()
        payload, ready = readiness_status(db, settings, now=now)
        assert ready is True
        assert payload["checks"]["schema"] == "ok"

    engine.dispose()
