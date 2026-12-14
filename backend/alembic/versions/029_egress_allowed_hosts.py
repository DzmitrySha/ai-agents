"""Superadmin-managed SSRF egress allowlist on app_settings.

Revision ID: 029_egress_allowed_hosts
Revises: 028_opencode_go_auth_header
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "029_egress_allowed_hosts"
down_revision: str | None = "028_opencode_go_auth_header"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        sa.Column("egress_allowed_hosts", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("app_settings", "egress_allowed_hosts")
