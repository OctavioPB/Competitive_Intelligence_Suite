"""Measurements reported in chapters 13 and 14 of the thesis. Simulations and a read-only look at a demo database.

    python docs/thesis/measurements.py [path/to/demo.db]

The database is opened read-only. Seeds are fixed, so the simulated figures repeat exactly.
Sample data shows how the methods behave, never what the market looks like.
"""

import sqlite3
import sys
from pathlib import Path

import numpy as np
from scipy.stats import beta, nbinom, spearmanr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evaluation.scoring import corrected_share
from modules.evidence_stats import classify_trends, rate_interval, share_change_pvalue
from modules.quotes import find_excerpt
from utils.llm import drop_unsupported_statistics

MOVED = {"rising", "declining"}


def exact(hits: int, n: int) -> str:
    low = 0.0 if hits == 0 else beta.ppf(0.025, hits, n - hits + 1)
    high = 1.0 if hits == n else beta.ppf(0.975, hits + 1, n - hits)
    return f"{hits}/{n} = {hits / n:.1%} [{low:.1%}, {high:.1%}]"


def old_arrow(now: np.ndarray, before: np.ndarray) -> np.ndarray:
    """The rule before ADR 0003: any change above 10%."""
    change = (now - before) / np.maximum(before, 1)
    return np.where(before == 0, now > 0, np.abs(change) > 0.10)


def trends() -> None:
    print("\n1. Topic trends: 8 topics per competitor, 2,000 simulated competitors")
    rng = np.random.default_rng(10)
    for rate in (5, 10, 20, 50, 100):
        now, before = rng.poisson(rate, (2000, 8)), rng.poisson(rate, (2000, 8))
        results = [classify_trends(list(zip(a.tolist(), b.tolist())), int(a.sum()), int(b.sum())) for a, b in zip(now, before)]
        arrows = sum(t in MOVED for r in results for t in r)
        screens = sum(bool(MOVED & set(r)) for r in results)
        doubled = now.copy()
        doubled[:, 0] = rng.poisson(2 * rate, 2000)
        found = sum(
            classify_trends(list(zip(a.tolist(), b.tolist())), int(a.sum()), int(b.sum()))[0] == "rising"
            for a, b in zip(doubled, before)
        )
        print(f"  {rate:>3}/month  old rule arrows {old_arrow(now, before).mean():.1%} | new arrows {arrows / 16000:.2%}"
              f" | screens with any false arrow {screens / 2000:.1%} | a doubling is found {found / 2000:.1%}")


def spikes() -> None:
    print("\n2. Review spikes: daily checks for 91 days, 3,000 runs, alerts more than 7 days apart count as new")
    rng = np.random.default_rng(11)
    for rate in (3, 12, 30, 60, 120):
        daily = rng.poisson(rate / 30, (3000, 128))
        total = np.hstack([np.zeros((3000, 1)), daily.cumsum(1)])
        ends = np.arange(38, 129)
        recent, base = total[:, ends] - total[:, ends - 7], total[:, ends - 7] - total[:, ends - 37]
        new = (recent > 0) & (nbinom.sf(recent - 1, base + 0.5, 30 / 37) < 0.01)
        old = (base > 0) & (recent / 7 > 2 * base / 30)

        def episodes(hits: np.ndarray) -> float:
            count = 0
            for row in hits:
                days = np.flatnonzero(row)
                count += len(days) and 1 + int((np.diff(days) > 7).sum())
            return count / len(hits)

        print(f"  {rate:>3}/month  old rule {episodes(old):.2f} false alerts per quarter | new {episodes(new):.2f}")


def guards(db: sqlite3.Connection) -> None:
    print("\n3. Quote check on excerpts of stored reviews")
    rng = np.random.default_rng(12)
    texts = [" ".join(t.split()) for (t,) in db.execute("SELECT DISTINCT review_text FROM reviews WHERE source != 'newsapi'")]
    kept = {"exact": 0, "one word changed": 0, "one word removed": 0, "two reviews spliced": 0, "other review": 0}
    runs = 2000
    for _ in range(runs):
        text, other = (texts[i] for i in rng.choice(len(texts), 2, replace=False))
        words, others = text.split(), other.split()
        size = min(len(words) - 1, int(rng.integers(8, 16)))
        at = int(rng.integers(0, len(words) - size + 1))
        part = words[at:at + size]
        middle = size // 2
        kept["exact"] += find_excerpt(" ".join(part), text) is not None
        kept["one word changed"] += find_excerpt(" ".join(part[:middle] + ["really"] + part[middle + 1:]), text) is not None
        kept["one word removed"] += find_excerpt(" ".join(part[:middle] + part[middle + 1:]), text) is not None
        kept["two reviews spliced"] += find_excerpt(" ".join(part[:middle] + others[:6]), text) is not None
        kept["other review"] += find_excerpt(" ".join(part), other) is not None and " ".join(part) not in other
    for name, n in kept.items():
        print(f"  {name:<20} kept {exact(n, runs)}")

    print("\n4. Invented figures in prose; the data says 12 of 40 complaints, 30%")
    prompt = "12 of 40 complaints mention pricing (30%)."
    probes = [
        "Pricing drives 45% of complaints.", "Pricing drives 45 percent of complaints.", "57 reviewers complained about pricing.",
        "57 customers complained about pricing.", "Nearly half of reviewers complain about pricing.", "One in three reviewers mention pricing.",
        "Complaints about pricing doubled this month.", "Pricing complaints are up 3x.", "Two thirds of complaints are about pricing.",
        "Buyers save $400 a month by switching.", "Fifty-seven reviewers complained about pricing.", "The average rating fell to 2.1.",
    ]
    for text in probes:
        print(f"  {'removed' if not drop_unsupported_statistics(text, prompt) else 'KEPT   '}  {text}")


def demo(db: sqlite3.Connection) -> None:
    print("\n5. Demo database (sample data)")
    customer = "source != 'newsapi'"
    window = "date > date((SELECT MAX(date) FROM processed_reviews WHERE competitor_name = p.competitor_name), '{} days')"
    now, both = window.format("-30"), window.format("-60")
    old = new = topics = 0
    for (name,) in db.execute("SELECT DISTINCT competitor_name FROM processed_reviews ORDER BY 1").fetchall():
        rows = db.execute(
            f"SELECT topic_label, SUM({now}), SUM({both}) - SUM({now}) FROM processed_reviews p "
            f"WHERE competitor_name = ? AND {customer} GROUP BY 1", (name,)).fetchall()
        n1, n2 = sum(r[1] for r in rows), sum(r[2] for r in rows)
        rows = [r for r in rows if r[0] not in ("misc", "insufficient_data")]
        states = classify_trends([(r[1], r[2]) for r in rows], n1, n2)
        arrows = int(old_arrow(np.array([r[1] for r in rows]), np.array([r[2] for r in rows])).sum())
        topics, old, new = topics + len(rows), old + arrows, new + sum(s in MOVED for s in states)
        print(f"  {name:<11} reviews {n1} now, {n2} before | {len(rows)} topics | old arrows {arrows} | "
              + ", ".join(f"{s} {states.count(s)}" for s in sorted(set(states))))
        for r, s in zip(rows, states):
            if s in MOVED:
                print(f"      {s}: {r[0]} {r[2]} -> {r[1]}, p = {share_change_pvalue(r[1], r[2], n1, n2):.5f}")
    print(f"  total: {topics} topics, {old} arrows before, {new} now")
    rated = db.execute(f"SELECT rating, sentiment_score FROM processed_reviews WHERE rating IS NOT NULL AND {customer}").fetchall()
    stars, score = np.array(rated).T
    rho = spearmanr(stars, score)
    print(f"  sentiment against stars: Spearman {rho.statistic:.2f}, n = {len(rated)}")
    for low, high in ((1, 2), (2, 3), (3, 4), (4, 5.01)):
        part = score[(stars >= low) & (stars < high)]
        print(f"    {low} to under {high:g} stars: n = {len(part)}, positive score {exact(int((part > 0).sum()), len(part))}")


def small_samples() -> None:
    print("\n6. Win rates, 95% Jeffreys interval")
    for won, total in ((3, 5), (6, 10), (12, 20), (30, 50)):
        low, high = rate_interval(won, total)
        print(f"  {won}/{total} = {won / total:.0%} [{low:.0%}, {high:.0%}]")

    print("\n7. Corrected share (PPI++): true share 30%, 1,000 unlabelled reviews, 1,000 studies")
    rng = np.random.default_rng(13)
    for labels in (50, 80, 150, 300):
        covered = plain = said = 0
        width, alone = [], []
        for _ in range(1000):
            truth = rng.random(labels + 1000) < 0.30
            model = np.where(truth, rng.random(truth.size) < 0.95, rng.random(truth.size) < 0.15)
            _, (low, high) = corrected_share(truth[:labels], model[:labels], model[labels:])
            covered += low <= 0.30 <= high
            width.append(high - low)
            half = 1.96 * truth[:labels].std(ddof=1) / labels**0.5
            plain += abs(truth[:labels].mean() - 0.30) <= half
            alone.append(2 * half)
            said += model.mean()
        print(f"  {labels:>3} labels: model alone says {said / 1000:.1%} | corrected covers {covered / 1000:.1%}, width {np.mean(width):.3f}"
              f" | labels alone cover {plain / 1000:.1%}, width {np.mean(alone):.3f}")


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "rivalsense_demo.db").resolve()
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    trends()
    spikes()
    guards(connection)
    demo(connection)
    small_samples()
