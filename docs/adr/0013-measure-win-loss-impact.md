# 0013: Record who gave each deal reason, and measure battlecard impact

- **Status:** Accepted (2026-12-21). Decisions 1 to 5 are built; 6 and 7 wait for deals.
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

## Implementation notes

- **Both reasons fit in one deal row.** `reason_source` says who gave the main reason. When the buyer's is added to a deal logged by a rep, it goes into two extra columns and the rep's stays. Readings use the buyer's.
- **Below the minimum, percentages are hidden,** not only the readings. The table shows "3 of 5".
- **The win rate is coloured** red or green only when its interval lies entirely on one side of 50%.
- **Battlecard usage logging is off** until `BATTLECARD_USAGE_LOG=true`. It stores the user's email, because the rollout test must know which team used a card. The app shows only totals per version, and the battlecard page tells users that opening is recorded. Check local employment rules before turning it on.
- **Sample deals cannot receive a buyer's reason** in the UI.
- **Decision 6 is a process, not code.** It needs improved cards, a list of teams and a manager's agreement. The log above supplies the data.
- **Decision 7 waits** for 20 closed deals per competitor. No model was written in advance, because nothing could test it.
