"""Add review revisions, integration state and durable deletion jobs.

Revision ID: 0003_reliability
Revises: 0002_ai_access
Create Date: 2026-07-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "0003_reliability"
down_revision: str | None = "0002_ai_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item["name"] for item in inspector.get_columns(table)}


def _unique_names(table: str) -> set[str]:
    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {item.get("name") or "" for item in inspector.get_unique_constraints(table)}


def upgrade() -> None:
    review_columns = _columns("reviews")
    if "schema_version" not in review_columns:
        op.add_column(
            "reviews",
            sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        )
    if "revision" not in review_columns:
        op.add_column(
            "reviews", sa.Column("revision", sa.Integer(), nullable=False, server_default="1")
        )

    sync_columns = _columns("sync_attempts")
    for name, default in (
        ("file_status", "pending"),
        ("memory_status", "pending"),
        ("withdrawal_status", "not_requested"),
    ):
        if name not in sync_columns:
            op.add_column(
                "sync_attempts",
                sa.Column(name, sa.String(32), nullable=False, server_default=default),
            )
    op.execute(
        sa.text(
            "UPDATE sync_attempts SET file_status = status "
            "WHERE file_status = 'pending' AND status <> 'pending'"
        )
    )

    # Older builds allowed more than one Hermes link per local customer. Keep the
    # most recently confirmed link before adding the invariant used by the API.
    op.execute(
        sa.text(
            "DELETE FROM integration_links WHERE id IN ("
            "SELECT id FROM ("
            "SELECT id, ROW_NUMBER() OVER ("
            "PARTITION BY source_system, customer_id "
            "ORDER BY confirmed_at DESC, id DESC) AS row_number "
            "FROM integration_links"
            ") ranked WHERE row_number > 1)"
        )
    )
    if "uq_integration_link_customer" not in _unique_names("integration_links"):
        with op.batch_alter_table("integration_links") as batch:
            batch.create_unique_constraint(
                "uq_integration_link_customer", ["source_system", "customer_id"]
            )

    inspector = inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "deletion_jobs" not in tables:
        op.create_table(
            "deletion_jobs",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("customer_id", sa.String(36), nullable=False),
            sa.Column("requested_by", sa.String(120), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("external_review_ids_json", sa.JSON(), nullable=False),
            sa.Column("withdrawn_review_ids_json", sa.JSON(), nullable=False),
            sa.Column("retries", sa.Integer(), nullable=False),
            sa.Column("error_code", sa.String(80), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_deletion_jobs_customer_id", "deletion_jobs", ["customer_id"])
        op.create_index("ix_deletion_jobs_status", "deletion_jobs", ["status"])
    if "deletion_tombstones" not in tables:
        op.create_table(
            "deletion_tombstones",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("subject_hash", sa.String(64), nullable=False),
            sa.Column("external_review_hashes_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("retain_until", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_deletion_tombstones_subject_hash",
            "deletion_tombstones",
            ["subject_hash"],
            unique=True,
        )
        op.create_index(
            "ix_deletion_tombstones_retain_until", "deletion_tombstones", ["retain_until"]
        )
    if "worker_heartbeats" not in tables:
        op.create_table(
            "worker_heartbeats",
            sa.Column("service_name", sa.String(80), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("details_json", sa.JSON(), nullable=False),
            sa.PrimaryKeyConstraint("service_name"),
        )


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "worker_heartbeats" in tables:
        op.drop_table("worker_heartbeats")
    if "deletion_tombstones" in tables:
        op.drop_index("ix_deletion_tombstones_retain_until", table_name="deletion_tombstones")
        op.drop_index("ix_deletion_tombstones_subject_hash", table_name="deletion_tombstones")
        op.drop_table("deletion_tombstones")
    if "deletion_jobs" in tables:
        op.drop_index("ix_deletion_jobs_status", table_name="deletion_jobs")
        op.drop_index("ix_deletion_jobs_customer_id", table_name="deletion_jobs")
        op.drop_table("deletion_jobs")
    if "uq_integration_link_customer" in _unique_names("integration_links"):
        with op.batch_alter_table("integration_links") as batch:
            batch.drop_constraint("uq_integration_link_customer", type_="unique")
    sync_columns = _columns("sync_attempts")
    with op.batch_alter_table("sync_attempts") as batch:
        for name in ("withdrawal_status", "memory_status", "file_status"):
            if name in sync_columns:
                batch.drop_column(name)
    review_columns = _columns("reviews")
    with op.batch_alter_table("reviews") as batch:
        if "revision" in review_columns:
            batch.drop_column("revision")
        if "schema_version" in review_columns:
            batch.drop_column("schema_version")
