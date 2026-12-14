"""Project-wide run limits (daily quota, queue, sub-runs) in `app_settings`.

Revision ID: 035_app_setting_run_limits
Revises: 034_fix_heat_losses_params
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "035_app_setting_run_limits"
down_revision: str | None = "034_fix_heat_losses_params"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        sa.Column("run_limits", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("app_settings", "run_limits")
