"""M08 — Intelligence Digest: Claude-synthesised weekly executive brief."""

import json
import logging
import os
from datetime import datetime, timezone

from database.db import execute, query_df
from modules.evidence_stats import DECLINING, INSUFFICIENT, RISING
from modules.review_population import COMPLAINT, IN_CURRENT, NAMED_TOPIC, compare_periods, window_params
from utils.llm import (
    REPAIR_SYSTEM_PROMPT,
    call_claude,
    drop_unsupported_statistics,
    parse_json_object,
)

logger = logging.getLogger(__name__)

_WINDOW_DAYS = 30

# ── SQL ───────────────────────────────────────────────────────────────────────

# The window anchors on the competitor's latest review rather than today's date, so
# the digest stays meaningful on fixture/demo data (see README, decision #2).
_TOP_PAIN_SQL = f"""
    SELECT topic_label, COUNT(*) AS cnt
    FROM processed_reviews
    WHERE competitor_name = :competitor AND {NAMED_TOPIC} AND {COMPLAINT} AND {IN_CURRENT}
    GROUP BY topic_label
    ORDER BY cnt DESC, topic_label
    LIMIT 1
"""

# sentiment_trend() speaks of any series; the digest speaks of customers' mood.
_SIGNALS = {RISING: "improving", DECLINING: "declining"}

_LATEST_DIGEST_SQL = "SELECT report_json FROM digests ORDER BY id DESC LIMIT 1"
_DIGEST_HISTORY_SQL = "SELECT id, generated_at FROM digests ORDER BY id DESC LIMIT 20"
_INSERT_DIGEST_SQL  = "INSERT INTO digests (generated_at, report_json, is_synthetic) VALUES (?, ?, ?)"

# ── Prompts ───────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are a B2B revenue intelligence analyst writing a Monday morning brief for a \
VP of Sales. You receive a structured snapshot of competitive data across multiple \
competitors and must synthesise it into an executive digest.

Return ONLY valid JSON. No markdown fences. No preamble. Schema:

{
  "overall_theme": "<1 sentence — the single most important competitive story this week>",
  "per_competitor": [
    {
      "name": "<competitor name>",
      "summary": "<2 sentence narrative of this competitor's competitive status>",
      "action_bullets": [
        "<concrete action the sales team should take — start with a verb>",
        "<second action>",
        "<third action>"
      ]
    }
  ],
  "top_alert": "<1-sentence description of the most urgent alert this week, or null>",
  "top_lead": "<1-sentence description of the highest-urgency prospect lead, or null>"
}

Rules:
- overall_theme must be opinionated and specific — not generic
- action_bullets must be concrete and actionable (e.g. "Lead with TCO comparison against Salesforce's latest pricing change")
- sentiment_signal in the data is the result of a statistical test. "stable" means no clear \
change and "insufficient_data" means too few reviews to tell: do not describe either as a rise or a fall
- Use only figures that appear in the data below; never estimate or invent one
- If no alert or lead data, use null
"""

_USER_PROMPT_TEMPLATE = """\
Generate a competitive intelligence digest for this week.

COMPETITOR DATA:
{competitor_lines}

ALERTS THIS WEEK: {alert_summary}

TOP PROSPECT LEAD: {lead_summary}

Generate the digest JSON now.
"""


# ── Internal helpers ──────────────────────────────────────────────────────────


def _sentiment(competitor: str, window_days: int = _WINDOW_DAYS) -> dict:
    """Change in average sentiment vs the window before, and whether it is more than noise."""
    periods = compare_periods(competitor, window_days)
    change = periods.sentiment.change
    return {
        "sentiment_delta": None if change is None else round(change, 4),
        "sentiment_signal": _SIGNALS.get(periods.sentiment_trend, periods.sentiment_trend),
    }


def _top_pain(competitor: str, window_days: int = _WINDOW_DAYS) -> str:
    row = query_df(_TOP_PAIN_SQL, window_params(competitor, window_days))
    if row.empty:
        return "insufficient data"
    return str(row.iloc[0]["topic_label"]).replace("_", " ")


def _fact_lines(name: str, facts: dict) -> str:
    delta = facts["sentiment_delta"]
    return (
        f"  {name}:\n"
        f"    sentiment_signal: {facts['sentiment_signal']}"
        + (f" (change {delta:+.3f})" if delta is not None and facts["sentiment_signal"] != INSUFFICIENT else "")
        + f"\n    top_pain_point: {facts['top_pain']}"
    )


def _brief(name: str, facts: dict, draft: dict, prompt: str) -> dict:
    """One competitor's entry: figures from the data, prose from the model."""
    bullets = draft.get("action_bullets")
    cleaned = [drop_unsupported_statistics(b, prompt) for b in bullets] if isinstance(bullets, list) else []
    return {
        "name": name,
        **facts,
        "summary": drop_unsupported_statistics(draft.get("summary"), prompt),
        "action_bullets": [b for b in cleaned if b],
    }


def _call_claude(system: str, user: str) -> str:
    return call_claude(system, user, max_tokens=2048, label="Digest")


def _parse_digest(raw: str) -> dict:
    return parse_json_object(
        raw,
        context="digest",
        repair=lambda text: _call_claude(REPAIR_SYSTEM_PROMPT, text),
    )


def _demo_top_lead() -> str | None:
    """Return a sample prospect line for the digest — demo mode only.

    Live Reddit scanning is too slow to run inline here, and a made-up lead must
    never reach a real executive brief, so outside DEMO_MODE this returns None.
    """
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        return None

    from modules.hot_prospect_finder import enrich_lead, score_urgency

    post = {
        "source": "reddit", "post_id": "dgst01",
        "username": "top_prospect",
        "post_text": "Switching from Salesforce — pricing is insane and support is terrible.",
        "post_url": "https://reddit.com/r/CRM/comments/example",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "competitor_name": "Salesforce",
        "upvotes": 50, "num_comments": 20, "sentiment_score": -0.75,
    }
    post["urgency_score"] = score_urgency(post)
    lead = enrich_lead(post)
    return (
        f"{lead['username']} (urgency={lead['urgency_score']:.2f}): "
        f"{lead['complaint_summary'][:100]}"
    )


def _store_digest(data: dict) -> None:
    """Persist digest to SQLite digests table."""
    try:
        execute(
            _INSERT_DIGEST_SQL,
            (
                data.get("generated_at", ""),
                json.dumps(data, ensure_ascii=False),
                # A digest written from the demo database summarises sample data.
                int(os.getenv("DEMO_MODE", "false").lower() == "true"),
            ),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not store digest: %s", exc)


# ── Public API ────────────────────────────────────────────────────────────────


def load_latest_digest() -> dict | None:
    """Return the most recently stored digest, or None."""
    try:
        row = query_df(_LATEST_DIGEST_SQL)
        if row.empty:
            return None
        return json.loads(str(row.iloc[0]["report_json"]))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not load latest digest: %s", exc)
        return None


def list_digest_history() -> list[dict]:
    """Return a list of {id, generated_at} for past digests."""
    try:
        df = query_df(_DIGEST_HISTORY_SQL)
        return df.to_dict(orient="records") if not df.empty else []
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not list digest history: %s", exc)
        return []


def generate_digest(competitor_names: list[str]) -> dict:
    """Generate a Claude-synthesised executive digest across all competitors.

    Args:
        competitor_names: List of competitor names to include.

    Returns:
        Digest dict with keys: generated_at, overall_theme, per_competitor,
        top_alert, top_lead.
    """
    from modules.trigger_alerts import check_triggers

    # ── Collect competitor intelligence ───────────────────────────────────────
    facts = {
        name: {**_sentiment(name), "top_pain": _top_pain(name)} for name in competitor_names
    }

    # ── Collect alerts ────────────────────────────────────────────────────────
    try:
        alerts = check_triggers(competitor_names)
        alert_summary = (
            f"{len(alerts)} alert(s): "
            + "; ".join(f"{a.competitor}/{a.trigger_type}" for a in alerts[:3])
            if alerts else "none"
        )
        top_alert_raw = (
            f"{alerts[0].competitor} — {alerts[0].trigger_type}: {alerts[0].evidence_summary}"
            if alerts else None
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Alert check failed in digest: %s", exc)
        alert_summary  = "unavailable"
        top_alert_raw  = None

    # ── Collect top prospect ──────────────────────────────────────────────────
    try:
        top_lead_raw = _demo_top_lead()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lead enrichment failed in digest: %s", exc)
        top_lead_raw = None

    # ── Build prompt ──────────────────────────────────────────────────────────
    user_prompt = _USER_PROMPT_TEMPLATE.format(
        competitor_lines="\n".join(_fact_lines(name, f) for name, f in facts.items()),
        alert_summary=alert_summary,
        lead_summary=top_lead_raw or "none",
    )

    logger.info("Generating digest for %d competitors ...", len(competitor_names))
    raw    = _call_claude(_SYSTEM_PROMPT, user_prompt)
    draft  = _parse_digest(raw)

    entries = draft.get("per_competitor")
    drafts = {
        str(c.get("name")): c for c in (entries if isinstance(entries, list) else []) if isinstance(c, dict)
    }
    digest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_theme": drop_unsupported_statistics(draft.get("overall_theme"), user_prompt),
        "per_competitor": [_brief(name, f, drafts.get(name, {}), user_prompt) for name, f in facts.items()],
        # The model may reword an alert or lead, but cannot create one.
        "top_alert": top_alert_raw and (drop_unsupported_statistics(draft.get("top_alert"), user_prompt) or top_alert_raw),
        "top_lead": top_lead_raw and (drop_unsupported_statistics(draft.get("top_lead"), user_prompt) or top_lead_raw),
    }

    _store_digest(digest)
    return digest
