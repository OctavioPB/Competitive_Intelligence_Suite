"""Which battlecard version was opened, for measuring whether cards help (ADR 0013).

Off unless BATTLECARD_USAGE_LOG=true, because it records what employees do.
The app only ever shows totals per competitor and version, never per person.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from database.db import execute, query_rows

ACTIONS = ("view", "export", "deal")


def enabled() -> bool:
    return os.getenv("BATTLECARD_USAGE_LOG", "false").lower() == "true"


def log_use(competitor: str, card_version: str | None, user: str | None, action: str, deal_id: int | None = None) -> bool:
    """Record one use. Returns False, and stores nothing, while logging is off."""
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {ACTIONS}")
    if not enabled():
        return False
    execute(
        "INSERT INTO battlecard_usage (competitor_name, card_version, user_email, action, deal_id, used_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (competitor, card_version, user, action, deal_id, datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    return True


def usage_summary() -> dict[str, Any]:
    """Totals per competitor and card version, newest first."""
    rows = query_rows(
        """
        SELECT competitor_name AS competitor, card_version,
               SUM(action = 'view') AS views, SUM(action = 'export') AS exports,
               COUNT(DISTINCT deal_id) AS deals, MAX(used_at) AS last_used
        FROM battlecard_usage GROUP BY competitor_name, card_version ORDER BY last_used DESC
        """
    ) if enabled() else []
    return {"enabled": enabled(), "versions": rows}
