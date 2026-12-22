# 0013: Record who gave each deal reason, and measure battlecard impact

- **Status:** Proposed
- **Date:** 2026-12-21
- **Research:** [3.4](../RESEARCH.md#34-winloss-that-measures-impact)

## Context

Win/Loss readings depend on reasons typed in by reps. A vendor of buyer interviews reports that reps are often wrong; its figures have no published method, but the risk is clear. Win rates also appear without uncertainty. With 3 wins in 5 deals the plausible range is 21% to 91%, and "60%" hides that. Nothing shows whether battlecards help.

## Decision

1. **Add `reason_source` to deals:** `rep` or `buyer`. Existing rows become `rep`. If both exist for a deal, keep both; readings use the buyer's.
2. **Show how many reasons came from buyers.** Do not mix the two silently.
3. **Show every win rate with a 95% interval** (Jeffreys), and the number of deals.
4. **Require 10 lost deals before a "lost" reading** (contested, strength), 10 won deals before "proven", and 10 of each before "untapped". Below that, show counts only.
5. **Log battlecard use:** competitor, version, user and time, optionally linked to a deal. Tell users that this is recorded, and do not rank individuals by it.
6. **Measure impact by staggered rollout.** Give teams or competitors improved cards at randomly chosen start dates, and compare. Decide the outcome and the analysis before starting.
7. **Fit a hierarchical Bayesian model** only when there are at least 20 closed deals per competitor. Before that, report intervals.

Collecting reasons directly from buyers through a form needs a public endpoint. That is a separate decision.

## Alternatives

- **Compare deals where the card was opened with the rest.** Rejected as proof: reps may open cards for harder deals.
- **Randomise per deal.** Rejected: reps talk to each other, and withholding help deal by deal will not be accepted.
- **Import reasons from the CRM.** Useful for volume, but they are still rep reasons and must be labelled so.

## Consequences

- Many teams will see "not enough deals" for months. That is the true state of the evidence.
- A rollout test needs management support and patience.
- Usage logging involves employee data. Check local rules before enabling it.

## Acceptance

- Existing deals migrate with `reason_source = 'rep'`, and totals do not change.
- No win rate appears without its interval and count.
- The demo, with 12 sample deals, shows counts and not readings.
