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
                summary_json={"customer_name": customer.name, "policy_count": 0},
                policies_json=[],
                schedules_json=[],
                issues_json=[],
            )
            db.add(review)
            db.commit()
            review_id = review.id

        missing = client.post(f"/api/v1/reviews/{review_id}/confirm")
        stale = client.post(
            f"/api/v1/reviews/{review_id}/confirm", headers={"If-Match": "2"}
        )
        current = client.post(
            f"/api/v1/reviews/{review_id}/confirm", headers={"If-Match": 'W/"3"'}
        )

        assert missing.status_code == 428
        assert stale.status_code == 409
        assert current.status_code == 200
        assert current.json()["status"] == "confirmed"
        assert current.json()["revision"] == 4
