"""Adds CAD upload queue state, removes the obsolete processing index, adds the index queue and worker ownership.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "uploads", sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint("ck_uploads_status", "uploads", type_="check")
    op.create_check_constraint(
        "ck_uploads_status",
        "uploads",
        "status IN ('uploading', 'queued', 'processing', 'ready', 'failed')",
    )
    op.execute(
        "UPDATE uploads SET status = 'queued', queued_at = updated_at "
        "WHERE status = 'processing'"
    )
    op.create_check_constraint(
        "ck_uploads_queue_time",
        "uploads",
        "status NOT IN ('queued', 'processing') OR queued_at IS NOT NULL",
    )
    op.create_index(
        "ix_uploads_queued",
        "uploads",
        ["queued_at", "file_id"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_index("ix_uploads_processing", table_name="uploads")
    op.create_table(
        "ograg_index_queue",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("record_id", sa.String(), nullable=False),
        sa.Column(
            "enqueued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("parked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_ograg_index_queue_record_id"),
        "ograg_index_queue",
        ["record_id"],
        unique=False,
    )
    op.add_column("uploads", sa.Column("worker_pid", sa.Integer(), nullable=True))
    op.add_column(
        "uploads",
        sa.Column("worker_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "worker_leads",
        sa.Column("task", sa.String(), nullable=False),
        sa.Column("worker_pid", sa.Integer(), nullable=False),
        sa.Column("worker_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("task"),
    )


def downgrade() -> None:
    op.drop_table("worker_leads")
    op.drop_column("uploads", "worker_started_at")
    op.drop_column("uploads", "worker_pid")
    op.drop_index(
        op.f("ix_ograg_index_queue_record_id"), table_name="ograg_index_queue"
    )
    op.drop_table("ograg_index_queue")
    op.drop_index(
        "ix_uploads_queued",
        table_name="uploads",
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_constraint("ck_uploads_queue_time", "uploads", type_="check")
    op.execute("UPDATE uploads SET status = 'processing' WHERE status = 'queued'")
    op.drop_constraint("ck_uploads_status", "uploads", type_="check")
    op.create_check_constraint(
        "ck_uploads_status",
        "uploads",
        "status IN ('uploading', 'processing', 'ready', 'failed')",
    )
    op.drop_column("uploads", "queued_at")
    op.create_index(
        "ix_uploads_processing",
        "uploads",
        ["updated_at"],
        unique=False,
        postgresql_where=sa.text("status = 'processing'"),
    )
