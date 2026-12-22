"""Scores with intervals (ADR 0006). Pure functions: the same input always gives the same score."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

RESAMPLES = 2000
_SEED = 20261221
MIN_LABELS_FOR_CORRECTION = 50
_Z95 = 1.959964

Interval = tuple[float, float]


def f1(pairs: Sequence[tuple[set, set]]) -> float:
    """Micro F1 over (expected, found) sets, one pair per review. 1.0 when both are always empty."""
    hits = sum(len(e & f) for e, f in pairs)
    size = sum(len(e) + len(f) for e, f in pairs)
    return 2 * hits / size if size else 1.0


def mean(values: Sequence[float]) -> float:
    return float(np.mean(values)) if len(values) else math.nan


def _resamples(n: int) -> np.ndarray:
    return np.random.default_rng(_SEED).integers(0, n, size=(RESAMPLES, n))


def interval(items: Sequence[Any], score: Callable[[list], float]) -> Interval:
    """95% bootstrap interval, resampling reviews."""
    values = [score([items[i] for i in picks]) for picks in _resamples(len(items))]
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def difference(a: Sequence[Any], b: Sequence[Any], score: Callable[[list], float]) -> tuple[float, Interval]:
    """score(b) - score(a) on the same reviews, with its interval. Each resample draws the same reviews for both."""
    if len(a) != len(b):
        raise ValueError("Both systems must be scored on the same reviews")
    values = [score([b[i] for i in picks]) - score([a[i] for i in picks]) for picks in _resamples(len(a))]
    low, high = np.percentile(values, [2.5, 97.5])
    return score(list(b)) - score(list(a)), (float(low), float(high))


def kappa(a: Sequence[Any], b: Sequence[Any]) -> float:
    """Cohen's kappa: agreement beyond what chance gives. 1.0 when both use one identical label throughout."""
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    expected = sum((list(a).count(c) / n) * (list(b).count(c) / n) for c in set(a) | set(b))
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def corrected_share(human: Sequence[float], model: Sequence[float], unlabelled: Sequence[float]) -> tuple[float, Interval] | None:
    """Share estimated from a few human labels and many model labels (PPI++, arXiv 2311.01453).

    Args:
        human: 0/1 labels by people, on a random sample.
        model: The model's 0/1 on the same reviews.
        unlabelled: The model's 0/1 on the reviews nobody labelled.

    The weight given to the model is tuned, so a useless model leaves the plain
    human share. None below MIN_LABELS_FOR_CORRECTION, where the normal
    approximation behind the interval is not reliable.
    """
    y, f, g = (np.asarray(v, dtype=float) for v in (human, model, unlabelled))
    n, m = len(y), len(g)
    if n < MIN_LABELS_FOR_CORRECTION or m == 0:
        return None
    variance = float(np.var(np.concatenate([f, g]), ddof=1))
    weight = 0.0
    if variance > 0:
        weight = float(np.clip(np.cov(y, f, ddof=1)[0, 1] / ((1 + n / m) * variance), 0, 1))
    estimate = float(y.mean() + weight * (g.mean() - f.mean()))
    error = math.sqrt(float(np.var(y - weight * f, ddof=1)) / n + weight**2 * float(np.var(g, ddof=1) if m > 1 else 0) / m)
    return estimate, (max(0.0, estimate - _Z95 * error), min(1.0, estimate + _Z95 * error))


def recall(expected: set, found: Sequence[Any]) -> float:
    return len(expected & set(found)) / len(expected)


def best_cutoff(answerable: Sequence[float], unanswerable: Sequence[float]) -> tuple[float, float] | None:
    """(cut-off, balanced accuracy) that best separates top scores of answerable and unanswerable questions."""
    if not answerable or not unanswerable:
        return None

    def accuracy(cut: float) -> float:
        return (mean([s >= cut for s in answerable]) + mean([s < cut for s in unanswerable])) / 2

    values = sorted({*answerable, *unanswerable})
    cuts = [(a + b) / 2 for a, b in zip(values, values[1:])] or values
    best = max(cuts, key=accuracy)
    return best, accuracy(best)
