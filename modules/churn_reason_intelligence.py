"""M07 — Churn Reason Intelligence: what unhappy reviewers complain about, by category.

Claude only decides which category each topic belongs to and picks quotes. The
shares and trends are counted from the reviews, and a quote is kept only if it is
an exact excerpt of one (ADR 0001, 0004).
"""

import json
import logging
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from config import PROJECT_ROOT
from database.db import query_rows
from modules.evidence_stats import DECLINING, INSUFFICIENT, RISING, STABLE, classify_trends
from modules.quotes import candidate_reviews, prompt_lines, verify_quote
from modules.review_population import (
    ANCHOR,
    COMPLAINT,
    CUSTOMER_REVIEW,
    IN_CURRENT,
    IN_PREVIOUS,
    NAMED_TOPIC,
    window_params,
)
from utils.llm import call_structured, provenance

logger = logging.getLogger(__name__)

_CACHE_DIR = PROJECT_ROOT / "outputs" / "churn"
_DAYS      = 180  # analyse the last 6 months of reviews …
_HALF      = _DAYS // 2  # … and compare the second half with the first

# Results saved by an older method have percentages written by the model.
_METHOD_VERSION = 2

_QUOTED_TOPICS     = 15   # topics that get candidate reviews in the prompt
_REVIEWS_PER_TOPIC = 2
_QUOTES_PER_BUCKET = 2

BUCKET_LABELS: dict[str, str] = {
    "pricing":     "Pricing & Contract Complexity",
    "ux":          "UX & Usability Friction",
    "features":    "Missing Features & Integrations",
    "support":     "Support & Documentation Quality",
    "reliability": "Reliability & Performance",
}

# More complaints is worse, whatever direction the line points.
_TREND_LABELS = {RISING: "worsening", DECLINING: "improving", STABLE: "stable", INSUFFICIENT: "insufficient_data"}

# ── SQL ───────────────────────────────────────────────────────────────────────

_IN_WINDOW = f"({IN_CURRENT} OR {IN_PREVIOUS})"

_TOPICS_SQL = f"""
    SELECT topic_label, COUNT(*) AS complaints, SUM({IN_CURRENT}) AS cur_n, SUM({IN_PREVIOUS}) AS prev_n
    FROM processed_reviews
    WHERE competitor_name = :competitor AND {COMPLAINT} AND {NAMED_TOPIC} AND {_IN_WINDOW}
    GROUP BY topic_label
    ORDER BY complaints DESC, topic_label
"""

_TOTALS_SQL = f"""
    SELECT COUNT(*) AS reviews,
           SUM({COMPLAINT})   AS complaints,
           SUM({IN_CURRENT})  AS cur_n,
           SUM({IN_PREVIOUS}) AS prev_n,
           date({ANCHOR}, :previous_from) AS since
    FROM processed_reviews
    WHERE competitor_name = :competitor AND {CUSTOMER_REVIEW} AND {_IN_WINDOW}
"""

# ── Prompts ───────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are a B2B competitive intelligence analyst. You receive numbered complaint topics from \
customer reviews of a product. Put each topic into one of five categories and pick quotes.

Categories:
  pricing     — pricing, contracts, billing, cost surprise, ROI complaints, enterprise tiers
  ux          — interface friction, learning curve, slow UI, poor mobile, bad design
  features    — missing functionality, missing integrations, API limits, ignored feature requests
  support     — slow support response, poor docs, unhelpful tickets, bad onboarding
  reliability — downtime, outages, sync errors, crashes, performance degradation

Rules:
- Include every topic exactly once; leave out a topic only if no category fits
- quotes: up to 2 per category, specific and informative, 1-2 sentences each
- Each quote is copied character for character from one of the reviews listed. Never paraphrase, \
shorten, correct or combine reviews
- Do not calculate percentages, totals or trends; the app does that
"""


class _TopicCategory(BaseModel):
    topic: int = Field(description="Topic number")
    category: Literal["pricing", "ux", "features", "support", "reliability"]


class _Quote(BaseModel):
    review_id: int
    quote: str = Field(description="Exact excerpt of that review")


class ChurnDraft(BaseModel):
    topics: list[_TopicCategory]
    quotes: list[_Quote]


_USER_PROMPT_TEMPLATE = """\
Competitor: {competitor}

COMPLAINT TOPICS (last {days} days, with reviews you may quote):
{topic_lines}

Categorise the topics and pick the quotes now.
"""


# ── Internal helpers ──────────────────────────────────────────────────────────


def _build_user_prompt(competitor: str, topics: list[dict], reviews: dict[str, list[dict]]) -> str:
    lines = []
    for i, t in enumerate(topics, 1):
        lines.append(f"  {i}. {t['topic_label'].replace('_', ' ')}")
        if reviews.get(t["topic_label"]):
            lines.append(prompt_lines(reviews[t["topic_label"]]))
    return _USER_PROMPT_TEMPLATE.format(competitor=competitor, days=_DAYS, topic_lines="\n".join(lines))


def _call_claude(system: str, user: str) -> dict:
    return call_structured(system, user, ChurnDraft, max_tokens=4096, label="Churn").model_dump()


def _dicts(value: object) -> list[dict]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _categories(draft: dict, topics: list[dict]) -> dict[str, str]:
    """topic_label → category, for every topic the model placed in a real category."""
    mapping: dict[str, str] = {}
    for item in _dicts(draft.get("topics")):
        number, category = item.get("topic"), item.get("category")
        if isinstance(number, int) and 1 <= number <= len(topics) and category in BUCKET_LABELS:
            mapping.setdefault(topics[number - 1]["topic_label"], category)
    return mapping


def _build_buckets(topics: list[dict], totals: dict, categories: dict[str, str]) -> list[dict]:
    """Share and trend per category, counted from the reviews."""
    counts = {cat: [0, 0, 0] for cat in BUCKET_LABELS}       # complaints, second half, first half
    for t in topics:
        cat = categories.get(t["topic_label"])
        if cat:
            for i, key in enumerate(("complaints", "cur_n", "prev_n")):
                counts[cat][i] += int(t[key] or 0)
    trends = classify_trends(
        [(cur, prev) for _, cur, prev in counts.values()],
        int(totals["cur_n"] or 0), int(totals["prev_n"] or 0),
    )
    complaints = int(totals["complaints"] or 0)
    buckets = [
        {
            "category":            cat,
            "label":               BUCKET_LABELS[cat],
            "complaints":          n,
            "mention_pct":         round(100 * n / complaints, 1) if complaints else 0.0,
            "trend_direction":     _TREND_LABELS[trend],
            "proof_quotes":        [],
            "proof_quote_sources": [],
        }
        for (cat, (n, _, _)), trend in zip(counts.items(), trends)
    ]
    return sorted(buckets, key=lambda b: -b["complaints"])


def _attach_quotes(
    buckets: list[dict], draft: dict, competitor: str,
    reviews: dict[str, list[dict]], categories: dict[str, str],
) -> None:
    by_category = {b["category"]: b for b in buckets}
    sent = [r for rows in reviews.values() for r in rows]
    topic_of = {r["review_id"]: topic for topic, rows in reviews.items() for r in rows}
    for item in _dicts(draft.get("quotes")):
        verified = verify_quote(item.get("quote"), item.get("review_id"), competitor, sent)
        if verified is None:
            logger.warning("[%s] Dropped a churn quote that is not in the reviews sent.", competitor)
            continue
        quote, source = verified
        # The review's own topic decides where the quote goes, not the model.
        bucket = by_category.get(categories.get(topic_of[source["review_id"]], ""))
        if bucket and len(bucket["proof_quotes"]) < _QUOTES_PER_BUCKET and quote not in bucket["proof_quotes"]:
            bucket["proof_quotes"].append(quote)
            bucket["proof_quote_sources"].append(source)


def _save(data: dict, competitor: str) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    slug    = competitor.lower().replace(" ", "_")
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    (_CACHE_DIR / f"{slug}_latest.json").write_text(payload, encoding="utf-8")
    logger.info("Churn analysis cached: %s", slug)


# ── Public API ────────────────────────────────────────────────────────────────


def load_cached_analysis(competitor: str) -> dict | None:
    """Load the most recent cached churn analysis from disk, or None.

    Results from an older method count as absent: their percentages, trends and
    quotes came from the model, so the analysis has to be run again.
    """
    slug = competitor.lower().replace(" ", "_")
    path = _CACHE_DIR / f"{slug}_latest.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not load churn cache for %s: %s", competitor, exc)
        return None
    return data if data.get("method_version") == _METHOD_VERSION else None


def analyse_competitor(competitor: str) -> dict:
    """Analyse what a competitor's unhappy reviewers complain about.

    Args:
        competitor: Competitor name matching processed_reviews.competitor_name.

    Returns:
        Dict with keys: competitor, generated_at, method_version,
        total_reviews_analysed, total_complaints, uncategorised_pct, buckets.
        Each bucket: category, label, complaints, mention_pct (share of all
        complaints in the window), trend_direction, proof_quotes,
        proof_quote_sources (one per quote).
    """
    params = window_params(competitor, _HALF)
    totals = query_rows(_TOTALS_SQL, params)[0]
    topics = query_rows(_TOPICS_SQL, params)

    categories: dict[str, str] = {}
    draft: dict = {}
    reviews: dict[str, list[dict]] = {}
    if topics:
        reviews = {
            t["topic_label"]: candidate_reviews(competitor, t["topic_label"], _REVIEWS_PER_TOPIC, totals["since"])
            for t in topics[:_QUOTED_TOPICS]
        }
        logger.info("[%s] Calling Claude for churn analysis ...", competitor)
        draft = _call_claude(_SYSTEM_PROMPT, _build_user_prompt(competitor, topics, reviews))
        categories = _categories(draft, topics)
    else:
        logger.warning("[%s] No complaints to analyse — returning empty categories.", competitor)

    buckets = _build_buckets(topics, totals, categories)
    _attach_quotes(buckets, draft, competitor, reviews, categories)

    complaints = int(totals["complaints"] or 0)
    placed = sum(b["complaints"] for b in buckets)
    data = {
        "competitor":             competitor,
        "generated_at":           datetime.now(timezone.utc).isoformat(),
        "method_version":         _METHOD_VERSION,
        "total_reviews_analysed": int(totals["reviews"] or 0),
        "total_complaints":       complaints,
        "uncategorised_pct":      round(100 * (complaints - placed) / complaints, 1) if complaints else 0.0,
        "buckets":                buckets,
    }
    if topics:
        data["generated_by"] = provenance(_SYSTEM_PROMPT, _USER_PROMPT_TEMPLATE)
        _save(data, competitor)
    return data
