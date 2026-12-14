"""Per-key limits on service keys and MCP servers.

Revision ID: 036_key_limits
Revises: 035_app_setting_run_limits
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "036_key_limits"
down_revision: str | None = "035_app_setting_run_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("daily_runs", sa.Integer()),
    ("daily_tokens", sa.Integer()),
    ("runs_per_minute", sa.Integer()),
    ("max_concurrent", sa.Integer()),
    ("expires_at", sa.DateTime(timezone=True)),
    ("limits_note", sa.Text()),
)


def upgrade() -> None:
    for column, type_ in _COLUMNS:
        op.add_column("service_keys", sa.Column(column, type_, nullable=True))
        op.add_column("mcp_servers", sa.Column(column, type_, nullable=True))
    # Existing DB keys get a conservative daily quota; MCP keys stay unlimited
    # so already-configured IDE clients keep working.
    op.execute("UPDATE service_keys SET daily_runs = 50")


def downgrade() -> None:
    for column, _ in reversed(_COLUMNS):
        op.drop_column("mcp_servers", column)
        op.drop_column("service_keys", column)
