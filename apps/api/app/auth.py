from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .db import get_db
from .models import UserAccount
from .schemas import LoginRequest

COOKIE_NAME = "policy_review_session"
COOKIE_TTL_SECONDS = 12 * 60 * 60
MOBILE_TOKEN_TTL_SECONDS = 7 * 24 * 60 * 60
LEGACY_ADMIN_ID = "00000000-0000-4000-8000-000000000001"
PASSWORD_HASHER = PasswordHasher()
MIGRATED_ADMIN_PASSWORD_PLACEHOLDER = "pending-api-bootstrap"


@dataclass(frozen=True)
class Principal:
    account_id: str
    username: str
    display_name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def normalize_username(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().lower()


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(encoded, password)
    except (InvalidHashError, VerifyMismatchError):
        return False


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


def ensure_admin_account(db: Session, settings: Settings) -> UserAccount:
    """Bootstrap the env-configured administrator without storing its plaintext password."""
    username = normalize_username(settings.admin_username)
    account = db.get(UserAccount, LEGACY_ADMIN_ID)
    collision = db.query(UserAccount).filter_by(username=username).one_or_none()
    if collision and collision.id != LEGACY_ADMIN_ID:
        raise RuntimeError("APP_ADMIN_USERNAME conflicts with an existing tester account")
    if account is None:
        account = UserAccount(
            id=LEGACY_ADMIN_ID,
            username=username,
            display_name="管理员",
            password_hash=hash_password(settings.admin_password),
            role="admin",
            is_active=True,
            hermes_connector_key="default",
        )
    else:
        account.username = username
        account.role = "admin"
        account.is_active = True
        account.hermes_connector_key = "default"
        if account.password_hash == MIGRATED_ADMIN_PASSWORD_PLACEHOLDER:
            # The 0004 migration creates this placeholder solely so the API can
            # replace it with the environment password at first startup. Keep
            # session_version=1 so still-valid v0.6.2 administrator cookies
            # remain compatible during the controlled upgrade window.
            account.password_hash = hash_password(settings.admin_password)
        elif not verify_password(settings.admin_password, account.password_hash):
            account.password_hash = hash_password(settings.admin_password)
            account.session_version += 1
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def principal_for(account: UserAccount) -> Principal:
    return Principal(
        account_id=account.id,
        username=account.username,
        display_name=account.display_name,
        role=account.role,
    )


def extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    scheme, _, credentials = auth_header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = credentials.strip()
    return token or None


def create_session_token(
    account: UserAccount,
    settings: Settings,
    *,
    ttl_seconds: int = COOKIE_TTL_SECONDS,
) -> tuple[str, datetime]:
    exp_ts = int(time.time()) + ttl_seconds
    token = _sign(
        {
            "uid": account.id,
            "sub": account.username,
            "role": account.role,
            "sv": account.session_version,
            "exp": exp_ts,
        },
        settings.session_secret,
    )
    return token, datetime.fromtimestamp(exp_ts, tz=UTC)


def issue_session(
    account: UserAccount,
    response: Response,
    settings: Settings,
    *,
    return_token: bool = False,
) -> tuple[str, datetime]:
    ttl = MOBILE_TOKEN_TTL_SECONDS if return_token else COOKIE_TTL_SECONDS
    token, expires_at = create_session_token(account, settings, ttl_seconds=ttl)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.env == "production",
        samesite="strict",
        max_age=ttl,
        path="/",
    )
    return token, expires_at


def login(
    payload: LoginRequest,
    response: Response,
    settings: Settings,
    db: Session,
) -> Principal:
    username = normalize_username(payload.username)
    account = db.query(UserAccount).filter_by(username=username).one_or_none()
    if not account or not account.is_active or not verify_password(
        payload.password, account.password_hash
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号或密码错误")
    if account.role == "admin" and settings.totp_secret:
        if not payload.totp or not pyotp.TOTP(settings.totp_secret).verify(
            payload.totp, valid_window=1
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="动态验证码错误")
    account.last_login_at = datetime.now(UTC)
    db.add(account)
    db.commit()
    issue_session(account, response, settings)
    return principal_for(account)


def logout(
    response: Response,
    token: str | None = None,
    settings: Settings | None = None,
    db: Session | None = None,
) -> None:
    if token and settings and db and not settings.auth_disabled:
        payload = _verify(token, settings.session_secret)
        if payload:
            account_id = str(payload.get("uid") or "")
            if not account_id and hmac.compare_digest(
                normalize_username(str(payload.get("sub") or "")),
                normalize_username(settings.admin_username),
            ):
                account_id = LEGACY_ADMIN_ID
            account = db.get(UserAccount, account_id) if account_id else None
            if account and account.is_active:
                account.session_version += 1
                db.add(account)
                db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")


def require_principal(
    request: Request,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Principal:
    if settings.auth_disabled:
        return principal_for(ensure_admin_account(db, settings))
    if request.url.path.endswith(("/auth/login", "/auth/register", "/auth/signup")):
        return Principal("anonymous", "anonymous", "未登录", "anonymous")
    effective_token = extract_bearer_token(request) or token
    payload = _verify(effective_token or "", settings.session_secret)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    account_id = str(payload.get("uid") or "")
    legacy_subject = normalize_username(str(payload.get("sub") or ""))
    if not account_id and hmac.compare_digest(
        legacy_subject, normalize_username(settings.admin_username)
    ):
        # Accept a v0.6.2 administrator cookie only during the upgrade window.
        account_id = LEGACY_ADMIN_ID
    account = db.get(UserAccount, account_id)
    # v0.6.2 cookies did not contain ``sv``. Treat them as version 1 rather
    # than whatever the account currently has, so a later password change
    # reliably revokes every legacy session as well.
    token_session_version = int(payload.get("sv", 1))
    if (
        not account
        or not account.is_active
        or token_session_version != account.session_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效，请重新登录",
        )
    return principal_for(account)


def require_auth(principal: Annotated[Principal, Depends(require_principal)]) -> str:
    return principal.username


def require_admin(principal: Annotated[Principal, Depends(require_principal)]) -> Principal:
    if not principal.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅管理员可以执行此操作")
    return principal


AuthPrincipal = Annotated[Principal, Depends(require_principal)]
AdminPrincipal = Annotated[Principal, Depends(require_admin)]
AuthActor = Annotated[str, Depends(require_auth)]
