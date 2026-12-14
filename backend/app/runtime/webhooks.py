"""Platform webhooks (phase 5 stub): log-only when RUN_WEBHOOKS_ENABLED."""

from __future__ import annotations

from typing import Any

from app.logging_setup import logger
from app.settings import get_settings


def emit_run_terminal(
    *,
    run_id: str,
    agent_slug: str,
    status: str,
    payload: dict[str, Any] | None = None,
) -> None:
    settings = get_settings()
    if not settings.run_webhooks_enabled:
        return
    logger.info(
        "run_webhook run_id={} agent={} status={} payload={}",
        run_id,
        agent_slug,
        status,
        payload or {},
    )