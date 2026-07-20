from dataclasses import replace

import app.main as main_module
import pytest
from app.config import (
    SECRET_FILE_LIMIT_BYTES,
    get_settings,
    prepare_runtime_directories,
    read_env_or_file,
)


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
    monkeypatch.setattr(
        main_module,
        "ensure_admin_account",
        lambda _db, _config: None,
    )
    async with main_module.lifespan(main_module.app):
        pass


def test_secret_can_be_loaded_from_file(monkeypatch, tmp_path) -> None:
    secret_file = tmp_path / "admin-password"
    secret_file.write_text("a-secret-from-docker\n", encoding="utf-8")
    monkeypatch.delenv("APP_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("APP_ADMIN_PASSWORD_FILE", str(secret_file))

    assert read_env_or_file("APP_ADMIN_PASSWORD") == "a-secret-from-docker"

    # Docker Compose may emit the optional direct variable as an empty string.
    monkeypatch.setenv("APP_ADMIN_PASSWORD", "")
    assert read_env_or_file("APP_ADMIN_PASSWORD") == "a-secret-from-docker"


def test_secret_file_rejects_ambiguous_empty_and_oversized_values(monkeypatch, tmp_path) -> None:
    secret_file = tmp_path / "secret"
    secret_file.write_text("file-secret", encoding="utf-8")
    monkeypatch.setenv("TEST_SECRET", "environment-secret")
    monkeypatch.setenv("TEST_SECRET_FILE", str(secret_file))
    with pytest.raises(RuntimeError, match="only one"):
        read_env_or_file("TEST_SECRET")

    monkeypatch.delenv("TEST_SECRET")
    secret_file.write_text("\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="must not be empty"):
        read_env_or_file("TEST_SECRET")

    secret_file.write_bytes(b"x" * (SECRET_FILE_LIMIT_BYTES + 1))
    with pytest.raises(RuntimeError, match="64 KiB"):
        read_env_or_file("TEST_SECRET")


def test_worker_production_validation_does_not_require_api_or_ai_secrets() -> None:
    worker = replace(
        get_settings(),
        env="production",
        auth_disabled=True,
        admin_password="change-me",
        session_secret="development-only-secret",
        allowed_origins=(),
        ai_feature_enabled=True,
        ai_license_secret=None,
        hermes_model_gateway_url=None,
        hermes_service_token=None,
    )

    worker.validate_for_startup(component="worker")


def test_integration_requires_dedicated_crm_token() -> None:
    unsafe = replace(
        get_settings(),
        env="production",
        auth_disabled=False,
        admin_password="a-strong-production-password",
        session_secret="test-only-key-not-a-production-secret",
        allowed_origins=("https://review.example.com",),
        integration_enabled=True,
        hermes_base_url="http://hermes.internal:8788",
        hermes_service_token="model-token-that-is-long-enough-1234",
        hermes_crm_service_token=None,
    )

    with pytest.raises(RuntimeError, match="CRM integration needs"):
        unsafe.validate_for_startup(component="worker")


def test_settings_repr_never_contains_credentials() -> None:
    settings = replace(
        get_settings(),
        database_url="postgresql://secret-database-password@example.invalid/app",
        admin_password="secret-admin-password",
        session_secret="secret-session-key",
        hermes_crm_service_token="secret-crm-token",
        hermes_account_connectors={
            "friend": {
                "base_url": "https://friend.example.invalid",
                "service_token": "secret-friend-token",
            }
        },
    )
    rendered = repr(settings)
    for secret in (
        "secret-database-password",
        "secret-admin-password",
        "secret-session-key",
        "secret-crm-token",
        "secret-friend-token",
    ):
        assert secret not in rendered


def test_connector_aliases_cannot_reuse_the_same_hermes_endpoint() -> None:
    duplicate = replace(
        get_settings(),
        hermes_base_url=None,
        hermes_crm_service_token=None,
        hermes_account_connectors={
            "friend-a": {
                "base_url": "https://friend.example.invalid",
                "service_token": "same-service-token-that-is-long-enough-1234",
            },
            "friend-b": {
                "base_url": "https://FRIEND.example.invalid/",
                "service_token": "different-service-token-long-enough-5678",
            },
        },
    )

    with pytest.raises(RuntimeError, match="endpoints must be unique"):
        duplicate.validate_connector_isolation()


def test_connector_aliases_cannot_reuse_the_same_service_token() -> None:
    shared_token = "shared-service-token-that-is-long-enough-1234"
    duplicate = replace(
        get_settings(),
        hermes_base_url=None,
        hermes_crm_service_token=None,
        hermes_account_connectors={
            "friend-a": {
                "base_url": "https://friend-a.example.invalid",
                "service_token": shared_token,
            },
            "friend-b": {
                "base_url": "https://friend-b.example.invalid",
                "service_token": shared_token,
            },
        },
    )

    with pytest.raises(RuntimeError, match="service tokens must be unique"):
        duplicate.validate_connector_isolation()


def test_account_connector_cannot_reuse_the_legacy_default_endpoint() -> None:
    duplicate = replace(
        get_settings(),
        hermes_base_url="https://hermes.example.invalid/",
        hermes_crm_service_token="default-service-token-that-is-long-enough-1234",
        hermes_account_connectors={
            "friend": {
                "base_url": "https://HERMES.example.invalid",
                "service_token": "friend-service-token-that-is-long-enough-5678",
            }
        },
    )

    with pytest.raises(RuntimeError, match="endpoint must not reuse"):
        duplicate.validate_connector_isolation()


def test_account_connector_cannot_reuse_the_legacy_default_service_token() -> None:
    shared_token = "shared-service-token-that-is-long-enough-1234"
    duplicate = replace(
        get_settings(),
        hermes_base_url="https://admin-hermes.example.invalid/",
        hermes_crm_service_token=shared_token,
        hermes_account_connectors={
            "friend": {
                "base_url": "https://friend-hermes.example.invalid",
                "service_token": shared_token,
            }
        },
    )

    with pytest.raises(RuntimeError, match="service token must not reuse"):
        duplicate.validate_connector_isolation()


def test_reading_settings_does_not_create_runtime_directories(
    monkeypatch, tmp_path
) -> None:
    temp_dir = tmp_path / "missing-temp" / "uploads"
    output_dir = tmp_path / "missing-output"
    database_path = tmp_path / "missing-data" / "review.db"
    monkeypatch.setenv("APP_TEMP_DIR", str(temp_dir))
    monkeypatch.setenv("APP_OUTPUT_DIR", str(output_dir))
    monkeypatch.setenv("APP_DATABASE_URL", f"sqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()

    settings = get_settings()

    assert not temp_dir.exists()
    assert not output_dir.exists()
    assert not database_path.parent.exists()

    prepare_runtime_directories(settings)

    assert temp_dir.is_dir()
    assert output_dir.is_dir()
    assert database_path.parent.is_dir()
    get_settings.cache_clear()
