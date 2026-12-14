"""Principal attribution columns and statistics indexes.

Revision ID: 037_stats_attribution
Revises: 036_key_limits
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "037_stats_attribution"
down_revision: str | None = "036_key_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("runs", "usage_events"):
        op.add_column(
            table,
            sa.Column(
                "principal_label",
                sa.String(200),
                nullable=False,
                server_default="",
            ),
        )
        op.add_column(
            table, sa.Column("key_fingerprint", sa.String(16), nullable=True)
        )
    op.create_index(
        "ix_runs_principal_created",
        "runs",
        ["principal_kind", "principal_id", "created_at"],
    )
    op.create_index(
        "ix_runs_agent_created", "runs", ["agent_slug", "created_at"]
    )
    op.create_index(
        "ix_usage_principal_ts",
        "usage_events",
        ["principal_kind", "principal_id", "ts"],
    )


def downgrade() -> None:
    op.drop_index("ix_usage_principal_ts", table_name="usage_events")
    op.drop_index("ix_runs_agent_created", table_name="runs")
    op.drop_index("ix_runs_principal_created", table_name="runs")
    for table in ("runs", "usage_events"):
        op.drop_column(table, "key_fingerprint")
        op.drop_column(table, "principal_label")
