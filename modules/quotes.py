"""Customer quotes: shown only when code finds them in a stored review (ADR 0001).

The prompt gets candidate reviews with their ids, the model answers with an id
and an excerpt, and ``verify_quote`` checks one against the other. What is
stored and shown is the review's own text, never the model's.
"""

from __future__ import annotations

import logging
from typing import Any

from database.db import query_rows
from modules.review_population import COMPLAINT
from utils.untrusted import outside

logger = logging.getLogger(__name__)

MIN_QUOTE_CHARS = 20
_MAX_CANDIDATE_CHARS = 700        # longer reviews are cut in the prompt, not in the check

# Typographic and plain quote marks are the same character for matching.
_QUOTE_MARKS = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
                              "‘": "'", "’": "'", "‚": "'", "`": "'"})

_CANDIDATES_SQL = f"""
    SELECT review_id, source, date, rating, is_synthetic, competitor_name, review_text
    FROM processed_reviews
    WHERE competitor_name = :competitor AND topic_label = :topic AND {COMPLAINT}
      AND review_id IS NOT NULL
      AND (:since IS NULL OR date > :since)
    ORDER BY sentiment_score ASC, date DESC, review_id ASC
    LIMIT :limit
"""


def candidate_reviews(competitor: str, topic: str, limit: int = 4, since: str | None = None) -> list[dict[str, Any]]:
    """The strongest complaints about a topic, for the model to quote from."""
    return query_rows(_CANDIDATES_SQL, {"competitor": competitor, "topic": topic, "since": since, "limit": limit})


def prompt_lines(reviews: list[dict[str, Any]], indent: str = "     ") -> str:
    """One marked JSON object per review, so review text cannot break out of its field."""
    return "\n".join(
        indent + outside({"review_id": r["review_id"], "text": r["review_text"][:_MAX_CANDIDATE_CHARS]}, "review")
        for r in reviews
    )


def _cuts_a_word(text: str, start: int, end: int) -> bool:
    """True when the excerpt begins or ends inside a word ("reliable" out of "unreliable")."""
    before = start > 0 and text[start - 1].isalnum() and text[start].isalnum()
    after = end < len(text) and text[end - 1].isalnum() and text[end].isalnum()
    return before or after


def find_excerpt(quote: str, source_text: str, min_chars: int = MIN_QUOTE_CHARS) -> str | None:
    """The part of ``source_text`` that ``quote`` copies exactly, or None.

    Only whitespace and the style of quotation marks may differ.
    """
    text = " ".join(source_text.split())
    haystack = text.translate(_QUOTE_MARKS)
    wanted = " ".join(quote.split()).translate(_QUOTE_MARKS)
    # Models often wrap the excerpt in its own quotation marks.
    for candidate in (wanted, wanted.strip("\"' ")):
        if len(candidate) < min_chars:
            continue
        start = haystack.find(candidate)
        while start != -1:
            end = start + len(candidate)
            if not _cuts_a_word(haystack, start, end):
                return text[start:end]
            start = haystack.find(candidate, start + 1)
    return None


def verify_quote(
    quote: Any, review_id: Any, competitor: str, sent: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]] | None:
    """Return (excerpt of the stored review, its source) or None if the quote is not real.

    Args:
        quote: Text the model claims to have quoted.
        review_id: Review the model says it comes from.
        competitor: Competitor the card is about.
        sent: The candidate reviews that were in the prompt.
    """
    if not isinstance(quote, str):
        return None
    try:
        review = next((r for r in sent if r["review_id"] == int(review_id)), None)
    except (TypeError, ValueError):
        review = None
    if review is None or review["competitor_name"] != competitor:
        return None

    excerpt = find_excerpt(quote, review["review_text"])
    return (excerpt, quote_source(review)) if excerpt else None


def quote_source(review: dict[str, Any]) -> dict[str, Any]:
    return {
        "review_id": int(review["review_id"]),
        "source": review["source"],
        "date": review["date"],
        "rating": review["rating"],
        "is_synthetic": bool(review["is_synthetic"]),
    }


def attribution(source: dict[str, Any]) -> str:
    """'g2 · 2025-12-30 · 1.4/5 · sample data' — printed under every quote."""
    parts = [str(source.get("source") or "review"), str(source.get("date") or "no date")]
    if source.get("rating") is not None:
        parts.append(f"{float(source['rating']):.1f}/5")
    if source.get("is_synthetic"):
        parts.append("sample data")
    return " · ".join(parts)


def displayable_quote(objection: dict[str, Any]) -> tuple[str, str] | None:
    """(quote, attribution) of a battlecard objection, or None when there is nothing to show.

    Cards saved before quotes were checked have no source; those quotes may be
    invented, so they stay hidden until the card is regenerated.
    """
    quote, source = objection.get("proof_quote"), objection.get("quote_source")
    if not quote or not isinstance(source, dict) or not source.get("review_id"):
        return None
    return str(quote), attribution(source)
