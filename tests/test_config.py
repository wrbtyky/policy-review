from dataclasses import replace

import app.main as main_module
import pytest
from app.config import get_settings


def test_production_rejects_development_credentials() -> None:
    unsafe = replace(get_settings(), env="production", auth_disabled=True)
    with pytest.raises(RuntimeError, match="Unsafe production configuration"):
        unsafe.validate_for_startup()


def test_production_accepts_hardened_configuration() -> None:
    safe = replace(
        get_settings(),
        env="production",
        auth_disabled=False,
        admin_password="a-strong-production-password",
        session_secret="test-only-key-not-a-production-secret",
        allowed_origins=("https://review.example.com",),
    )
    safe.validate_for_startup()


def test_production_rejects_retention_longer_than_seven_days() -> None:
    unsafe = replace(
        get_settings(),
        env="production",
        auth_disabled=False,
        admin_password="a-strong-production-password",
        session_secret="test-only-key-not-a-production-secret",
        allowed_origins=("https://review.example.com",),
        data_retention_days=8,
    )
    with pytest.raises(RuntimeError, match="APP_DATA_RETENTION_DAYS"):
        unsafe.validate_for_startup()


def test_production_ai_requires_hermes_and_locked_model_policy() -> None:
    unsafe = replace(
        get_settings(),
        env="production",
        auth_disabled=False,
        admin_password="a-strong-production-password",
        session_secret="test-only-key-not-a-production-secret",
        allowed_origins=("https://review.example.com",),
        ai_feature_enabled=True,
        ai_license_secret="test-only-key-not-a-production-secret",
        hermes_model_gateway_url="http://hermes.internal/v1/chat/completions",
        hermes_service_token="service-token",
        openai_model="latest",
    )
    with pytest.raises(RuntimeError, match="gpt-5.6-sol"):
        unsafe.validate_for_startup()


@pytest.mark.asyncio
async def test_production_lifespan_does_not_auto_create_schema(monkeypatch) -> None:
    safe = replace(
        get_settings(),
        env="production",
        auth_disabled=False,
        admin_password="a-strong-production-password",
        session_secret="test-only-key-not-a-production-secret",
        allowed_origins=("https://review.example.com",),
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: safe)

    def unexpected_create_schema() -> None:
        raise AssertionError("production startup must rely on Alembic migrations")

    monkeypatch.setattr(main_module, "create_schema", unexpected_create_schema)
    async with main_module.lifespan(main_module.app):
        pass
