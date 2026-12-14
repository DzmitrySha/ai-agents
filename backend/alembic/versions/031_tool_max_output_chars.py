"""Per-tool result budget on custom_tools.

Revision ID: 031_tool_max_output_chars
Revises: 030_tool_output_max_chars
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "031_tool_max_output_chars"
down_revision: str | None = "030_tool_output_max_chars"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "custom_tools",
        sa.Column("max_output_chars", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("custom_tools", "max_output_chars")
