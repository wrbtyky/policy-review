from dataclasses import replace

import pyotp
import pytest
from app.auth import _verify, login
from app.config import get_settings
from app.schemas import LoginRequest
from fastapi import HTTPException, Response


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
    login(LoginRequest(username="advisor", password="a-strong-test-password"), response, settings)
    cookie = response.headers["set-cookie"]
    token = cookie.split(";", 1)[0].split("=", 1)[1]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert _verify(token, settings.session_secret)["sub"] == "advisor"


def test_login_rejects_wrong_password_and_checks_totp() -> None:
    settings = auth_settings(totp_secret=pyotp.random_base32())
    with pytest.raises(HTTPException) as wrong:
        login(LoginRequest(username="advisor", password="wrong"), Response(), settings)
    assert wrong.value.status_code == 401

    code = pyotp.TOTP(settings.totp_secret).now()
    response = Response()
    login(
        LoginRequest(username="advisor", password="a-strong-test-password", totp=code),
        response,
        settings,
    )
    assert "policy_review_session=" in response.headers["set-cookie"]
