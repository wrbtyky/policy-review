"""Add v1.0.0 service-loop tables: policy_deadlines and clause_references."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_service_loop_v1"
down_revision = "0005_indexes_rate_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "policy_deadlines" not in tables:
        op.create_table(
            "policy_deadlines",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "account_id",
                sa.String(length=36),
                sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "customer_id",
                sa.String(length=36),
                sa.ForeignKey("customers.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "review_id",
                sa.String(length=36),
                sa.ForeignKey("reviews.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("source_key", sa.String(length=160), nullable=True),
            sa.Column("policy_number", sa.String(length=80), nullable=True),
            sa.Column("deadline_type", sa.String(length=32), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("evidence_note", sa.Text(), nullable=True),
            sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_policy_deadlines_account_id", "policy_deadlines", ["account_id"], unique=False
        )
        op.create_index(
            "ix_policy_deadlines_customer_id", "policy_deadlines", ["customer_id"], unique=False
        )
        op.create_index(
            "ix_policy_deadlines_review_id", "policy_deadlines", ["review_id"], unique=False
        )
        op.create_index("ix_policy_deadlines_status", "policy_deadlines", ["status"], unique=False)
        op.create_index(
            "ix_policy_deadlines_account_due",
            "policy_deadlines",
            ["account_id", "due_date"],
            unique=False,
        )

    if "clause_references" not in tables:
        op.create_table(
            "clause_references",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "account_id",
                sa.String(length=36),
                sa.ForeignKey("user_accounts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("clause_code", sa.String(length=80), nullable=False),
            sa.Column("product_name", sa.String(length=200), nullable=False),
            sa.Column("insurer", sa.String(length=120), nullable=True),
            sa.Column("version_year", sa.String(length=20), nullable=True),
            sa.Column("benefit_scope", sa.Text(), nullable=True),
            sa.Column("ward_standard", sa.Text(), nullable=True),
            sa.Column("exclusions", sa.Text(), nullable=True),
            sa.Column("source_doc_note", sa.String(length=500), nullable=True),
            sa.Column("verified", sa.Boolean(), nullable=False),
            sa.Column("verified_by", sa.String(length=120), nullable=True),
            sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("account_id", "clause_code"),
        )
        op.create_index(
            "ix_clause_references_account_id", "clause_references", ["account_id"], unique=False
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "clause_references" in tables:
        op.drop_table("clause_references")
    if "policy_deadlines" in tables:
        op.drop_table("policy_deadlines")
