"""Last successful editor test on custom_tools.

Revision ID: 033_tool_last_test
Revises: 032_tool_shaping
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "033_tool_last_test"
down_revision: str | None = "032_tool_shaping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("custom_tools", sa.Column("last_test", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("custom_tools", "last_test")
