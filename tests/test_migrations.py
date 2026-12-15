from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from app import models  # noqa: F401
from app.db import Base
from app.health import EXPECTED_SCHEMA_REVISION
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

EXPECTED_TABLES = {
    "agent_profiles",
    "account_invitations",
    "ai_access_grants",
    "ai_messages",
    "ai_sessions",
    "audit_events",
    "clause_references",
    "customers",
    "deletion_jobs",
    "deletion_tombstones",
    "integration_links",
    "login_rate_limits",
    "policy_deadlines",
    "review_jobs",
    "reviews",
    "sync_attempts",
    "user_accounts",
    "worker_heartbeats",
}
EXPECTED_REVISION = "0006_service_loop_v1"


def test_health_expected_schema_revision_matches_alembic_head() -> None:
    assert EXPECTED_SCHEMA_REVISION == EXPECTED_REVISION


def test_initial_migration_round_trip(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "migration.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", database_url)
    config = Config("alembic.ini")

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert (
            connection.execute(text("select version_num from alembic_version")).scalar_one()
            == EXPECTED_REVISION
        )
        # A rolled-back v0.6.2 application omits account_id. Once the tenant
        # migration is installed, those writes must fail closed rather than be
        # silently attributed to the administrator.
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO customers "
                    "(id, name, source_system, created_at, updated_at) "
                    "VALUES ('legacy-customer', '旧版写入', 'local', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        connection.rollback()

        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO review_jobs "
                    "(id, status, progress, message, files_json, temp_dir, created_at, expires_at) "
                    "VALUES ('legacy-job', 'awaiting_password', 0, '等待', '[]', "
                    "'/tmp/legacy', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        connection.rollback()

    inspector = inspect(engine)
    connector_index = next(
        item
        for item in inspector.get_indexes("user_accounts")
        if item["name"] == "ix_user_accounts_hermes_connector_key"
    )
    assert bool(connector_index["unique"])
    for table in ("customers", "review_jobs", "agent_profiles", "deletion_jobs"):
        account_column = next(
            item for item in inspector.get_columns(table) if item["name"] == "account_id"
        )
        assert account_column["default"] is None

    # The checked-in migration must represent the current SQLAlchemy metadata.
    command.check(config)

    command.downgrade(config, "base")
    assert not (EXPECTED_TABLES & set(inspect(engine).get_table_names()))
    engine.dispose()


def test_initial_migration_adopts_complete_legacy_schema(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "legacy.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    monkeypatch.setenv("ALEMBIC_DATABASE_URL", database_url)
    config = Config("alembic.ini")
    command.upgrade(config, "head")

    with engine.connect() as connection:
        assert (
            connection.execute(text("select version_num from alembic_version")).scalar_one()
            == EXPECTED_REVISION
        )
    command.check(config)
    engine.dispose()
