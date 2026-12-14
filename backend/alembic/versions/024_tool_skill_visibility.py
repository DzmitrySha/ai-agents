"""Owner/visibility/status for custom tools and skills.

Revision ID: 024_tool_skill_visibility
Revises: 023_custom_packs
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "024_tool_skill_visibility"
down_revision: str | None = "023_custom_packs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Инструменты: private/draft для новых, существующие остаются общими и опубликованными.
    op.add_column(
        "custom_tools",
        sa.Column("visibility", sa.String(length=16), nullable=False, server_default="private"),
    )
    op.add_column(
        "custom_tools",
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
    )
    op.create_index(
        "ix_custom_tools_visibility_status", "custom_tools", ["visibility", "status"]
    )
    op.execute("UPDATE custom_tools SET visibility = 'shared', status = 'published'")

    # Навыки: владелец из created_by; существующие опубликованы для совместимости.
    op.add_column(
        "skills",
        sa.Column("owner_kind", sa.String(length=16), nullable=False, server_default="user"),
    )
    op.add_column(
        "skills",
        sa.Column("owner_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "skills",
        sa.Column("visibility", sa.String(length=16), nullable=False, server_default="private"),
    )
    op.add_column(
        "skills",
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
    )
    op.create_index("ix_skills_visibility_status", "skills", ["visibility", "status"])
    op.create_index("ix_skills_owner_id", "skills", ["owner_id"])
    op.execute(
        "UPDATE skills SET owner_kind = 'user', owner_id = created_by, "
        "visibility = 'shared', status = 'published'"
    )


def downgrade() -> None:
    op.drop_index("ix_skills_owner_id", table_name="skills")
    op.drop_index("ix_skills_visibility_status", table_name="skills")
    op.drop_column("skills", "status")
    op.drop_column("skills", "visibility")
    op.drop_column("skills", "owner_id")
    op.drop_column("skills", "owner_kind")

    op.drop_index("ix_custom_tools_visibility_status", table_name="custom_tools")
    op.drop_column("custom_tools", "status")
    op.drop_column("custom_tools", "visibility")
