"""Superadmin-managed tool output budget on app_settings.

Revision ID: 030_tool_output_max_chars
Revises: 029_egress_allowed_hosts
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "030_tool_output_max_chars"
down_revision: str | None = "029_egress_allowed_hosts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        sa.Column("tool_output_max_chars", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("app_settings", "tool_output_max_chars")
