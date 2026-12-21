"""Add apple_sub column on user_accounts for Sign in with Apple."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_apple_sign_in"
down_revision = "0006_service_loop_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns("user_accounts")}
    indexes = {item["name"] for item in inspector.get_indexes("user_accounts")}

    if "apple_sub" not in columns:
        with op.batch_alter_table("user_accounts") as batch_op:
            batch_op.add_column(sa.Column("apple_sub", sa.String(length=128), nullable=True))

    if "ix_user_accounts_apple_sub" not in indexes:
        op.create_index(
            "ix_user_accounts_apple_sub",
            "user_accounts",
            ["apple_sub"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns("user_accounts")}
    indexes = {item["name"] for item in inspector.get_indexes("user_accounts")}

    if "ix_user_accounts_apple_sub" in indexes:
        op.drop_index("ix_user_accounts_apple_sub", table_name="user_accounts")
    if "apple_sub" in columns:
        with op.batch_alter_table("user_accounts") as batch_op:
            batch_op.drop_column("apple_sub")
