"""M09 — Outreach Composer: generate personalised outreach from competitive intelligence."""

import logging
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from utils.llm import call_structured
from utils.untrusted import outside

logger = logging.getLogger(__name__)

# ── Prompts ───────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are an expert B2B sales development rep. You receive a prospect's complaint about \
a competitor and relevant competitive intelligence about that competitor's weaknesses. \
Write three outreach variants that feel personal, specific, and evidence-backed — not \
generic or salesy.

Rules:
- Reference the prospect's actual complaint language — do not use generic phrases
- Ground every claim in the competitive intelligence provided
- Email body must be < 200 words — busy people don't read long emails
- linkedin_dm must be <= 280 characters — verify the count before returning
- call_bullets: 3 bullets only, each <= 30 words, starts with a verb or power word
- Do NOT use competitor's name as a negative — say "I noticed you've been evaluating alternatives"
- Close with a question, not a statement
"""


class _Email(BaseModel):
    subject: str = Field(description="Specific and curiosity-driven, max 60 characters")
    body: str = Field(description="3-4 short paragraphs, ends with a soft call to action")


class OutreachDraft(BaseModel):
    email: _Email
    linkedin_dm: str = Field(description="Max 280 characters, personal, references their specific complaint")
    call_bullets: list[str] = Field(description=(
        "3 bullets: an opening hook on their exact complaint, a bridge to our strength against this "
        "competitor weakness, a soft close proposing a 15-minute call"
    ))


_USER_PROMPT_TEMPLATE = """\
PROSPECT INFORMATION:
  Username / name: {username}
  Competitor they are leaving: {competitor}
  Their complaint: {complaint}

COMPETITIVE INTELLIGENCE ABOUT {competitor}:
  Top pain points:
{pain_lines}
  Recommended pitch from battlecard: {pitch}

Write the three outreach variants now.
"""


# ── Internal helpers ──────────────────────────────────────────────────────────


def _get_pain_context(competitor: str) -> str:
    """Fetch top 3 pain points for the competitor as formatted lines."""
    try:
        from modules.pain_point_radar import get_pain_points
        df = get_pain_points(competitor, top_n=3)
        if df.empty:
            return "  (no pain point data available)"
        lines = []
        for _, row in df.iterrows():
            label    = str(row["topic_label"]).replace("_", " ")
            severity = float(row["avg_severity"])
            trend    = str(row["trend_direction"])
            lines.append(f"    - {label}: severity={severity:.2f}, trend={trend}")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not fetch pain points for outreach: %s", exc)
        return "  (pain point data unavailable)"


def _get_pitch(competitor: str) -> str:
    """Return the cached battlecard recommended pitch, or a generic fallback."""
    try:
        from modules.battlecard_generator import load_cached_battlecard
        card = load_cached_battlecard(competitor)
        if card and card.get("recommended_pitch"):
            return card["recommended_pitch"][:300]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not load battlecard pitch for outreach: %s", exc)
    return "(no cached battlecard — use the competitor's top pain points to frame your pitch)"


def _call_claude(system: str, user: str) -> dict:
    return call_structured(system, user, OutreachDraft, max_tokens=1024, label="Outreach").model_dump()


# ── Public API ────────────────────────────────────────────────────────────────


def compose_outreach(competitor: str, complaint: str, username: str = "Prospect") -> dict:
    """Generate three personalised outreach variants for a switching-intent prospect.

    Args:
        competitor: Competitor name the prospect is leaving.
        complaint:  The prospect's complaint text (from Reddit post or manual input).
        username:   Prospect's Reddit username or name (used to personalise the opening).

    Returns:
        Dict with keys: competitor, username, generated_at,
        email {subject, body}, linkedin_dm (str), call_bullets (list[str]).
    """
    pain_lines = _get_pain_context(competitor)
    pitch      = _get_pitch(competitor)

    user_prompt = _USER_PROMPT_TEMPLATE.format(
        username=outside(username, "username"),
        competitor=competitor,
        complaint=outside(complaint[:400], "post"),
        pain_lines=pain_lines,
        pitch=pitch,
    )

    logger.info("[%s] Composing outreach for %s ...", competitor, username)
    return {
        "competitor": competitor,
        "username": username,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **_call_claude(_SYSTEM_PROMPT, user_prompt),
    }
