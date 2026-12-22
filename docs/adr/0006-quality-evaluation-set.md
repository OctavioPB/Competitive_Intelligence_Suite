# 0006: Measure output quality on labelled real reviews

- **Status:** Proposed
- **Date:** 2026-12-21
- **Research:** [2.2](../RESEARCH.md#22-labelled-evaluation-set-with-error-corrected-estimates)

## Context

The test suite checks that code runs correctly. Nothing measures whether sentiment, topics or answers are right. Decisions 0005, 0007 and 0008 all need that evidence. The demo data cannot provide it, because it is synthetic.

## Decision

1. **Label 200 to 300 real reviews** for aspect, polarity, kind (complaint, praise, wish, switch, comparison) and quote. Sample across competitors, sources and ratings.
2. **Have two people label at least 50 of them.** If people disagree often, fix the guidelines before judging a model.
3. **Write 40 to 50 questions for Ask,** with the reviews that answer them. Include counting questions and some with no answer.
4. **Split the labels** into a tuning part and a final part that is not used while adjusting prompts.
5. **Store labels, not reviews, in git.** Each label file refers to a hash of the review text. The text stays in the local database, because it belongs to its authors and may contain personal data. Quotes are stored as character positions.
6. **Run it by hand** with `scripts/run_eval.py`. It is not part of `pytest`, which must never call the API. It shows the estimated cost and asks before spending.
7. **Report uncertainty.** Every score comes with an interval, and two systems are compared on the same reviews.

**Corrected estimates.** For headline shares such as "38% of complaints are about pricing", use prediction-powered inference (PPI++) to combine human labels with model labels. Show the interval only when the labels include enough reviews from that competitor and period. Until then, show the plain count.

## Alternatives

- **Let a stronger model produce the labels.** Rejected as the reference: it would measure agreement between models. It may suggest labels that a person then confirms.
- **Use a public benchmark.** Rejected as the only test: most cover restaurants and laptops, not business software.
- **Commit the review text.** Rejected for the privacy and ownership reasons above.

## Consequences

- Someone has to do the labelling. It is the main cost, and it cannot be automated away.
- The evaluation needs a database containing the labelled reviews, so a fresh clone cannot run it. The script must say which reviews are missing.
- Labels age. Add recent reviews when sources or competitors change.

## Acceptance

- The current pipeline has a recorded baseline score.
- Running the evaluation twice on stored outputs gives identical scores.
- The script refuses to report results from synthetic reviews as real quality.
