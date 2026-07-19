import time
from dataclasses import replace

import pyotp
import pytest
from app.auth import _sign, _verify, ensure_admin_account, login, require_principal
from app.config import get_settings
from app.db import SessionLocal, create_schema
from app.main import _login_failures, app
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


def test_legacy_admin_cookie_is_revoked_after_session_version_changes() -> None:
    settings = auth_settings()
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
