from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SECRET_FILE_LIMIT_BYTES = 64 * 1024


def read_env_or_file(name: str, default: str | None = None) -> str | None:
    """Read a value from ``NAME`` or ``NAME_FILE``, never both.

    Docker/Kubernetes secret files commonly contain one trailing newline, which
    is removed.  Empty and unexpectedly large files are rejected before their
    value can reach application configuration.
    """

    direct_value = os.getenv(name)
    file_name = os.getenv(f"{name}_FILE")
    # Compose commonly materializes an unset optional variable as an empty
    # string. Treat that as absent when an explicit secret file is configured.
    if direct_value not in (None, "") and file_name:
        raise RuntimeError(f"Configure only one of {name} and {name}_FILE")
    if not file_name:
        return direct_value if direct_value is not None else default

    secret_path = Path(file_name)
    try:
        if not secret_path.is_file():
            raise RuntimeError(f"{name}_FILE must point to a readable file")
        if secret_path.stat().st_size > SECRET_FILE_LIMIT_BYTES:
            raise RuntimeError(f"{name}_FILE exceeds the 64 KiB limit")
        with secret_path.open("rb") as secret_file:
            raw = secret_file.read(SECRET_FILE_LIMIT_BYTES + 1)
    except OSError as exc:
        raise RuntimeError(f"Unable to read {name}_FILE") from exc
    if len(raw) > SECRET_FILE_LIMIT_BYTES:
        raise RuntimeError(f"{name}_FILE exceeds the 64 KiB limit")
    try:
        value = raw.decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{name}_FILE must contain UTF-8 text") from exc
    if not value:
        raise RuntimeError(f"{name}_FILE must not be empty")
    if "\x00" in value:
        raise RuntimeError(f"{name}_FILE must not contain NUL bytes")
    return value


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _normalize_hermes_base_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.netloc
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Hermes connector base_url must be an HTTP(S) service URL")
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            "",
            "",
        )
    )


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str = field(repr=False)
    temp_dir: Path
    output_dir: Path
    allowed_origins: tuple[str, ...]
    auth_disabled: bool
    admin_username: str
    admin_password: str = field(repr=False)
    session_secret: str = field(repr=False)
    totp_secret: str | None = field(repr=False)
    job_ttl_minutes: int
    max_upload_files: int
    max_pdf_bytes: int
    max_upload_total_bytes: int
    max_upload_concurrency: int
    api_sweep_interval_seconds: int
    orphan_grace_seconds: int
    worker_interval_seconds: int
    worker_heartbeat_timeout_seconds: int
    data_retention_days: int
    integration_enabled: bool
    ai_feature_enabled: bool
    ai_entitlements: frozenset[str]
    ai_license_secret: str | None = field(repr=False)
    openai_model: str
    openai_reasoning_effort: str
    openai_zdr_approved: bool
    openai_supported_region_confirmed: bool
    hermes_base_url: str | None
    hermes_model_gateway_url: str | None
    hermes_model_timeout_seconds: int
    hermes_service_token: str | None = field(repr=False)
    hermes_crm_service_token: str | None = field(repr=False)
    hermes_account_connectors: dict[str, dict[str, str]] = field(repr=False)
    max_pdf_pages: int = 200
    ocr_page_timeout_seconds: int = 30
    max_parse_concurrency: int = 2
    allow_self_registration: bool = False
    apple_client_ids: tuple[str, ...] = ()
    retention_exempt_usernames: tuple[str, ...] = (
        "apple_review_demo",
        "apple_reviewer",
    )

    @property
    def ai_enabled(self) -> bool:
        return bool(
            self.ai_feature_enabled
            and self.ai_license_secret
            and self.hermes_model_gateway_url
            and self.hermes_service_token
        )

    def has_ai_entitlement(self, capability: str) -> bool:
        return self.ai_enabled and capability in self.ai_entitlements

    def validate_connector_isolation(self) -> None:
        """Reject aliases that would assign one Hermes store to two accounts."""
        endpoints: dict[str, str] = {}
        service_tokens: dict[str, str] = {}
        for key, connector in self.hermes_account_connectors.items():
            endpoint = _normalize_hermes_base_url(connector["base_url"])
            previous_endpoint = endpoints.get(endpoint)
            if previous_endpoint is not None:
                raise RuntimeError(
                    "Hermes connector endpoints must be unique; connector aliases "
                    f"{previous_endpoint!r} and {key!r} may target the same store"
                )
            endpoints[endpoint] = key

            token = connector["service_token"]
            previous_token = service_tokens.get(token)
            if previous_token is not None:
                raise RuntimeError(
                    "Hermes connector service tokens must be unique; connectors "
                    f"{previous_token!r} and {key!r} reuse one credential"
                )
            service_tokens[token] = key

        if self.hermes_base_url and self.hermes_crm_service_token:
            default_endpoint = _normalize_hermes_base_url(self.hermes_base_url)
            reused_endpoint_by = endpoints.get(default_endpoint)
            if reused_endpoint_by is not None:
                raise RuntimeError(
                    "Hermes account connector endpoint must not reuse the legacy "
                    f"default connector ({reused_endpoint_by!r})"
                )
            reused_token_by = service_tokens.get(self.hermes_crm_service_token)
            if reused_token_by is not None:
                raise RuntimeError(
                    "Hermes account connector service token must not reuse the legacy "
                    f"default connector ({reused_token_by!r})"
                )

    def validate_for_startup(self, component: str = "api") -> None:
        if component not in {"api", "worker"}:
            raise ValueError(f"Unknown application component: {component}")
        self.validate_connector_isolation()
        if self.env != "production":
            return
        errors: list[str] = []
        if not 1 <= self.data_retention_days <= 7:
            errors.append("APP_DATA_RETENTION_DAYS must be between 1 and 7")
        if not 1 <= self.job_ttl_minutes <= 1440:
            errors.append("APP_JOB_TTL_MINUTES must be between 1 and 1440")
        if not 15 <= self.worker_interval_seconds <= 3600:
            errors.append("APP_WORKER_INTERVAL_SECONDS must be between 15 and 3600")
        if self.worker_heartbeat_timeout_seconds < self.worker_interval_seconds * 2:
            errors.append(
                "APP_WORKER_HEARTBEAT_TIMEOUT_SECONDS must be at least twice "
                "APP_WORKER_INTERVAL_SECONDS"
            )
        if component == "api":
            if self.auth_disabled:
                errors.append("APP_AUTH_DISABLED must be false")
            if self.admin_password == "change-me" or len(self.admin_password) < 12:
                errors.append(
                    "APP_ADMIN_PASSWORD must be changed and contain at least 12 characters"
                )
            if self.session_secret == "development-only-secret" or len(self.session_secret) < 32:
                errors.append("APP_SESSION_SECRET must contain at least 32 characters")
            if not self.allowed_origins or any(
                not origin.startswith("https://") for origin in self.allowed_origins
            ):
                errors.append("APP_ALLOWED_ORIGINS must contain production HTTPS origins only")
            if not 1 <= self.max_upload_files <= 20:
                errors.append("APP_MAX_UPLOAD_FILES must be between 1 and 20")
            if not 1024 * 1024 <= self.max_pdf_bytes <= 100 * 1024 * 1024:
                errors.append("APP_MAX_PDF_BYTES must be between 1 MB and 100 MB")
            if not self.max_pdf_bytes <= self.max_upload_total_bytes <= 400 * 1024 * 1024:
                errors.append(
                    "APP_MAX_UPLOAD_TOTAL_BYTES must be at least APP_MAX_PDF_BYTES "
                    "and no more than 400 MB"
                )
            if not 1 <= self.max_upload_concurrency <= 8:
                errors.append("APP_MAX_UPLOAD_CONCURRENCY must be between 1 and 8")
            if not 15 <= self.api_sweep_interval_seconds <= 3600:
                errors.append("APP_API_SWEEP_INTERVAL_SECONDS must be between 15 and 3600")
            if not 0 <= self.orphan_grace_seconds <= 3600:
                errors.append("APP_ORPHAN_GRACE_SECONDS must be between 0 and 3600")
            if self.ai_feature_enabled:
                if not self.ai_license_secret or len(self.ai_license_secret) < 32:
                    errors.append("APP_AI_LICENSE_SECRET must contain at least 32 characters")
                if not self.hermes_model_gateway_url:
                    errors.append("HERMES_MODEL_GATEWAY_URL must be configured")
                if not self.hermes_service_token or len(self.hermes_service_token) < 32:
                    errors.append("HERMES_SERVICE_TOKEN must contain at least 32 characters")
                if self.openai_model != "gpt-5.6-sol":
                    errors.append(
                        "OPENAI_MODEL must remain gpt-5.6-sol unless explicitly approved"
                    )
                if self.openai_reasoning_effort != "medium":
                    errors.append(
                        "OPENAI_REASONING_EFFORT must remain medium unless explicitly approved"
                    )
        if self.integration_enabled:
            default_connector_ready = bool(
                self.hermes_base_url
                and self.hermes_crm_service_token
                and len(self.hermes_crm_service_token) >= 32
            )
            if not default_connector_ready and not self.hermes_account_connectors:
                errors.append(
                    "CRM integration needs either the default HERMES_BASE_URL plus a "
                    "32+ character HERMES_CRM_SERVICE_TOKEN, or at least one "
                    "HERMES_ACCOUNT_CONNECTORS_JSON entry"
                )
        if errors:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(errors))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    connector_raw = read_env_or_file("HERMES_ACCOUNT_CONNECTORS_JSON", "{}") or "{}"
    try:
        parsed_connectors = json.loads(connector_raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("HERMES_ACCOUNT_CONNECTORS_JSON must be valid JSON") from exc
    if not isinstance(parsed_connectors, dict):
        raise RuntimeError("HERMES_ACCOUNT_CONNECTORS_JSON must be a JSON object")
    hermes_account_connectors: dict[str, dict[str, str]] = {}
    for key, value in parsed_connectors.items():
        if (
            not isinstance(key, str)
            or not key
            or key == "default"
            or not isinstance(value, dict)
            or not isinstance(value.get("base_url"), str)
            or not isinstance(value.get("service_token"), str)
            or len(value["service_token"]) < 32
        ):
            raise RuntimeError(
                "Each Hermes account connector needs base_url and a 32+ character service_token"
            )
        hermes_account_connectors[key] = {
            "base_url": _normalize_hermes_base_url(value["base_url"]),
            "service_token": value["service_token"],
        }
    settings = Settings(
        env=os.getenv("APP_ENV", "development"),
        database_url=read_env_or_file(
            "APP_DATABASE_URL", "sqlite:///./data/policy_review.db"
        )
        or "sqlite:///./data/policy_review.db",
        temp_dir=Path(os.getenv("APP_TEMP_DIR", "./tmp/uploads")).resolve(),
        output_dir=Path(os.getenv("APP_OUTPUT_DIR", "./output")).resolve(),
        allowed_origins=tuple(
            value.strip()
            for value in os.getenv(
                "APP_ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:8080"
            ).split(",")
            if value.strip()
        ),
        auth_disabled=_bool("APP_AUTH_DISABLED", False),
        admin_username=os.getenv("APP_ADMIN_USERNAME", "admin"),
        admin_password=read_env_or_file("APP_ADMIN_PASSWORD", "change-me") or "change-me",
        session_secret=read_env_or_file(
            "APP_SESSION_SECRET", "development-only-secret"
        )
        or "development-only-secret",
        totp_secret=read_env_or_file("APP_TOTP_SECRET") or None,
        job_ttl_minutes=int(os.getenv("APP_JOB_TTL_MINUTES", "30")),
        max_upload_files=int(os.getenv("APP_MAX_UPLOAD_FILES", "10")),
        max_pdf_bytes=int(os.getenv("APP_MAX_PDF_BYTES", str(50 * 1024 * 1024))),
        max_upload_total_bytes=int(
            os.getenv("APP_MAX_UPLOAD_TOTAL_BYTES", str(200 * 1024 * 1024))
        ),
        max_upload_concurrency=int(os.getenv("APP_MAX_UPLOAD_CONCURRENCY", "2")),
        api_sweep_interval_seconds=int(os.getenv("APP_API_SWEEP_INTERVAL_SECONDS", "60")),
        orphan_grace_seconds=int(os.getenv("APP_ORPHAN_GRACE_SECONDS", "300")),
        worker_interval_seconds=int(os.getenv("APP_WORKER_INTERVAL_SECONDS", "60")),
        worker_heartbeat_timeout_seconds=int(
            os.getenv("APP_WORKER_HEARTBEAT_TIMEOUT_SECONDS", "180")
        ),
        data_retention_days=int(os.getenv("APP_DATA_RETENTION_DAYS", "7")),
        integration_enabled=_bool("APP_INTEGRATION_ENABLED", False),
        ai_feature_enabled=_bool("APP_AI_FEATURE_ENABLED", False),
        ai_entitlements=frozenset(
            item.strip()
            for item in os.getenv("APP_AI_ENTITLEMENTS", "analysis,chat").split(",")
            if item.strip()
        ),
        ai_license_secret=read_env_or_file("APP_AI_LICENSE_SECRET") or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5.6-sol"),
        openai_reasoning_effort=os.getenv("OPENAI_REASONING_EFFORT", "medium"),
        openai_zdr_approved=_bool("OPENAI_ZDR_APPROVED", False),
        openai_supported_region_confirmed=_bool("OPENAI_SUPPORTED_REGION_CONFIRMED", False),
        hermes_base_url=os.getenv("HERMES_BASE_URL") or None,
        hermes_model_gateway_url=os.getenv("HERMES_MODEL_GATEWAY_URL") or None,
        hermes_model_timeout_seconds=int(os.getenv("HERMES_MODEL_TIMEOUT_SECONDS", "120")),
        hermes_service_token=read_env_or_file("HERMES_SERVICE_TOKEN") or None,
        hermes_crm_service_token=read_env_or_file("HERMES_CRM_SERVICE_TOKEN") or None,
        hermes_account_connectors=hermes_account_connectors,
        max_pdf_pages=int(os.getenv("APP_MAX_PDF_PAGES", "200")),
        ocr_page_timeout_seconds=int(os.getenv("APP_OCR_PAGE_TIMEOUT_SECONDS", "30")),
        max_parse_concurrency=int(os.getenv("APP_MAX_PARSE_CONCURRENCY", "2")),
        allow_self_registration=_bool("APP_ALLOW_SELF_REGISTRATION", False),
        apple_client_ids=tuple(
            item.strip()
            for item in os.getenv("APP_APPLE_CLIENT_IDS", "").split(",")
            if item.strip()
        ),
        retention_exempt_usernames=tuple(
            item.strip().lower()
            for item in os.getenv(
                "APP_RETENTION_EXEMPT_USERNAMES",
                "apple_review_demo,apple_reviewer",
            ).split(",")
            if item.strip()
        ),
    )
    settings.validate_connector_isolation()
    return settings


def prepare_runtime_directories(settings: Settings) -> None:
    """Create writable runtime paths only in components that actually use them.

    Reading configuration must stay side-effect free so the migration container
    can run with a read-only root filesystem and database-only credentials.
    """

    settings.temp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings.output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite:///"):
        database_path = settings.database_url.removeprefix("sqlite:///")
        if database_path and database_path != ":memory:":
            Path(database_path).expanduser().resolve().parent.mkdir(
                mode=0o700, parents=True, exist_ok=True
            )
