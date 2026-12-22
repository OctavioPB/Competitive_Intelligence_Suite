"""M05 — Trigger Alerts: detect competitor vulnerability signals and draft outreach."""

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from database.db import query_df
from modules.evidence_stats import (
    MIN_SENTIMENT_MOVE,
    SENTIMENT_ALERT_ALPHA,
    SPIKE_ALPHA,
    spike_pvalue,
)
from modules.market_signals import hiring_signal_items, latest_pricing_change
from modules.product_changes import product_change_items, stale_claim_items
from modules.review_population import compare_periods
from utils.llm import call_claude
from utils.untrusted import outside

logger = logging.getLogger(__name__)

_NEGATIVE_KEYWORDS = [
    "outage", "outages", "lawsuit", "lawsuits", "layoff", "layoffs", "breach", "breaches",
    "breached", "downtime", "fired", "hack", "hacks", "hacked",
]
# Whole words only: "hackathon" is not a hack.
_NEGATIVE_NEWS_RE = re.compile(rf"\b(?:{'|'.join(_NEGATIVE_KEYWORDS)})\b", re.IGNORECASE)

_RECENT_DAYS = 7
_BASELINE_DAYS = 30

# Anchors on MAX(date) in the dataset so fixture data works correctly.
_NEWS_SQL = """
    SELECT review_text, date
    FROM processed_reviews
    WHERE competitor_name = ?
      AND source = 'newsapi'
      AND date >= date(
              (SELECT MAX(date) FROM processed_reviews
               WHERE competitor_name = ? AND source = 'newsapi'),
              '-2 days'
          )
    ORDER BY date DESC
    LIMIT 50
"""

_OUTREACH_TEMPLATES: dict[str, str] = {
    "sentiment_drop": (
        "Hi [Name],\n\n"
        "I noticed {competitor} has been receiving significantly more negative feedback "
        "from their customers over the past week. If your team is feeling that friction or "
        "starting to evaluate alternatives, I'd love to show you how we compare.\n\n"
        "Would a quick 15-minute call this week work?\n\nBest,"
    ),
    "negative_news": (
        "Hi [Name],\n\n"
        "I saw the recent news around {competitor} — moments like these often prompt teams "
        "to review their vendor stack. We've helped several {competitor} customers transition "
        "smoothly, and I'd be happy to share how we could do the same for you.\n\n"
        "Worth a brief conversation?\n\nBest,"
    ),
    "review_spike": (
        "Hi [Name],\n\n"
        "There's been an unusual spike in {competitor} customer complaints recently — "
        "usually a sign of broader friction in the platform. If your team is feeling the same "
        "pain, we'd love to show you a better alternative.\n\n"
        "Open to a quick call?\n\nBest,"
    ),
    "pricing_change": (
        "Hi [Name],\n\n"
        "{competitor} just changed its pricing. Renewals after a price change are a natural "
        "moment to check you are still getting the best value — happy to put together a "
        "side-by-side so you can compare before you commit.\n\n"
        "Worth 15 minutes?\n\nBest,"
    ),
    "hiring_signal": (
        "Hi [Name],\n\n"
        "{competitor} is hiring heavily in exactly the areas customers tend to struggle with. "
        "If your team is waiting on fixes or support from them, we'd be glad to show how we "
        "handle it today, without the wait.\n\n"
        "Open to a quick call?\n\nBest,"
    ),
    "product_change": (
        "Hi [Name],\n\n"
        "{competitor} recently changed its product. If you are checking how that affects your "
        "team, I'd be happy to walk through how the two compare today.\n\n"
        "Worth 15 minutes?\n\nBest,"
    ),
    # Not outreach: this one is for our own team.
    "battlecard_stale": (
        "Internal: a claim on our {competitor} battlecard may be out of date. Check the page "
        "in the evidence and regenerate or correct the card before using that claim."
    ),
}

# Alerts about our own material. There is nobody to write to.
INTERNAL_ALERTS = frozenset({"battlecard_stale"})

ALERT_LABELS: dict[str, str] = {
    "sentiment_drop": "[Sentiment Drop]",
    "negative_news": "[Negative News]",
    "review_spike": "[Review Spike]",
    "pricing_change": "[Pricing Change]",
    "hiring_signal": "[Hiring Signal]",
    "product_change": "[Product Change]",
    "battlecard_stale": "[Battlecard May Be Stale]",
}


@dataclass
class Alert:
    """A detected competitor vulnerability signal."""

    trigger_type: str       # a key of ALERT_LABELS
    competitor: str
    evidence_summary: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    outreach_draft: str = ""
    # Tells two detections of the same type apart (a different headline, a new
    # price change). Empty for signals that are one ongoing condition, such as a
    # sentiment drop — see modules/alert_history.py.
    dedupe_key: str = ""


# ── Internal signal detectors ─────────────────────────────────────────────────


def _check_sentiment_drop(competitor: str) -> Alert | None:
    periods = compare_periods(competitor, _RECENT_DAYS, _BASELINE_DAYS, drop_only=True)
    s, pvalue = periods.sentiment, periods.sentiment_pvalue
    if pvalue is None or pvalue >= SENTIMENT_ALERT_ALPHA or s.change > -MIN_SENTIMENT_MOVE:
        return None
    left_out = f"; {', '.join(s.excluded_sources)} left out, not in both periods" if s.excluded_sources else ""
    return Alert(
        trigger_type="sentiment_drop",
        competitor=competitor,
        evidence_summary=(
            f"Average sentiment fell from {s.previous:+.2f} to {s.current:+.2f}: last {_RECENT_DAYS} days "
            f"({s.n_current} reviews) vs the {_BASELINE_DAYS} before ({s.n_previous}), "
            f"same source mix{left_out}"
        ),
    )


def _check_negative_news(competitor: str) -> Alert | None:
    df = query_df(_NEWS_SQL, (competitor, competitor))
    if df.empty:
        return None
    for _, row in df.iterrows():
        found = {m.lower() for m in _NEGATIVE_NEWS_RE.findall(str(row["review_text"]))}
        matched = [kw for kw in _NEGATIVE_KEYWORDS if kw in found]
        if matched:
            headline = str(row["review_text"])[:120]
            return Alert(
                trigger_type="negative_news",
                competitor=competitor,
                evidence_summary=(
                    f"News article with keywords {matched} on {row['date']}: "
                    f'"{headline}..."'
                ),
                dedupe_key=f"{row['date']}|{headline[:60]}",
            )
    return None


def _check_review_spike(competitor: str) -> Alert | None:
    periods = compare_periods(competitor, _RECENT_DAYS, _BASELINE_DAYS)
    recent, baseline = periods.reviews_current, periods.reviews_previous
    # With an empty baseline there is no usual pace to exceed, only a first import.
    if not baseline or spike_pvalue(recent, baseline, _RECENT_DAYS, _BASELINE_DAYS) >= SPIKE_ALPHA:
        return None
    return Alert(
        trigger_type="review_spike",
        competitor=competitor,
        evidence_summary=(
            f"{recent} reviews in the last {_RECENT_DAYS} days; the pace of the {_BASELINE_DAYS} days "
            f"before suggests about {baseline / _BASELINE_DAYS * _RECENT_DAYS:.1f}"
        ),
    )


def _check_pricing_change(competitor: str) -> Alert | None:
    change = latest_pricing_change(competitor)
    if change is None:
        return None
    return Alert(
        trigger_type="pricing_change",
        competitor=competitor,
        evidence_summary=change["evidence"],
        dedupe_key=f"{change['url']}|{change['date']}",
    )


def _check_hiring(competitor: str) -> list[Alert]:
    return [
        Alert(trigger_type="hiring_signal", competitor=competitor, evidence_summary=evidence, dedupe_key=kind)
        for kind, evidence in hiring_signal_items(competitor)
    ]


def _check_product_change(competitor: str) -> list[Alert]:
    return [
        Alert(trigger_type="product_change", competitor=competitor, evidence_summary=evidence, dedupe_key=key)
        for key, evidence in product_change_items(competitor)
    ]


def _check_stale_battlecard(competitor: str) -> list[Alert]:
    return [
        Alert(trigger_type="battlecard_stale", competitor=competitor, evidence_summary=evidence, dedupe_key=key)
        for key, evidence in stale_claim_items(competitor)
    ]


def _build_slack_payload(alert: Alert) -> dict:
    alert_label = ALERT_LABELS.get(alert.trigger_type, "[Alert]")
    ts = alert.timestamp.strftime("%Y-%m-%d %H:%M UTC")
    return {
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"{alert_label} RivalSense Alert: {alert.competitor}",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Type:* `{alert.trigger_type}`"},
                    {"type": "mrkdwn", "text": f"*Detected:* {ts}"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Evidence:* {alert.evidence_summary}",
                },
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{'Next step' if alert.trigger_type in INTERNAL_ALERTS else 'Suggested outreach'}:*\n{alert.outreach_draft or '_Not yet generated._'}",
                },
            },
        ]
    }


# ── Public API ────────────────────────────────────────────────────────────────


def check_triggers(competitor_list: list[str]) -> list[Alert]:
    """Scan for every signal type across the given competitors.

    Signal 1: Sentiment of the last 7 days is lower than the 30 days before by
              more than chance explains, with the same source mix in both.
    Signal 2: NewsAPI article containing a negative keyword in last 48 h.
    Signal 3: More reviews in the last 7 days than the 30 before make plausible.
    Signal 4: Pricing page changed in the last 14 days.
    Signal 5: Hiring wave in support, or a push on integration engineering.
    Signal 6: Meaningful change on a watched product page in the last 14 days.
    Signal 7: Such a change seems to undo a claim on the current battlecard.

    Uses the latest stored date per competitor as the anchor so fixture data works correctly.

    Args:
        competitor_list: Competitor names to scan.

    Returns:
        List of Alert objects (empty if no signals detected).
    """
    alerts: list[Alert] = []
    checkers = (
        _check_sentiment_drop, _check_negative_news, _check_review_spike,
        _check_pricing_change, _check_hiring, _check_product_change, _check_stale_battlecard,
    )

    for competitor in competitor_list:
        for checker in checkers:
            try:
                found = checker(competitor)
                for alert in found if isinstance(found, list) else [found]:
                    if alert is None:
                        continue
                    alerts.append(alert)
                    logger.info(
                        "Alert detected: %s / %s", competitor, alert.trigger_type
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Signal check failed for %s (%s): %s",
                    competitor, checker.__name__, exc,
                )

    return alerts


def _call_claude_outreach(alert: Alert) -> str:
    prompt = (
        f"Write a brief, warm B2B sales outreach email body (3–4 sentences max) "
        f"for this situation:\n\n"
        f"Competitor: {alert.competitor}\n"
        f"Signal type: {alert.trigger_type}\n"
        f"Evidence: {outside(alert.evidence_summary, 'evidence')}\n\n"
        f"Be empathetic, reference the specific situation, and include a soft call to action. "
        f"Return only the email body — no subject line, no greeting salutation."
    )
    return call_claude(None, prompt, max_tokens=300, label="Alert outreach")


def generate_outreach(alert: Alert, llm: bool = True) -> str:
    """Draft an outreach message for a detected alert.

    Args:
        alert: Alert returned by check_triggers().
        llm: If True, call Claude API for a personalised draft.
             If False, use a template substitution (faster, no API cost).

    Returns:
        Outreach message string.
    """
    if llm and alert.trigger_type not in INTERNAL_ALERTS:
        try:
            return _call_claude_outreach(alert)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "LLM outreach generation failed for %s — falling back to template: %s",
                alert.competitor, exc,
            )

    template = _OUTREACH_TEMPLATES.get(
        alert.trigger_type,
        "Hi [Name],\n\nI noticed some changes around {competitor} recently — "
        "would love to chat if you're evaluating alternatives.\n\nBest,",
    )
    return template.format(competitor=alert.competitor)


def send_slack_alert(alert: Alert) -> None:
    """Post an alert to the configured Slack webhook.

    Reads SLACK_WEBHOOK_URL from environment. Silently skips if not set.

    Args:
        alert: Alert object (outreach_draft should already be populated).
    """
    from outputs.slack_webhook import post_message

    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
    if not webhook_url:
        logger.warning(
            "SLACK_WEBHOOK_URL not set — Slack notification skipped for %s / %s.",
            alert.competitor, alert.trigger_type,
        )
        return

    payload = _build_slack_payload(alert)
    post_message(webhook_url, payload)
    logger.info(
        "Slack alert sent: %s / %s", alert.competitor, alert.trigger_type
    )
