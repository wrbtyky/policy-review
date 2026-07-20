import json
from unittest.mock import patch
from uuid import uuid4

from app.db import SessionLocal
from app.main import app
from app.models import Customer, DeletionJob, IntegrationLink, Review
from fastapi.testclient import TestClient


class FakeHermesConnector:
    def __init__(self, external_customer_id: str) -> None:
        self.external_customer_id = external_customer_id
        self.append_calls = 0
        self.withdrawn: list[str] = []

    def append_review(self, external_customer_id, payload, idempotency_key):
        assert external_customer_id == self.external_customer_id
        assert payload["reviewSnapshotId"] == idempotency_key
        assert payload["review"]["schemaVersion"] == "policy-review-crm/v1"
        assert "aiAnalysis" not in json.dumps(payload, ensure_ascii=False)
        self.append_calls += 1
        return "hermes-review-1"

    def withdraw_review(self, external_review_id):
        self.withdrawn.append(external_review_id)

    def get_sync_status(self, external_review_id):
        assert external_review_id == "hermes-review-1"
        return "synced"


def test_sync_is_idempotent_and_withdrawable() -> None:
    external_customer_id = f"hermes-customer-{uuid4()}"
    connector = FakeHermesConnector(external_customer_id)
    with patch("app.main._connector", return_value=connector), TestClient(app) as client:
        db = SessionLocal()
        customer = Customer(name="Hermes 契约测试")
        db.add(customer)
        db.flush()
        review = Review(
            customer_id=customer.id,
            status="confirmed",
            snapshot_id=str(uuid4()),
            summary_json={"policy_count": 1},
            policies_json=[],
            schedules_json=[],
            issues_json=[],
        )
        db.add(review)
        db.flush()
        db.add(
            IntegrationLink(
                customer_id=customer.id,
                external_customer_id=external_customer_id,
                confirmed_by="contract-test",
            )
        )
        db.commit()
        review_id, customer_id = review.id, customer.id
        db.close()

        first = client.post(f"/api/v1/integrations/reviews/{review_id}/sync")
        second = client.post(f"/api/v1/integrations/reviews/{review_id}/sync")
        assert first.status_code == second.status_code == 200
        assert first.json()["external_review_id"] == "hermes-review-1"
        assert connector.append_calls == 1

        status = client.get(f"/api/v1/integrations/reviews/{review_id}/status")
        assert status.json()["status"] == "synced"
        withdrawn = client.delete(f"/api/v1/integrations/reviews/{review_id}/sync")
        assert withdrawn.status_code == 200
        assert withdrawn.json()["status"] == "withdrawn"
        assert connector.withdrawn == ["hermes-review-1"]

        deletion = client.delete(f"/api/v1/customers/{customer_id}")
        assert deletion.status_code == 202
        assert deletion.json()["status"] == "pending"
        assert deletion.json()["deletionJobId"]
        with SessionLocal() as db:
            deletion_job = db.get(DeletionJob, deletion.json()["deletionJobId"])
            assert deletion_job is not None
            assert deletion_job.external_review_ids_json == []
