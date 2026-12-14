"""Repair OpenCode Go auth header after early manual setup.

Revision ID: 028_opencode_go_auth_header
Revises: 027_opencode_go_base_url
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "028_opencode_go_auth_header"
down_revision: str | None = "027_opencode_go_base_url"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE llm_providers
        SET auth_header = 'Authorization',
            auth_prefix = 'Bearer ',
            session_header = COALESCE(session_header, 'x-opencode-session'),
            models_url = COALESCE(models_url, 'https://opencode.ai/inference/go/v1/models')
        WHERE base_url LIKE 'https://opencode.ai/inference/go/v1%'
        """
    )


def downgrade() -> None:
    pass
