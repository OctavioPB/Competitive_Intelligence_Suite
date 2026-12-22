# 0012: Build the switching map only if enough comparisons exist

- **Status:** Proposed. Not built: waits for the count below
- **Date:** 2026-12-21
- **Research:** [3.2](../RESEARCH.md#32-head-to-head-and-switching-map)

## Context

Reviews sometimes say "we moved from X to Y because…". Collected, these would show who wins customers from whom and why. Explicit comparisons are known to be rare in ordinary reviews, and inferring implicit ones still works poorly.

## Decision

1. **Count first.** In real reviews, find mentions of other tracked competitors and read 100 of them. Record the number of usable comparisons per pair here.
2. **Take the data from `review_opinions`** ([0007](0007-aspect-level-opinions.md)), kinds `switch` and `comparison`. No separate extraction.
3. **Let the evidence choose the display:**

| Comparisons for a pair | Shown |
|---|---|
| Under 30 | Quotes and raw counts |
| 30 or more | Preference share with an interval |
| 30 or more per pair, with the pairs connected | A Bradley–Terry ranking with uncertainty, per aspect |

4. **Count each author once** per pair and aspect.
5. **Use explicit statements only.** Do not infer a preference from two separate reviews.
6. State the direction and period, and call them "reported switches", never "market share".

## Alternatives

- **Always fit the ranking.** Rejected: a ranking from 5 comparisons looks precise and is not.
- **Infer switches from ratings of two products.** Rejected: research reports modest accuracy.
- **Buy install-base data.** Out of scope, though more representative. Reconsider if this feature proves popular.

## Consequences

- The feature may ship as a list of quotes, which is still useful to a rep.
- People who switched and then wrote a review are not typical customers.
- 30 is a practical starting point, not a standard.

## Acceptance

- The count from step 1 is recorded before any interface work.
- A fixture with known switches produces the right direction for "from X to Y" and "to Y from X".

## Implementation notes

- Not started. The first step is counting comparisons in real reviews, which needs real reviews in the database and the extractor of [0007](0007-aspect-level-opinions.md) adopted.
