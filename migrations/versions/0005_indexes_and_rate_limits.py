"""Add performance indexes and DB-backed login rate limit table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_indexes_rate_limits"
down_revision = "0004_multi_account"
branch_labels = None
depends_on = None


def _has_index(inspector: sa.Inspector, table: str, name: str) -> bool:
    return any(idx.get("name") == name for idx in inspector.get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "reviews" in tables and not _has_index(inspector, "reviews", "ix_reviews_customer_id"):
        op.create_index("ix_reviews_customer_id", "reviews", ["customer_id"], unique=False)
    if "integration_links" in tables and not _has_index(
        inspector, "integration_links", "ix_integration_links_customer_id"
    ):
        op.create_index(
            "ix_integration_links_customer_id", "integration_links", ["customer_id"], unique=False
        )
    if "ai_sessions" in tables and not _has_index(
        inspector, "ai_sessions", "ix_ai_sessions_review_id"
    ):
        op.create_index("ix_ai_sessions_review_id", "ai_sessions", ["review_id"], unique=False)
    if "sync_attempts" in tables and not _has_index(
        inspector, "sync_attempts", "ix_sync_attempts_review_id"
    ):
        op.create_index("ix_sync_attempts_review_id", "sync_attempts", ["review_id"], unique=False)
    if "deletion_jobs" in tables and not _has_index(
        inspector, "deletion_jobs", "ix_deletion_jobs_account_status"
    ):
        op.create_index(
            "ix_deletion_jobs_account_status",
            "deletion_jobs",
            ["account_id", "status"],
            unique=False,
        )
    if "login_rate_limits" not in tables:
        op.create_table(
            "login_rate_limits",
            sa.Column("bucket_key", sa.String(length=160), primary_key=True),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "login_rate_limits" in tables:
        op.drop_table("login_rate_limits")
    if "deletion_jobs" in tables and _has_index(
        inspector, "deletion_jobs", "ix_deletion_jobs_account_status"
    ):
        op.drop_index("ix_deletion_jobs_account_status", table_name="deletion_jobs")
    if "sync_attempts" in tables and _has_index(
        inspector, "sync_attempts", "ix_sync_attempts_review_id"
    ):
        op.drop_index("ix_sync_attempts_review_id", table_name="sync_attempts")
    if "ai_sessions" in tables and _has_index(inspector, "ai_sessions", "ix_ai_sessions_review_id"):
        op.drop_index("ix_ai_sessions_review_id", table_name="ai_sessions")
    if "integration_links" in tables and _has_index(
        inspector, "integration_links", "ix_integration_links_customer_id"
    ):
        op.drop_index("ix_integration_links_customer_id", table_name="integration_links")
    if "reviews" in tables and _has_index(inspector, "reviews", "ix_reviews_customer_id"):
        op.drop_index("ix_reviews_customer_id", table_name="reviews")
