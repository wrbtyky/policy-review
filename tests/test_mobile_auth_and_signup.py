"""Security and isolation tests for iOS Bearer token auth and public self-registration."""

from __future__ import annotations

import pytest
from app.config import get_settings
from app.db import SessionLocal
from app.deletions import finalize_deleted_accounts
from app.main import app
from app.models import LoginRateLimit
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _enable_auth(monkeypatch, *, allow_self_registration: bool = False) -> None:
    monkeypatch.setenv("APP_AUTH_DISABLED", "false")
    monkeypatch.setenv("APP_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("APP_ADMIN_PASSWORD", "AdminPass-123456!")
    monkeypatch.setenv("APP_SESSION_SECRET", "mobile-auth-test-secret-0123456789abcdef")
    monkeypatch.setenv(
        "APP_ALLOW_SELF_REGISTRATION", "true" if allow_self_registration else "false"
    )
    get_settings.cache_clear()


def test_mobile_bearer_login_access_and_logout_revocation(monkeypatch) -> None:
    _enable_auth(monkeypatch, allow_self_registration=False)
    with TestClient(app) as client:
        login_resp = client.post(
            "/api/v1/auth/login",
            json={
                "username": "admin",
                "password": "AdminPass-123456!",
                "return_token": True,
            },
        )
        assert login_resp.status_code == 200
        body = login_resp.json()
        assert body["tokenType"] == "Bearer"
        token = body["accessToken"]
        assert isinstance(token, str) and "." in token
        assert body["expiresAt"]

        # Clear cookies to prove Bearer token works independently (native iOS URLSession mode)
        client.cookies.clear()
        headers = {"Authorization": f"Bearer {token}"}

        status_resp = client.get("/api/v1/auth/status", headers=headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["authenticated"] is True
        assert status_resp.json()["account"]["username"] == "admin"
        assert status_resp.json()["selfRegistrationEnabled"] is False

        customers_resp = client.get("/api/v1/customers", headers=headers)
        assert customers_resp.status_code == 200

        # Logout with Bearer token revokes session_version on server
        logout_resp = client.post("/api/v1/auth/logout", headers=headers)
        assert logout_resp.status_code == 200

        # Previously issued Bearer token must fail closed immediately
        after_logout = client.get("/api/v1/customers", headers=headers)
        assert after_logout.status_code == 401


def test_self_signup_disabled_by_default_fails_closed(monkeypatch) -> None:
    _enable_auth(monkeypatch, allow_self_registration=False)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/auth/signup",
            json={
                "username": "public_user1",
                "display_name": "公开用户",
                "password": "StrongPassword!123",
                "agreed_to_terms": True,
                "return_token": True,
            },
        )
        assert resp.status_code == 403


def test_self_signup_isolation_no_admin_ai_and_self_deletion(monkeypatch) -> None:
    _enable_auth(monkeypatch, allow_self_registration=True)
    with TestClient(app) as client:
        # 1. Admin creates a customer under legacy admin tenant
        admin_login = client.post(
            "/api/v1/auth/login",
            json={
                "username": "admin",
                "password": "AdminPass-123456!",
                "return_token": True,
            },
        )
        admin_token = admin_login.json()["accessToken"]
        client.cookies.clear()

        # 2. Reserved username & unaccepted terms are rejected
        reserved = client.post(
            "/api/v1/auth/signup",
            json={
                "username": "root",
                "display_name": "Root",
                "password": "StrongPassword!123",
                "agreed_to_terms": True,
            },
        )
        assert reserved.status_code == 400

        no_terms = client.post(
            "/api/v1/auth/signup",
            json={
                "username": "ios_user_01",
                "display_name": "测试用户",
                "password": "StrongPassword!123",
                "agreed_to_terms": False,
            },
        )
        assert no_terms.status_code == 422

        # 3. Valid public self-signup returns isolated account + one-time recoveryKey + Bearer token
        signup = client.post(
            "/api/v1/auth/signup",
            json={
                "username": "ios_user_01",
                "display_name": "王小明",
                "password": "StrongPassword!123",
                "agreed_to_terms": True,
                "return_token": True,
            },
        )
        assert signup.status_code == 201
        data = signup.json()
        assert data["account"]["username"] == "ios_user_01"
        assert data["account"]["role"] == "tester"
        assert data["account"]["hermesConnected"] is False
        assert len(data["recoveryKey"]) >= 32
        user_token = data["accessToken"]

        client.cookies.clear()
        user_headers = {"Authorization": f"Bearer {user_token}"}

        # 4. Self-registered user NEVER inherits admin AI or admin endpoints
        assert client.get("/api/v1/ai/status", headers=user_headers).status_code == 403
        assert client.get("/api/v1/admin/accounts", headers=user_headers).status_code == 403

        # 5. Password change invalidates old Bearer token immediately
        change_pw = client.post(
            "/api/v1/auth/change-password",
            headers=user_headers,
            json={
                "current_password": "StrongPassword!123",
                "new_password": "NewStrongPassword!456",
            },
        )
        assert change_pw.status_code == 200
        client.cookies.clear()
        assert client.get("/api/v1/customers", headers=user_headers).status_code == 401

        # 6. Re-login with new password & self-delete account revokes session
        relogin = client.post(
            "/api/v1/auth/login",
            json={
                "username": "ios_user_01",
                "password": "NewStrongPassword!456",
                "return_token": True,
            },
        )
        assert relogin.status_code == 200
        new_token = relogin.json()["accessToken"]
        client.cookies.clear()
        new_headers = {"Authorization": f"Bearer {new_token}"}

        delete_resp = client.delete("/api/v1/account", headers=new_headers)
        assert delete_resp.status_code == 202
        assert client.get("/api/v1/customers", headers=new_headers).status_code == 401
        with SessionLocal() as db:
            assert finalize_deleted_accounts(db) >= 1

        # Admin token still works unaffected
        assert (
            client.get(
                "/api/v1/customers", headers={"Authorization": f"Bearer {admin_token}"}
            ).status_code
            == 200
        )


def test_self_signup_rate_limit(monkeypatch) -> None:
    _enable_auth(monkeypatch, allow_self_registration=True)
    with SessionLocal() as db:
        db.query(LoginRateLimit).filter(LoginRateLimit.bucket_key.like("signup:%")).delete()
        db.commit()
    with TestClient(app) as client:
        for i in range(5):
            resp = client.post(
                "/api/v1/auth/signup",
                json={
                    "username": f"rate_user_{i}",
                    "display_name": f"用户{i}",
                    "password": "StrongPassword!123",
                    "agreed_to_terms": True,
                },
            )
            assert resp.status_code == 201
        blocked = client.post(
            "/api/v1/auth/signup",
            json={
                "username": "rate_user_overflow",
                "display_name": "超限用户",
                "password": "StrongPassword!123",
                "agreed_to_terms": True,
            },
        )
        assert blocked.status_code == 429
