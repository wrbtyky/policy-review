from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections import defaultdict
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from threading import Lock
from uuid import uuid4

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import update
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
from .auth import COOKIE_NAME, AuthActor, login, logout, require_auth
from .config import Settings, get_settings, prepare_runtime_directories
from .crm_payload import crm_review_payload
from .db import SessionLocal, create_schema, get_db
from .health import liveness_status, readiness_status
from .integrations import (
    CustomerQuery,
    IntegrationUnavailable,
    get_connector,
    rank_candidates,
)
from .model_gateway import ModelGatewayError
from .models import (
    AgentProfile,
    AIAccessGrant,
    AISession,
    AuditEvent,
    Customer,
    DeletionJob,
    IntegrationLink,
    Review,
    ReviewJob,
    SyncAttempt,
)
from .reports import render_encrypted_html, render_long_png, render_pdf
from .review_domain import normalize_review_data
from .schemas import (
    AgentProfileUpdate,
    AIAnalysisResponse,
    AIAnswer,
    AILicenseActivate,
    CustomerCandidateQuery,
    CustomerLinkCreate,
    CustomerResponse,
    ExportRequest,
    LoginRequest,
    ReviewJobCreated,
    ReviewJobResponse,
    ReviewPatch,
    ReviewResponse,
    UnlockRequest,
)
from .services import (
    create_review_job,
    process_review_job,
    run_temp_storage_sweeper,
    serialize_review,
)

CONSENT_VERSION = "privacy-v2"
LOGIN_WINDOW_SECONDS = 10 * 60
LOGIN_MAX_FAILURES = 5
_login_failures: dict[str, list[float]] = defaultdict(list)
_login_failure_lock = Lock()
LOGGER = logging.getLogger("policy-review-api")

try:
    APP_VERSION = package_version("policy-review")
except PackageNotFoundError:  # pragma: no cover - only for an unpackaged source tree
    APP_VERSION = "0.6.0"


@asynccontextmanager
async def lifespan(_: FastAPI):
    config = get_settings()
    config.validate_for_startup()
    prepare_runtime_directories(config)
    if config.env != "production":
        create_schema()
    app.state.upload_slots = asyncio.Semaphore(config.max_upload_concurrency)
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
    db = SessionLocal()
    try:
        process_review_job(db, job_id, passwords)
    except Exception:
        # 状态和安全清理由 service 统一记录；密码不会进入日志。
        pass
    finally:
        passwords.clear()
        db.close()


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


@app.get("/api/health/live")
def health_live() -> dict[str, str]:
    return liveness_status()


@app.get("/api/health/ready")
def health_ready(
    db: Session = Depends(get_db), config: Settings = Depends(get_settings)
):
    payload, ready = readiness_status(db, config)
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@app.get("/api/v1/auth/status")
def auth_status(request: Request, config: Settings = Depends(get_settings)) -> dict:
    authenticated = config.auth_disabled
    if not authenticated:
        try:
            require_auth(request, request.cookies.get(COOKIE_NAME), config)
            authenticated = True
        except HTTPException:
            authenticated = False
    return {
        "authDisabled": config.auth_disabled,
        "totpRequired": bool(config.totp_secret),
        "authenticated": authenticated,
    }


@app.post("/api/v1/auth/login")
def auth_login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    config: Settings = Depends(get_settings),
):
    client_key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _login_failure_lock:
        recent = [
            value
            for value in _login_failures[client_key]
            if now - value <= LOGIN_WINDOW_SECONDS
        ]
        _login_failures[client_key] = recent
        if len(recent) >= LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="登录失败次数过多，请十分钟后重试")
    try:
        login(payload, response, config)
    except HTTPException:
        with _login_failure_lock:
            _login_failures[client_key].append(now)
        raise
    with _login_failure_lock:
        _login_failures.pop(client_key, None)
    return {"ok": True}


@app.post("/api/v1/auth/logout")
def auth_logout(response: Response):
    logout(response)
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


@app.get("/api/v1/ai/status", dependencies=[Depends(require_auth)])
def ai_status(
    actor: AuthActor,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    return _ai_status(db, actor, config)


@app.post("/api/v1/ai/activate", dependencies=[Depends(require_auth)])
def activate_ai_license(
    payload: AILicenseActivate,
    actor: AuthActor,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if not config.ai_enabled or not config.ai_license_secret:
        raise HTTPException(status_code=503, detail="AI 解读服务尚未配置")
    if not hmac.compare_digest(actor, config.admin_username) or not hmac.compare_digest(
        payload.current_password, config.admin_password
    ):
        raise HTTPException(status_code=401, detail="当前登录密码错误")
    try:
        claims = verify_license_key(payload.license_key, config.ai_license_secret)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if claims.username and not hmac.compare_digest(claims.username, actor):
        raise HTTPException(status_code=403, detail="该授权 Key 不属于当前登录账号")
    entitlements = sorted(set(claims.entitlements) & config.ai_entitlements)
    if not entitlements:
        raise HTTPException(status_code=403, detail="该授权 Key 不包含 AI 解读权限")
    existing = db.query(AIAccessGrant).filter_by(license_id=claims.license_id).one_or_none()
    if existing and existing.username != actor:
        raise HTTPException(status_code=409, detail="该授权 Key 已绑定其他账号")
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
    consent: str | None = Header(default=None, alias="X-Policy-Review-Consent"),
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    if consent != CONSENT_VERSION:
        raise HTTPException(status_code=428, detail="请先阅读并确认隐私、结论及非官方使用声明")
    if not files:
        raise HTTPException(status_code=400, detail="至少上传一份 PDF")
    try:
        job = create_review_job(db, files, config)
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
    db: Session = Depends(get_db),
):
    job = db.get(ReviewJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    expected = {item["id"] for item in job.files_json}
    if set(payload.passwords) != expected:
        raise HTTPException(status_code=400, detail="请为每份 PDF 提供密码")
    claimed = db.execute(
        update(ReviewJob)
        .where(ReviewJob.id == job_id, ReviewJob.status == "awaiting_password")
        .values(status="queued", progress=5, message="密码已接收，等待解析", error=None)
    ).rowcount
    db.commit()
    if claimed != 1:
        raise HTTPException(status_code=409, detail="任务正在处理或已经完成，请勿重复提交")
    background.add_task(_run_job, job.id, dict(payload.passwords))
    current = db.get(ReviewJob, job.id)
    assert current is not None
    return current


@app.get(
    "/api/v1/review-jobs/{job_id}",
    response_model=ReviewJobResponse,
    dependencies=[Depends(require_auth)],
)
def get_review_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(ReviewJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@app.get(
    "/api/v1/reviews",
    response_model=list[ReviewResponse],
    dependencies=[Depends(require_auth)],
)
def list_reviews(db: Session = Depends(get_db)):
    reviews = db.query(Review).order_by(Review.created_at.desc()).all()
    return [serialize_review(review) for review in reviews]


@app.get(
    "/api/v1/reviews/{review_id}",
    response_model=ReviewResponse,
    dependencies=[Depends(require_auth)],
)
def get_review(review_id: str, db: Session = Depends(get_db)):
    review = db.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    return serialize_review(review)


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
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = db.query(Review).filter_by(id=review_id).with_for_update().one_or_none()
    if not review or review.status != "draft":
        raise HTTPException(status_code=409, detail="只能修改待确认的检视")
    values = payload.model_dump(exclude_unset=True, mode="json")
    requested_revision = values.pop("revision", None)
    requested_schema = values.pop("schema_version", review.schema_version)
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

    summary = values.get("summary", review.summary_json)
    policies = values.get("policies", review.policies_json)
    schedules = values.get("schedules", review.schedules_json)
    issues = values.get("issues", review.issues_json)
    try:
        (
            review.summary_json,
            review.policies_json,
            review.schedules_json,
            review.issues_json,
        ) = normalize_review_data(summary, policies, schedules, issues)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="审核数据结构不正确") from exc
    review.revision += 1
    db.add(
        AuditEvent(
            event_type="review.draft.updated",
            actor=actor,
            entity_id=review.id,
            payload_json={"revision": review.revision, "schema_version": review.schema_version},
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
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = db.query(Review).filter_by(id=review_id).with_for_update().one_or_none()
    if not review or review.status != "draft":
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
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
):
    review = db.query(Review).filter_by(id=review_id).with_for_update().one_or_none()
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
    if any(
        item.get("severity") != "info" and not item.get("resolved") for item in review.issues_json
    ):
        raise HTTPException(status_code=409, detail="仍有问题未确认，不能发布")
    review.status = "confirmed"
    review.snapshot_id = review.snapshot_id or str(uuid4())
    review.revision += 1
    db.add(
        AuditEvent(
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
def get_ai_analysis(review_id: str, db: Session = Depends(get_db)):
    review = db.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = db.get(Review, review_id)
    if not review or review.status != "confirmed" or not review.snapshot_id:
        raise HTTPException(status_code=409, detail="请先完成人工校验并确认审核快照")
    _require_ai_grant(db, actor, config)
    try:
        session = generate_analysis(db, review, actor, config)
    except ModelGatewayError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    db.add(
        AuditEvent(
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    _require_ai_grant(db, actor, config)
    session = _get_ai_session(db, session_id)
    review = db.get(Review, session.review_id)
    if not review or session.snapshot_id != review.snapshot_id:
        raise HTTPException(status_code=409, detail="该 AI 草稿不属于当前审核快照")
    update_session_answer(session, payload, actor)
    db.add(
        AuditEvent(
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    _require_ai_grant(db, actor, config)
    session = _get_ai_session(db, session_id)
    review = db.get(Review, session.review_id)
    if not review or review.status != "confirmed" or session.snapshot_id != review.snapshot_id:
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
    db: Session = Depends(get_db),
):
    review = db.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    if review.status != "confirmed":
        raise HTTPException(status_code=409, detail="请先完成人工确认再导出")
    profile = db.get(AgentProfile, 1)
    if payload.format == "pdf":
        content = render_pdf(review, profile, payload.password)
        media_type, suffix = "application/pdf", "pdf"
    elif payload.format == "png":
        content = render_long_png(review, profile)
        media_type, suffix = "image/png", "png"
    else:
        if not payload.password:
            raise HTTPException(status_code=400, detail="离线 HTML 必须设置至少 6 位密码")
        try:
            content = render_encrypted_html(review, profile, payload.password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        media_type, suffix = "text/html; charset=utf-8", "html"
    db.add(
        AuditEvent(
            event_type="review.report.generated",
            actor=actor,
            entity_id=review.id,
            payload_json={"format": payload.format, "password_protected": bool(payload.password)},
        )
    )
    db.commit()
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="policy-review.{suffix}"'},
    )


@app.get(
    "/api/v1/customers",
    response_model=list[CustomerResponse],
    dependencies=[Depends(require_auth)],
)
def list_customers(db: Session = Depends(get_db)):
    return db.query(Customer).order_by(Customer.created_at.desc()).all()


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


@app.delete(
    "/api/v1/customers/{customer_id}",
    status_code=202,
    dependencies=[Depends(require_auth)],
)
def delete_customer(customer_id: str, actor: AuthActor, db: Session = Depends(get_db)):
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="客户不存在")
    existing_job = (
        db.query(DeletionJob)
        .filter(
            DeletionJob.customer_id == customer_id,
            DeletionJob.status.in_(("pending", "syncing", "needs_attention")),
        )
        .one_or_none()
    )
    if existing_job:
        return _deletion_response(existing_job)
    reviews = db.query(Review).filter_by(customer_id=customer.id).all()
    review_ids = [review.id for review in reviews]
    attempts = (
        db.query(SyncAttempt).filter(SyncAttempt.review_id.in_(review_ids)).all()
        if review_ids
        else []
    )
    external_review_ids = sorted(
        {
            attempt.external_review_id
            for attempt in attempts
            if attempt.external_review_id and attempt.status != "withdrawn"
        }
    )
    job = DeletionJob(
        customer_id=customer.id,
        requested_by=actor,
        status="pending",
        external_review_ids_json=external_review_ids,
    )
    db.add(job)
    db.flush()
    db.add(
        AuditEvent(
            event_type="review.customer.deletion.requested",
            actor=actor,
            entity_id=customer.id,
            payload_json={
                "deletion_job_id": job.id,
                "external_copy_count": len(external_review_ids),
            },
        )
    )
    db.commit()
    db.refresh(job)
    return _deletion_response(job)


@app.get(
    "/api/v1/customer-deletions/{deletion_job_id}",
    dependencies=[Depends(require_auth)],
)
def customer_deletion_status(deletion_job_id: str, db: Session = Depends(get_db)):
    job = db.get(DeletionJob, deletion_job_id)
    if not job:
        raise HTTPException(status_code=404, detail="删除任务不存在")
    return _deletion_response(job)


@app.get("/api/v1/agent-profile", dependencies=[Depends(require_auth)])
def get_agent_profile(db: Session = Depends(get_db)):
    profile = db.get(AgentProfile, 1)
    if not profile:
        profile = AgentProfile(id=1)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@app.put("/api/v1/agent-profile", dependencies=[Depends(require_auth)])
def update_agent_profile(
    payload: AgentProfileUpdate, actor: AuthActor, db: Session = Depends(get_db)
):
    profile = db.get(AgentProfile, 1) or AgentProfile(id=1)
    for key, value in payload.model_dump().items():
        setattr(profile, key, value)
    db.add(profile)
    db.add(AuditEvent(event_type="agent.profile.updated", actor=actor, entity_id="1"))
    db.commit()
    db.refresh(profile)
    return profile


def _connector(config: Settings):
    try:
        return get_connector(config)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _refresh_external_sync_status(
    attempt: SyncAttempt | None, config: Settings, db: Session
) -> None:
    if not attempt or not attempt.external_review_id:
        return
    try:
        connector = _connector(config)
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = db.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    link = db.query(IntegrationLink).filter_by(customer_id=review.customer_id).one_or_none()
    attempt = db.query(SyncAttempt).filter_by(review_id=review.id).one_or_none()
    _refresh_external_sync_status(attempt, config, db)
    return {
        "enabled": config.integration_enabled,
        "linked": bool(link),
        "externalCustomerId": link.external_customer_id if link else None,
        "confirmedBy": link.confirmed_by if link else None,
        "confirmedAt": link.confirmed_at if link else None,
        "sync": _sync_response(attempt) if attempt else None,
    }


@app.get(
    "/api/v1/integrations/customer-candidates",
    dependencies=[Depends(require_auth)],
)
def integration_customer_candidates(
    name: str = Query(min_length=1, max_length=120),
    phone_suffix: str | None = Query(default=None, min_length=4, max_length=4),
    birth_date: str | None = None,
    id_suffix: str | None = Query(default=None, min_length=4, max_length=4),
    config: Settings = Depends(get_settings),
):
    query = CustomerQuery(name, phone_suffix, birth_date, id_suffix)
    try:
        candidates = _connector(config).search_candidates(query)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [
        {"candidate": asdict(item["candidate"]), "evidence": item["evidence"]}
        for item in rank_candidates(query, candidates)
    ]


@app.post(
    "/api/v1/integrations/customer-candidates",
    dependencies=[Depends(require_auth)],
)
def integration_customer_candidates_post(
    payload: CustomerCandidateQuery,
    config: Settings = Depends(get_settings),
):
    query = CustomerQuery(
        payload.name, payload.phone_suffix, payload.birth_date, payload.id_suffix
    )
    try:
        candidates = _connector(config).search_candidates(query)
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    customer = db.get(Customer, payload.customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="本地客户不存在")
    try:
        candidate = _connector(config).get_customer(payload.external_customer_id)
    except IntegrationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    existing = (
        db.query(IntegrationLink)
        .filter_by(
            source_system=payload.source_system,
            external_customer_id=candidate.external_customer_id,
        )
        .one_or_none()
    )
    if existing and existing.customer_id != customer.id:
        raise HTTPException(status_code=409, detail="该 Hermes 客户已关联其他本地客户")
    local_link = (
        db.query(IntegrationLink)
        .filter_by(source_system=payload.source_system, customer_id=customer.id)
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
    link = existing or local_link or IntegrationLink(
        customer_id=customer.id,
        source_system=payload.source_system,
        external_customer_id=candidate.external_customer_id,
        confirmed_by=actor,
    )
    customer.external_customer_id = candidate.external_customer_id
    customer.source_system = payload.source_system
    db.add(link)
    db.add(
        AuditEvent(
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
    db: Session = Depends(get_db),
):
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="本地客户不存在")
    link = db.query(IntegrationLink).filter_by(customer_id=customer_id).one_or_none()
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    review = db.get(Review, review_id)
    if not review or review.status != "confirmed" or not review.snapshot_id:
        raise HTTPException(status_code=409, detail="只有已人工确认的审核快照才能同步")
    link = db.query(IntegrationLink).filter_by(customer_id=review.customer_id).one_or_none()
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
        _refresh_external_sync_status(attempt, config, db)
        return _sync_response(attempt)
    if attempt and attempt.status in {"pending", "syncing"}:
        if attempt.external_review_id:
            _refresh_external_sync_status(attempt, config, db)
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
        winner = (
            db.query(SyncAttempt).filter_by(idempotency_key=review.snapshot_id).one_or_none()
        )
        if winner is None:
            raise
        return _sync_response(winner)
    try:
        connector = _connector(config)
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
    _refresh_external_sync_status(attempt, config, db)
    db.add(
        AuditEvent(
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
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    attempt = db.query(SyncAttempt).filter_by(review_id=review_id).one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="尚无同步记录")
    _refresh_external_sync_status(attempt, config, db)
    return _sync_response(attempt)


@app.delete(
    "/api/v1/integrations/reviews/{review_id}/sync",
    dependencies=[Depends(require_auth)],
)
def withdraw_review_sync(
    review_id: str,
    actor: AuthActor,
    db: Session = Depends(get_db),
    config: Settings = Depends(get_settings),
):
    attempt = db.query(SyncAttempt).filter_by(review_id=review_id).one_or_none()
    if not attempt or not attempt.external_review_id:
        raise HTTPException(status_code=404, detail="没有可撤回的同步记录")
    try:
        connector = _connector(config)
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
        _refresh_external_sync_status(attempt, config, db)
    else:
        # One-release compatibility for older connectors: a successful DELETE is
        # authoritative even when their legacy status endpoint still says synced.
        attempt.status = "withdrawn"
        attempt.file_status = "withdrawn"
        attempt.withdrawal_status = "withdrawn"
        db.commit()
    db.add(
        AuditEvent(
            event_type="integration.review.withdrawn",
            actor=actor,
            entity_id=review_id,
            payload_json={"external_review_id": attempt.external_review_id},
        )
    )
    db.commit()
    return _sync_response(attempt)
