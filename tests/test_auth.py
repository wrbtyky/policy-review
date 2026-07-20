import time
from dataclasses import replace

import pyotp
import pytest
from app.ai_license import fingerprint, issue_license_key, verify_license_key
from app.auth import (
    MIGRATED_ADMIN_PASSWORD_PLACEHOLDER,
    _sign,
    _verify,
    ensure_admin_account,
    login,
    require_principal,
    verify_password,
)
from app.config import get_settings
from app.db import SessionLocal, create_schema
from app.main import _login_failures, app
from app.models import LEGACY_ADMIN_ID, AIAccessGrant, UserAccount
from app.schemas import LoginRequest
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
from starlette.requests import Request


def auth_settings(**changes):
    return replace(
        get_settings(),
        auth_disabled=False,
        admin_username="advisor",
        admin_password="a-strong-test-password",
        session_secret="test-only-key-not-a-production-secret",
        **changes,
    )


def test_login_issues_a_valid_http_only_session() -> None:
    response = Response()
    settings = auth_settings()
    create_schema()
    with SessionLocal() as db:
        ensure_admin_account(db, settings)
        login(
            LoginRequest(username="advisor", password="a-strong-test-password"),
            response,
            settings,
            db,
        )
    cookie = response.headers["set-cookie"]
    token = cookie.split(";", 1)[0].split("=", 1)[1]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert _verify(token, settings.session_secret)["sub"] == "advisor"


def test_login_rejects_wrong_password_and_checks_totp() -> None:
    settings = auth_settings(totp_secret=pyotp.random_base32())
    create_schema()
    with SessionLocal() as db:
        ensure_admin_account(db, settings)
        with pytest.raises(HTTPException) as wrong:
            login(LoginRequest(username="advisor", password="wrong"), Response(), settings, db)
    assert wrong.value.status_code == 401

    code = pyotp.TOTP(settings.totp_secret).now()
    response = Response()
    with SessionLocal() as db:
        login(
            LoginRequest(username="advisor", password="a-strong-test-password", totp=code),
            response,
            settings,
            db,
        )
    assert "policy_review_session=" in response.headers["set-cookie"]


def test_migrated_admin_placeholder_keeps_legacy_session_version() -> None:
    settings = auth_settings()
    create_schema()
    with SessionLocal() as db:
        account = db.get(UserAccount, LEGACY_ADMIN_ID)
        if account is None:
            account = UserAccount(
                id=LEGACY_ADMIN_ID,
                username="legacy-admin",
                display_name="管理员",
                password_hash=MIGRATED_ADMIN_PASSWORD_PLACEHOLDER,
                role="admin",
                session_version=1,
                hermes_connector_key="default",
            )
        else:
            account.username = "legacy-admin"
            account.password_hash = MIGRATED_ADMIN_PASSWORD_PLACEHOLDER
            account.session_version = 1
        db.add(account)
        db.commit()

        bootstrapped = ensure_admin_account(db, settings)

        assert bootstrapped.session_version == 1
        assert verify_password(settings.admin_password, bootstrapped.password_hash)


def test_login_rate_limit_blocks_repeated_password_guessing() -> None:
    _login_failures.clear()
    try:
        with TestClient(app) as client:
            for _ in range(5):
                response = client.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "definitely-wrong"},
                )
                assert response.status_code == 401
            blocked = client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "definitely-wrong"},
            )
            assert blocked.status_code == 429
            assert blocked.headers["cache-control"].startswith("no-store")
    finally:
        _login_failures.clear()


def test_login_rate_limit_cannot_be_bypassed_by_rotating_usernames() -> None:
    _login_failures.clear()
    try:
        with TestClient(app) as client:
            for index in range(5):
                response = client.post(
                    "/api/v1/auth/login",
                    json={
                        "username": f"never-existed-{index}",
                        "password": "definitely-wrong",
                    },
                )
                assert response.status_code == 401
            blocked = client.post(
                "/api/v1/auth/login",
                json={"username": "another-new-name", "password": "definitely-wrong"},
            )
            assert blocked.status_code == 429
            assert len(_login_failures) == 1
    finally:
        _login_failures.clear()


def test_login_rate_limit_fails_closed_when_client_bucket_cap_is_reached(
    monkeypatch,
) -> None:
    _login_failures.clear()
    try:
        _login_failures["another-active-client"] = [time.monotonic()]
        monkeypatch.setattr("app.main.LOGIN_MAX_TRACKED_CLIENTS", 1)
        with TestClient(app) as client:
            blocked = client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "definitely-wrong"},
            )
        assert blocked.status_code == 429
        assert len(_login_failures) == 1
    finally:
        _login_failures.clear()


def test_legacy_admin_cookie_is_revoked_after_session_version_changes() -> None:
    settings = replace(auth_settings(), admin_username="Mixed-Advisor")
    create_schema()
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/reviews",
            "headers": [],
            "query_string": b"",
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
        }
    )
    legacy_cookie = _sign(
        {"sub": settings.admin_username, "exp": int(time.time()) + 3600},
        settings.session_secret,
    )
    with SessionLocal() as db:
        account = ensure_admin_account(db, settings)
        account.session_version = 1
        db.commit()
        assert require_principal(request, legacy_cookie, settings, db).is_admin

        account.session_version = 2
        db.commit()
        with pytest.raises(HTTPException) as revoked:
            require_principal(request, legacy_cookie, settings, db)
        assert revoked.value.status_code == 401


def test_ai_activation_normalizes_admin_and_license_usernames() -> None:
    base = get_settings()
    license_secret = "test-license-signing-secret-that-is-long-enough"
    password = "mixed-admin-password-at-least-12"
    settings = replace(
        base,
        auth_disabled=False,
        admin_username="Mixed-Advisor",
        admin_password=password,
        session_secret="mixed-admin-session-secret-at-least-32-bytes",
        totp_secret=None,
        ai_feature_enabled=True,
        ai_entitlements=frozenset({"analysis"}),
        ai_license_secret=license_secret,
        hermes_model_gateway_url="http://hermes-model-gateway.invalid",
        hermes_service_token="model-service-token-that-is-long-enough-1234",
    )
    license_key = issue_license_key(
        license_secret,
        username="MIXED-ADVISOR",
    )
    claims = verify_license_key(license_key, license_secret)
    create_schema()
    with SessionLocal() as db:
        ensure_admin_account(db, settings)
        db.add(
            AIAccessGrant(
                license_id=claims.license_id,
                key_fingerprint=fingerprint(license_key),
                username="Mixed-Advisor",
                entitlements_json=list(claims.entitlements),
                expires_at=claims.expires_at,
            )
        )
        db.commit()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    try:
        logged_in = client.post(
            "/api/v1/auth/login",
            json={"username": "mixed-advisor", "password": password},
        )
        assert logged_in.status_code == 200, logged_in.text
        status_response = client.get("/api/v1/ai/status")
        assert status_response.status_code == 200, status_response.text
        assert status_response.json()["authorized"] is True
        activated = client.post(
            "/api/v1/ai/activate",
            json={"license_key": license_key, "current_password": password},
        )
        assert activated.status_code == 200, activated.text
        assert activated.json()["username"] == "mixed-advisor"
        with SessionLocal() as db:
            stored = db.query(AIAccessGrant).filter_by(license_id=claims.license_id).one()
            assert stored.username == "mixed-advisor"
    finally:
        client.close()
        app.dependency_overrides.pop(get_settings, None)
        with SessionLocal() as db:
            ensure_admin_account(db, base)
