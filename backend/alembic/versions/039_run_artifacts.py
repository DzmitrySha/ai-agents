"""run_artifacts table for oversized payloads (phase 5)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "039_run_artifacts"
down_revision = "038_quota_alerts_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_artifacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("event_seq", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False, server_default="tool_result"),
        sa.Column("bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("run_artifacts")