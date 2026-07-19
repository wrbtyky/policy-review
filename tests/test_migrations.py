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
