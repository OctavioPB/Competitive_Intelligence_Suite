"""Product-page changes, and battlecards they may have made wrong (ADR 0011).

Each check stores a page version only when its text changed. Claude then reads
only the difference: what kind of change it is, and which claims on the current
battlecard it seems to undo. Its excerpts must be in the new text, or they are
dropped. A change is a suggestion to review the card; nothing edits the card.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from contextlib import closing
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from database.db import execute, get_conn, query_rows
from modules.quotes import find_excerpt
from utils.llm import LLMConfigError, call_structured, provenance
from utils.untrusted import outside

logger = logging.getLogger(__name__)

ALERT_DAYS = 14
TRIAL_DAYS = 14             # a page raises no alerts until it has been watched this long
_MAX_PROMPT_BLOCKS = 40     # per side of the difference

KIND_LABELS = {
    "feature": "New feature",
    "removal": "Removed",
    "limit": "Limit or packaging change",
    "positioning": "Positioning",
    "incident": "Incident",
}

_SYSTEM_PROMPT = """\
You compare two versions of a competitor's web page for a sales team. You get the text blocks that \
were added and removed, and numbered claims from our current battlecard about this competitor.

Rules:
- Report each meaningful change to the product once. Rewording, dates, customer logos, event \
announcements and layout are not meaningful: use an empty list when nothing else changed
- excerpt is copied character for character from one block. Never paraphrase or combine blocks
- For a removal, quote the removed block. For every other kind, quote an added block
- undoes lists a claim only when the change, as announced, directly makes that claim false or \
clearly weaker. When unsure, leave it out
"""

_USER_PROMPT_TEMPLATE = """\
Competitor: {competitor}

ADDED BLOCKS:
{added}

REMOVED BLOCKS:
{removed}

CLAIMS ON OUR BATTLECARD:
{claims}

Report the meaningful changes now.
"""


class _Change(BaseModel):
    kind: Literal["feature", "removal", "limit", "positioning", "incident"]
    summary: str = Field(description="One plain sentence: what changed")
    excerpt: str = Field(description="Exact excerpt of one block that shows it")
    aspect: Literal["pricing", "features", "support", "ux", "reliability", "integrations", "other"]
    undoes: list[int] = Field(description="Numbers of the claims this change undoes; usually empty")


class PageChanges(BaseModel):
    changes: list[_Change]


# ── Storage ───────────────────────────────────────────────────────────────────


def _hash(blocks: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(set(blocks))).encode("utf-8")).hexdigest()


def record_page_check(
    competitor: str, url: str, blocks: list[str], checked_on: date | None = None, *, is_synthetic: bool = False,
) -> dict[str, Any]:
    """Store one check. Returns {"status": "first" | "unchanged" | "changed", "id", "added", "removed"}."""
    day = (checked_on or date.today()).isoformat()
    digest = _hash(blocks)
    with closing(get_conn()) as conn, conn:
        latest = conn.execute(
            "SELECT id, content_hash, blocks FROM page_snapshots WHERE competitor_name = ? AND url = ? "
            "ORDER BY first_seen DESC, id DESC LIMIT 1", (competitor, url),
        ).fetchone()
        if latest is not None and latest["content_hash"] == digest:
            conn.execute("UPDATE page_snapshots SET last_seen = ? WHERE id = ?", (day, latest["id"]))
            return {"status": "unchanged", "id": latest["id"], "added": [], "removed": []}
        added = removed = None
        if latest is not None:
            before = json.loads(latest["blocks"])
            old, new = set(before), set(blocks)
            added = [b for b in blocks if b not in old]
            removed = [b for b in before if b not in new]
        cur = conn.execute(
            "INSERT INTO page_snapshots (competitor_name, url, first_seen, last_seen, content_hash, blocks, "
            "added, removed, is_synthetic) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (competitor, url, day, day, digest, json.dumps(blocks, ensure_ascii=False),
             None if added is None else json.dumps(added, ensure_ascii=False),
             None if removed is None else json.dumps(removed, ensure_ascii=False), int(is_synthetic)),
        )
        return {
            "status": "first" if latest is None else "changed", "id": cur.lastrowid,
            "added": added or [], "removed": removed or [],
        }


# ── Classification ────────────────────────────────────────────────────────────


def _claims(competitor: str) -> list[dict[str, str]]:
    """What the current battlecard says that a release could make wrong."""
    from modules.battlecard_generator import load_cached_battlecard

    card = load_cached_battlecard(competitor) or {}
    gaps = [{"kind": "gap", "text": str(g.get("gap") or "")} for g in card.get("feature_gaps", [])]
    counters = [{"kind": "counter", "text": str(o.get("counter") or "")} for o in card.get("objections", [])]
    return [c for c in gaps + counters if c["text"]]


def _call_claude(system: str, user: str) -> list[dict[str, Any]]:
    return call_structured(system, user, PageChanges, max_tokens=3000, label="Page changes").model_dump()["changes"]


def _lines(blocks: list[str]) -> str:
    return "\n".join(f"  - {outside(b, 'page')}" for b in blocks[:_MAX_PROMPT_BLOCKS]) or "  (none)"


def classify_snapshot(snapshot_id: int) -> list[dict[str, Any]]:
    """Ask Claude what one stored difference means, keep what the text supports, and store it."""
    row = query_rows("SELECT * FROM page_snapshots WHERE id = ?", (snapshot_id,))[0]
    added, removed = json.loads(row["added"] or "[]"), json.loads(row["removed"] or "[]")
    claims = _claims(row["competitor_name"])
    prompt = _USER_PROMPT_TEMPLATE.format(
        competitor=row["competitor_name"], added=_lines(added), removed=_lines(removed),
        claims="\n".join(f"  {i}. ({c['kind']}) {c['text']}" for i, c in enumerate(claims, 1)) or "  (none)",
    )
    kept = []
    for change in _call_claude(_SYSTEM_PROMPT, prompt):
        blocks = removed if change["kind"] == "removal" else added
        excerpt = next((e for b in blocks if (e := find_excerpt(change["excerpt"], b))), None)
        if excerpt is None:
            logger.warning("[%s] Dropped a page change whose excerpt is not on the page.", row["competitor_name"])
            continue
        kept.append({
            "kind": change["kind"], "aspect": change["aspect"], "summary": change["summary"], "excerpt": excerpt,
            "undoes": [claims[n - 1] for n in dict.fromkeys(change["undoes"]) if 1 <= n <= len(claims)],
        })
    save_changes(snapshot_id, kept, provenance(_SYSTEM_PROMPT, _USER_PROMPT_TEMPLATE))
    return kept


def save_changes(snapshot_id: int, changes: list[dict[str, Any]], generated_by: dict[str, str] | None) -> None:
    execute(
        "UPDATE page_snapshots SET changes = ?, generated_by = ? WHERE id = ?",
        (json.dumps(changes, ensure_ascii=False), json.dumps(generated_by) if generated_by else None, snapshot_id),
    )


def classify_pending(competitor: str) -> int:
    """Classify recent differences not read yet. Without an API key they stay unclassified."""
    rows = query_rows(
        "SELECT id FROM page_snapshots WHERE competitor_name = ? AND changes IS NULL AND is_synthetic = 0 "
        "AND (added IS NOT NULL OR removed IS NOT NULL) "
        "AND first_seen >= date((SELECT MAX(last_seen) FROM page_snapshots WHERE competitor_name = ?), ?) "
        "ORDER BY id", (competitor, competitor, f"-{ALERT_DAYS} days"),
    )
    done = 0
    for row in rows:
        try:
            classify_snapshot(row["id"])
            done += 1
        except LLMConfigError:
            logger.info("[%s] No API key: page changes are stored unclassified.", competitor)
            break
        except Exception as exc:  # noqa: BLE001 — tried again at the next check
            logger.warning("[%s] Could not classify a page change: %s", competitor, exc)
    return done


# ── Reading ───────────────────────────────────────────────────────────────────


def _short_url(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


def get_product_overview(competitor: str) -> dict[str, Any]:
    """Watched pages and their recent differences, newest first."""
    rows = query_rows(
        "SELECT id, url, first_seen, last_seen, added, removed, changes, is_synthetic, "
        "MIN(first_seen) OVER (PARTITION BY url) AS since, MAX(last_seen) OVER (PARTITION BY url) AS checked "
        "FROM page_snapshots WHERE competitor_name = ? ORDER BY first_seen DESC, id DESC", (competitor,),
    )
    pages: dict[str, dict[str, Any]] = {}
    for r in rows:
        page = pages.setdefault(r["url"], {
            "url": r["url"], "monitored_since": r["since"], "last_checked": r["checked"],
            "in_trial": (date.fromisoformat(r["checked"]) - date.fromisoformat(r["since"])).days < TRIAL_DAYS,
            "is_synthetic": bool(r["is_synthetic"]), "versions": [],
        })
        if r["added"] is None and r["removed"] is None:
            continue                                    # the first version has nothing to compare with
        if len(page["versions"]) < 5:
            page["versions"].append({
                "date": r["first_seen"],
                "added": json.loads(r["added"] or "[]")[:10], "removed": json.loads(r["removed"] or "[]")[:10],
                "changes": None if r["changes"] is None else json.loads(r["changes"]),
            })
    return {"competitor": competitor, "pages": list(pages.values()), "kind_labels": KIND_LABELS}


def recent_changes(competitor: str) -> list[dict[str, Any]]:
    """Meaningful changes of the last 14 days, on pages past their trial.

    Counted back from the latest check, so stored sample data works too.
    """
    rows = query_rows(
        """
        SELECT s.id, s.url, s.first_seen, s.changes FROM page_snapshots s
        WHERE s.competitor_name = :c AND s.changes IS NOT NULL
          AND s.first_seen >= date((SELECT MAX(last_seen) FROM page_snapshots WHERE competitor_name = :c), :window)
          AND s.first_seen >= date((SELECT MIN(first_seen) FROM page_snapshots
                                    WHERE competitor_name = :c AND url = s.url), :trial)
        ORDER BY s.first_seen DESC, s.id DESC
        """,
        {"c": competitor, "window": f"-{ALERT_DAYS} days", "trial": f"+{TRIAL_DAYS} days"},
    )
    return [
        {**change, "url": r["url"], "date": r["first_seen"], "snapshot_id": r["id"]}
        for r in rows for change in json.loads(r["changes"])
    ]


def product_change_items(competitor: str) -> list[tuple[str, str]]:
    """(dedupe key, evidence) per changed page version."""
    by_version: dict[int, list[dict[str, Any]]] = {}
    for change in recent_changes(competitor):
        by_version.setdefault(change["snapshot_id"], []).append(change)
    items = []
    for changes in by_version.values():
        first = changes[0]
        shown = "; ".join(f"{KIND_LABELS[c['kind']]}: “{c['excerpt'][:160]}”" for c in changes[:3])
        more = f"; +{len(changes) - 3} more" if len(changes) > 3 else ""
        items.append((
            f"{first['url']}|{first['date']}",
            f"Page changed on {first['date']} ({_short_url(first['url'])}): {shown}{more}",
        ))
    return items


def stale_claim_items(competitor: str) -> list[tuple[str, str]]:
    """(dedupe key, evidence) per claim still on the card that a change seems to undo."""
    current = {c["text"] for c in _claims(competitor)}
    items: dict[str, str] = {}
    for change in recent_changes(competitor):
        for claim in change["undoes"]:
            if claim["text"] not in current:
                continue                                # the card was already updated
            key = hashlib.sha256(f"{change['url']}|{claim['text']}".encode("utf-8")).hexdigest()[:16]
            items.setdefault(key, (
                f"Our card says: “{claim['text'][:200]}”. Their page says since {change['date']}: "
                f"“{change['excerpt'][:200]}” ({_short_url(change['url'])}). Check whether the card is still right."
            ))
    return list(items.items())
