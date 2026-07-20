from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from app.auth import ensure_admin_account
from app.config import get_settings
from app.db import SessionLocal, create_schema
from app.deletions import finalize_deleted_accounts, process_pending_deletions
from app.integrations import IntegrationUnavailable, get_connector
from app.main import app
from app.models import (
    DELETED_USERNAME_PREFIX,
    AccountInvitation,
    Customer,
    Review,
    ReviewJob,
    UserAccount,
)
from fastapi.testclient import TestClient

ADMIN_LOGIN_VALUE = "admin-password-for-multi-account-tests"


@pytest.fixture
def account_api():
    base = get_settings()
    settings = replace(
        base,
        auth_disabled=False,
        admin_username="multi-admin",
        admin_password=ADMIN_LOGIN_VALUE,
        session_secret="multi-account-test-session-secret-32-bytes",
        totp_secret=None,
        integration_enabled=True,
        hermes_base_url="http://admin-hermes",
        hermes_crm_service_token="admin-crm-token-that-is-long-enough-1234",
        hermes_account_connectors={
            "friend-a": {
                "base_url": "https://friend-a.example.test",
                "service_token": "friend-a-service-token-that-is-long-enough",
            },
            "friend-b": {
                "base_url": "https://friend-b.example.test",
                "service_token": "friend-b-service-token-that-is-long-enough",
            },
        },
    )
    create_schema()
    with SessionLocal() as db:
        ensure_admin_account(db, settings)
    app.dependency_overrides[get_settings] = lambda: settings
    admin = TestClient(app)
    response = admin.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": ADMIN_LOGIN_VALUE},
    )
    assert response.status_code == 200, response.text
    try:
        yield settings, admin
    finally:
        admin.close()
        app.dependency_overrides.pop(get_settings, None)
        with SessionLocal() as db:
            ensure_admin_account(db, base)


def _invite_and_register(
    admin: TestClient,
    *,
    username: str,
    display_name: str,
    password: str = "tester-password-at-least-12",
) -> tuple[TestClient, dict]:
    invited = admin.post(
        "/api/v1/admin/invitations",
        json={"label": display_name, "expires_in_days": 7},
    )
    assert invited.status_code == 201, invited.text
    invitation = invited.json()
    assert invitation["registrationUrl"].startswith("/#invite=")
    assert "?invite=" not in invitation["registrationUrl"]
    client = TestClient(app)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "invitation_code": invitation["invitationCode"],
            "username": username,
            "display_name": display_name,
            "password": password,
        },
    )
    assert registered.status_code == 201, registered.text
    registration = registered.json()
    assert len(registration["recoveryKey"]) >= 32
    account = registration["account"]
    account["_recovery_key"] = registration["recoveryKey"]
    return client, account


def _seed_review(account_id: str, name: str, *, root: Path) -> tuple[str, str, str]:
    customer = Customer(account_id=account_id, name=name)
    review = Review(
        customer=customer,
        status="confirmed",
        summary_json={
            "customer_name": name,
            "policy_count": 1,
            "total_paid": 1000,
            "cash_value": 500,
            "account_value": 0,
            "next_year_premium": 0,
        },
        policies_json=[
            {
                "policy_number": f"P-{account_id[-6:]}",
                "product_name": "测试保单",
                "applicant": name,
                "insured": name,
                "total_paid": 1000,
                "cash_value": 500,
                "account_value": 0,
            }
        ],
        schedules_json=[],
        issues_json=[],
        snapshot_id=str(uuid4()),
    )
    job_id = str(uuid4())
    job_dir = root / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    job = ReviewJob(
        id=job_id,
        account_id=account_id,
        status="completed",
        progress=100,
        message="完成",
        files_json=[],
        temp_dir=str(job_dir),
        review_id=review.id,
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )
    with SessionLocal() as db:
        db.add_all([customer, review, job])
        db.commit()
        return customer.id, review.id, job.id


def test_invites_are_one_time_hashed_expiring_revocable_and_atomic(account_api) -> None:
    _, admin = account_api
    token = uuid4().hex[:8]
    reserved_invite = admin.post(
        "/api/v1/admin/invitations",
        json={"label": "保留账号名前缀", "expires_in_days": 7},
    ).json()["invitationCode"]
    reserved = TestClient(app)
    try:
        rejected = reserved.post(
            "/api/v1/auth/register",
            json={
                "invitation_code": reserved_invite,
                "username": f"{DELETED_USERNAME_PREFIX}{uuid4().hex}",
                "display_name": "不允许注册",
                "password": "tester-password-at-least-12",
            },
        )
        assert rejected.status_code == 400
        assert "系统保留" in rejected.json()["detail"]
    finally:
        reserved.close()
    invited = admin.post(
        "/api/v1/admin/invitations",
        json={"label": "并发邀请", "expires_in_days": 7},
    ).json()
    code = invited["invitationCode"]

    with SessionLocal() as db:
        row = db.get(AccountInvitation, invited["id"])
        assert row is not None
        assert row.code_hash != code
        assert code not in row.code_hash

    def register(index: int) -> int:
        client = TestClient(app)
        try:
            response = client.post(
                "/api/v1/auth/register",
                json={
                    "invitation_code": code,
                    "username": f"race-{token}-{index}",
                    "display_name": f"并发测试 {index}",
                    "password": "tester-password-at-least-12",
                },
            )
            return response.status_code
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(register, (1, 2)))
    assert sorted(statuses) == [201, 400]

    expired = admin.post(
        "/api/v1/admin/invitations", json={"label": "过期", "expires_in_days": 1}
    ).json()
    with SessionLocal() as db:
        row = db.get(AccountInvitation, expired["id"])
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert (
        TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "invitation_code": expired["invitationCode"],
                "username": f"expired-{token}",
                "display_name": "过期",
                "password": "tester-password-at-least-12",
            },
        ).status_code
        == 400
    )

    revoked = admin.post(
        "/api/v1/admin/invitations", json={"label": "撤销", "expires_in_days": 1}
    ).json()
    assert admin.delete(f"/api/v1/admin/invitations/{revoked['id']}").status_code == 200
    assert (
        TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "invitation_code": revoked["invitationCode"],
                "username": f"revoked-{token}",
                "display_name": "撤销",
                "password": "tester-password-at-least-12",
            },
        ).status_code
        == 400
    )


def test_every_customer_review_job_export_and_profile_are_tenant_isolated(
    account_api,
) -> None:
    settings, admin = account_api
    suffix = uuid4().hex[:8]
    client_a, account_a = _invite_and_register(
        admin, username=f"tenant-a-{suffix}", display_name="账号甲"
    )
    client_b, account_b = _invite_and_register(
        admin, username=f"tenant-b-{suffix}", display_name="账号乙"
    )
    try:
        customer_a, review_a, job_a = _seed_review(
            account_a["id"], "甲客户", root=settings.temp_dir
        )
        customer_b, review_b, job_b = _seed_review(
            account_b["id"], "乙客户", root=settings.temp_dir
        )

        assert [row["id"] for row in client_a.get("/api/v1/reviews").json()] == [review_a]
        assert [row["id"] for row in client_b.get("/api/v1/reviews").json()] == [review_b]
        assert [row["id"] for row in client_a.get("/api/v1/customers").json()] == [customer_a]
        assert client_a.get(f"/api/v1/reviews/{review_b}").status_code == 404
        assert client_a.get(f"/api/v1/review-jobs/{job_b}").status_code == 404
        assert (
            client_a.post(
                f"/api/v1/review-jobs/{job_b}/unlock", json={"passwords": {}}
            ).status_code
            == 404
        )
        assert client_a.get(f"/api/v1/review-jobs/{job_a}").status_code == 200
        assert (
            client_a.patch(
                f"/api/v1/reviews/{review_b}/draft",
                headers={"If-Match": "1"},
                json={"customer_name": "越权修改"},
            ).status_code
            == 404
        )
        assert client_a.post(f"/api/v1/reviews/{review_b}/confirm").status_code == 404
        assert (
            client_a.post(
                f"/api/v1/reviews/{review_b}/exports", json={"format": "pdf"}
            ).status_code
            == 404
        )
        assert client_a.get(f"/api/v1/reviews/{review_b}/ai-analysis").status_code == 404
        assert client_a.get("/api/v1/ai/status").status_code == 403
        assert client_a.get(f"/api/v1/reviews/{review_a}/ai-analysis").status_code == 403
        assert client_a.post(f"/api/v1/reviews/{review_a}/ai-analysis").status_code == 403
        assert (
            client_a.get(f"/api/v1/integrations/reviews/{review_b}/link").status_code
            == 404
        )
        assert (
            client_a.post(f"/api/v1/integrations/reviews/{review_b}/sync").status_code
            == 404
        )
        assert (
            client_a.get(f"/api/v1/integrations/reviews/{review_b}/status").status_code
            == 404
        )
        assert (
            client_a.delete(f"/api/v1/integrations/reviews/{review_b}/sync").status_code
            == 404
        )
        assert (
            client_a.post(
                "/api/v1/integrations/customer-links",
                json={"customer_id": customer_b, "external_customer_id": "external-b"},
            ).status_code
            == 404
        )
        assert (
            client_a.delete(
                f"/api/v1/integrations/customer-links/{customer_b}"
            ).status_code
            == 404
        )
        assert client_a.delete(f"/api/v1/customers/{customer_b}").status_code == 404

        saved = client_a.put(
            "/api/v1/agent-profile",
            json={"display_name": "甲顾问", "phone": None, "wechat": None, "qr_data_url": None},
        )
        assert saved.status_code == 200
        assert client_b.get("/api/v1/agent-profile").json()["display_name"] == "专属保险顾问"

        # The administrator is an ordinary tenant for customer content, not a
        # hidden global reader of friends' policy data.
        assert admin.get(f"/api/v1/reviews/{review_a}").status_code == 404
    finally:
        client_a.close()
        client_b.close()


def test_password_change_reset_disable_and_account_deletion_revoke_sessions(
    account_api,
) -> None:
    settings, admin = account_api
    suffix = uuid4().hex[:8]
    original_password = "tester-password-at-least-12"
    tester, account = _invite_and_register(
        admin,
        username=f"lifecycle-{suffix}",
        display_name="生命周期测试",
        password=original_password,
    )
    try:
        old_cookie = tester.cookies.get("policy_review_session")
        changed = tester.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": original_password,
                "new_password": "changed-password-at-least-12",
            },
        )
        assert changed.status_code == 200, changed.text
        stale = TestClient(app)
        stale.cookies.set("policy_review_session", old_cookie)
        assert stale.get("/api/v1/reviews").status_code == 401
        stale.close()

        reset = admin.post(f"/api/v1/admin/accounts/{account['id']}/password-reset")
        assert reset.status_code == 201
        reset_path = reset.json()["resetUrl"]
        assert reset_path.startswith("/#reset=") and "?reset=" not in reset_path
        reset_code = reset_path.split("=", 1)[1]
        reset_client = TestClient(app)
        rejected = reset_client.post(
            "/api/v1/auth/reset-password",
            json={
                "reset_code": reset_code,
                "recovery_key": "wrong-recovery-key-that-is-long-enough",
                "new_password": "reset-password-at-least-12",
            },
        )
        assert rejected.status_code == 400
        completed = reset_client.post(
            "/api/v1/auth/reset-password",
            json={
                "reset_code": reset_code,
                "recovery_key": account["_recovery_key"],
                "new_password": "reset-password-at-least-12",
            },
        )
        assert completed.status_code == 200, completed.text
        assert tester.get("/api/v1/reviews").status_code == 401
        assert (
            reset_client.post(
                "/api/v1/auth/reset-password",
                json={
                    "reset_code": reset_code,
                    "recovery_key": account["_recovery_key"],
                    "new_password": "another-password-at-least-12",
                },
            ).status_code
            == 400
        )

        disabled = admin.patch(
            f"/api/v1/admin/accounts/{account['id']}", json={"is_active": False}
        )
        assert disabled.status_code == 200
        assert reset_client.get("/api/v1/reviews").status_code == 401
        assert (
            reset_client.post(
                "/api/v1/auth/login",
                json={"username": account["username"], "password": "reset-password-at-least-12"},
            ).status_code
            == 401
        )
        assert (
            admin.patch(
                f"/api/v1/admin/accounts/{account['id']}", json={"is_active": True}
            ).status_code
            == 200
        )
        assert (
            reset_client.post(
                "/api/v1/auth/login",
                json={"username": account["username"], "password": "reset-password-at-least-12"},
            ).status_code
            == 200
        )

        customer_id, _, _ = _seed_review(
            account["id"], "待删除客户", root=settings.temp_dir
        )
        deleted = reset_client.delete("/api/v1/account")
        assert deleted.status_code == 202, deleted.text
        assert reset_client.get("/api/v1/reviews").status_code == 401
        with SessionLocal() as db:
            predictable_tombstone = (
                f"{DELETED_USERNAME_PREFIX}{account['id'].replace('-', '')[:32]}"
            )
            collision = UserAccount(
                username=predictable_tombstone,
                display_name="旧版占位冲突模拟",
                password_hash="not-a-login-capable-hash",
                role="tester",
                is_active=False,
            )
            db.add(collision)
            db.commit()
            process_pending_deletions(db, replace(settings, integration_enabled=False))
            assert finalize_deleted_accounts(db) == 1
            assert db.get(Customer, customer_id) is None
            scrubbed = db.get(UserAccount, account["id"])
            assert scrubbed is not None
            assert scrubbed.deleted_at is not None
            assert scrubbed.display_name == "已删除账号"
            assert scrubbed.username.startswith("deleted-")
            assert len(scrubbed.username) == 40
            assert scrubbed.username != predictable_tombstone
            assert scrubbed.recovery_key_hash is None
            assert scrubbed.hermes_connector_key is None
            db.delete(collision)
            db.commit()
    finally:
        tester.close()


def test_hermes_connector_is_explicit_one_to_one_and_never_falls_back_to_admin(
    account_api,
) -> None:
    settings, admin = account_api
    suffix = uuid4().hex[:8]
    client_a, account_a = _invite_and_register(
        admin, username=f"hermes-a-{suffix}", display_name="Hermes 甲"
    )
    client_b, account_b = _invite_and_register(
        admin, username=f"hermes-b-{suffix}", display_name="Hermes 乙"
    )
    try:
        with SessionLocal() as db:
            with pytest.raises(IntegrationUnavailable, match="尚未绑定独立 Hermes"):
                get_connector(settings, db, account_a["id"])
        assert (
            client_a.post(
                "/api/v1/integrations/customer-candidates", json={"name": "任何客户"}
            ).status_code
            == 503
        )
        assert (
            admin.put(
                f"/api/v1/admin/accounts/{account_a['id']}/hermes-connector",
                json={"connector_key": "default"},
            ).status_code
            == 409
        )
        assigned = admin.put(
            f"/api/v1/admin/accounts/{account_a['id']}/hermes-connector",
            json={"connector_key": "friend-a"},
        )
        assert assigned.status_code == 200, assigned.text
        with SessionLocal() as db:
            connector = get_connector(settings, db, account_a["id"])
            assert connector.base_url == "https://friend-a.example.test"
            assert connector.headers["Authorization"].endswith(
                "friend-a-service-token-that-is-long-enough"
            )

        # A connector definition belongs to one account; assigning the same
        # private Hermes to another tester is rejected.
        reused = admin.put(
            f"/api/v1/admin/accounts/{account_b['id']}/hermes-connector",
            json={"connector_key": "friend-a"},
        )
        assert reused.status_code == 409
    finally:
        client_a.close()
        client_b.close()
