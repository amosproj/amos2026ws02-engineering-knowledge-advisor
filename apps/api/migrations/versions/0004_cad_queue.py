"""Adds CAD upload queue state and removes the obsolete processing index.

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


def downgrade() -> None:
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
