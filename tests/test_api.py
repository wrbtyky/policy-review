from __future__ import annotations

import base64
import os
from io import BytesIO
from pathlib import Path

import pytest
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import Customer, Review
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

SAMPLE_PATH = Path(os.getenv("POLICY_REVIEW_SAMPLE_PDF", "__private_sample_not_configured__"))
SAMPLE_PASSWORD = os.getenv("POLICY_REVIEW_SAMPLE_PASSWORD")


def test_application_meta_is_public_and_no_store() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/meta")

    assert response.status_code == 200
    assert response.json()["version"] == app.version
    assert set(response.json()) == {"version", "releasedAt", "deployedAt"}
    assert response.headers["cache-control"] == "no-store, private"


@pytest.mark.parametrize("consent", ["", "privacy-v2", "privacy-v3"])
def test_upload_rejects_missing_or_outdated_retention_notice(consent) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/review-jobs",
            headers={"X-Policy-Review-Consent": consent},
            files={"files": ("synthetic.pdf", b"%PDF-1.7 synthetic", "application/pdf")},
        )
    assert response.status_code == 428
    assert response.headers["cache-control"] == "no-store, private"


def test_schema_v2_confirmation_requires_premium_basis() -> None:
    with TestClient(app) as client:
        with SessionLocal() as db:
            customer = Customer(name="Premium reconciliation test")
            db.add(customer)
            db.flush()
            review = Review(
                customer_id=customer.id,
                schema_version=2,
                summary_json={
                    "next_year_premium": 1500.00,
                    "reported_next_year_premium": 1500.00,
                    "premium_reconciliation": {
                        "reported_total": 1500.00,
                        "schedule_total": 1200.00,
                        "difference": 300.00,
                        "status": "source_inconsistent",
                        "selected_basis": None,
                        "requires_confirmation": True,
                    },
                },
                policies_json=[],
                schedules_json=[{"month": "2026年7月", "amount": 1200.00}],
                issues_json=[],
            )
            db.add(review)
            db.commit()
            review_id = review.id

        blocked = client.post(
            f"/api/v1/reviews/{review_id}/confirm",
            headers={"If-Match": "1"},
        )
        assert blocked.status_code == 409

        current = client.get(f"/api/v1/reviews/{review_id}").json()
        missing_note = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={
                "schema_version": 2,
                "revision": current["revision"],
                "premium_reconciliation": {
                    "selected_basis": "reported",
                    "confirmation_note": "   ",
                },
            },
        )
        assert missing_note.status_code == 422

        reconciled = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={
                "schema_version": 2,
                "revision": current["revision"],
                "premium_reconciliation": {
                    "selected_basis": "reported",
                    "confirmation_note": "Operator verified the source overview.",
                },
            },
        )
        assert reconciled.status_code == 200, reconciled.text
        resolved = reconciled.json()
        assert resolved["summary"]["premium_reconciliation"]["requires_confirmation"] is False

        confirmed = client.post(
            f"/api/v1/reviews/{review_id}/confirm",
            headers={"If-Match": str(resolved["revision"])},
        )
        assert confirmed.status_code == 200, confirmed.text


@pytest.mark.skipif(
    not SAMPLE_PATH.exists() or not SAMPLE_PASSWORD,
    reason="私密回归样本或密码环境变量未提供",
)
def test_upload_unlock_review_and_confirm() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ai"]["enabled"] is False
        with SAMPLE_PATH.open("rb") as source:
            upload = client.post(
                "/api/v1/review-jobs",
                headers={"X-Policy-Review-Consent": "privacy-v4"},
                files=[("files", ("sample.pdf", source, "application/pdf"))],
            )
        assert upload.status_code == 200, upload.text
        job = upload.json()
        unlock = client.post(
            f"/api/v1/review-jobs/{job['id']}/unlock",
            json={"passwords": {job["files"][0]["id"]: SAMPLE_PASSWORD}},
        )
        assert unlock.status_code == 200, unlock.text
        state = client.get(f"/api/v1/review-jobs/{job['id']}").json()
        assert state["status"] == "completed"
        assert state["progress"] == 100
        assert not (get_settings().temp_dir / job["id"]).exists()

        review_response = client.get(f"/api/v1/reviews/{state['review_id']}")
        assert review_response.status_code == 200
        review = review_response.json()
        assert review["summary"]["policy_count"] > 0
        assert len(review["policies"]) == review["summary"]["policy_count"]
        assert review["view"]["insights"]["version"] == "deterministic-v2"
        assert len(review["view"]["insights"]["checklist"]) == 10

        patched = client.patch(
            f"/api/v1/reviews/{review['id']}/draft",
            json={
                "customer_name": "测试客户",
                "schema_version": review["schema_version"],
                "revision": review["revision"],
            },
        )
        assert patched.status_code == 200
        assert patched.json()["customer_name"] == "测试客户"
        current = patched.json()
        reconciliation = current["summary"].get("premium_reconciliation") or {}
        if reconciliation.get("requires_confirmation"):
            reconciled = client.patch(
                f"/api/v1/reviews/{review['id']}/draft",
                json={
                    "schema_version": current["schema_version"],
                    "revision": current["revision"],
                    "premium_reconciliation": {
                        "selected_basis": "reported",
                        "confirmation_note": "私密回归测试确认采用原报告概览。",
                    },
                },
            )
            assert reconciled.status_code == 200, reconciled.text
            current = reconciled.json()
        for index, issue in enumerate(current["issues"]):
            if issue.get("severity") != "info":
                resolved = client.post(
                    f"/api/v1/reviews/{review['id']}/issues/{index}/resolve",
                    headers={"If-Match": str(current["revision"])},
                )
                assert resolved.status_code == 200
                current = resolved.json()
        confirmed = client.post(
            f"/api/v1/reviews/{review['id']}/confirm",
            headers={"If-Match": str(current["revision"])},
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["snapshot_id"]

        qr_buffer = BytesIO()
        Image.new("RGB", (16, 16), "white").save(qr_buffer, format="PNG")
        qr_data_url = "data:image/png;base64," + base64.b64encode(qr_buffer.getvalue()).decode()
        profile = client.put(
            "/api/v1/agent-profile",
            json={"display_name": "测试顾问", "wechat": "advisor-test", "qr_data_url": qr_data_url},
        )
        assert profile.status_code == 200

        pdf = client.post(f"/api/v1/reviews/{review['id']}/exports", json={"format": "pdf"})
        assert pdf.status_code == 200, pdf.text
        pdf_reader = PdfReader(BytesIO(pdf.content))
        assert len(pdf_reader.pages) >= 2
        assert any(
            item.get_object().get("/Subtype") == "/Image"
            for page in pdf_reader.pages
            for item in (page.get("/Resources", {}).get("/XObject", {}) or {}).values()
        )

        png = client.post(f"/api/v1/reviews/{review['id']}/exports", json={"format": "png"})
        assert png.status_code == 200
        image = Image.open(BytesIO(png.content))
        assert image.width == 1600
        assert image.height > 5000
        assert image.getpixel((1450, image.height - 125)) == (255, 255, 255)

        html = client.post(
            f"/api/v1/reviews/{review['id']}/exports",
            json={"format": "html", "password": "export-secret"},
        )
        assert html.status_code == 200
        assert "测试客户".encode() not in html.content
        assert qr_data_url.encode() not in html.content
        assert b"AES-GCM" in html.content
        assert b"Content-Security-Policy" in html.content
        assert b"money(s.amount)])))}" in html.content
        assert "按保障功能看现有保单".encode() in html.content
        assert b"rateContext" in html.content
        assert "建议先核对的事项".encode() in html.content

        deleted = client.delete(f"/api/v1/customers/{review['customer_id']}")
        assert deleted.status_code == 200
        assert client.get(f"/api/v1/reviews/{review['id']}").status_code == 404


def test_upload_requires_current_consent() -> None:
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/review-jobs",
            files=[("files", ("sample.pdf", BytesIO(b"not-a-pdf"), "application/pdf"))],
        )
        assert upload.status_code == 428
        assert "声明" in upload.json()["detail"]


def test_owner_locked_pdf_unlocks_with_empty_or_omitted_or_nonempty_password(tmp_path) -> None:
    """Owner-only PDFs (no open password) unlock with omitted, blank, or non-empty passwords."""
    from app.parser import PDFPasswordError, _reader
    from pypdf import PdfWriter

    owner_only_path = tmp_path / "owner_only.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt(user_password="", owner_password="owner-edit-lock-only")
    with owner_only_path.open("wb") as handle:
        writer.write(handle)

    assert len(_reader(owner_only_path, "").pages) == 1
    assert len(_reader(owner_only_path, "some-typed-password").pages) == 1

    user_locked_path = tmp_path / "user_locked.pdf"
    writer2 = PdfWriter()
    writer2.add_blank_page(width=200, height=200)
    writer2.encrypt(user_password="correct-123", owner_password="owner-456")
    with user_locked_path.open("wb") as handle:
        writer2.write(handle)

    assert len(_reader(user_locked_path, "correct-123").pages) == 1
    assert len(_reader(user_locked_path, " correct-123 ").pages) == 1
    with pytest.raises(PDFPasswordError):
        _reader(user_locked_path, "wrong-password")
    with pytest.raises(PDFPasswordError):
        _reader(user_locked_path, "")

    with TestClient(app) as client:
        with owner_only_path.open("rb") as source:
            upload = client.post(
                "/api/v1/review-jobs",
                headers={"X-Policy-Review-Consent": "privacy-v4"},
                files=[("files", ("owner-only.pdf", source, "application/pdf"))],
            )
        assert upload.status_code == 200, upload.text
        job = upload.json()
        # Omitted file key (e.g. untouched SecureField on iOS) must default to empty password.
        unlock = client.post(
            f"/api/v1/review-jobs/{job['id']}/unlock",
            json={"passwords": {}},
        )
        assert unlock.status_code == 200, unlock.text
        # Unknown file IDs must still be rejected.
        with owner_only_path.open("rb") as source:
            upload2 = client.post(
                "/api/v1/review-jobs",
                headers={"X-Policy-Review-Consent": "privacy-v4"},
                files=[("files", ("owner-only-2.pdf", source, "application/pdf"))],
            )
        bad_unlock = client.post(
            f"/api/v1/review-jobs/{upload2.json()['id']}/unlock",
            json={"passwords": {"unknown-file": ""}},
        )
        assert bad_unlock.status_code == 400
