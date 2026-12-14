"""Tool response shaping and embeddings providers.

Revision ID: 032_tool_shaping
Revises: 031_tool_max_output_chars
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "032_tool_shaping"
down_revision: str | None = "031_tool_max_output_chars"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("custom_tools", sa.Column("transform", sa.JSON(), nullable=True))
    op.add_column(
        "app_settings",
        sa.Column("active_embedding_provider_id", sa.String(length=36), nullable=True),
    )
    op.create_table(
        "embedding_providers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False, unique=True),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("api_key", sa.String(length=500), nullable=True),
        sa.Column("auth_type", sa.String(length=16), nullable=False, server_default="bearer"),
        sa.Column(
            "auth_header",
            sa.String(length=64),
            nullable=False,
            server_default="Authorization",
        ),
        sa.Column("auth_prefix", sa.String(length=32), nullable=False, server_default="Bearer "),
        sa.Column("created_by", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("embedding_providers")
    op.drop_column("app_settings", "active_embedding_provider_id")
    op.drop_column("custom_tools", "transform")
