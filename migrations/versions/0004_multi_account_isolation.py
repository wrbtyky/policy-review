"""Add tester accounts, invitations and tenant ownership.

Revision ID: 0004_multi_account
Revises: 0003_reliability
Create Date: 2026-07-19
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "0004_multi_account"
down_revision: str | None = "0003_reliability"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_ADMIN_ID = "00000000-0000-4000-8000-000000000001"


def _tables() -> set[str]:
    return set(inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item["name"] for item in inspector.get_columns(table)}


def _foreign_keys(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item.get("name") or "" for item in inspector.get_foreign_keys(table)}


def _indexes(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item.get("name") or "" for item in inspector.get_indexes(table)}


def _add_owner(table: str, *, nullable: bool = False) -> None:
    if "account_id" not in _columns(table):
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column(
                    "account_id",
                    sa.String(36),
                    nullable=True,
                    server_default=LEGACY_ADMIN_ID,
                )
            )
        op.execute(
            sa.text(f"UPDATE {table} SET account_id = :account_id").bindparams(
                account_id=LEGACY_ADMIN_ID
            )
        )
        with op.batch_alter_table(table) as batch:
            # The default is only needed while existing rows are backfilled.
            # Remove it before the migration completes so a rolled-back
            # single-tenant application cannot silently write new admin-owned
            # rows after tester data exists.
            batch.alter_column(
                "account_id",
                existing_type=sa.String(36),
                nullable=nullable,
                server_default=None,
            )
            batch.create_foreign_key(
                f"fk_{table}_account_id_user_accounts",
                "user_accounts",
                ["account_id"],
                ["id"],
                ondelete="SET NULL" if nullable else "RESTRICT",
            )
    index_name = f"ix_{table}_account_id"
    if index_name not in _indexes(table):
        op.create_index(index_name, table, ["account_id"])


def upgrade() -> None:
    tables = _tables()
    if "user_accounts" not in tables:
        op.create_table(
            "user_accounts",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("username", sa.String(40), nullable=False),
            sa.Column("display_name", sa.String(120), nullable=False),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("recovery_key_hash", sa.String(64), nullable=True),
            sa.Column("role", sa.String(24), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("session_version", sa.Integer(), nullable=False),
            sa.Column("hermes_connector_key", sa.String(80), nullable=True),
            sa.Column("created_by_id", sa.String(36), nullable=True),
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["created_by_id"], ["user_accounts.id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_user_accounts_username", "user_accounts", ["username"], unique=True)
        op.create_index("ix_user_accounts_role", "user_accounts", ["role"])
        op.create_index("ix_user_accounts_is_active", "user_accounts", ["is_active"])

    connector_index = "ix_user_accounts_hermes_connector_key"
    if connector_index not in _indexes("user_accounts"):
        op.create_index(
            connector_index,
            "user_accounts",
            ["hermes_connector_key"],
            unique=True,
        )

    existing_admin = op.get_bind().execute(
        sa.text("SELECT id FROM user_accounts WHERE id = :id"), {"id": LEGACY_ADMIN_ID}
    ).first()
    if not existing_admin:
        now = datetime.now(UTC)
        op.get_bind().execute(
            sa.text(
                "INSERT INTO user_accounts "
                "(id, username, display_name, password_hash, role, is_active, "
                "session_version, hermes_connector_key, created_by_id, last_login_at, "
                "deletion_requested_at, "
                "deleted_at, created_at, updated_at) "
                "VALUES (:id, :username, :display_name, :password_hash, :role, :is_active, "
                ":session_version, 'default', NULL, NULL, NULL, NULL, :created_at, :updated_at)"
            ),
            {
                "id": LEGACY_ADMIN_ID,
                "username": "legacy-admin",
                "display_name": "管理员",
                "password_hash": "pending-api-bootstrap",
                "role": "admin",
                "is_active": True,
                "session_version": 1,
                "created_at": now,
                "updated_at": now,
            },
        )

    tables = _tables()
    if "account_invitations" not in tables:
        op.create_table(
            "account_invitations",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("code_hash", sa.String(64), nullable=False),
            sa.Column("purpose", sa.String(24), nullable=False),
            sa.Column("label", sa.String(120), nullable=True),
            sa.Column("created_by_id", sa.String(36), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("used_by_id", sa.String(36), nullable=True),
            sa.Column("target_account_id", sa.String(36), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["created_by_id"], ["user_accounts.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["used_by_id"], ["user_accounts.id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["target_account_id"], ["user_accounts.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_account_invitations_code_hash",
            "account_invitations",
            ["code_hash"],
            unique=True,
        )
        op.create_index(
            "ix_account_invitations_created_by_id",
            "account_invitations",
            ["created_by_id"],
        )
        op.create_index(
            "ix_account_invitations_expires_at", "account_invitations", ["expires_at"]
        )
        op.create_index("ix_account_invitations_purpose", "account_invitations", ["purpose"])
        op.create_index(
            "ix_account_invitations_target_account_id",
            "account_invitations",
            ["target_account_id"],
        )

    for table in ("customers", "review_jobs", "deletion_jobs"):
        _add_owner(table)
    _add_owner("audit_events", nullable=True)

    if "account_id" not in _columns("agent_profiles"):
        with op.batch_alter_table("agent_profiles") as batch:
            batch.add_column(
                sa.Column(
                    "account_id",
                    sa.String(36),
                    nullable=True,
                    server_default=LEGACY_ADMIN_ID,
                )
            )
        op.execute(
            sa.text("UPDATE agent_profiles SET account_id = :account_id").bindparams(
                account_id=LEGACY_ADMIN_ID
            )
        )
        with op.batch_alter_table("agent_profiles") as batch:
            batch.alter_column(
                "account_id",
                existing_type=sa.String(36),
                nullable=False,
                server_default=None,
            )
            batch.create_foreign_key(
                "fk_agent_profiles_account_id_user_accounts",
                "user_accounts",
                ["account_id"],
                ["id"],
                ondelete="CASCADE",
            )
    if "ix_agent_profiles_account_id" not in _indexes("agent_profiles"):
        op.create_index(
            "ix_agent_profiles_account_id", "agent_profiles", ["account_id"], unique=True
        )

    # v0.5.x deliberately inserted the singleton profile with id=1, which did
    # not advance PostgreSQL's generated sequence. Align the next automatic id
    # before tester profiles can be created. SQLite has no separate sequence.
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                DO $$
                DECLARE
                    profile_sequence text;
                    next_profile_id bigint;
                BEGIN
                    profile_sequence := pg_get_serial_sequence('agent_profiles', 'id');
                    IF profile_sequence IS NOT NULL THEN
                        SELECT COALESCE(MAX(id), 0) + 1
                        INTO next_profile_id
                        FROM agent_profiles;
                        PERFORM setval(profile_sequence, next_profile_id, false);
                    END IF;
                END $$
                """
            )
        )

    for table in ("customers", "integration_links"):
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "source_system",
                existing_type=sa.String(32),
                type_=sa.String(80),
                existing_nullable=False,
            )


def downgrade() -> None:
    for table in ("customers", "integration_links"):
        if table in _tables():
            with op.batch_alter_table(table) as batch:
                batch.alter_column(
                    "source_system",
                    existing_type=sa.String(80),
                    type_=sa.String(32),
                    existing_nullable=False,
                )
    for table in ("agent_profiles", "audit_events", "deletion_jobs", "review_jobs", "customers"):
        if "account_id" not in _columns(table):
            continue
        index_name = f"ix_{table}_account_id"
        if index_name in _indexes(table):
            op.drop_index(index_name, table_name=table)
        fk_name = f"fk_{table}_account_id_user_accounts"
        if fk_name in _foreign_keys(table):
            with op.batch_alter_table(table) as batch:
                batch.drop_constraint(fk_name, type_="foreignkey")
                batch.drop_column("account_id")
        else:
            with op.batch_alter_table(table) as batch:
                batch.drop_column("account_id")
    if "account_invitations" in _tables():
        op.drop_table("account_invitations")
    if "user_accounts" in _tables():
        op.drop_table("user_accounts")
