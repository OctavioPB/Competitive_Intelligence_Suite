# 0003: Trends and alerts must pass a statistical test

- **Status:** Accepted (2026-12-21)
- **Date:** 2026-12-21
- **Research:** [1.3](../RESEARCH.md#13-most-trend-arrows-are-noise), [2.3](../RESEARCH.md#23-better-change-detection)

## Context

A topic is "rising" when mentions grow by more than 10%, even from 2 to 3. In simulation, a topic averaging 10 mentions a month with no real change gets an arrow 82% of the time. On the demo data 14 of 23 topics show an arrow, and one survives a test that accounts for review volume. The spike and sentiment alerts have the same weakness.

## Decision

One shared module holds these tests. Pain Points, What Changed, Compare, the digest and alerts all use it.

| Signal | Rule |
|---|---|
| Topic trend | Compare the topic's *share* of reviews. With `x` mentions now, `y` before, and totals `N1`, `N2`, run an exact test of `x` against Binomial(`x + y`, `N1 / (N1 + N2)`) |
| Several topics | Benjamini–Hochberg correction within each competitor, at 10% |
| Too little data | Fewer than 10 mentions across both windows: no test |
| Review spike | Compare the 7-day count with a negative binomial (`r = b + 0.5`, `p = 30/37`), where `b` is the 30-day baseline count. Alert below 1% |
| Sentiment drop | Compare the two windows' means with a permutation test. Needs at least 10 reviews in each |

**What users see.** Four states: rising, declining, no clear change, not enough data. The API adds `insufficient_data` to `trend_direction`. `stable` stays as the value for "no clear change", because failing a test does not prove stability.

**Ranking.** Pain points are ordered by a severity shrunk towards the competitor's average, so a handful of reviews cannot top the list. The table still shows the raw count.

**Tuning.** Thresholds are named constants. Alert thresholds are set by simulating daily checks, aiming for about one false alert per competitor per quarter for each signal type. The 1% figure above is per check, and overlapping daily windows make the yearly rate higher.

**Later.** Add a weekly CUSUM if slow declines are being missed, and e-detectors only if the number of monitored signals makes simulation-based tuning unworkable. Neither is needed now.

## Alternatives

- **Raise the threshold to 50%.** Rejected: still ignores sample size.
- **Require a minimum count only.** Rejected: at 100 mentions a month, noise still produces an arrow 48% of the time.
- **Start with e-detectors.** Deferred: stronger guarantees, but harder to explain and maintain.

## Consequences

- Far fewer arrows and alerts. Explain this in the UI, or it will look broken.
- Real changes in small topics will be missed. At 10 mentions a month, even a doubling is caught only about 37% of the time by an uncorrected test, and less after correction. Longer windows are the remedy.
- Several existing tests assert the old rule, for example "10 vs 5 is rising" and "3 vs 0 is rising". They must change on purpose.
- Real reviews arrive in bursts, which these tests do not model. Expect more false alarms than in simulation.

## Acceptance

- A simulation test with a fixed seed confirms the false-alarm rate stays under target.
- The seeded Salesforce crisis still triggers its alerts.
- HubSpot's "Custom / Enterprise / Attribution" no longer shows as rising.
