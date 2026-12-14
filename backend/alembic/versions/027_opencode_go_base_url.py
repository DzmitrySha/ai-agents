"""Point existing OpenCode Go providers at the gateway root.

Revision ID: 027_opencode_go_base_url
Revises: 026_llm_provider_endpoints
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "027_opencode_go_base_url"
down_revision: str | None = "026_llm_provider_endpoints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE llm_providers
        SET base_url = 'https://opencode.ai/inference/go/v1',
            models_url = 'https://opencode.ai/inference/go/v1/models',
            session_header = COALESCE(session_header, 'x-opencode-session')
        WHERE base_url IN (
            'https://opencode.ai/inference/go/openai/v1',
            'https://opencode.ai/inference/go/openai/v1/',
            'https://opencode.ai/inference/openai/v1'
        )
        """
    )


def downgrade() -> None:
    pass
