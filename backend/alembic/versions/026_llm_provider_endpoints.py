"""Optional model-list URL and session header for LLM providers.

Revision ID: 026_llm_provider_endpoints
Revises: 025_tool_skill_versions
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "026_llm_provider_endpoints"
down_revision: str | None = "025_tool_skill_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "llm_providers",
        sa.Column("models_url", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "llm_providers",
        sa.Column("session_header", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("llm_providers", "session_header")
    op.drop_column("llm_providers", "models_url")
