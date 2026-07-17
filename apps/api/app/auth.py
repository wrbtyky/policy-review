from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Annotated

import pyotp
from fastapi import Cookie, Depends, HTTPException, Request, Response, status

from .config import Settings, get_settings
from .schemas import LoginRequest

COOKIE_NAME = "policy_review_session"


def _sign(payload: dict, secret: str) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def _verify(token: str, secret: str) -> dict | None:
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def login(payload: LoginRequest, response: Response, settings: Settings) -> None:
    if not (
        hmac.compare_digest(payload.username, settings.admin_username)
        and hmac.compare_digest(payload.password, settings.admin_password)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号或密码错误")
    if settings.totp_secret:
        if not payload.totp or not pyotp.TOTP(settings.totp_secret).verify(
            payload.totp, valid_window=1
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="动态验证码错误")
    token = _sign(
        {"sub": settings.admin_username, "exp": int(time.time()) + 12 * 60 * 60},
        settings.session_secret,
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.env == "production",
        samesite="strict",
        max_age=12 * 60 * 60,
        path="/",
    )


def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def require_auth(
    request: Request,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    settings: Settings = Depends(get_settings),
) -> str:
    if settings.auth_disabled:
        return "local-dev"
    if request.url.path.endswith("/auth/login"):
        return "anonymous"
    payload = _verify(token or "", settings.session_secret)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    return str(payload["sub"])


AuthActor = Annotated[str, Depends(require_auth)]
