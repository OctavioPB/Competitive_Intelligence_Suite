# 0006: Measure output quality on labelled real reviews

- **Status:** Accepted. Tools built; no reviews labelled yet, so there is no baseline score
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

## Implementation notes

- **What exists:** `scripts/label_reviews.py` makes a spreadsheet and stores the filled-in labels; `scripts/run_eval.py` scores the pipeline, the extractor of [0007](0007-aspect-level-opinions.md), search and Ask. The instructions for labellers are in [`evaluation/GUIDELINES.md`](../../evaluation/GUIDELINES.md).
- **What is missing needs people:** 200 to 300 labelled reviews, 50 of them by a second person, and 40 to 50 questions. The database available while building this had no real reviews to sample.
- **Sampling changed.** The decision says to sample across competitors, sources and ratings. The sheet takes the same number of reviews per competitor, at random within each. Forcing quotas by source or rating would bias the corrected shares, which need a plain random sample.
- **The split follows the review's hash:** 40% tuning, 60% final. Nobody can move a review from one to the other.
- **Annotators are codes** such as `a1`, because label files go into git. The first code by name is the reference.
- **Scores:** F1 on aspects, F1 on aspect and polarity together, and the share of reviews whose overall polarity is right. Intervals come from 2,000 resamples of the reviews with a fixed seed, so a saved run always scores the same.
- **The current pipeline can name only one aspect per review,** so it starts with a handicap on reviews with several opinions. That is the limitation being measured, not an unfair test.
- **A refusal is an answer without citations.** That is how unanswerable questions are scored; read the printed answers as well.
- **Corrected shares** (PPI++) need 50 labelled reviews of a competitor. In 200 simulated studies with a biased model, the interval held the true value more than 90% of the time and was over 20% narrower than labels alone.
