"""Where leads come from (ADR 0002).

Every source returns the same lead shape plus ``source`` and ``external_id``,
which together identify a lead. A source that cannot be read raises
SourceUnavailableError: "blocked" must never look like "no leads found".
"""

from __future__ import annotations

import csv
import io
import os
import re
from datetime import date
from typing import Any

from modules.settings_store import competitor_names

IMPORT = "import"
REDDIT = "reddit"

MAX_IMPORT_ROWS = 2000

_ALIASES = {
    "account": "account", "account_name": "account", "company": "account",
    "competitor": "competitor", "competitor_name": "competitor",
    "renewal_date": "renewal_date", "renewal": "renewal_date",
    "notes": "notes", "note": "notes",
    "external_id": "external_id", "opportunity_id": "external_id", "id": "external_id",
}


class SourceUnavailableError(RuntimeError):
    """The source cannot be read: not permitted, not configured, or blocked."""


class ImportFormatError(ValueError):
    """The file as a whole cannot be read as a list of accounts."""


# ── Reddit ────────────────────────────────────────────────────────────────────


def require_reddit() -> None:
    """Raise unless Reddit may be used: a written agreement and credentials are needed."""
    if os.getenv("REDDIT_COMMERCIAL_AGREEMENT", "false").lower() != "true":
        raise SourceUnavailableError(
            "Reddit is switched off. Its terms are reported to require written approval for commercial use. "
            "Import your open opportunities instead, or set REDDIT_COMMERCIAL_AGREEMENT=true "
            "once you have an agreement."
        )
    if not (os.getenv("REDDIT_CLIENT_ID") and os.getenv("REDDIT_CLIENT_SECRET")):
        raise SourceUnavailableError("Reddit is not configured: set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET.")


def reddit_status() -> dict[str, Any]:
    try:
        require_reddit()
    except SourceUnavailableError as exc:
        return {"available": False, "reason": str(exc)}
    return {"available": True, "reason": None}


# ── First-party accounts ──────────────────────────────────────────────────────


def renewal_urgency(renewal_date: str | None, today: date | None = None) -> float:
    """How soon the account can switch. Hand-set steps, like the Reddit score (see ADR 0016)."""
    if not renewal_date:
        return 0.3
    days = (date.fromisoformat(renewal_date) - (today or date.today())).days
    if days < 0:
        return 0.1                      # just renewed, or the date is out of date
    for limit, score in ((30, 0.9), (90, 0.7), (180, 0.5)):
        if days <= limit:
            return score
    return 0.2


def parse_accounts(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read a CSV of open opportunities. Returns (leads, rejected rows with the reason).

    Columns: account, competitor, renewal_date (YYYY-MM-DD), notes, external_id.
    Only the first two are required.
    """
    text = text.lstrip("\ufeff")
    header = text.split("\n", 1)[0]
    delimiter = max((",", ";", "\t"), key=header.count)     # Excel writes ";" in many countries
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        rows = [row for row in reader if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        raise ImportFormatError(f"The file is not a valid CSV: {exc}") from exc
    if not rows:
        raise ImportFormatError("The file is empty.")
    columns = [_ALIASES.get(re.sub(r"\W+", "_", c.strip().lower())) for c in rows[0]]
    missing = [c for c in ("account", "competitor") if c not in columns]
    if missing:
        raise ImportFormatError(f"Missing column: {', '.join(missing)}. Expected account, competitor, "
                                "and optionally renewal_date, notes, external_id.")
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise ImportFormatError(f"Too many rows: import at most {MAX_IMPORT_ROWS} at a time.")

    known = {name.lower(): name for name in competitor_names()}
    leads: dict[str, dict[str, Any]] = {}
    rejected = []
    for line, row in enumerate(rows[1:], start=2):
        cell = {c: v.strip() for c, v in zip(columns, row) if c}
        account = cell.get("account", "")[:200]
        competitor = known.get(cell.get("competitor", "").lower())
        renewal = cell.get("renewal_date") or None
        reason = None
        if not account:
            reason = "no account name"
        elif competitor is None:
            reason = f"'{cell.get('competitor', '')[:60]}' is not a tracked competitor"
        elif renewal:
            try:
                renewal = date.fromisoformat(renewal).isoformat()
            except ValueError:
                reason = f"renewal date '{renewal[:20]}' is not YYYY-MM-DD"
        if reason:
            rejected.append({"row": line, "account": account, "reason": reason})
            continue
        external_id = cell.get("external_id", "")[:200] or f"{account.lower()}|{competitor.lower()}"
        leads[external_id] = {
            "source": IMPORT,
            "external_id": external_id,
            "username": account,
            "competitor_name": competitor,
            "renewal_date": renewal,
            "note": cell.get("notes", "")[:2000] or None,
            "is_synthetic": False,
        }
    return list(leads.values()), rejected
