from __future__ import annotations

from alembic import command
from alembic.config import Config
from app import models  # noqa: F401
from app.db import Base
from sqlalchemy import create_engine, inspect, text

EXPECTED_TABLES = {
    "agent_profiles",
    "account_invitations",
    "ai_access_grants",
    "ai_messages",
    "ai_sessions",
    "audit_events",
    "customers",
    "deletion_jobs",
    "deletion_tombstones",
    "integration_links",
    "review_jobs",
    "reviews",
    "sync_attempts",
    "user_accounts",
    "worker_heartbeats",
}
EXPECTED_REVISION = "0004_multi_account"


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
        # v0.6.2 does not send account_id. Keep database defaults for one release
        # so rolling the application containers back does not break new inserts.
        connection.execute(
            text(
                "INSERT INTO customers "
                "(id, name, source_system, created_at, updated_at) "
                "VALUES ('legacy-customer', '旧版写入', 'local', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO review_jobs "
                "(id, status, progress, message, files_json, temp_dir, created_at, expires_at) "
                "VALUES ('legacy-job', 'awaiting_password', 0, '等待', '[]', '/tmp/legacy', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        owners = connection.execute(
            text(
                "SELECT account_id FROM customers WHERE id='legacy-customer' "
                "UNION ALL SELECT account_id FROM review_jobs WHERE id='legacy-job'"
            )
        ).scalars().all()
        assert owners == ["00000000-0000-4000-8000-000000000001"] * 2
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
        assert "00000000-0000-4000-8000-000000000001" in str(
            account_column["default"]
        )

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
