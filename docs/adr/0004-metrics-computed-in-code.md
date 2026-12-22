# 0004: Code computes every metric, over a stated population

- **Status:** Accepted (2026-12-21)
- **Date:** 2026-12-21
- **Research:** [1.4](../RESEARCH.md#14-smaller-correctness-fixes), [2.5](../RESEARCH.md#25-source-mix-and-selection-bias-controls)

## Context

Several numbers do not mean what their labels say:

- Claude, not code, calculates churn percentages.
- Churn "worsening" describes how negative reviews are, not whether they are getting worse.
- Praise counts as pain. Two demo "pain points" contain no negative reviews at all ("Excellent / Outstanding / Highly" and "Genuine differentiator"), and Win/Loss treats them as complaints.
- News articles are averaged into customer sentiment in the timeline. The digest excludes them.
- If a source is blocked for a week, average sentiment moves although no customer changed their mind.

## Decision

1. **The model classifies and writes; code counts.** No percentage, count, trend or delta shown to a user comes from model output. For churn, Claude maps topics to categories, and SQL does the rest.
2. **"Customer reviews" has one definition:** every source except `newsapi`. It lives in one place. News keeps its own uses: event markers and alerts.
3. **A complaint is a negative review:** a rating of 3 or lower or, with no rating, a sentiment score below 0. Pain Points and Win/Loss count only these. [0007](0007-aspect-level-opinions.md) later replaces this rule.
4. **Trends compare two periods,** using [0003](0003-statistical-evidence-for-trends-and-alerts.md).
5. **Period comparisons hold the source mix fixed.** Average within each source, then combine with the same weights in both periods. A source missing from either period is left out, and the UI says so.
6. **Wording matches the evidence.** Write "of reviewers who complained", never "of customers" or "of churners".

This also covers two bugs: the first review's `sentiment_delta` must be 0, and news keywords must match whole words.

## Alternatives

- **Correct for selection bias with a statistical model.** Rejected: there is no unbiased sample to calibrate against. Stating the limit is more honest.
- **Use star ratings instead of sentiment.** Rejected as the only measure: some sources have no rating.
- **Keep model-computed percentages and validate the total.** Rejected: numbers can add up to 100 and still be wrong.

## Consequences

- Displayed numbers will change. Record the date, so nobody reads the correction as a market shift.
- Stored churn results use the old method and must be regenerated.
- A mixed 3-star review counts as a complaint. That is a known simplification until 0007.

## Acceptance

- A test that removes one source from the later period leaves reported sentiment unchanged when each remaining source is unchanged.
- A topic made only of 5-star reviews never appears as a pain point.
- Churn percentages match a direct SQL count.
