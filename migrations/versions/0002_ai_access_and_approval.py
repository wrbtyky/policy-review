"""Add AI access grants and approval audit fields.

Revision ID: 0002_ai_access
Revises: 0001_initial
Create Date: 2026-07-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "0002_ai_access"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item["name"] for item in inspector.get_columns(table)}


def upgrade() -> None:
    existing = _columns("ai_sessions")
    if "approved_by" not in existing:
        op.add_column("ai_sessions", sa.Column("approved_by", sa.String(120), nullable=True))
    if "approved_at" not in existing:
        op.add_column(
            "ai_sessions", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True)
        )
    if "updated_at" not in existing:
        op.add_column(
            "ai_sessions",
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )

    if "ai_access_grants" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "ai_access_grants",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("license_id", sa.String(64), nullable=False),
            sa.Column("key_fingerprint", sa.String(64), nullable=False),
            sa.Column("username", sa.String(120), nullable=False),
            sa.Column("entitlements_json", sa.JSON(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("license_id"),
            sa.UniqueConstraint("key_fingerprint"),
        )
        op.create_index("ix_ai_access_grants_username", "ai_access_grants", ["username"])


def downgrade() -> None:
    if "ai_access_grants" in inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_ai_access_grants_username", table_name="ai_access_grants")
        op.drop_table("ai_access_grants")
    existing = _columns("ai_sessions")
    with op.batch_alter_table("ai_sessions") as batch:
        if "updated_at" in existing:
            batch.drop_column("updated_at")
        if "approved_at" in existing:
            batch.drop_column("approved_at")
        if "approved_by" in existing:
            batch.drop_column("approved_by")
