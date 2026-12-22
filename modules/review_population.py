"""Who is counted: the one definition of "customer review" and "complaint" (ADR 0004).

Every module that counts or averages reviews builds its SQL from these two
conditions, and every two-period comparison reads its rows through here.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from database.db import query_df
from modules.evidence_stats import (
    MixComparison,
    compare_fixed_mix,
    sentiment_change_pvalue,
    sentiment_trend,
)

# News articles are about a competitor, not from its customers.
CUSTOMER_REVIEW = "source != 'newsapi'"

# A negative review. Some sources carry no star rating; there the sentiment score decides.
COMPLAINT = (
    f"({CUSTOMER_REVIEW} AND (rating <= 3 OR (rating IS NULL AND sentiment_score < 0)))"
)

# Topics that name something; BERTopic puts outliers in cluster -1.
NAMED_TOPIC = "(topic_cluster >= 0 AND topic_label NOT IN ('misc', 'insufficient_data'))"

# Windows end on the competitor's latest customer review, not on today, so
# fixture data and databases that are not refreshed daily still work.
ANCHOR = f"(SELECT MAX(date) FROM processed_reviews WHERE competitor_name = :competitor AND {CUSTOMER_REVIEW})"

# (anchor - days, anchor] and the window before it. Both are exact day counts.
IN_CURRENT = f"(date > date({ANCHOR}, :current_from))"
IN_PREVIOUS = f"(date <= date({ANCHOR}, :current_from) AND date > date({ANCHOR}, :previous_from))"


def window_params(competitor: str, days: int, previous_days: int | None = None) -> dict[str, str]:
    """Parameters for ANCHOR, IN_CURRENT and IN_PREVIOUS."""
    return {
        "competitor": competitor,
        "current_from": f"-{days} days",
        "previous_from": f"-{days + (previous_days or days)} days",
    }


_WINDOW_SQL = f"""
    SELECT source, rating, sentiment_score, {IN_CURRENT} AS is_current
    FROM processed_reviews
    WHERE competitor_name = :competitor AND {CUSTOMER_REVIEW}
      AND ({IN_CURRENT} OR {IN_PREVIOUS})
"""

_ANCHOR_SQL = f"SELECT {ANCHOR} AS anchor"


@dataclass(frozen=True)
class PeriodComparison:
    """Customer reviews of one competitor in two consecutive windows."""

    anchor: str | None
    reviews_current: int
    reviews_previous: int
    sentiment: MixComparison
    sentiment_pvalue: float | None
    rating: MixComparison

    @property
    def sentiment_trend(self) -> str:
        return sentiment_trend(self.sentiment.change, self.sentiment_pvalue)


def _by_source(rows: pd.DataFrame, column: str) -> dict[str, list[float]]:
    values = pd.to_numeric(rows[column], errors="coerce")
    return {str(s): v.tolist() for s, v in values.groupby(rows["source"])}


def compare_periods(
    competitor: str,
    days: int,
    previous_days: int | None = None,
    *,
    drop_only: bool = False,
) -> PeriodComparison:
    """Volume, sentiment and rating of the last ``days`` against the window before.

    Args:
        competitor: Competitor name.
        days: Length of the current window.
        previous_days: Length of the window before it (default: the same).
        drop_only: Test only for a fall in sentiment, as the alert does.
    """
    anchor = query_df(_ANCHOR_SQL, {"competitor": competitor}).iloc[0]["anchor"]
    rows = query_df(_WINDOW_SQL, window_params(competitor, days, previous_days))
    current, previous = rows[rows["is_current"] == 1], rows[rows["is_current"] == 0]
    now, before = _by_source(current, "sentiment_score"), _by_source(previous, "sentiment_score")
    return PeriodComparison(
        anchor=anchor if isinstance(anchor, str) else None,
        reviews_current=len(current),
        reviews_previous=len(previous),
        sentiment=compare_fixed_mix(now, before),
        sentiment_pvalue=sentiment_change_pvalue(now, before, drop_only=drop_only),
        rating=compare_fixed_mix(_by_source(current, "rating"), _by_source(previous, "rating")),
    )
