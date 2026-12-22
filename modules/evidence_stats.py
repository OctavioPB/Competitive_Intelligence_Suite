"""Statistical tests behind every trend arrow and volume / sentiment alert (ADR 0003).

Pure functions on counts and scores: no database, no competitor names. Every
module that says something "rose", "fell" or "spiked" asks this one, so the same
data always gets the same answer.

The alert levels were set by simulating daily checks on data with no real change
(tests/test_evidence.py repeats a smaller version). Consecutive days share most
of their reviews, so a per-check level is not a per-quarter false-alarm rate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
from scipy.stats import beta, binomtest, nbinom

RISING, DECLINING, STABLE, INSUFFICIENT = "rising", "declining", "stable", "insufficient_data"

MIN_TREND_MENTIONS = 10       # across both windows; below this, no test
TREND_FDR = 0.10              # Benjamini–Hochberg level within one competitor

SPIKE_ALPHA = 0.01            # per check, for the review-spike alert and highlight

MIN_SENTIMENT_REVIEWS = 10    # in each window
SENTIMENT_ALPHA = 0.05        # a sentiment change shown on a page
SENTIMENT_ALERT_ALPHA = 0.01  # per check, for the sentiment-drop alert
MIN_SENTIMENT_MOVE = 0.05     # smaller moves are not worth reporting, however certain
PERMUTATIONS = 5000

WIN_RATE_CONFIDENCE = 0.95
SEVERITY_PRIOR_REVIEWS = 10   # an average topic's worth of evidence added to each topic


# ── Topic trends ──────────────────────────────────────────────────────────────


def share_change_pvalue(current: int, previous: int, total_current: int, total_previous: int) -> float:
    """Exact two-sided p-value that a topic's *share* of reviews changed.

    If the share did not change, each of the ``current + previous`` mentions
    falls in the current window with probability N1 / (N1 + N2).
    """
    mentions = current + previous
    if mentions == 0 or total_current + total_previous == 0:
        return 1.0
    expected_share = total_current / (total_current + total_previous)
    return float(binomtest(current, mentions, expected_share).pvalue)


def benjamini_hochberg(pvalues: Sequence[float], level: float = TREND_FDR) -> list[bool]:
    """Which p-values are discoveries when the false discovery rate is held at ``level``."""
    n = len(pvalues)
    order = sorted(range(n), key=lambda i: pvalues[i])
    passed = 0
    for rank, i in enumerate(order, 1):
        if pvalues[i] <= level * rank / n:
            passed = rank
    accepted = set(order[:passed])
    return [i in accepted for i in range(n)]


def classify_trends(counts: Sequence[tuple[int, int]], total_current: int, total_previous: int) -> list[str]:
    """Trend of each topic from its (current, previous) mentions.

    Pass every topic of one competitor at once: the correction for testing many
    topics needs all of them, including those that will not be displayed.
    """
    trends = [INSUFFICIENT] * len(counts)
    if not total_current or not total_previous:
        return trends               # no second period to compare with
    tested = [i for i, (cur, prev) in enumerate(counts) if cur + prev >= MIN_TREND_MENTIONS]
    pvalues = [share_change_pvalue(*counts[i], total_current, total_previous) for i in tested]
    for i, changed in zip(tested, benjamini_hochberg(pvalues)):
        cur, prev = counts[i]
        if not changed:
            trends[i] = STABLE
        else:
            trends[i] = RISING if cur / total_current > prev / total_previous else DECLINING
    return trends


# ── Review volume ─────────────────────────────────────────────────────────────


def spike_pvalue(recent: int, baseline: int, recent_days: int, baseline_days: int) -> float:
    """Chance of at least ``recent`` reviews if the baseline's pace had continued.

    Negative binomial rather than Poisson, because the pace itself is only
    estimated from the baseline count.
    """
    if recent <= 0:
        return 1.0
    return float(nbinom.sf(recent - 1, baseline + 0.5, baseline_days / (baseline_days + recent_days)))


# ── Sentiment ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MixComparison:
    """Two periods compared with the source mix held fixed.

    ``current`` and ``previous`` cover only the sources present in both periods.
    With no shared source they are the plain averages, and ``change`` is None.
    """

    current: float | None
    previous: float | None
    change: float | None
    n_current: int
    n_previous: int
    excluded_sources: tuple[str, ...]


Groups = dict[str, np.ndarray]    # source → scores


def _clean(groups: dict[str, Sequence[float]]) -> Groups:
    arrays = {s: np.asarray(v, dtype=float) for s, v in groups.items()}
    arrays = {s: a[~np.isnan(a)] for s, a in arrays.items()}
    return {s: a for s, a in arrays.items() if a.size}


def _plain_mean(groups: Groups) -> float | None:
    return float(np.concatenate(list(groups.values())).mean()) if groups else None


def compare_fixed_mix(current: dict[str, Sequence[float]], previous: dict[str, Sequence[float]]) -> MixComparison:
    """Average within each source, then combine with the same weights in both periods.

    A source missing from either period is left out and named in the result, so a
    blocked scraper cannot look like customers changing their mind.
    """
    cur, prev = _clean(current), _clean(previous)
    shared = sorted(set(cur) & set(prev))
    if not shared:
        return MixComparison(
            _plain_mean(cur), _plain_mean(prev), None,
            sum(a.size for a in cur.values()), sum(a.size for a in prev.values()),
            tuple(sorted(set(cur) | set(prev))) if cur and prev else (),
        )
    weights = np.array([cur[s].size + prev[s].size for s in shared], dtype=float)
    weights /= weights.sum()
    now = float(weights @ [cur[s].mean() for s in shared])
    before = float(weights @ [prev[s].mean() for s in shared])
    return MixComparison(
        now, before, now - before,
        sum(cur[s].size for s in shared), sum(prev[s].size for s in shared),
        tuple(sorted(set(cur) ^ set(prev))),
    )


def sentiment_change_pvalue(
    current: dict[str, Sequence[float]],
    previous: dict[str, Sequence[float]],
    *,
    drop_only: bool = False,
    permutations: int = PERMUTATIONS,
) -> float | None:
    """Permutation p-value for the fixed-mix change; None when there is too little data.

    Scores are shuffled between periods *within* each source, so differences
    between sources never count as change. The seed is fixed: the same reviews
    always give the same answer.
    """
    observed = compare_fixed_mix(current, previous)
    if observed.change is None or min(observed.n_current, observed.n_previous) < MIN_SENTIMENT_REVIEWS:
        return None

    cur, prev = _clean(current), _clean(previous)
    shared = sorted(set(cur) & set(prev))
    total = observed.n_current + observed.n_previous
    rng = np.random.default_rng(0)
    diffs = np.zeros(permutations)
    for s in shared:
        pool = np.concatenate([cur[s], prev[s]])
        k = cur[s].size
        shuffled = rng.permuted(np.tile(pool, (permutations, 1)), axis=1)
        gap = shuffled[:, :k].mean(axis=1) - shuffled[:, k:].mean(axis=1)
        diffs += pool.size / total * gap

    slack = 1e-12                    # equal up to rounding counts as "at least as extreme"
    extreme = diffs <= observed.change + slack if drop_only else np.abs(diffs) >= abs(observed.change) - slack
    return float((extreme.sum() + 1) / (permutations + 1))


def sentiment_trend(change: float | None, pvalue: float | None, alpha: float = SENTIMENT_ALPHA) -> str:
    """rising / declining / stable / insufficient_data for a sentiment comparison."""
    if change is None or pvalue is None:
        return INSUFFICIENT
    if pvalue > alpha or abs(change) < MIN_SENTIMENT_MOVE:
        return STABLE
    return RISING if change > 0 else DECLINING


# ── Ranking ───────────────────────────────────────────────────────────────────


def shrink(mean: float, n: int, overall_mean: float, prior_n: int = SEVERITY_PRIOR_REVIEWS) -> float:
    """Pull a small group's mean towards the overall mean; large groups barely move."""
    return (n * mean + prior_n * overall_mean) / (n + prior_n)


def rate_interval(successes: int, total: int) -> tuple[float, float] | None:
    """95% Jeffreys interval for a rate, or None without data. 3 of 5 gives 21% to 91%."""
    if total <= 0:
        return None
    tail = (1 - WIN_RATE_CONFIDENCE) / 2
    failures = total - successes
    low = 0.0 if successes == 0 else float(beta.ppf(tail, successes + 0.5, failures + 0.5))
    high = 1.0 if failures == 0 else float(beta.ppf(1 - tail, successes + 0.5, failures + 0.5))
    return low, high
