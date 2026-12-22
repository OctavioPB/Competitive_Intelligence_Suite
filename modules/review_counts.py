"""Fixed, read-only queries Claude may call to count reviews (ADR 0008).

Claude picks a query and its filters; it never writes SQL. Competitor names are
checked, results use the same definitions as the dashboards, and each result
comes with a plain description that the page shows under the answer.
"""

from __future__ import annotations

import math
from typing import Any

import anthropic
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from database.db import query_rows
from modules.evidence_stats import INSUFFICIENT
from modules.pain_point_radar import get_pain_points
from modules.review_population import COMPLAINT, CUSTOMER_REVIEW, NAMED_TOPIC, compare_periods
from modules.settings_store import competitor_names


class QueryError(ValueError):
    """The message goes back to Claude, so it can correct the call."""


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CountReviews(_Args):
    """Count stored customer reviews. News articles are never counted."""

    competitor: str | None = Field(None, description="Exact competitor name; null for all")
    complaints_only: bool = Field(False, description="Only negative reviews")
    mentions: str | None = Field(None, description="Word or phrase the review must contain, e.g. SSO")
    source: str | None = Field(None, description="Exact source, e.g. g2, trustpilot, appstore, reddit")
    date_from: str | None = Field(None, description="YYYY-MM-DD, included")
    date_to: str | None = Field(None, description="YYYY-MM-DD, included")


class TopicShare(_Args):
    """Complaint topics of one competitor: complaints per topic, share of all its complaints, 30-day trend."""

    competitor: str = Field(description="Exact competitor name")


class SentimentTrend(_Args):
    """Reviews, average sentiment (-1 to 1) and rating of the latest N days against the N days before."""

    competitor: str = Field(description="Exact competitor name")
    days: int = Field(30, description="Length of each period, 7 to 365")


class CompareCompetitors(_Args):
    """Every competitor side by side: reviews, complaint share, and the latest 30 days."""


def _known(name: str) -> str:
    names = competitor_names()
    match = next((n for n in names if n.lower() == name.strip().lower()), None)
    if match is None:
        raise QueryError(f"Unknown competitor. Known: {', '.join(names)}")
    return match


def _day(value: str) -> str:
    from datetime import date

    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise QueryError("Dates must be YYYY-MM-DD") from exc


def fts_phrase(text: str) -> str:
    """``text`` as one FTS5 phrase; nothing in it can act as query syntax."""
    return '"' + text.replace('"', " ").strip() + '"'


def _pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def count_reviews(args: CountReviews) -> tuple[dict[str, Any], str]:
    scope, params, words = [CUSTOMER_REVIEW], {}, []
    if args.competitor:
        scope.append("competitor_name = :competitor")
        params["competitor"] = _known(args.competitor)
        words.append(params["competitor"])
    if args.source:
        scope.append("source = :source")
        params["source"] = args.source.strip().lower()
        words.append(params["source"])
    for bound, op in (("date_from", ">="), ("date_to", "<=")):
        if value := getattr(args, bound):
            # Some dates carry a time; compare days.
            scope.append(f"substr(date, 1, 10) {op} :{bound}")
            params[bound] = _day(value)

    match = ["1 = 1"]
    if args.complaints_only:
        match.append(COMPLAINT)
    if args.mentions:
        if not any(c.isalnum() for c in args.mentions) or len(args.mentions) > 100:
            raise QueryError("mentions: a word or short phrase")
        match.append("id IN (SELECT rowid FROM review_fts WHERE review_fts MATCH :mentions)")
        params["mentions"] = fts_phrase(args.mentions)

    row = query_rows(
        f"SELECT COUNT(*) AS total, SUM({' AND '.join(match)}) AS matching, SUM(is_synthetic) AS sample, "
        f"MIN(date) AS first, MAX(date) AS last FROM processed_reviews WHERE {' AND '.join(scope)}", params)[0]
    total, matching = row["total"], int(row["matching"] or 0)
    label = f"{' · '.join(words) or 'All competitors'}: {'complaints' if args.complaints_only else 'reviews'}"
    if args.mentions:
        label += f" mentioning “{args.mentions.strip()}”"
    if args.date_from or args.date_to:
        label += f" ({args.date_from or 'start'} to {args.date_to or 'latest'})"
    return {
        "matching": matching, "out_of": total, "share_pct": _pct(matching, total),
        "sample_reviews": int(row["sample"] or 0), "first_date": row["first"], "last_date": row["last"],
    }, f"{label}: {matching} of {total}"


def topic_share(args: TopicShare) -> tuple[dict[str, Any], str]:
    name = _known(args.competitor)
    row = query_rows(
        f"SELECT SUM({COMPLAINT}) AS complaints, SUM({COMPLAINT} AND {NAMED_TOPIC}) AS with_topic, "
        "SUM(is_synthetic) AS sample FROM processed_reviews WHERE competitor_name = ?", (name,))[0]
    complaints = int(row["complaints"] or 0)
    topics = sorted(get_pain_points(name, top_n=1000).to_dict("records"), key=lambda t: -t["mention_count"])
    return {
        "competitor": name, "complaints": complaints, "complaints_with_a_topic": int(row["with_topic"] or 0),
        "sample_reviews": int(row["sample"] or 0),
        "topics": [
            {"topic": t["topic_label"], "complaints": int(t["mention_count"]),
             "share_pct": _pct(int(t["mention_count"]), complaints), "trend_30d": t["trend_direction"]}
            for t in topics[:15]
        ],
    }, f"{name}: share of {complaints} complaints per topic"


def sentiment_trend(args: SentimentTrend) -> tuple[dict[str, Any], str]:
    name, days = _known(args.competitor), min(max(args.days, 7), 365)
    p = compare_periods(name, days)
    return {
        "competitor": name, "days": days, "latest_review": p.anchor,
        "reviews": {"latest": p.reviews_current, "before": p.reviews_previous},
        "sentiment": {"latest": _round(p.sentiment.current), "before": _round(p.sentiment.previous)},
        "rating": {"latest": _round(p.rating.current), "before": _round(p.rating.previous)},
        # "stable" means no clear change; the test behind it is in evidence_stats.
        "trend": p.sentiment_trend, "enough_data": p.sentiment_trend != INSUFFICIENT,
    }, f"{name}: latest {days} days against the {days} before ({p.reviews_current} and {p.reviews_previous} reviews)"


def compare_competitors(args: CompareCompetitors) -> tuple[dict[str, Any], str]:
    rows = []
    for name in competitor_names():
        totals, _ = count_reviews(CountReviews(competitor=name, complaints_only=True))
        recent = compare_periods(name, 30)
        rows.append({
            "competitor": name, "reviews": totals["out_of"], "complaints": totals["matching"],
            "complaint_share_pct": totals["share_pct"], "sample_reviews": totals["sample_reviews"],
            "reviews_30d": recent.reviews_current, "sentiment_30d": _round(recent.sentiment.current),
            "rating_30d": _round(recent.rating.current), "sentiment_trend_30d": recent.sentiment_trend,
        })
    return {"competitors": rows}, f"Compared {len(rows)} competitors"


def _round(value: float | None) -> float | None:
    return None if value is None or math.isnan(value) else round(float(value), 2)


_QUERIES = {
    "count_reviews": (CountReviews, count_reviews),
    "topic_share": (TopicShare, topic_share),
    "sentiment_trend": (SentimentTrend, sentiment_trend),
    "compare_competitors": (CompareCompetitors, compare_competitors),
}

TOOLS = [
    {"name": name, "description": schema.__doc__, "input_schema": anthropic.transform_schema(schema)}
    for name, (schema, _) in _QUERIES.items()
]


def run_query(name: str, arguments: Any) -> tuple[dict[str, Any], str]:
    """(result, description). Raises QueryError with a message Claude can act on."""
    if name not in _QUERIES:
        raise QueryError(f"Unknown query. Available: {', '.join(_QUERIES)}")
    schema, function = _QUERIES[name]
    try:
        args = schema.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise QueryError(problems) from exc
    return function(args)
