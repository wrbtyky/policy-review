from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    temp_dir: Path
    output_dir: Path
    allowed_origins: tuple[str, ...]
    auth_disabled: bool
    admin_username: str
    admin_password: str
    session_secret: str
    totp_secret: str | None
    job_ttl_minutes: int
    max_upload_files: int
    max_pdf_bytes: int
    max_upload_total_bytes: int
    api_sweep_interval_seconds: int
    orphan_grace_seconds: int
    worker_interval_seconds: int
    worker_heartbeat_timeout_seconds: int
    data_retention_days: int
    integration_enabled: bool
    ai_feature_enabled: bool
    ai_entitlements: frozenset[str]
    ai_license_secret: str | None
    openai_api_key: str | None
    openai_model: str
    openai_reasoning_effort: str
    openai_zdr_approved: bool
    openai_supported_region_confirmed: bool
    hermes_base_url: str | None
    hermes_model_gateway_url: str | None
    hermes_model_timeout_seconds: int
    hermes_service_token: str | None
    hermes_crm_service_token: str | None
    hermes_jwt_secret: str | None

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

    def validate_for_startup(self) -> None:
        if self.env != "production":
            return
        errors: list[str] = []
        if self.auth_disabled:
            errors.append("APP_AUTH_DISABLED must be false")
        if self.admin_password == "change-me" or len(self.admin_password) < 12:
            errors.append("APP_ADMIN_PASSWORD must be changed and contain at least 12 characters")
        if self.session_secret == "development-only-secret" or len(self.session_secret) < 32:
            errors.append("APP_SESSION_SECRET must contain at least 32 characters")
        if not self.allowed_origins or any(
            not origin.startswith("https://") for origin in self.allowed_origins
        ):
            errors.append("APP_ALLOWED_ORIGINS must contain production HTTPS origins only")
        if not 1 <= self.data_retention_days <= 7:
            errors.append("APP_DATA_RETENTION_DAYS must be between 1 and 7")
        if not 1 <= self.job_ttl_minutes <= 1440:
            errors.append("APP_JOB_TTL_MINUTES must be between 1 and 1440")
        if not 1 <= self.max_upload_files <= 20:
            errors.append("APP_MAX_UPLOAD_FILES must be between 1 and 20")
        if not 1024 * 1024 <= self.max_pdf_bytes <= 100 * 1024 * 1024:
            errors.append("APP_MAX_PDF_BYTES must be between 1 MB and 100 MB")
        if not self.max_pdf_bytes <= self.max_upload_total_bytes <= 400 * 1024 * 1024:
            errors.append(
                "APP_MAX_UPLOAD_TOTAL_BYTES must be at least APP_MAX_PDF_BYTES "
                "and no more than 400 MB"
            )
        if not 15 <= self.api_sweep_interval_seconds <= 3600:
            errors.append("APP_API_SWEEP_INTERVAL_SECONDS must be between 15 and 3600")
        if not 0 <= self.orphan_grace_seconds <= 3600:
            errors.append("APP_ORPHAN_GRACE_SECONDS must be between 0 and 3600")
        if not 15 <= self.worker_interval_seconds <= 3600:
            errors.append("APP_WORKER_INTERVAL_SECONDS must be between 15 and 3600")
        if self.worker_heartbeat_timeout_seconds < self.worker_interval_seconds * 2:
            errors.append(
                "APP_WORKER_HEARTBEAT_TIMEOUT_SECONDS must be at least twice "
                "APP_WORKER_INTERVAL_SECONDS"
            )
        if self.ai_feature_enabled:
            if not self.ai_license_secret or len(self.ai_license_secret) < 32:
                errors.append("APP_AI_LICENSE_SECRET must contain at least 32 characters")
            if not self.hermes_model_gateway_url:
                errors.append("HERMES_MODEL_GATEWAY_URL must be configured")
            if not self.hermes_service_token:
                errors.append("HERMES_SERVICE_TOKEN must be configured")
            if self.openai_model != "gpt-5.6-sol":
                errors.append("OPENAI_MODEL must remain gpt-5.6-sol unless explicitly approved")
            if self.openai_reasoning_effort != "medium":
                errors.append(
                    "OPENAI_REASONING_EFFORT must remain medium unless explicitly approved"
                )
        if self.integration_enabled:
            if not self.hermes_base_url:
                errors.append("HERMES_BASE_URL must be configured when CRM integration is enabled")
            crm_token = self.hermes_crm_service_token or self.hermes_service_token
            if not crm_token or len(crm_token) < 32:
                errors.append(
                    "HERMES_CRM_SERVICE_TOKEN must contain at least 32 characters "
                    "when CRM integration is enabled"
                )
        if errors:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(errors))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings(
        env=os.getenv("APP_ENV", "development"),
        database_url=os.getenv("APP_DATABASE_URL", "sqlite:///./data/policy_review.db"),
        temp_dir=Path(os.getenv("APP_TEMP_DIR", "./tmp/uploads")).resolve(),
        output_dir=Path(os.getenv("APP_OUTPUT_DIR", "./output")).resolve(),
        allowed_origins=tuple(
            value.strip()
            for value in os.getenv(
                "APP_ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:8080"
            ).split(",")
            if value.strip()
        ),
        auth_disabled=_bool("APP_AUTH_DISABLED", True),
        admin_username=os.getenv("APP_ADMIN_USERNAME", "admin"),
        admin_password=os.getenv("APP_ADMIN_PASSWORD", "change-me"),
        session_secret=os.getenv("APP_SESSION_SECRET", "development-only-secret"),
        totp_secret=os.getenv("APP_TOTP_SECRET") or None,
        job_ttl_minutes=int(os.getenv("APP_JOB_TTL_MINUTES", "30")),
        max_upload_files=int(os.getenv("APP_MAX_UPLOAD_FILES", "10")),
        max_pdf_bytes=int(os.getenv("APP_MAX_PDF_BYTES", str(50 * 1024 * 1024))),
        max_upload_total_bytes=int(
            os.getenv("APP_MAX_UPLOAD_TOTAL_BYTES", str(200 * 1024 * 1024))
        ),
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
        ai_license_secret=os.getenv("APP_AI_LICENSE_SECRET") or None,
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5.6-sol"),
        openai_reasoning_effort=os.getenv("OPENAI_REASONING_EFFORT", "medium"),
        openai_zdr_approved=_bool("OPENAI_ZDR_APPROVED", False),
        openai_supported_region_confirmed=_bool("OPENAI_SUPPORTED_REGION_CONFIRMED", False),
        hermes_base_url=os.getenv("HERMES_BASE_URL") or None,
        hermes_model_gateway_url=os.getenv("HERMES_MODEL_GATEWAY_URL") or None,
        hermes_model_timeout_seconds=int(os.getenv("HERMES_MODEL_TIMEOUT_SECONDS", "120")),
        hermes_service_token=os.getenv("HERMES_SERVICE_TOKEN") or None,
        hermes_crm_service_token=os.getenv("HERMES_CRM_SERVICE_TOKEN") or None,
        hermes_jwt_secret=os.getenv("HERMES_JWT_SECRET") or None,
    )
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite"):
        Path("./data").mkdir(parents=True, exist_ok=True)
    return settings
