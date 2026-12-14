from __future__ import annotations

from app.db import SessionLocal
from app.health import record_worker_heartbeat
from app.main import app
from app.models import Customer, Review
from fastapi.testclient import TestClient


def test_stale_review_revision_is_rejected_without_overwriting_newer_edit() -> None:
    with TestClient(app) as client:
        with SessionLocal() as db:
            customer = Customer(name="初始客户名")
            db.add(customer)
            db.flush()
            review = Review(
                customer_id=customer.id,
                status="draft",
                revision=1,
                summary_json={"customer_name": "初始客户名", "policy_count": 0},
                policies_json=[],
                schedules_json=[],
                issues_json=[],
            )
            db.add(review)
            db.commit()
            review_id = review.id

        first = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={"revision": 1, "schema_version": 1, "customer_name": "先保存的客户名"},
        )
        stale = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={"revision": 1, "schema_version": 1, "customer_name": "陈旧页面覆盖名"},
        )

        assert first.status_code == 200
        assert first.json()["revision"] == 2
        assert stale.status_code == 409
        assert "其他页面更新" in stale.json()["detail"]
        current = client.get(f"/api/v1/reviews/{review_id}")
        assert current.json()["customer_name"] == "先保存的客户名"
        assert current.json()["revision"] == 2


def test_ready_endpoint_changes_from_unavailable_to_ready_after_worker_heartbeat() -> None:
    with TestClient(app) as client:
        unavailable = client.get("/api/health/ready")
        assert unavailable.status_code == 503
        assert unavailable.json()["checks"]["worker"] == "error"

        with SessionLocal() as db:
            record_worker_heartbeat(db, healthy=True)

        ready = client.get("/api/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ok"
        assert set(ready.json()["checks"].values()) == {"ok"}


def test_confirm_requires_current_revision_header() -> None:
    with TestClient(app) as client:
        with SessionLocal() as db:
            customer = Customer(name="并发确认客户")
            db.add(customer)
            db.flush()
            review = Review(
                customer_id=customer.id,
                status="draft",
                revision=3,
                summary_json={
                    "customer_name": customer.name,
                    "policy_count": 0,
                    "reported_next_year_premium": 0,
                },
                policies_json=[],
                schedules_json=[
                    {"month": f"2026年{month}月", "amount": 0, "line_items_complete": True}
                    for month in range(1, 13)
                ],
                issues_json=[],
            )
            db.add(review)
            db.commit()
            review_id = review.id

        missing = client.post(f"/api/v1/reviews/{review_id}/confirm")
        stale = client.post(f"/api/v1/reviews/{review_id}/confirm", headers={"If-Match": "2"})
        current = client.post(f"/api/v1/reviews/{review_id}/confirm", headers={"If-Match": 'W/"3"'})

        assert missing.status_code == 428
        assert stale.status_code == 409
        assert current.status_code == 200
        assert current.json()["status"] == "confirmed"
        assert current.json()["revision"] == 4


def test_manual_edits_cannot_replace_original_source_evidence() -> None:
    with TestClient(app) as client:
        with SessionLocal() as db:
            customer = Customer(name="合成证据测试")
            db.add(customer)
            db.flush()
            review = Review(
                customer_id=customer.id,
                schema_version=2,
                revision=1,
                summary_json={
                    "source_snapshot": {"original": True},
                    "source_documents": [{"sha256": "a" * 64}],
                },
                policies_json=[
                    {
                        "policy_number": "S001**0001",
                        "product_name": "原名称",
                        "source_file_id": "source-1",
                        "source_pages": [5],
                        "field_evidence": {"product_name": [{"page": 5}]},
                    }
                ],
                schedules_json=[],
                issues_json=[],
            )
            db.add(review)
            db.commit()
            review_id = review.id
        response = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={
                "revision": 1,
                "schema_version": 2,
                "summary": {"source_snapshot": {"forged": True}, "source_documents": []},
                "policies": [
                    {
                        "policy_number": "S001**0001",
                        "product_name": "修正名称",
                        "source_file_id": "forged",
                        "source_pages": [99],
                        "field_evidence": {},
                    }
                ],
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["summary"]["source_snapshot"] == {"original": True}
        assert data["summary"]["source_documents"] == [{"sha256": "a" * 64}]
        assert data["policies"][0]["product_name"] == "修正名称"
        assert data["policies"][0]["source_pages"] == [5]
        assert data["policies"][0]["source_file_id"] == "source-1"


def test_manual_schedule_cannot_claim_a_fabricated_source_page():
    with TestClient(app) as client:
        with SessionLocal() as db:
            customer = Customer(name="合成缴费证据")
            db.add(customer)
            db.flush()
            review = Review(
                customer_id=customer.id,
                schema_version=2,
                revision=1,
                summary_json={},
                policies_json=[],
                issues_json=[],
                schedules_json=[
                    {
                        "month": "2026年1月",
                        "amount": 100,
                        "source_file_id": "file-1",
                        "source_pages": [5],
                        "line_items": [
                            {
                                "policy_number": "S001**0001",
                                "amount": 100,
                                "source_page": 5,
                                "source_row_hash": "a" * 64,
                            }
                        ],
                    }
                ],
            )
            db.add(review)
            db.commit()
            review_id = review.id
        response = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={
                "schema_version": 2,
                "revision": 1,
                "schedules": [
                    {
                        "month": "2026年1月",
                        "amount": 101,
                        "source_file_id": "forged",
                        "source_pages": [99],
                        "line_items": [
                            {
                                "policy_number": "S001**0001",
                                "amount": 101,
                                "source_page": 99,
                                "source_row_hash": "forged",
                            }
                        ],
                    }
                ],
            },
        )
        assert response.status_code == 200
        row = response.json()["schedules"][0]
        assert row["source_file_id"] == "file-1"
        assert row["source_pages"] == [5]
        assert row["line_items"][0]["source_page"] == 5
        assert row["line_items"][0]["source_row_hash"] == "a" * 64
        assert row["line_items"][0]["source"] == "manual"
