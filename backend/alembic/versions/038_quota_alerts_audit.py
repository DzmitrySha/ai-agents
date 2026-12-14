"""Quota alerts, their deliveries and key audit journal.

Revision ID: 038_quota_alerts_audit
Revises: 037_stats_attribution
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "038_quota_alerts_audit"
down_revision: str | None = "037_stats_attribution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quota_alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("principal_kind", sa.String(16), nullable=False),
        sa.Column("principal_id", sa.String(64), nullable=False),
        sa.Column(
            "principal_label", sa.String(200), nullable=False, server_default=""
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="runs"),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("limit_value", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "principal_kind",
            "principal_id",
            "day",
            "kind",
            "threshold",
            name="uq_quota_alerts_threshold",
        ),
    )
    op.create_table(
        "quota_alert_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "alert_id",
            sa.String(36),
            sa.ForeignKey("quota_alerts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "channel_id",
            sa.String(36),
            sa.ForeignKey("notification_channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="pending"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "alert_id", "channel_id", name="uq_quota_alert_delivery"
        ),
    )
    op.create_index(
        "ix_quota_alert_deliveries_due",
        "quota_alert_deliveries",
        ["status", "next_attempt_at"],
    )
    op.create_table(
        "key_audit",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("target_kind", sa.String(16), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("actor", sa.String(200), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_key_audit_target_created",
        "key_audit",
        ["target_kind", "target_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_key_audit_target_created", table_name="key_audit")
    op.drop_table("key_audit")
    op.drop_index(
        "ix_quota_alert_deliveries_due", table_name="quota_alert_deliveries"
    )
    op.drop_table("quota_alert_deliveries")
    op.drop_table("quota_alerts")
