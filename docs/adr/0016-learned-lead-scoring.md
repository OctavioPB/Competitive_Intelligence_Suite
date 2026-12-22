# 0016: Learn lead scores from outcomes once there are enough

- **Status:** Proposed, deferred to stage 4
- **Date:** 2026-12-21
- **Research:** [3.7](../RESEARCH.md#37-learned-lead-scoring)

## Context

Urgency is a sum of hand-set weights, never compared with results. Phrase matching also misfires: "leaving" matches "leaving a review". The pipeline already records what happened to each lead.

## Decision

1. **Record stage history now.** Only the latest stage is stored today, so past transitions are lost. Add a table with lead, stage, time and user. This part should not wait.
2. **Classify intent** for leads that contain text: evaluating, complaining, already switched, irrelevant. Validate the output as in [0005](0005-structured-llm-responses.md).
3. **Keep the hand-set score** until there are at least 100 finished leads, including 30 that became opportunities.
4. **Then fit a regularised logistic regression** and calibrate it. Test it on later leads than it was trained on.
5. **Switch only if it ranks later leads better** than the hand-set score.
6. **Show the main reasons** for each score.
7. **Contact some lower-scored leads at random,** so the model can learn from more than its own choices.
8. **Exclude sample leads and personal characteristics** from training.

Train on first-party leads ([0002](0002-replace-reddit-leads.md)). Reddit outcomes describe a different population.

## Alternatives

- **Gradient boosting or a neural network.** Rejected at this volume: likely to overfit, and harder to explain.
- **Ask Claude for a score.** Rejected: not calibrated, and it can change between model versions.
- **Adjust the weights by hand.** Acceptable meanwhile, but still a guess.

## Consequences

- "Contacted" depends on the rep's choice, not on the lead's quality. Train on "opportunity".
- Reps must keep stages up to date, or the labels are wrong.
- 100 and 30 are practical minimums. Uncertainty will still be large.

## Reconsider when

The counts in step 3 are reached. Step 1 can be accepted separately today.
