# 0007: Store opinions per aspect, on a shared taxonomy

- **Status:** Proposed. The extractor is built and switched off; adoption depends on the evaluation below
- **Date:** 2026-12-21
- **Research:** [2.1](../RESEARCH.md#21-aspect-level-opinion-extraction)
- **Replaces if accepted:** part of [engineering decision 6](../ENGINEERING_DECISIONS.md) ("Claude API used only for generation")

## Context

Each review gets one topic and one score, so mixed reviews average out to neutral. Topics are learned separately per competitor, so they cannot be compared, and retraining can change them. Feature wishes rely on regular expressions, and Win/Loss matches keywords in topic names.

The original design rejected using Claude per review because of cost and speed. At current prices, 10,000 reviews would cost about $1 to $2 with a small model, assuming 700 input and 300 output tokens each.

## Decision

1. Extract every opinion in a review into a new `review_opinions` table: aspect, polarity, kind, optional other product and direction, and a quote. The schema is in the research document.
2. **Use one taxonomy for all competitors and for deals.** Start from the Win/Loss categories. Store it in the database, and let admins edit it.
3. **Verify every quote** with [0001](0001-verified-quotes-only.md). An opinion whose quote fails is not stored.
4. **Allow "other".** Run BERTopic on those opinions to suggest new aspects, which an admin approves. BERTopic becomes a discovery tool.
5. **Process only new or changed reviews.** Replace a review's opinions in one transaction, and record the model and prompt version. Use the Batch API for backfills.
6. **Keep the current pipeline** for running without an API key, for demo mode and in tests. Each module states which method produced its numbers, and never mixes the two in one chart.
7. Move modules over one at a time: Pain Points, then Feature Wishes, Churn, Win/Loss, Compare, What Changed and Battlecards.

## Go or no-go

On the final split of [0006](0006-quality-evaluation-set.md), adopt this only if:

- its polarity and aspect scores are better than the current pipeline's, with an interval that excludes zero difference; and
- at least 95% of returned quotes pass verification.

Compare a small and a larger model, and take the cheaper one unless the larger is clearly better. If neither qualifies, keep the current pipeline with the fixes in [0004](0004-metrics-computed-in-code.md).

## Alternatives

- **Fine-tune a small local model.** Deferred: research supports it, but it needs far more labels than planned. It becomes attractive if review text may not leave the company.
- **Let the model invent topics freely.** Rejected: names drift between runs, and research finds them too general on specialised text.
- **Improve the regular expressions and VADER.** Rejected: neither can separate two opinions in one sentence reliably.

## Consequences

- Competitors become comparable, and deals and reviews share one vocabulary.
- Review text is sent to the API in volume. Check source terms and any customer data policy first.
- History must be backfilled before any trend is shown, or the method change will look like a market change.
- Changing the taxonomy requires reprocessing affected reviews.
- Two pipelines must be maintained.

## Acceptance

- The evaluation result is recorded in this ADR.
- "Great pipeline view, but support takes a week" produces one positive and one negative opinion.
- Reprocessing a review never duplicates its opinions.

## Implementation notes

- **No page uses it.** `modules/opinions.py` and `scripts/extract_opinions.py` can fill `review_opinions`, so that the comparison with the current pipeline is possible. The go or no-go rule above is printed by `scripts/run_eval.py opinions`.
- **To decide:** label the reviews ([0006](0006-quality-evaluation-set.md)), run the evaluation with a small and a larger model on the tuning split, then once on the final split. Record the result here.
- **The taxonomy is the Win/Loss list in code,** shared with deals. Storing it in the database and editing it in Settings waits for adoption, because every change means reprocessing.
- **Also waiting for adoption:** suggesting new aspects from "other", moving modules over, and the Batch API. At about $2 for 10,000 reviews with a small model, half price does not justify a second code path yet.
- **A review is read again** when its text, the model or the prompt changes, so the table never mixes two methods for long. Reviews without any opinion are remembered too.
- **Quotes may be as short as 8 characters here,** against 20 on battlecards. "Great UI" is an opinion, but not a quote worth showing.
- **Only customer reviews are read,** not news.
