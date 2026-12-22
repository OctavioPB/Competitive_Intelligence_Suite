# 0014: Report event impact as an estimate against controls

- **Status:** Proposed. Not built: waits for data
- **Date:** 2026-12-21
- **Research:** [3.5](../RESEARCH.md#35-impact-of-competitor-events)

## Context

The Sentiment Timeline places events above the curve and leaves readers to assume that one caused the other. Users want to know whether a price rise or an outage really changed customer opinion.

## Decision

1. **Compare the affected competitor with controls:** other companies in the category that had no similar event. Track 8 to 10. They are marked as controls and appear nowhere else in the product.
2. **Use a weekly complaint share** for the relevant aspect, with a fixed source mix ([0004](0004-metrics-computed-in-code.md)).
3. **Start simple:** difference-in-differences with an interval. Move to synthetic difference-in-differences or Bayesian structural time series only if the simple version misleads.
4. **Always run a check with fake dates and unaffected companies.** If it finds similar "effects", report no conclusion.
5. **Show nothing** with under 26 weeks before the event, under 4 weeks after it, or fewer than 5 usable controls.
6. **Say "consistent with",** never "caused".

## Alternatives

- **Before/after only.** Rejected as a conclusion: it credits every market-wide change to the event. It is acceptable as a labelled chart.
- **Use only the three current competitors as controls.** Rejected: too few, and direct rivals may be affected by the same event.
- **Ask Claude to judge the impact.** Rejected: it would produce a persuasive story, not a measurement.

## Consequences

- Collecting data for control companies costs time and API usage. That is the main reason to defer.
- Most events will end with "no clear effect".
- The cut-offs are starting points and should be tested by simulation.

## Reconsider when

[0007](0007-aspect-level-opinions.md) is live, at least 26 weeks of real reviews exist, and a user has asked this question about a real event.

## Implementation notes

- Not started. It needs a longer history of real reviews than any database here holds, and comparable topics across competitors from [0007](0007-aspect-level-opinions.md).
