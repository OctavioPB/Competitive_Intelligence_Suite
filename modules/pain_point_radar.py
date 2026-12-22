"""M01 — Pain Point Radar: rank competitor pain points by severity and trend."""

import logging

import pandas as pd

from database.db import query_df
from modules.evidence_stats import classify_trends, shrink
from modules.review_population import (
    COMPLAINT,
    CUSTOMER_REVIEW,
    IN_CURRENT,
    IN_PREVIOUS,
    NAMED_TOPIC,
    window_params,
)

logger = logging.getLogger(__name__)

_TREND_WINDOW_DAYS = 30

# One round-trip: complaints per topic plus the two trend windows. There is no
# LIMIT: the trend correction and the ranking both need every topic.
# The totals count all customer reviews, so a topic only trends when its share
# of reviews moves — not when more people happen to write reviews.
_PAIN_SQL = f"""
    SELECT
        topic_label,
        topic_cluster,
        COUNT(*)              AS mention_count,
        AVG(sentiment_score)  AS avg_sentiment,
        SUM({IN_CURRENT})     AS current_count,
        SUM({IN_PREVIOUS})    AS prior_count,
        (SELECT COUNT(*) FROM processed_reviews
          WHERE competitor_name = :competitor AND {CUSTOMER_REVIEW} AND {IN_CURRENT})  AS current_total,
        (SELECT COUNT(*) FROM processed_reviews
          WHERE competitor_name = :competitor AND {CUSTOMER_REVIEW} AND {IN_PREVIOUS}) AS prior_total
    FROM processed_reviews
    WHERE competitor_name = :competitor AND {NAMED_TOPIC} AND {COMPLAINT}
    GROUP BY topic_label, topic_cluster
"""

_COLUMNS = ["topic_label", "mention_count", "avg_severity", "trend_direction"]


def _count(value) -> int:
    """SQL SUM() yields NULL (None/NaN) on empty sets — treat as zero."""
    return 0 if pd.isna(value) else int(value)


def get_pain_points(competitor: str, top_n: int = 10) -> pd.DataFrame:
    """Return the top N pain points for a competitor ranked by severity.

    Only complaints count (see modules/review_population.py): praise about a
    topic is not pain.

    Args:
        competitor: Competitor name matching processed_reviews.competitor_name.
        top_n: Number of pain points to return.

    Returns:
        DataFrame with columns:
        topic_label (str), mention_count (int, complaints),
        avg_severity (float 0–1, pulled towards the competitor's average when a
        topic has few complaints, so a handful of reviews cannot top the list),
        trend_direction (rising | declining | stable | insufficient_data, over
        the last 30 days vs the 30 before; "stable" means no clear change).
        Sorted by avg_severity descending (worst pain first).
        Returns empty DataFrame if no data exists for the competitor.
    """
    df = query_df(_PAIN_SQL, window_params(competitor, _TREND_WINDOW_DAYS))

    if df.empty:
        logger.warning("[%s] No complaints found — run the pipeline first.", competitor)
        return pd.DataFrame(columns=_COLUMNS)

    df["mention_count"] = df["mention_count"].astype(int)
    # Maps [-1, 1] sentiment → [1, 0] severity (sentiment -1 is maximum pain).
    severity = ((1.0 - df["avg_sentiment"].astype(float)) / 2.0).clip(0.0, 1.0)
    overall = float((severity * df["mention_count"]).sum() / df["mention_count"].sum())
    df["avg_severity"] = [
        round(shrink(s, n, overall), 3) for s, n in zip(severity, df["mention_count"])
    ]
    df["trend_direction"] = classify_trends(
        [(_count(c), _count(p)) for c, p in zip(df["current_count"], df["prior_count"])],
        _count(df["current_total"].iloc[0]),
        _count(df["prior_total"].iloc[0]),
    )

    df = df.sort_values(["avg_severity", "mention_count"], ascending=False, kind="stable")
    return df[_COLUMNS].head(top_n).reset_index(drop=True)
