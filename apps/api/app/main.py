from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
import shutil
import time
from collections import defaultdict
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock, Semaphore
from urllib.parse import quote
from uuid import uuid4

from fastapi import (
    BackgroundTasks,
    Cookie,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .ai_license import fingerprint, verify_license_key
from .ai_service import (
    active_grant,
    generate_analysis,
    serialize_session,
    session_answer,
    update_session_answer,
)
from .apple_auth import AppleAuthError, verify_apple_identity_token
from .auth import (
    COOKIE_NAME,
    AdminPrincipal,
    AuthActor,
    AuthPrincipal,
    ensure_admin_account,
    extract_bearer_token,
    hash_password,
    issue_session,
    login,
    logout,
    normalize_username,
    require_auth,
    require_principal,
    verify_password,
)
from .config import Settings, get_settings, prepare_runtime_directories
from .crm_payload import crm_review_payload
from .db import SessionLocal, create_schema, get_db
from .health import liveness_status, readiness_status
from .integrations import (
    CustomerQuery,
    IntegrationUnavailable,
    connector_configured,
    get_connector,
    rank_candidates,
)
from .model_gateway import ModelGatewayError
from .models import (
    DELETED_USERNAME_PREFIX,
    AccountInvitation,
    AgentProfile,
    AIAccessGrant,
    AISession,
    AuditEvent,
    Customer,
    DeletionJob,
    IntegrationLink,
    LoginRateLimit,
    PolicyDeadline,
    Review,
    ReviewJob,
    SyncAttempt,
    UserAccount,
)
from .release_meta import application_version, release_metadata
from .reports import render_encrypted_html, render_long_png, render_pdf, render_summary_png
from .review_domain import normalize_review_data
from .routers.service_loop import router as service_loop_router
from .schemas import (
    AccountUpdate,
    AgentProfileUpdate,
    AIAnalysisResponse,
    AIAnswer,
    AILicenseActivate,
    AppleSignInRequest,
    CustomerCandidateQuery,
    CustomerLinkCreate,
    CustomerResponse,
    ExportRequest,
    HermesConnectorAssignment,
    InvitationCreate,
    LoginRequest,
    PasswordChange,
    PasswordReset,
    RegistrationRequest,
    ReviewJobCreated,
    ReviewJobResponse,
    ReviewPatch,
    ReviewResponse,
    SelfSignupRequest,
    UnlockRequest,
)
from .services import (
    create_review_job,
    expire_account_review_jobs,
    external_review_ids_requiring_withdrawal,
    process_review_job,
    run_temp_storage_sweeper,
    serialize_review,
)
from .tenancy import integration_source as _integration_source
from .tenancy import owned_review as _owned_review_scoped

CONSENT_VERSION = "privacy-v4"
LOGIN_WINDOW_SECONDS = 10 * 60
LOGIN_MAX_FAILURES = 5
LOGIN_ACCOUNT_MAX_FAILURES = 10
LOGIN_MAX_TRACKED_CLIENTS = 10_000
SIGNUP_WINDOW_SECONDS = 60 * 60
SIGNUP_MAX_PER_IP = 5
RESERVED_USERNAMES = frozenset({"admin", "administrator", "root", "system", "support", "anonymous"})
_login_failures: dict[str, list[float]] = defaultdict(list)
_login_failure_lock = Lock()
LOGGER = logging.getLogger("policy-review-api")


def _prune_login_failures(now: float) -> None:
    """Drop expired buckets while the caller holds ``_login_failure_lock``."""

    for client_key, failures in list(_login_failures.items()):
        recent = [value for value in failures if now - value <= LOGIN_WINDOW_SECONDS]
        if recent:
            _login_failures[client_key] = recent
        else:
            _login_failures.pop(client_key, None)


APP_VERSION = application_version()


@asynccontextmanager
async def lifespan(_: FastAPI):
    config = get_settings()
    config.validate_for_startup()
    prepare_runtime_directories(config)
    if config.env != "production":
        create_schema()
    bootstrap_db = SessionLocal()
    try:
        ensure_admin_account(bootstrap_db, config)
        # Recover orphaned parsing jobs left mid-flight by a prior process crash/restart.
        orphans = (
            bootstrap_db.query(ReviewJob)
            .filter(ReviewJob.status.in_(("queued", "processing")))
            .all()
        )
        for orphan in orphans:
            if orphan.temp_dir and Path(orphan.temp_dir).is_dir():
                orphan.status = "awaiting_password"
                orphan.progress = 0
                orphan.message = "服务重启中断了上次解析，请重新输入密码继续"
            else:
                orphan.status = "failed"
                orphan.error = "服务重启后临时文件已清理，请重新上传 PDF"
        if orphans:
            bootstrap_db.commit()
    finally:
        bootstrap_db.close()
    app.state.upload_slots = asyncio.Semaphore(config.max_upload_concurrency)
    app.state.parse_slots = Semaphore(config.max_parse_concurrency)
    sweeper = asyncio.create_task(run_temp_storage_sweeper(config))
    try:
        yield
    finally:
        sweeper.cancel()
        with suppress(asyncio.CancelledError):
            await sweeper


settings = get_settings()
app = FastAPI(
    title="保单检视 API",
    version=APP_VERSION,
    description="基础检视无需 AI；授权后可通过 Hermes 生成并人工确认深度解读。",
    lifespan=lifespan,
    docs_url=None if settings.env == "production" else "/docs",
    redoc_url=None if settings.env == "production" else "/redoc",
    openapi_url=None if settings.env == "production" else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(service_loop_router)


@app.middleware("http")
async def security_guard(request: Request, call_next):
    config = get_settings()
    request_id = request.headers.get("X-Request-ID") or str(uuid4())
    origin = request.headers.get("origin")
    if (
        config.env == "production"
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and origin
        and origin not in config.allowed_origins
    ):
        response = JSONResponse(status_code=403, content={"detail": "请求来源不受信任"})
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store, private"
        return response
    request.state.request_id = request_id
    upload_slot = False
    if request.method == "POST" and request.url.path == "/api/v1/review-jobs":
        semaphore = getattr(app.state, "upload_slots", None)
        if semaphore is not None:
            try:
                await asyncio.wait_for(semaphore.acquire(), timeout=0.1)
                upload_slot = True
            except TimeoutError:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": "上传任务繁忙，请稍后重试"},
                )
                response.headers["Retry-After"] = "5"
                response.headers["X-Request-ID"] = request_id
                response.headers["Cache-Control"] = "no-store, private"
                return response
    try:
        response = await call_next(request)
    except Exception:
        LOGGER.error(
            "request_id=%s method=%s path=%s status=500",
            request_id,
            request.method,
            request.url.path,
        )
        raise
    finally:
        if upload_slot:
            semaphore.release()
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Request-ID"] = request_id
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Pragma"] = "no-cache"
    if request.url.path not in {"/api/health/live", "/api/health/ready"}:
        LOGGER.info(
            "request_id=%s method=%s path=%s status=%s",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
        )
    return response


def _run_job(job_id: str, passwords: dict[str, str]) -> None:
    slots: Semaphore | None = getattr(app.state, "parse_slots", None)
    if slots is not None:
        slots.acquire()
    db = SessionLocal()
    try:
        process_review_job(db, job_id, passwords)
    except Exception:
        # 状态和安全清理由 service 统一记录；密码不会进入日志。
        pass
    finally:
        passwords.clear()
        db.close()
        if slots is not None:
            slots.release()


@app.get("/api/health")
def health(config: Settings = Depends(get_settings)) -> dict:
    return {
        "status": "ok",
        "version": app.version,
        "ai": {
            "enabled": config.ai_enabled,
            "entitlements": sorted(config.ai_entitlements) if config.ai_enabled else [],
        },
        "integration": {"enabled": config.integration_enabled},
        "retention": {"days": config.data_retention_days},
    }


def _application_meta() -> dict[str, str | None]:
    return release_metadata()


@app.get("/api/meta")
@app.get("/api/v1/meta")
def application_meta() -> dict[str, str | None]:
    return _application_meta()


@app.get("/api/health/live")
def health_live() -> dict[str, str]:
    return liveness_status()


@app.get("/api/health/ready")
def health_ready(db: Session = Depends(get_db), config: Settings = Depends(get_settings)):
    payload, ready = readiness_status(db, config)
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@app.get("/api/v1/auth/status")
def auth_status(
    request: Request,
    config: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict:
    authenticated = config.auth_disabled
    principal = None
    if not authenticated:
        try:
            auth_token = extract_bearer_token(request) or request.cookies.get(COOKIE_NAME)
            principal = require_principal(request, auth_token, config, db)
            authenticated = True
        except HTTPException:
            authenticated = False
    elif config.auth_disabled:
        principal = require_principal(request, None, config, db)
    return {
        "authDisabled": config.auth_disabled,
        "totpRequired": bool(config.totp_secret),
        "selfRegistrationEnabled": config.allow_self_registration,
        "appleSignInEnabled": bool(config.apple_client_ids),
        "authenticated": authenticated,
        "account": (
            _account_payload(db.get(UserAccount, principal.account_id), config)
            if principal
            else None
        ),
    }


@app.post("/api/v1/auth/login")
def auth_login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    config: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    client_key = client_ip
    account_bucket_key = f"acct:{normalize_username(payload.username)}"
    now = time.monotonic()
    utc_now = datetime.now(UTC)
    with _login_failure_lock:
        _prune_login_failures(now)
        if client_key not in _login_failures and len(_login_failures) >= LOGIN_MAX_TRACKED_CLIENTS:
            raise HTTPException(
                status_code=429,
                detail="登录保护正在限流，请稍后重试",
            )
        recent = _login_failures[client_key]
        if len(recent) >= LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="登录失败次数过多，请十分钟后重试")
    db_bucket = db.get(LoginRateLimit, account_bucket_key)
    if db_bucket is not None:
        window_start = _as_utc(db_bucket.window_started_at)
        if (utc_now - window_start).total_seconds() > LOGIN_WINDOW_SECONDS:
            db.delete(db_bucket)
            db.commit()
            db_bucket = None
        elif db_bucket.attempts >= LOGIN_ACCOUNT_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="该账号登录失败次数过多，请十分钟后重试")
    try:
        principal = login(payload, response, config, db)
    except HTTPException:
        with _login_failure_lock:
            _login_failures[client_key].append(now)
        if db_bucket is None:
            db_bucket = LoginRateLimit(
                bucket_key=account_bucket_key,
                attempts=1,
                window_started_at=utc_now,
                updated_at=utc_now,
            )
            db.add(db_bucket)
        else:
            db_bucket.attempts += 1
            db_bucket.updated_at = utc_now
        db.commit()
        raise
    with _login_failure_lock:
        _login_failures.pop(client_key, None)
    if db_bucket is not None:
        db.delete(db_bucket)
        db.commit()
    account = db.get(UserAccount, principal.account_id)
    assert account is not None
    result: dict = {"ok": True, "account": _account_payload(account, config)}
    if payload.return_token:
        token, expires_at = issue_session(account, response, config, return_token=True)
        result["accessToken"] = token
        result["tokenType"] = "Bearer"
        result["expiresAt"] = expires_at.isoformat()
    return result


def _code_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _account_payload(account: UserAccount, config: Settings) -> dict:
    return {
        "id": account.id,
        "username": account.username,
        "displayName": account.display_name,
        "role": account.role,
        "hermesConnected": connector_configured(config, account),
        "authProvider": "apple" if account.apple_sub else "password",
    }


@app.post("/api/v1/auth/register", status_code=201)
def auth_register(
    payload: RegistrationRequest,
    response: Response,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    username = normalize_username(payload.username)
    if username.startswith(DELETED_USERNAME_PREFIX):
        raise HTTPException(status_code=400, detail="该账号名前缀由系统保留")
    recovery_key = secrets.token_urlsafe(32)
    invitation = (
        db.query(AccountInvitation)
        .filter_by(code_hash=_code_hash(payload.invitation_code))
        .one_or_none()
    )
    now = datetime.now(UTC)
    if (
        not invitation
        or invitation.purpose != "register"
        or invitation.revoked_at
        or invitation.used_at
        or _as_utc(invitation.expires_at) < now
    ):
        raise HTTPException(status_code=400, detail="邀请码无效、已使用或已经过期")
    account = UserAccount(
        username=username,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        recovery_key_hash=_code_hash(recovery_key),
        role="tester",
        is_active=True,
        created_by_id=invitation.created_by_id,
    )
    db.add(account)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该账号名已被使用") from exc
    claimed = db.execute(
        update(AccountInvitation)
        .where(
            AccountInvitation.id == invitation.id,
            AccountInvitation.purpose == "register",
            AccountInvitation.used_at.is_(None),
            AccountInvitation.revoked_at.is_(None),
            AccountInvitation.expires_at >= now,
        )
        .values(used_at=now, used_by_id=account.id)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="邀请码无效、已使用或已经过期")
    db.add(
        AuditEvent(
            account_id=account.id,
            event_type="account.registered",
            actor=account.username,
            entity_id=account.id,
            payload_json={"invitation_id": invitation.id},
        )
    )
    db.commit()
    db.refresh(account)
    token, expires_at = issue_session(
        account, response, config, return_token=payload.return_token
    )
    result: dict = {
        "ok": True,
        "account": _account_payload(account, config),
        # Shown once to the tester. Only its hash is retained; administrators
        # never receive it and therefore cannot use an admin-created reset link
        # to impersonate the account.
        "recoveryKey": recovery_key,
    }
    if payload.return_token:
        result["accessToken"] = token
        result["tokenType"] = "Bearer"
        result["expiresAt"] = expires_at.isoformat()
    return result


@app.post("/api/v1/auth/signup", status_code=201)
def auth_signup(
    payload: SelfSignupRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if not config.allow_self_registration:
        raise HTTPException(status_code=403, detail="当前未开放自助注册，请联系管理员获取邀请链接")
    username = normalize_username(payload.username)
    if username.startswith(DELETED_USERNAME_PREFIX) or username in RESERVED_USERNAMES:
        raise HTTPException(status_code=400, detail="该账号名由系统保留，请更换其他账号名")
    client_ip = request.client.host if request.client else "unknown"
    signup_bucket_key = f"signup:{client_ip}"
    now = datetime.now(UTC)
    db_bucket = db.get(LoginRateLimit, signup_bucket_key)
    if db_bucket is not None:
        window_start = _as_utc(db_bucket.window_started_at)
        if (now - window_start).total_seconds() > SIGNUP_WINDOW_SECONDS:
            db.delete(db_bucket)
            db.commit()
            db_bucket = None
        elif db_bucket.attempts >= SIGNUP_MAX_PER_IP:
            raise HTTPException(status_code=429, detail="注册过于频繁，请一小时后重试")

    recovery_key = secrets.token_urlsafe(32)
    account = UserAccount(
        username=username,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        recovery_key_hash=_code_hash(recovery_key),
        role="tester",
        is_active=True,
        hermes_connector_key=None,
    )
    db.add(account)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该账号名已被使用") from exc

    if db_bucket is None:
        db.add(
            LoginRateLimit(
                bucket_key=signup_bucket_key,
                attempts=1,
                window_started_at=now,
                updated_at=now,
            )
        )
    else:
        db_bucket.attempts += 1
        db_bucket.updated_at = now
    db.add(
        AuditEvent(
            account_id=account.id,
            event_type="account.self_registered",
            actor=account.username,
            entity_id=account.id,
            payload_json={"agreed_to_terms": True},
        )
    )
    db.commit()
    db.refresh(account)
    token, expires_at = issue_session(
        account, response, config, return_token=payload.return_token
    )
    result: dict = {
        "ok": True,
        "account": _account_payload(account, config),
        "recoveryKey": recovery_key,
    }
    if payload.return_token:
        result["accessToken"] = token
        result["tokenType"] = "Bearer"
        result["expiresAt"] = expires_at.isoformat()
    return result


@app.post("/api/v1/auth/apple")
def auth_apple(
    payload: AppleSignInRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if not config.apple_client_ids:
        raise HTTPException(status_code=403, detail="当前未启用 Apple 账号登录")

    client_ip = request.client.host if request.client else "unknown"
    bucket_key = f"apple:{client_ip}"
    now = datetime.now(UTC)
    db_bucket = db.get(LoginRateLimit, bucket_key)
    if db_bucket is not None:
        window_start = _as_utc(db_bucket.window_started_at)
        if (now - window_start).total_seconds() > LOGIN_WINDOW_SECONDS:
            db.delete(db_bucket)
            db.commit()
            db_bucket = None
        elif db_bucket.attempts >= LOGIN_ACCOUNT_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="Apple 登录尝试过于频繁，请稍后再试")

    try:
        claims = verify_apple_identity_token(
            payload.identity_token,
            allowed_audiences=config.apple_client_ids,
            raw_nonce=payload.nonce,
        )
    except AppleAuthError as exc:
        if db_bucket is None:
            db.add(
                LoginRateLimit(
                    bucket_key=bucket_key,
                    attempts=1,
                    window_started_at=now,
                    updated_at=now,
                )
            )
        else:
            db_bucket.attempts += 1
            db_bucket.updated_at = now
        db.commit()
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if db_bucket is not None:
        db.delete(db_bucket)

    account = db.query(UserAccount).filter_by(apple_sub=claims.sub).one_or_none()
    is_new_account = False
    if account is not None:
        if not account.is_active or account.deleted_at is not None:
            raise HTTPException(status_code=403, detail="该账号已停用，请联系管理员")
        account.last_login_at = now
        db.add(
            AuditEvent(
                account_id=account.id,
                event_type="account.apple_login",
                actor=account.username,
                entity_id=account.id,
                payload_json={},
            )
        )
        db.commit()
        db.refresh(account)
    else:
        is_new_account = True
        sub_digest = hashlib.sha256(claims.sub.encode("utf-8")).hexdigest()[:16]
        candidate_username = f"apple_{sub_digest}"
        if db.query(UserAccount).filter_by(username=candidate_username).first() is not None:
            candidate_username = f"apple_{secrets.token_hex(8)}"
        clean_name = (payload.display_name or "").strip()[:120] or "Apple 用户"
        account = UserAccount(
            username=candidate_username,
            display_name=clean_name,
            password_hash=hash_password(secrets.token_urlsafe(36)),
            recovery_key_hash=None,
            apple_sub=claims.sub,
            role="tester",
            is_active=True,
            hermes_connector_key=None,
            last_login_at=now,
        )
        db.add(account)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            account = db.query(UserAccount).filter_by(apple_sub=claims.sub).one_or_none()
            if account is None or not account.is_active or account.deleted_at is not None:
                raise HTTPException(
                    status_code=409, detail="Apple 账号初始化冲突，请重试"
                ) from None
            is_new_account = False
            account.last_login_at = now
        if is_new_account:
            db.add(
                AuditEvent(
                    account_id=account.id,
                    event_type="account.apple_registered",
                    actor=account.username,
                    entity_id=account.id,
                    payload_json={},
                )
            )
        db.commit()
        db.refresh(account)

    token, expires_at = issue_session(
        account, response, config, return_token=payload.return_token
    )
    result: dict = {
        "ok": True,
        "account": _account_payload(account, config),
        "isNewAccount": is_new_account,
    }
    if payload.return_token:
        result["accessToken"] = token
        result["tokenType"] = "Bearer"
        result["expiresAt"] = expires_at.isoformat()
    return result


@app.get("/api/v1/admin/accounts")
def admin_accounts(_: AdminPrincipal, db: Session = Depends(get_db)):
    accounts = db.query(UserAccount).order_by(UserAccount.created_at.desc()).all()
    counts = dict(
        db.query(Customer.account_id, func.count(Customer.id))
        .group_by(Customer.account_id)
        .all()
    )
    current_settings = get_settings()
    return [
        {
            "id": item.id,
            "username": item.username,
            "displayName": item.display_name,
            "role": item.role,
            "isActive": item.is_active,
            "createdAt": item.created_at,
            "lastLoginAt": item.last_login_at,
            "deletionRequestedAt": item.deletion_requested_at,
            "deletedAt": item.deleted_at,
            "hermesConnectorKey": item.hermes_connector_key,
            "hermesConnected": connector_configured(current_settings, item),
            "customerCount": int(counts.get(item.id, 0)),
        }
        for item in accounts
    ]


@app.patch("/api/v1/admin/accounts/{account_id}")
def admin_update_account(
    account_id: str,
    payload: AccountUpdate,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
):
    account = db.get(UserAccount, account_id)
    if not account or account.deleted_at:
        raise HTTPException(status_code=404, detail="账号不存在")
    if account.role == "admin" or account.id == admin.account_id:
        raise HTTPException(status_code=409, detail="不能停用管理员账号")
    if account.deletion_requested_at:
        raise HTTPException(status_code=409, detail="账号正在删除，不能重新启用或修改状态")
    if account.is_active != payload.is_active:
        account.is_active = payload.is_active
        account.session_version += 1
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="account.enabled" if payload.is_active else "account.disabled",
            actor=admin.username,
            entity_id=account.id,
            payload_json={},
        )
    )
    db.commit()
    return {"id": account.id, "isActive": account.is_active}


@app.get("/api/v1/admin/hermes-connectors")
def admin_hermes_connectors(
    _: AdminPrincipal,
    config: Settings = Depends(get_settings),
):
    rows = [
        {
            "key": key,
            "configured": True,
            "kind": "account",
        }
        for key in sorted(config.hermes_account_connectors)
    ]
    if config.hermes_base_url and config.hermes_crm_service_token:
        rows.insert(0, {"key": "default", "configured": True, "kind": "legacy-admin"})
    return rows


@app.put("/api/v1/admin/accounts/{account_id}/hermes-connector")
def admin_assign_hermes_connector(
    account_id: str,
    payload: HermesConnectorAssignment,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    account = db.get(UserAccount, account_id)
    if not account or account.deleted_at:
        raise HTTPException(status_code=404, detail="账号不存在")
    connector_key = payload.connector_key.strip() if payload.connector_key else None
    if account.role == "admin" and connector_key not in {None, "default"}:
        raise HTTPException(status_code=409, detail="旧管理员账号只能使用服务器默认 Hermes")
    if account.role != "admin" and connector_key == "default":
        raise HTTPException(status_code=409, detail="默认 Hermes 只属于管理员，不能分配给其他账号")
    if (
        connector_key
        and connector_key != "default"
        and connector_key not in config.hermes_account_connectors
    ):
        raise HTTPException(status_code=404, detail="该 Hermes 连接尚未在服务器安全配置文件中定义")
    if connector_key:
        already_assigned = (
            db.query(UserAccount)
            .filter(
                UserAccount.hermes_connector_key == connector_key,
                UserAccount.id != account.id,
                UserAccount.deleted_at.is_(None),
            )
            .first()
        )
        if already_assigned:
            raise HTTPException(
                status_code=409,
                detail="该 Hermes 连接已分配给其他账号，不能共享",
            )
    source = _integration_source(account.id)
    active_link = (
        db.query(IntegrationLink)
        .join(Customer, Customer.id == IntegrationLink.customer_id)
        .filter(
            Customer.account_id == account.id,
            IntegrationLink.source_system == source,
        )
        .first()
    )
    if active_link and connector_key != account.hermes_connector_key:
        raise HTTPException(status_code=409, detail="请先撤回并解除该账号现有 Hermes 客户关联")
    account.hermes_connector_key = connector_key
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="account.hermes_connector.assigned",
            actor=admin.username,
            entity_id=account.id,
            payload_json={"connector_key": connector_key},
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="该 Hermes 连接已分配给其他账号，不能共享",
        ) from exc
    return {
        "accountId": account.id,
        "connectorKey": connector_key,
        "hermesConnected": connector_configured(config, account),
    }


@app.get("/api/v1/admin/invitations")
def admin_invitations(_: AdminPrincipal, db: Session = Depends(get_db)):
    rows = db.query(AccountInvitation).order_by(AccountInvitation.created_at.desc()).all()
    return [
        {
            "id": item.id,
            "label": item.label,
            "expiresAt": item.expires_at,
            "usedAt": item.used_at,
            "revokedAt": item.revoked_at,
            "status": (
                "revoked"
                if item.revoked_at
                else "used"
                if item.used_at
                else "expired"
                if _as_utc(item.expires_at) < datetime.now(UTC)
                else "active"
            ),
        }
        for item in rows
    ]


@app.post("/api/v1/admin/invitations", status_code=201)
def admin_create_invitation(
    payload: InvitationCreate,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
):
    code = secrets.token_urlsafe(32)
    invitation = AccountInvitation(
        code_hash=_code_hash(code),
        purpose="register",
        label=payload.label.strip() if payload.label else None,
        created_by_id=admin.account_id,
        expires_at=datetime.now(UTC) + timedelta(days=payload.expires_in_days),
    )
    db.add(invitation)
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="account.invitation.created",
            actor=admin.username,
            entity_id=invitation.id,
            payload_json={"expires_at": invitation.expires_at.isoformat()},
        )
    )
    db.commit()
    db.refresh(invitation)
    return {
        "id": invitation.id,
        "invitationCode": code,
        "expiresAt": invitation.expires_at,
        "registrationUrl": f"/#invite={code}",
    }


@app.delete("/api/v1/admin/invitations/{invitation_id}")
def admin_revoke_invitation(
    invitation_id: str,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
):
    invitation = db.get(AccountInvitation, invitation_id)
    if not invitation:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    if not invitation.used_at:
        invitation.revoked_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="account.invitation.revoked",
            actor=admin.username,
            entity_id=invitation.id,
            payload_json={},
        )
    )
    db.commit()
    return {"ok": True}


@app.post("/api/v1/auth/change-password")
def auth_change_password(
    payload: PasswordChange,
    response: Response,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if principal.is_admin:
        raise HTTPException(
            status_code=409,
            detail="管理员密码由服务器 APP_ADMIN_PASSWORD 管理，请在服务器修改",
        )
    account = db.get(UserAccount, principal.account_id)
    if account and account.apple_sub:
        raise HTTPException(
            status_code=400,
            detail="Apple 账号登录无需在本应用设置密码，请在设备「Apple 账号」中管理安全设置",
        )
    if not account or not verify_password(payload.current_password, account.password_hash):
        raise HTTPException(status_code=401, detail="当前密码错误")
    account.password_hash = hash_password(payload.new_password)
    account.session_version += 1
    db.add(
        AuditEvent(
            account_id=account.id,
            event_type="account.password.changed",
            actor=account.username,
            entity_id=account.id,
            payload_json={},
        )
    )
    db.commit()
    issue_session(account, response, config)
    return {"ok": True}


@app.post("/api/v1/auth/reset-password")
def auth_reset_password(
    payload: PasswordReset,
    response: Response,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    now = datetime.now(UTC)
    invitation = (
        db.query(AccountInvitation)
        .filter_by(code_hash=_code_hash(payload.reset_code), purpose="password_reset")
        .one_or_none()
    )
    if (
        not invitation
        or not invitation.target_account_id
        or invitation.revoked_at
        or invitation.used_at
        or _as_utc(invitation.expires_at) < now
    ):
        raise HTTPException(status_code=400, detail="重置链接无效、已使用或已经过期")
    account = db.get(UserAccount, invitation.target_account_id)
    if not account or not account.is_active or account.deleted_at:
        raise HTTPException(status_code=400, detail="重置链接无效、已使用或已经过期")
    if not account.recovery_key_hash or not hmac.compare_digest(
        account.recovery_key_hash,
        _code_hash(payload.recovery_key),
    ):
        raise HTTPException(status_code=400, detail="恢复密钥不正确")
    claimed = db.execute(
        update(AccountInvitation)
        .where(
            AccountInvitation.id == invitation.id,
            AccountInvitation.purpose == "password_reset",
            AccountInvitation.used_at.is_(None),
            AccountInvitation.revoked_at.is_(None),
            AccountInvitation.expires_at >= now,
        )
        .values(used_at=now, used_by_id=account.id)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="重置链接无效、已使用或已经过期")
    account.password_hash = hash_password(payload.new_password)
    account.session_version += 1
    db.add(
        AuditEvent(
            account_id=account.id,
            event_type="account.password.reset",
            actor=account.username,
            entity_id=account.id,
            payload_json={"invitation_id": invitation.id},
        )
    )
    db.commit()
    issue_session(account, response, config)
    return {"ok": True}


@app.post("/api/v1/admin/accounts/{account_id}/password-reset", status_code=201)
def admin_create_password_reset(
    account_id: str,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
):
    account = db.get(UserAccount, account_id)
    if not account or account.role != "tester" or account.deleted_at:
        raise HTTPException(status_code=404, detail="测试账号不存在")
    if not account.is_active or account.deletion_requested_at:
        raise HTTPException(status_code=409, detail="请先启用账号，再生成密码重置链接")
    now = datetime.now(UTC)
    db.execute(
        update(AccountInvitation)
        .where(
            AccountInvitation.purpose == "password_reset",
            AccountInvitation.target_account_id == account.id,
            AccountInvitation.used_at.is_(None),
            AccountInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    code = secrets.token_urlsafe(32)
    invitation = AccountInvitation(
        code_hash=_code_hash(code),
        purpose="password_reset",
        label=f"重置 {account.display_name}",
        created_by_id=admin.account_id,
        target_account_id=account.id,
        expires_at=now + timedelta(hours=24),
    )
    db.add(invitation)
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="account.password_reset.created",
            actor=admin.username,
            entity_id=account.id,
            payload_json={"expires_at": invitation.expires_at.isoformat()},
        )
    )
    db.commit()
    return {
        "id": invitation.id,
        "expiresAt": invitation.expires_at,
        "resetUrl": f"/#reset={code}",
    }


@app.post("/api/v1/auth/logout")
def auth_logout(
    request: Request,
    response: Response,
    token: str | None = Cookie(default=None, alias=COOKIE_NAME),
    config: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
):
    effective_token = extract_bearer_token(request) or token
    logout(response, token=effective_token, settings=config, db=db)
    return {"ok": True}


def _ai_status(db: Session, actor: str, config: Settings) -> dict:
    grant = active_grant(db, actor, "analysis", config)
    return {
        "configured": config.ai_enabled,
        "authorized": bool(grant),
        "username": actor,
        "model": config.openai_model if config.ai_enabled else None,
        "reasoningEffort": config.openai_reasoning_effort if config.ai_enabled else None,
        "entitlements": grant.entitlements_json if grant else [],
        "expiresAt": grant.expires_at if grant else None,
    }


def _require_ai_admin(principal) -> None:
    if not principal.is_admin:
        raise HTTPException(status_code=403, detail="测试账号未开通 AI 解读")


@app.get("/api/v1/ai/status", dependencies=[Depends(require_auth)])
def ai_status(
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    _require_ai_admin(principal)
    return _ai_status(db, actor, config)


@app.post("/api/v1/ai/activate", dependencies=[Depends(require_auth)])
def activate_ai_license(
    payload: AILicenseActivate,
    actor: AuthActor,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if not config.ai_enabled or not config.ai_license_secret:
        raise HTTPException(status_code=503, detail="AI 解读服务尚未配置")
    configured_admin = normalize_username(config.admin_username)
    if not hmac.compare_digest(actor, configured_admin) or not hmac.compare_digest(
        payload.current_password, config.admin_password
    ):
        raise HTTPException(status_code=401, detail="当前登录密码错误")
    try:
        claims = verify_license_key(payload.license_key, config.ai_license_secret)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if claims.username and not hmac.compare_digest(normalize_username(claims.username), actor):
        raise HTTPException(status_code=403, detail="该授权 Key 不属于当前登录账号")
    entitlements = sorted(set(claims.entitlements) & config.ai_entitlements)
    if not entitlements:
        raise HTTPException(status_code=403, detail="该授权 Key 不包含 AI 解读权限")
    existing = db.query(AIAccessGrant).filter_by(license_id=claims.license_id).one_or_none()
    if existing and not hmac.compare_digest(normalize_username(existing.username), actor):
        raise HTTPException(status_code=409, detail="该授权 Key 已绑定其他账号")
    if existing:
        # v0.6.2 stored the configured administrator username verbatim.
        # Canonicalize the owner once the same license is used after upgrade.
        existing.username = actor
    grant = existing or AIAccessGrant(
        license_id=claims.license_id,
        key_fingerprint=fingerprint(payload.license_key),
        username=actor,
        entitlements_json=entitlements,
        expires_at=claims.expires_at,
    )
    if existing:
        grant.key_fingerprint = fingerprint(payload.license_key)
        grant.entitlements_json = entitlements
        grant.expires_at = claims.expires_at
        grant.revoked_at = None
    db.add(grant)
    db.add(
        AuditEvent(
            account_id=admin.account_id,
            event_type="ai.license.activated",
            actor=actor,
            entity_id=grant.id,
            payload_json={
                "license_id": claims.license_id,
                "entitlements": entitlements,
                "expires_at": claims.expires_at.isoformat(),
            },
        )
    )
    db.commit()
    return _ai_status(db, actor, config)


@app.post(
    "/api/v1/review-jobs",
    response_model=ReviewJobCreated,
    dependencies=[Depends(require_auth)],
)
def upload_review_job(
    files: list[UploadFile],
    principal: AuthPrincipal,
    consent: str | None = Header(default=None, alias="X-Policy-Review-Consent"),
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if consent != CONSENT_VERSION:
        raise HTTPException(status_code=428, detail="请先阅读并确认隐私、结论及非官方使用声明")
    if not files:
        raise HTTPException(status_code=400, detail="至少上传一份 PDF")
    try:
        job = create_review_job(db, files, config, principal.account_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": job.id, "status": job.status, "files": job.files_json}


@app.post(
    "/api/v1/review-jobs/{job_id}/unlock",
    response_model=ReviewJobResponse,
    dependencies=[Depends(require_auth)],
)
def unlock_review_job(
    job_id: str,
    payload: UnlockRequest,
    background: BackgroundTasks,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    job = db.query(ReviewJob).filter_by(id=job_id, account_id=principal.account_id).one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    expected = {item["id"] for item in job.files_json}
    unknown = set(payload.passwords) - expected
    if unknown:
        raise HTTPException(status_code=400, detail="包含未知的 PDF 文件标识")
    normalized_passwords = {
        file_id: payload.passwords.get(file_id, "")
        for file_id in expected
    }
    claimed = db.execute(
        update(ReviewJob)
        .where(
            ReviewJob.id == job_id,
            ReviewJob.account_id == principal.account_id,
            ReviewJob.status == "awaiting_password",
        )
        .values(status="queued", progress=5, message="密码已接收，等待解析", error=None)
    ).rowcount
    db.commit()
    if claimed != 1:
        raise HTTPException(status_code=409, detail="任务正在处理或已经完成，请勿重复提交")
    background.add_task(_run_job, job.id, normalized_passwords)
    current = db.get(ReviewJob, job.id)
    assert current is not None
    return current


@app.get(
    "/api/v1/review-jobs/{job_id}",
    response_model=ReviewJobResponse,
    dependencies=[Depends(require_auth)],
)
def get_review_job(job_id: str, principal: AuthPrincipal, db: Session = Depends(get_db)):
    job = db.query(ReviewJob).filter_by(id=job_id, account_id=principal.account_id).one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@app.get(
    "/api/v1/reviews",
    response_model=list[ReviewResponse],
    dependencies=[Depends(require_auth)],
)
def list_reviews(principal: AuthPrincipal, db: Session = Depends(get_db)):
    reviews = (
        db.query(Review)
        .join(Customer, Customer.id == Review.customer_id)
        .filter(Customer.account_id == principal.account_id)
        .order_by(Review.created_at.desc())
        .all()
    )
    return [serialize_review(review) for review in reviews]


@app.get(
    "/api/v1/reviews/{review_id}",
    response_model=ReviewResponse,
    dependencies=[Depends(require_auth)],
)
def get_review(review_id: str, principal: AuthPrincipal, db: Session = Depends(get_db)):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    return serialize_review(review)


@app.delete(
    "/api/v1/reviews/{review_id}",
    status_code=204,
    dependencies=[Depends(require_auth)],
)
def delete_review(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal, for_update=True)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    customer = review.customer
    customer_id = review.customer_id
    temp_root = config.temp_dir.resolve()
    for job in (
        db.query(ReviewJob)
        .filter_by(account_id=principal.account_id, review_id=review.id)
        .all()
    ):
        if job.temp_dir:
            with suppress(OSError, ValueError):
                target_dir = Path(job.temp_dir).resolve()
                if target_dir.is_relative_to(temp_root) and target_dir != temp_root:
                    shutil.rmtree(target_dir, ignore_errors=True)
        db.delete(job)
    db.query(SyncAttempt).filter_by(review_id=review.id).delete()
    db.query(PolicyDeadline).filter_by(review_id=review.id).delete()
    db.delete(review)
    db.flush()
    remaining = (
        db.query(Review)
        .filter_by(customer_id=customer_id)
        .count()
    )
    if remaining == 0 and customer is not None:
        db.delete(customer)
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="review.deleted",
            actor=actor,
            entity_id=review_id,
            payload_json={"customer_id": customer_id, "customer_removed": remaining == 0},
        )
    )
    db.commit()
    return Response(status_code=204)


def _owned_review(
    db: Session,
    review_id: str,
    principal,
    *,
    for_update: bool = False,
) -> Review | None:
    return _owned_review_scoped(db, review_id, principal, for_update=for_update)


def _require_if_match(review: Review, value: str | None) -> None:
    if not value:
        raise HTTPException(status_code=428, detail="请刷新检视后重试")
    normalized = value.strip()
    if normalized.startswith("W/"):
        normalized = normalized[2:].strip()
    normalized = normalized.strip('"')
    try:
        revision = int(normalized)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="If-Match 修订号格式不正确") from exc
    if revision != review.revision:
        raise HTTPException(status_code=409, detail="该检视已在其他页面更新，请刷新后再操作")


@app.patch(
    "/api/v1/reviews/{review_id}/draft",
    response_model=ReviewResponse,
    dependencies=[Depends(require_auth)],
)
def patch_review(
    review_id: str,
    payload: ReviewPatch,
    actor: AuthActor,
    principal: AuthPrincipal,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = _owned_review(db, review_id, principal, for_update=True)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "draft":
        raise HTTPException(status_code=409, detail="只能修改待确认的检视")
    values = payload.model_dump(exclude_unset=True, mode="json")
    requested_revision = values.pop("revision", None)
    requested_schema = values.pop("schema_version", review.schema_version)
    premium_decision = values.pop("premium_reconciliation", None)
    if requested_schema != review.schema_version:
        raise HTTPException(status_code=409, detail="审核数据版本不兼容，请刷新页面后重试")
    if requested_revision is None:
        _require_if_match(review, if_match)
    elif requested_revision != review.revision:
        raise HTTPException(status_code=409, detail="该检视已在其他页面更新，请刷新后再修改")
    if "customer_name" in values:
        name = str(values.pop("customer_name") or "").strip()
        if not name:
            raise HTTPException(status_code=422, detail="客户姓名不能为空")
        review.customer.name = name

    summary = dict(values.get("summary", review.summary_json))
    # The source candidate and reconciliation audit state are server-controlled.
    # Never allow raw PATCH summary payload to forge selected_basis or confirmed_by.
    for key in ("source_snapshot", "source_documents", "evidence", "premium_reconciliation"):
        if key in review.summary_json:
            summary[key] = review.summary_json[key]
        else:
            summary.pop(key, None)
    schedules_changed = "schedules" in values
    if premium_decision is not None:
        reconciliation = dict(summary.get("premium_reconciliation") or {})
        reconciliation.update(premium_decision)
        reconciliation.update(
            {
                "confirmed_by": actor,
                "confirmed_at": datetime.now(UTC).isoformat(),
            }
        )
        summary["premium_reconciliation"] = reconciliation
    policies = values.get("policies", review.policies_json)
    originals = {item["policy_number"]: item for item in review.policies_json}
    for policy in policies:
        original = originals.get(policy["policy_number"], {})
        for key in ("source_file_id", "source_pages", "field_evidence"):
            if key in original:
                policy[key] = original[key]
            else:
                policy.pop(key, None)
    schedules = values.get("schedules", review.schedules_json)
    original_schedules: dict[str, list[dict]] = {}
    for row in review.schedules_json:
        original_schedules.setdefault(row["month"], []).append(row)
    for row in schedules if schedules_changed else []:
        candidates = original_schedules.get(row["month"], [])
        if len(candidates) > 1:
            candidates = [
                candidate
                for candidate in candidates
                if candidate.get("source_file_id") == row.get("source_file_id")
                and candidate.get("source_pages") == row.get("source_pages")
            ]
            if len(candidates) != 1:
                raise HTTPException(
                    status_code=422, detail="同月份有多个来源，请保留原来源后逐项核对"
                )
        original_row = candidates[0] if len(candidates) == 1 else {}
        for key in ("source_file_id", "source_pages", "continuation_merged"):
            if key in original_row:
                row[key] = original_row[key]
            else:
                row.pop(key, None)
        original_lines = {
            item["policy_number"]: item for item in original_row.get("line_items", [])
        }
        for line in row.get("line_items", []):
            original_line = original_lines.get(line["policy_number"], {})
            for key in ("source_file_id", "source_page", "source_row_hash"):
                if key in original_line:
                    line[key] = original_line[key]
                else:
                    line.pop(key, None)
            if not original_line or any(
                line.get(key) != original_line.get(key)
                for key in ("amount", "product_name", "insurer")
            ):
                line["source"] = "manual"
    issues = values.get("issues", review.issues_json)
    try:
        (
            review.summary_json,
            review.policies_json,
            review.schedules_json,
            review.issues_json,
        ) = normalize_review_data(
            summary,
            policies,
            schedules,
            issues,
            invalidate_premium_selection=premium_decision is None
            and (
                schedules_changed
                or summary.get("reported_next_year_premium")
                != review.summary_json.get("reported_next_year_premium")
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="审核数据结构不正确") from exc
    review.revision += 1
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="review.draft.updated",
            actor=actor,
            entity_id=review.id,
            payload_json={"revision": review.revision, "schema_version": review.schema_version},
        )
    )
    if premium_decision is not None:
        reconciliation = review.summary_json.get("premium_reconciliation") or {}
        db.add(
            AuditEvent(
                account_id=principal.account_id,
                event_type="review.premium.reconciled",
                actor=actor,
                entity_id=review.id,
                payload_json={
                    "revision": review.revision,
                    "selected_basis": reconciliation.get("selected_basis"),
                    "reported_total": reconciliation.get("reported_total"),
                    "schedule_total": reconciliation.get("schedule_total"),
                    "difference": reconciliation.get("difference"),
                },
            )
        )
    db.commit()
    db.refresh(review)
    return serialize_review(review)


@app.post(
    "/api/v1/reviews/{review_id}/issues/{issue_index}/resolve",
    response_model=ReviewResponse,
    dependencies=[Depends(require_auth)],
)
def resolve_review_issue(
    review_id: str,
    issue_index: int,
    actor: AuthActor,
    principal: AuthPrincipal,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = _owned_review(db, review_id, principal, for_update=True)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "draft":
        raise HTTPException(status_code=409, detail="只能处理待确认检视的问题")
    _require_if_match(review, if_match)
    issues = list(review.issues_json)
    if issue_index < 0 or issue_index >= len(issues):
        raise HTTPException(status_code=404, detail="问题不存在")
    issues[issue_index] = {**issues[issue_index], "resolved": True, "resolved_by": actor}
    review.issues_json = issues
    review.revision += 1
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="review.issue.resolved",
            actor=actor,
            entity_id=review.id,
            payload_json={
                "issue_index": issue_index,
                "code": issues[issue_index].get("code"),
                "revision": review.revision,
            },
        )
    )
    db.commit()
    db.refresh(review)
    return serialize_review(review)


@app.post(
    "/api/v1/reviews/{review_id}/confirm",
    response_model=ReviewResponse,
    dependencies=[Depends(require_auth)],
)
def confirm_review(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = _owned_review(db, review_id, principal, for_update=True)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "draft":
        raise HTTPException(status_code=409, detail="该检视已经确认，不能重复发布")
    _require_if_match(review, if_match)
    try:
        (
            review.summary_json,
            review.policies_json,
            review.schedules_json,
            review.issues_json,
        ) = normalize_review_data(
            review.summary_json,
            review.policies_json,
            review.schedules_json,
            review.issues_json,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="审核数据结构不正确，不能发布") from exc
    reconciliation = review.summary_json.get("premium_reconciliation") or {}
    if review.schema_version >= 2 and reconciliation.get("requires_confirmation"):
        raise HTTPException(status_code=409, detail="未来一年缴费差异尚未选择正式采用口径")
    unresolved_count = sum(
        1
        for item in review.issues_json
        if item.get("severity") != "info" and not item.get("resolved")
    )
    if unresolved_count:
        raise HTTPException(
            status_code=409,
            detail=(
                f"仍有 {unresolved_count} 项问题未确认，"
                "请向下滑动至「重点核对提示」逐项点「已核对」后再发布"
            ),
        )
    review.status = "confirmed"
    review.snapshot_id = review.snapshot_id or str(uuid4())
    review.revision += 1
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="review.snapshot.confirmed",
            actor=actor,
            entity_id=review.id,
            payload_json={"snapshot_id": review.snapshot_id},
        )
    )
    db.commit()
    db.refresh(review)
    return serialize_review(review)


def _get_ai_session(db: Session, session_id: str) -> AISession:
    session = db.get(AISession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="AI 解读不存在")
    return session


def _require_ai_grant(db: Session, actor: str, config: Settings) -> AIAccessGrant:
    grant = active_grant(db, actor, "analysis", config)
    if not grant:
        raise HTTPException(status_code=403, detail="请先使用有效授权 Key 开通 AI 解读")
    return grant


@app.get(
    "/api/v1/reviews/{review_id}/ai-analysis",
    response_model=AIAnalysisResponse | None,
    dependencies=[Depends(require_auth)],
)
def get_ai_analysis(review_id: str, principal: AuthPrincipal, db: Session = Depends(get_db)):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    _require_ai_admin(principal)
    session = (
        db.query(AISession)
        .filter_by(review_id=review.id, snapshot_id=review.snapshot_id)
        .order_by(AISession.created_at.desc())
        .first()
    )
    return serialize_session(session) if session else None


@app.post(
    "/api/v1/reviews/{review_id}/ai-analysis",
    response_model=AIAnalysisResponse,
    dependencies=[Depends(require_auth)],
)
def create_ai_analysis(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    _require_ai_admin(principal)
    if review.status != "confirmed" or not review.snapshot_id:
        raise HTTPException(status_code=409, detail="请先完成人工校验并确认审核快照")
    _require_ai_grant(db, actor, config)
    try:
        session = generate_analysis(db, review, actor, config)
    except ModelGatewayError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="ai.analysis.generated",
            actor=actor,
            entity_id=review.id,
            payload_json={
                "session_id": session.id,
                "snapshot_id": review.snapshot_id,
                "model": session.model,
                "reasoning_effort": session.reasoning_effort,
            },
        )
    )
    db.commit()
    db.refresh(session)
    return serialize_session(session)


@app.patch(
    "/api/v1/ai-sessions/{session_id}/draft",
    response_model=AIAnalysisResponse,
    dependencies=[Depends(require_auth)],
)
def edit_ai_analysis(
    session_id: str,
    payload: AIAnswer,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    _require_ai_grant(db, actor, config)
    session = _get_ai_session(db, session_id)
    review = _owned_review(db, session.review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="AI 解读不存在")
    _require_ai_admin(principal)
    if session.snapshot_id != review.snapshot_id:
        raise HTTPException(status_code=409, detail="该 AI 草稿不属于当前审核快照")
    update_session_answer(session, payload, actor)
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="ai.analysis.edited",
            actor=actor,
            entity_id=review.id,
            payload_json={"session_id": session.id},
        )
    )
    db.commit()
    db.refresh(session)
    return serialize_session(session)


@app.post(
    "/api/v1/ai-sessions/{session_id}/approve",
    response_model=AIAnalysisResponse,
    dependencies=[Depends(require_auth)],
)
def approve_ai_analysis(
    session_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    _require_ai_grant(db, actor, config)
    session = _get_ai_session(db, session_id)
    review = _owned_review(db, session.review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="AI 解读不存在")
    _require_ai_admin(principal)
    if review.status != "confirmed" or session.snapshot_id != review.snapshot_id:
        raise HTTPException(status_code=409, detail="只能确认当前已发布审核快照的 AI 解读")
    session_answer(session)
    for other in db.query(AISession).filter_by(review_id=review.id).all():
        if other.id != session.id:
            other.approved = False
            other.approved_by = None
            other.approved_at = None
    session.approved = True
    session.approved_by = actor
    session.approved_at = datetime.now(UTC)
    session.updated_at = session.approved_at
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="ai.analysis.approved",
            actor=actor,
            entity_id=review.id,
            payload_json={
                "session_id": session.id,
                "snapshot_id": review.snapshot_id,
                "model": session.model,
            },
        )
    )
    db.commit()
    db.refresh(session)
    return serialize_session(session)


@app.post(
    "/api/v1/reviews/{review_id}/exports",
    dependencies=[Depends(require_auth)],
)
def export_review(
    review_id: str,
    payload: ExportRequest,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "confirmed":
        raise HTTPException(status_code=409, detail="请先完成人工确认再导出")
    profile = db.query(AgentProfile).filter_by(account_id=principal.account_id).one_or_none()
    if payload.format == "pdf":
        content = render_pdf(review, profile, payload.password)
        media_type, suffix, label = "application/pdf", "pdf", "保单检视报告"
    elif payload.format == "png":
        content = render_long_png(review, profile)
        media_type, suffix, label = "image/png", "png", "保单检视长图"
    elif payload.format == "summary_png":
        content = render_summary_png(review, profile)
        media_type, suffix, label = "image/png", "png", "保单检视摘要"
    else:
        if not payload.password:
            raise HTTPException(status_code=400, detail="离线 HTML 必须设置至少 8 位密码")
        try:
            content = render_encrypted_html(review, profile, payload.password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        media_type, suffix, label = "text/html; charset=utf-8", "html", "保单检视离线版"
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="review.report.generated",
            actor=actor,
            entity_id=review.id,
            payload_json={"format": payload.format, "password_protected": bool(payload.password)},
        )
    )
    db.commit()
    raw_name = (review.customer.name if review.customer else "") or ""
    clean_name = re.sub(r'[\\/:*?"<>|\s]+', "", raw_name).strip("_-") or "客户"
    report_date = str((review.summary_json or {}).get("report_date") or "").strip()
    date_part = f"-{report_date}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", report_date) else ""
    utf8_filename = f"衡见{label}-{clean_name}{date_part}.{suffix}"
    ascii_filename = f"policy-review{date_part}.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_filename}"; '
                f"filename*=UTF-8''{quote(utf8_filename)}"
            )
        },
    )


@app.get(
    "/api/v1/customers",
    response_model=list[CustomerResponse],
    dependencies=[Depends(require_auth)],
)
def list_customers(principal: AuthPrincipal, db: Session = Depends(get_db)):
    return (
        db.query(Customer)
        .filter_by(account_id=principal.account_id)
        .order_by(Customer.created_at.desc())
        .all()
    )


def _deletion_response(job: DeletionJob) -> dict:
    return {
        "id": job.id,
        "deletionJobId": job.id,
        "customer_id": job.customer_id,
        "status": job.status,
        "retries": job.retries,
        "error_code": job.error_code,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "completed_at": job.completed_at,
    }


def _queue_customer_deletion(
    db: Session,
    customer: Customer,
    *,
    account_id: str,
    requested_by: str,
) -> DeletionJob:
    existing_job = (
        db.query(DeletionJob)
        .filter(
            DeletionJob.customer_id == customer.id,
            DeletionJob.status.in_(("pending", "syncing", "needs_attention")),
        )
        .one_or_none()
    )
    if existing_job:
        return existing_job
    reviews = db.query(Review).filter_by(customer_id=customer.id).all()
    review_ids = [review.id for review in reviews]
    attempts = (
        db.query(SyncAttempt).filter(SyncAttempt.review_id.in_(review_ids)).all()
        if review_ids
        else []
    )
    external_review_ids = external_review_ids_requiring_withdrawal(reviews, attempts)
    job = DeletionJob(
        account_id=account_id,
        customer_id=customer.id,
        requested_by=requested_by,
        status="pending",
        external_review_ids_json=sorted(external_review_ids),
    )
    db.add(job)
    db.flush()
    db.add(
        AuditEvent(
            account_id=account_id,
            event_type="review.customer.deletion.requested",
            actor=requested_by,
            entity_id=customer.id,
            payload_json={
                "deletion_job_id": job.id,
                "external_copy_count": len(external_review_ids),
            },
        )
    )
    return job


@app.delete(
    "/api/v1/customers/{customer_id}",
    status_code=202,
    dependencies=[Depends(require_auth)],
)
def delete_customer(
    customer_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    customer = (
        db.query(Customer).filter_by(id=customer_id, account_id=principal.account_id).one_or_none()
    )
    if not customer:
        raise HTTPException(status_code=404, detail="客户不存在")
    job = _queue_customer_deletion(
        db,
        customer,
        account_id=principal.account_id,
        requested_by=actor,
    )
    db.commit()
    db.refresh(job)
    return _deletion_response(job)


def _request_account_deletion(
    account: UserAccount,
    *,
    requested_by: str,
    audit_account_id: str,
    db: Session,
    config: Settings,
) -> dict:
    account = db.execute(
        select(UserAccount)
        .where(UserAccount.id == account.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    if account.role == "admin":
        raise HTTPException(status_code=409, detail="管理员账号不能通过此入口删除")
    if account.deleted_at:
        return {"status": "completed", "accountId": account.id, "deletionJobs": []}
    now = datetime.now(UTC)
    account.is_active = False
    account.session_version += 1
    account.apple_sub = None
    account.deletion_requested_at = account.deletion_requested_at or now
    upload_cleanup = expire_account_review_jobs(db, account.id, config)
    jobs = [
        _queue_customer_deletion(
            db,
            customer,
            account_id=account.id,
            requested_by=requested_by,
        )
        for customer in db.query(Customer).filter_by(account_id=account.id).all()
    ]
    db.execute(
        update(AccountInvitation)
        .where(
            AccountInvitation.target_account_id == account.id,
            AccountInvitation.used_at.is_(None),
            AccountInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.add(
        AuditEvent(
            account_id=audit_account_id,
            event_type="account.deletion.requested",
            actor=requested_by,
            entity_id=account.id,
            payload_json={
                "customer_count": len(jobs),
                "upload_cleanup": upload_cleanup,
            },
        )
    )
    db.commit()
    return {
        "status": "pending",
        "accountId": account.id,
        "deletionJobs": [job.id for job in jobs],
        "uploadCleanup": upload_cleanup,
    }


@app.delete("/api/v1/account", status_code=202)
def delete_own_account(
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    account = db.get(UserAccount, principal.account_id)
    if not account:
        raise HTTPException(status_code=404, detail="账号不存在")
    return _request_account_deletion(
        account,
        requested_by=principal.username,
        audit_account_id=principal.account_id,
        db=db,
        config=config,
    )


@app.delete("/api/v1/admin/accounts/{account_id}", status_code=202)
def admin_delete_account(
    account_id: str,
    admin: AdminPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    account = db.get(UserAccount, account_id)
    if not account or account.role not in {"tester", "deleted"}:
        raise HTTPException(status_code=404, detail="测试账号不存在")
    return _request_account_deletion(
        account,
        requested_by=admin.username,
        audit_account_id=admin.account_id,
        db=db,
        config=config,
    )


@app.get(
    "/api/v1/customer-deletions/{deletion_job_id}",
    dependencies=[Depends(require_auth)],
)
def customer_deletion_status(
    deletion_job_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    job = (
        db.query(DeletionJob)
        .filter_by(id=deletion_job_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not job:
        raise HTTPException(status_code=404, detail="删除任务不存在")
    return _deletion_response(job)


@app.get("/api/v1/agent-profile", dependencies=[Depends(require_auth)])
def get_agent_profile(principal: AuthPrincipal, db: Session = Depends(get_db)):
    profile = db.query(AgentProfile).filter_by(account_id=principal.account_id).one_or_none()
    if not profile:
        profile = AgentProfile(account_id=principal.account_id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@app.put("/api/v1/agent-profile", dependencies=[Depends(require_auth)])
def update_agent_profile(
    payload: AgentProfileUpdate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    profile = db.query(AgentProfile).filter_by(account_id=principal.account_id).one_or_none()
    profile = profile or AgentProfile(account_id=principal.account_id)
    for key, value in payload.model_dump().items():
        setattr(profile, key, value)
    db.add(profile)
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="agent.profile.updated",
            actor=actor,
            entity_id=principal.account_id,
        )
    )
    db.commit()
    db.refresh(profile)
    return profile


def _connector(config: Settings, db: Session, principal):
    try:
        return get_connector(config, db, principal.account_id)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _refresh_external_sync_status(
    attempt: SyncAttempt | None, config: Settings, db: Session, principal
) -> None:
    if not attempt or not attempt.external_review_id:
        return
    try:
        connector = _connector(config, db, principal)
        if hasattr(connector, "get_sync_details"):
            details = connector.get_sync_details(attempt.external_review_id)
            attempt.file_status = details.file_status
            attempt.memory_status = details.memory_status
            attempt.withdrawal_status = details.withdrawal_status
            if details.withdrawal_status == "withdrawn":
                attempt.status = "withdrawn"
            elif "needs_attention" in {
                details.file_status,
                details.memory_status,
                details.withdrawal_status,
            }:
                attempt.status = "needs_attention"
            elif details.file_status == "synced" and details.memory_status in {
                "synced",
                "disabled",
            }:
                attempt.status = "synced"
            else:
                attempt.status = "syncing"
        else:
            attempt.status = connector.get_sync_status(attempt.external_review_id)
            attempt.file_status = attempt.status
    except (IntegrationUnavailable, HTTPException):
        return
    db.commit()


@app.get(
    "/api/v1/integrations/reviews/{review_id}/link",
    dependencies=[Depends(require_auth)],
)
def review_customer_link(
    review_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    link = (
        db.query(IntegrationLink)
        .filter_by(
            customer_id=review.customer_id,
            source_system=_integration_source(principal.account_id),
        )
        .one_or_none()
    )
    attempt = db.query(SyncAttempt).filter_by(review_id=review.id).one_or_none()
    _refresh_external_sync_status(attempt, config, db, principal)
    return {
        "enabled": connector_configured(config, db.get(UserAccount, principal.account_id)),
        "linked": bool(link),
        "externalCustomerId": link.external_customer_id if link else None,
        "confirmedBy": link.confirmed_by if link else None,
        "confirmedAt": link.confirmed_at if link else None,
        "sync": _sync_response(attempt) if attempt else None,
    }


@app.post(
    "/api/v1/integrations/customer-candidates",
    dependencies=[Depends(require_auth)],
)
def integration_customer_candidates_post(
    payload: CustomerCandidateQuery,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    query = CustomerQuery(payload.name, payload.phone_suffix, payload.birth_date, payload.id_suffix)
    try:
        candidates = _connector(config, db, principal).search_candidates(query)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [
        {"candidate": asdict(item["candidate"]), "evidence": item["evidence"]}
        for item in rank_candidates(query, candidates)
    ]


@app.post(
    "/api/v1/integrations/customer-links",
    dependencies=[Depends(require_auth)],
)
def create_customer_link(
    payload: CustomerLinkCreate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    customer = (
        db.query(Customer)
        .filter_by(id=payload.customer_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not customer:
        raise HTTPException(status_code=404, detail="本地客户不存在")
    try:
        candidate = _connector(config, db, principal).get_customer(payload.external_customer_id)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    source_system = _integration_source(principal.account_id)
    existing = (
        db.query(IntegrationLink)
        .filter_by(
            source_system=source_system,
            external_customer_id=candidate.external_customer_id,
        )
        .one_or_none()
    )
    if existing and existing.customer_id != customer.id:
        raise HTTPException(status_code=409, detail="该 Hermes 客户已关联其他本地客户")
    local_link = (
        db.query(IntegrationLink)
        .filter_by(source_system=source_system, customer_id=customer.id)
        .one_or_none()
    )
    if local_link and local_link.external_customer_id != candidate.external_customer_id:
        active_sync = (
            db.query(SyncAttempt)
            .join(Review, Review.id == SyncAttempt.review_id)
            .filter(
                Review.customer_id == customer.id,
                SyncAttempt.status.notin_(("withdrawn",)),
                SyncAttempt.external_review_id.is_not(None),
            )
            .first()
        )
        if active_sync:
            raise HTTPException(status_code=409, detail="请先撤回已同步报告，再改选 Hermes 客户")
        db.delete(local_link)
        db.flush()
        local_link = None
    link = (
        existing
        or local_link
        or IntegrationLink(
            customer_id=customer.id,
            source_system=source_system,
            external_customer_id=candidate.external_customer_id,
            confirmed_by=actor,
        )
    )
    customer.external_customer_id = candidate.external_customer_id
    customer.source_system = source_system
    db.add(link)
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="integration.customer.linked",
            actor=actor,
            entity_id=customer.id,
            payload_json={"external_customer_id": candidate.external_customer_id},
        )
    )
    db.commit()
    return {"id": link.id, "customer_id": customer.id, "candidate": asdict(candidate)}


@app.delete(
    "/api/v1/integrations/customer-links/{customer_id}",
    dependencies=[Depends(require_auth)],
)
def delete_customer_link(
    customer_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    customer = (
        db.query(Customer).filter_by(id=customer_id, account_id=principal.account_id).one_or_none()
    )
    if not customer:
        raise HTTPException(status_code=404, detail="本地客户不存在")
    link = (
        db.query(IntegrationLink)
        .filter_by(
            customer_id=customer_id,
            source_system=_integration_source(principal.account_id),
        )
        .one_or_none()
    )
    if not link:
        return {"ok": True}
    active_sync = (
        db.query(SyncAttempt)
        .join(Review, Review.id == SyncAttempt.review_id)
        .filter(
            Review.customer_id == customer.id,
            SyncAttempt.external_review_id.is_not(None),
            SyncAttempt.status.notin_(("withdrawn",)),
        )
        .first()
    )
    if active_sync:
        raise HTTPException(status_code=409, detail="请先撤回已同步报告，再解除客户关联")
    external_customer_id = link.external_customer_id
    db.delete(link)
    customer.external_customer_id = None
    customer.source_system = "local"
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="integration.customer.unlinked",
            actor=actor,
            entity_id=customer.id,
            payload_json={"external_customer_id_hash": fingerprint(external_customer_id)},
        )
    )
    db.commit()
    return {"ok": True}


def _sync_response(attempt: SyncAttempt) -> dict:
    return {
        "review_id": attempt.review_id,
        "idempotency_key": attempt.idempotency_key,
        "status": attempt.status,
        "external_review_id": attempt.external_review_id,
        "retries": attempt.retries,
        "error_code": attempt.error_code,
        "file_status": attempt.file_status,
        "memory_status": attempt.memory_status,
        "withdrawal_status": attempt.withdrawal_status,
        "fileStatus": attempt.file_status,
        "memoryStatus": attempt.memory_status,
        "withdrawalStatus": attempt.withdrawal_status,
    }


@app.post(
    "/api/v1/integrations/reviews/{review_id}/sync",
    dependencies=[Depends(require_auth)],
)
def sync_review(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "confirmed" or not review.snapshot_id:
        raise HTTPException(status_code=409, detail="只有已人工确认的审核快照才能同步")
    link = (
        db.query(IntegrationLink)
        .filter_by(
            customer_id=review.customer_id,
            source_system=_integration_source(principal.account_id),
        )
        .one_or_none()
    )
    if not link:
        raise HTTPException(status_code=409, detail="请先由营销员确认 Hermes 客户关联")
    attempt = (
        db.query(SyncAttempt)
        .filter_by(idempotency_key=review.snapshot_id)
        .with_for_update()
        .one_or_none()
    )
    if attempt and attempt.status == "withdrawn":
        raise HTTPException(status_code=409, detail="该审核快照已经撤回，不能用同一快照再次同步")
    if attempt and attempt.status == "synced":
        _refresh_external_sync_status(attempt, config, db, principal)
        return _sync_response(attempt)
    if attempt and attempt.status in {"pending", "syncing"}:
        if attempt.external_review_id:
            _refresh_external_sync_status(attempt, config, db, principal)
            return _sync_response(attempt)
        updated_at = attempt.updated_at
        if updated_at is not None and updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=UTC)
        is_stale = updated_at is not None and updated_at < datetime.now(UTC) - timedelta(minutes=5)
        if not is_stale:
            return _sync_response(attempt)
    attempt = attempt or SyncAttempt(
        review_id=review.id,
        idempotency_key=review.snapshot_id,
        status="pending",
    )
    attempt.status = "syncing"
    attempt.file_status = "pending"
    attempt.memory_status = "pending"
    attempt.withdrawal_status = "not_requested"
    attempt.error_code = None
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        # A second click can race between the initial SELECT and INSERT. The
        # snapshot ID is the idempotency key, so return the winner's attempt.
        db.rollback()
        winner = db.query(SyncAttempt).filter_by(idempotency_key=review.snapshot_id).one_or_none()
        if winner is None:
            raise
        return _sync_response(winner)
    try:
        connector = _connector(config, db, principal)
        external_id = connector.append_review(
            link.external_customer_id,
            {
                "reviewSnapshotId": review.snapshot_id,
                "reviewedBy": actor,
                "source": "policy-review",
                "review": crm_review_payload(review, str(actor)),
            },
            review.snapshot_id,
        )
    except IntegrationUnavailable as exc:
        attempt.status = "needs_attention"
        attempt.retries += 1
        attempt.error_code = "CONNECTOR_UNAVAILABLE"
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    attempt.external_review_id = external_id
    review.external_review_id = external_id
    _refresh_external_sync_status(attempt, config, db, principal)
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="integration.review.synced",
            actor=actor,
            entity_id=review.id,
            payload_json={"external_review_id": external_id},
        )
    )
    db.commit()
    return _sync_response(attempt)


@app.get(
    "/api/v1/integrations/reviews/{review_id}/status",
    dependencies=[Depends(require_auth)],
)
def review_sync_status(
    review_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    attempt = db.query(SyncAttempt).filter_by(review_id=review.id).one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="尚无同步记录")
    _refresh_external_sync_status(attempt, config, db, principal)
    return _sync_response(attempt)


@app.delete(
    "/api/v1/integrations/reviews/{review_id}/sync",
    dependencies=[Depends(require_auth)],
)
def withdraw_review_sync(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = _owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    attempt = db.query(SyncAttempt).filter_by(review_id=review.id).one_or_none()
    if not attempt or not attempt.external_review_id:
        raise HTTPException(status_code=404, detail="没有可撤回的同步记录")
    try:
        connector = _connector(config, db, principal)
        attempt.withdrawal_status = "pending"
        attempt.status = "syncing"
        db.commit()
        connector.withdraw_review(attempt.external_review_id)
    except IntegrationUnavailable as exc:
        attempt.withdrawal_status = "needs_attention"
        attempt.status = "needs_attention"
        attempt.retries += 1
        attempt.error_code = "CONNECTOR_UNAVAILABLE"
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if hasattr(connector, "get_sync_details"):
        _refresh_external_sync_status(attempt, config, db, principal)
    else:
        # One-release compatibility for older connectors: a successful DELETE is
        # authoritative even when their legacy status endpoint still says synced.
        attempt.status = "withdrawn"
        attempt.file_status = "withdrawn"
        attempt.withdrawal_status = "withdrawn"
        db.commit()
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="integration.review.withdrawn",
            actor=actor,
            entity_id=review_id,
            payload_json={"external_review_id": attempt.external_review_id},
        )
    )
    db.commit()
    return _sync_response(attempt)
