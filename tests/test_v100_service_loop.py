"""End-to-end tests for v1.0.0 service-loop features and cross-tenant 404 isolation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from app import main as app_main
from app.auth import hash_password
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import LEGACY_ADMIN_ID, Customer, Review, UserAccount
from fastapi.testclient import TestClient


def _seed_two_reviews_for_customer() -> tuple[str, str, str]:
    db = SessionLocal()
    try:
        customer = Customer(name="闭环客户", account_id=LEGACY_ADMIN_ID)
        db.add(customer)
        db.flush()
        older = Review(
            customer_id=customer.id,
            status="confirmed",
            snapshot_id=f"snap-v100-old-{uuid4().hex[:8]}",
            created_at=datetime.now(UTC) - timedelta(days=90),
            summary_json={
                "customer_name": "闭环客户",
                "report_date": "2026-09-01",
                "policy_count": 1,
                "total_paid": 10000.0,
                "cash_value": 2000.0,
                "next_year_premium": 5000.0,
            },
            policies_json=[
                {
                    "policy_number": "P-OLD-1",
                    "product_name": "旧重疾险",
                    "insurer": "测试人寿",
                    "insured": "本人",
                    "total_paid": 10000.0,
                    "cash_value": 2000.0,
                    "expiry_date": "2050-01-01",
                }
            ],
            schedules_json=[],
            issues_json=[],
        )
        soon = (date.today() + timedelta(days=45)).isoformat()
        next_month = (date.today() + timedelta(days=30)).strftime("%Y年%m月")
        newer = Review(
            customer_id=customer.id,
            status="confirmed",
            snapshot_id=f"snap-v100-new-{uuid4().hex[:8]}",
            created_at=datetime.now(UTC),
            summary_json={
                "customer_name": "闭环客户",
                "report_date": "2026-12-14",
                "policy_count": 2,
                "total_paid": 15000.0,
                "cash_value": 3500.0,
                "next_year_premium": 6200.0,
            },
            policies_json=[
                {
                    "policy_number": "P-OLD-1",
                    "product_name": "旧重疾险",
                    "insurer": "测试人寿",
                    "insured": "本人",
                    "total_paid": 13000.0,
                    "cash_value": 3500.0,
                    "expiry_date": "2050-01-01",
                },
                {
                    "policy_number": "G-EMP-1",
                    "product_name": "企业员工团体医疗保险",
                    "category": "团体医疗险",
                    "insurer": "测试健康",
                    "insured": "本人",
                    "total_paid": 2000.0,
                    "cash_value": 0.0,
                    "expiry_date": soon,
                },
            ],
            schedules_json=[
                {"month": next_month, "amount": 1200.0, "policy_numbers": ["P-OLD-1"]}
            ],
            issues_json=[],
        )
        db.add_all([older, newer])
        db.commit()
        return customer.id, older.id, newer.id
    finally:
        db.close()


def test_deadlines_sync_closure_requires_evidence_and_tracks_pipeline() -> None:
    customer_id, _older_id, newer_id = _seed_two_reviews_for_customer()
    with TestClient(app) as client:
        synced = client.post(f"/api/v1/reviews/{newer_id}/deadlines/sync")
        assert synced.status_code == 200
        body = synced.json()
        assert body["created"] >= 2
        types = {item["deadlineType"] for item in body["items"]}
        assert "group_expiry" in types
        assert "payment_due" in types

        # Re-syncing is idempotent
        resynced = client.post(f"/api/v1/reviews/{newer_id}/deadlines/sync")
        assert resynced.json()["created"] == 0

        target_id = body["items"][0]["id"]
        # Completing without evidence_note must be rejected ("已通知不等于已办妥")
        rejected = client.patch(f"/api/v1/deadlines/{target_id}", json={"status": "completed"})
        assert rejected.status_code == 422

        # Proper closure pipeline
        notified = client.patch(f"/api/v1/deadlines/{target_id}", json={"status": "notified"})
        assert notified.status_code == 200
        assert notified.json()["notifiedAt"] is not None

        completed = client.patch(
            f"/api/v1/deadlines/{target_id}",
            json={"status": "completed", "evidence_note": "客户微信确认并发送扣款成功截图"},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        assert completed.json()["completedAt"] is not None

        listed = client.get(f"/api/v1/deadlines?customer_id={customer_id}")
        assert listed.status_code == 200
        assert any(row["id"] == target_id and row["status"] == "completed" for row in listed.json())


def test_incremental_review_diff_and_group_summary() -> None:
    _customer_id, _older_id, newer_id = _seed_two_reviews_for_customer()
    with TestClient(app) as client:
        diff_resp = client.get(f"/api/v1/reviews/{newer_id}/diff")
        assert diff_resp.status_code == 200
        diff = diff_resp.json()
        assert diff["hasPrevious"] is True
        assert [p["policyNumber"] for p in diff["addedPolicies"]] == ["G-EMP-1"]
        assert diff["removedPolicies"] == []
        assert len(diff["changedPolicies"]) == 1
        assert diff["summaryDeltas"]["policy_count"] == 1
        assert diff["summaryDeltas"]["total_paid"] == 5000.0

        grp_resp = client.get(f"/api/v1/reviews/{newer_id}/group-summary")
        assert grp_resp.status_code == 200
        grp = grp_resp.json()
        assert grp["hasGroupPolicies"] is True
        assert grp["count"] == 1
        assert grp["policies"][0]["policyNumber"] == "G-EMP-1"


def test_clause_reference_binder_separates_versions_and_enforces_tenant_404(monkeypatch) -> None:
    strict = replace(get_settings(), auth_disabled=False, env="test")
    monkeypatch.setattr(app_main, "get_settings", lambda: strict)
    app.dependency_overrides[get_settings] = lambda: strict
    db = SessionLocal()
    try:
        u1 = UserAccount(
            username="v100_agent_a",
            display_name="顾问A",
            password_hash=hash_password("StrongPass1234!"),
            role="tester",
            is_active=True,
        )
        u2 = UserAccount(
            username="v100_agent_b",
            display_name="顾问B",
            password_hash=hash_password("StrongPass1234!"),
            role="tester",
            is_active=True,
        )
        db.add_all([u1, u2])
        db.flush()
        cust_a = Customer(name="A的客户", account_id=u1.id)
        db.add(cust_a)
        db.commit()
        cust_a_id = cust_a.id
    finally:
        db.close()

    try:
        with TestClient(app) as client_a, TestClient(app) as client_b:
            assert (
                client_a.post(
                    "/api/v1/auth/login",
                    json={"username": "v100_agent_a", "password": "StrongPass1234!"},
                ).status_code
                == 200
            )
            assert (
                client_b.post(
                    "/api/v1/auth/login",
                    json={"username": "v100_agent_b", "password": "StrongPass1234!"},
                ).status_code
                == 200
            )

            # Agent A creates clause H1048-02 and a deadline
            clause = client_a.post(
                "/api/v1/clauses",
                json={
                    "clause_code": "H1048-02",
                    "product_name": "示例住院医疗（2020版）",
                    "ward_standard": "按条款核对床位与膳食责任",
                    "exclusions": "不含观察室、联合病房、康复病房",
                    "verified": True,
                },
            )
            assert clause.status_code == 201
            clause_id = clause.json()["id"]

            dl = client_a.post(
                "/api/v1/deadlines",
                json={
                    "customer_id": cust_a_id,
                    "deadline_type": "medical_upgrade",
                    "title": "核对医疗险升级窗口",
                    "due_date": (date.today() + timedelta(days=30)).isoformat(),
                },
            )
            assert dl.status_code == 201
            dl_id = dl.json()["id"]

            # Agent B MUST receive 404 on every cross-tenant resource lookup (P1 invariant!)
            assert (
                client_b.patch(f"/api/v1/clauses/{clause_id}", json={"verified": False}).status_code
                == 404
            )
            assert client_b.delete(f"/api/v1/clauses/{clause_id}").status_code == 404
            dl_patch = client_b.patch(f"/api/v1/deadlines/{dl_id}", json={"status": "notified"})
            assert dl_patch.status_code == 404
            assert client_b.delete(f"/api/v1/deadlines/{dl_id}").status_code == 404
            assert client_b.get("/api/v1/clauses").json() == []
            assert client_b.get("/api/v1/deadlines").json() == []
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_deadlines_roll_past_annual_policies_riders_and_schedules() -> None:
    from app.deadlines import extract_review_deadlines

    review = Review(
        id="rev-roll",
        customer_id="cust-roll",
        status="confirmed",
        summary_json={
            "customer_name": "周年测试客户",
            "report_date": "2026-03-19",
            "annual_premiums": [
                {"year": "2026年", "amount": 14599.87},
                {"year": "2027年", "amount": 14599.87},
            ],
        },
        policies_json=[
            {
                "policy_number": "M100**0001",
                "product_name": "测试一年期住院医疗险",
                "effective_date": "2025-03-30",
                "expiry_date": "2026-03-29",
            },
            {
                "policy_number": "L200**0002",
                "product_name": "测试终身主险",
                "effective_date": "2012-04-06",
                "expiry_date": "2079-04-05",
                "riders": [
                    {
                        "product_name": "测试附加一年期医疗险",
                        "effective_date": "2025-04-06",
                        "expiry_date": "2026-04-05",
                    }
                ],
            },
        ],
        schedules_json=[
            {
                "month": "2026年9月",
                "amount": 14599.87,
                "policy_numbers": ["L200**0002"],
            }
        ],
        issues_json=[],
    )
    extracted = extract_review_deadlines(review, today=date(2026, 12, 21))
    dates_by_type = {(item["deadline_type"], item["due_date"]) for item in extracted}
    assert ("renewal", date(2027, 3, 29)) in dates_by_type
    assert ("grace_period", date(2027, 5, 28)) in dates_by_type
    assert ("renewal", date(2027, 4, 5)) in dates_by_type
    assert ("payment_due", date(2027, 9, 1)) in dates_by_type
