"""Prospect pipeline: leads kept across scans and imports, each with a stage.

A lead is identified by its source and the source's own id (ADR 0002). Seeing it
again refreshes its data, but the stage and note a rep set are never
overwritten. Stages: new → contacted → replied → opportunity, plus ``dismissed``
for leads that are not a fit. Every stage change is kept (ADR 0016).
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Any

from database.db import get_conn, query_rows
from modules.lead_sources import IMPORT, REDDIT, renewal_urgency

STAGES = ("new", "contacted", "replied", "opportunity", "dismissed")
STAGE_LABELS = {
    "new": "New",
    "contacted": "Contacted",
    "replied": "Replied",
    "opportunity": "Opportunity",
    "dismissed": "Not a fit",
}

REMOVED = "[removed]"

_COLUMNS = (
    "id, source, external_id, post_url, username, competitor_name, created_at, renewal_date, urgency_score, "
    "complaint_summary, company_signals, suggested_angle, status, note, first_seen, last_seen, "
    "status_changed_at, is_synthetic"
)


class UnknownLeadError(LookupError):
    """No stored lead with that id."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _lead(record: dict[str, Any]) -> dict[str, Any]:
    try:
        signals = json.loads(record["company_signals"] or "[]")
    except (TypeError, json.JSONDecodeError):
        signals = []
    # A renewal comes closer every day, so this score is worked out when read.
    urgency = (
        renewal_urgency(record["renewal_date"]) if record["source"] == IMPORT
        else float(record["urgency_score"] or 0.0)
    )
    return {
        "id": record["id"],
        "source": record["source"],
        "username": record["username"],
        "post_url": record["post_url"] or "",
        "created_at": record["created_at"] or "",
        "renewal_date": record["renewal_date"],
        "competitor_name": record["competitor_name"] or "",
        "urgency_score": urgency,
        "complaint_summary": record["complaint_summary"] or "",
        "company_signals": signals if isinstance(signals, list) else [],
        "suggested_angle": record["suggested_angle"] or "",
        "is_synthetic": bool(record["is_synthetic"]),
        "status": record["status"],
        "note": record["note"],
        "first_seen": record["first_seen"],
        "last_seen": record["last_seen"],
        "status_changed_at": record["status_changed_at"],
    }


def _log_stage(conn: sqlite3.Connection, lead_id: int, stage: str, at: str, user: str | None) -> None:
    conn.execute(
        "INSERT INTO lead_stage_history (lead_id, stage, changed_at, changed_by) VALUES (?, ?, ?, ?)",
        (lead_id, stage, at, user),
    )


def upsert_leads(
    leads: list[dict[str, Any]], seen_on: date | None = None, user: str | None = None,
) -> list[dict[str, Any]]:
    """Store leads from one source; return them (same order) with their pipeline stage."""
    day = (seen_on or date.today()).isoformat()
    out: list[dict[str, Any]] = []
    with closing(get_conn()) as conn, conn:
        for lead in leads:
            key = (lead.get("source") or REDDIT, lead.get("external_id") or lead["post_url"])
            values = (
                lead.get("post_url") or None, lead["username"], lead.get("competitor_name"), lead.get("created_at"),
                lead.get("renewal_date"), float(lead.get("urgency_score") or 0.0), lead.get("complaint_summary"),
                json.dumps(lead.get("company_signals") or []), lead.get("suggested_angle"),
            )
            cur = conn.execute(
                """
                UPDATE prospect_leads
                SET post_url = ?, username = ?, competitor_name = ?, created_at = ?, renewal_date = ?,
                    urgency_score = ?, complaint_summary = ?, company_signals = ?, suggested_angle = ?, last_seen = ?
                WHERE source = ? AND external_id = ?
                """,
                (*values, day, *key),
            )
            if cur.rowcount == 0:
                cur = conn.execute(
                    """
                    INSERT INTO prospect_leads (
                        post_url, username, competitor_name, created_at, renewal_date, urgency_score,
                        complaint_summary, company_signals, suggested_angle, last_seen, source, external_id,
                        note, first_seen, is_synthetic
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*values, day, *key, lead.get("note"), day, int(bool(lead.get("is_synthetic")))),
                )
                _log_stage(conn, cur.lastrowid, "new", _now(), user)
            record = conn.execute(
                f"SELECT {_COLUMNS} FROM prospect_leads WHERE source = ? AND external_id = ?", key,
            ).fetchone()
            out.append(_lead(dict(record)))
    return out


def set_stage(lead_id: int, status: str, note: str | None = None, user: str | None = None) -> dict[str, Any]:
    """Move a lead to another stage (and optionally replace its note)."""
    if status not in STAGES:
        raise ValueError(f"status must be one of {STAGES}")
    now = _now()
    with closing(get_conn()) as conn, conn:
        before = conn.execute("SELECT status FROM prospect_leads WHERE id = ?", (lead_id,)).fetchone()
        if before is None:
            raise UnknownLeadError(lead_id)
        if before["status"] != status:
            conn.execute(
                "UPDATE prospect_leads SET status = ?, status_changed_at = ? WHERE id = ?", (status, now, lead_id),
            )
            _log_stage(conn, lead_id, status, now, user)
        if note is not None:
            conn.execute("UPDATE prospect_leads SET note = ? WHERE id = ?", (note.strip() or None, lead_id))
        record = conn.execute(f"SELECT {_COLUMNS} FROM prospect_leads WHERE id = ?", (lead_id,)).fetchone()
    return _lead(dict(record))


def get_pipeline(include_dismissed: bool = False) -> dict[str, Any]:
    """All stored leads by stage (most urgent first) with a count per stage."""
    leads = [_lead(r) for r in query_rows(f"SELECT {_COLUMNS} FROM prospect_leads ORDER BY last_seen DESC, id")]
    leads.sort(key=lambda lead: -lead["urgency_score"])
    counts = {s: 0 for s in STAGES}
    for lead in leads:
        counts[lead["status"]] = counts.get(lead["status"], 0) + 1
    if not include_dismissed:
        leads = [lead for lead in leads if lead["status"] != "dismissed"]
    return {
        "stages": [{"id": s, "label": STAGE_LABELS[s], "count": counts[s]} for s in STAGES],
        "leads": leads,
    }


def remove_expired_post_text(today: date | None = None) -> int:
    """Forget what Reddit users wrote, and who they are, once the retention period ends.

    The link, competitor, stage and note stay. Counts from the last time a scan
    found the post. Returns how many leads were cleared.
    """
    days = int(os.getenv("REDDIT_RETENTION_DAYS") or 30)
    cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
    with closing(get_conn()) as conn, conn:
        return conn.execute(
            """
            UPDATE prospect_leads SET username = ?, complaint_summary = NULL, company_signals = '[]'
            WHERE source = ? AND is_synthetic = 0 AND last_seen < ? AND username != ?
            """,
            (REMOVED, REDDIT, cutoff, REMOVED),
        ).rowcount
