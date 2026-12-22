# 0001: Show a customer quote only if code finds it in a stored review

- **Status:** Accepted (2026-12-21)
- **Date:** 2026-12-21
- **Research:** [1.1](../RESEARCH.md#11-battlecard-quotes-are-invented)

## Context

Battlecards ask Claude for a `proof_quote` that "must feel authentic", but the prompt does not contain the reviews behind the pain points. Churn Intelligence sends short fragments and never checks what comes back. Both are displayed as customer quotes, and reps may repeat them to buyers.

## Decision

A quote is shown only when code has confirmed it is an exact excerpt of a stored review.

1. The prompt includes candidate reviews for each pain point, each with its `review_id`.
2. Claude returns a `review_id` and the quoted text.
3. A shared helper, used by every module, checks that:
   - the review was among those sent, and belongs to the same competitor;
   - the quote is a substring of the review, after normalising whitespace and quote marks only;
   - the quote is at least 20 characters long.
4. A quote that fails is dropped. The objection stays, without a quote.
5. The stored quote carries the review's source, date, rating and `is_synthetic`. The UI and exports show them.
6. Cards and churn results saved before this change have no `review_id`. Their quotes are hidden until regenerated.

`proof_quote` remains a string, so existing readers keep working. New fields sit beside it.

## Alternatives

- **Ask the model to quote accurately.** Rejected: it lowers the error rate but proves nothing.
- **Use the API's citations feature.** Rejected here: it cannot be combined with structured outputs, which these modules need ([0005](0005-structured-llm-responses.md)). It suits Ask ([0008](0008-ask-retrieval-modes.md)).
- **Have a second model check quotes.** Rejected: a string comparison is free and certain.
- **Fuzzy matching.** Rejected: "almost what they said" is not a quote.

## Consequences

- Some objections will have no quote. That is accurate, and it shows where evidence is thin.
- Prompts get longer and cost slightly more.
- The demo battlecards in `scripts/seed_demo_db.py` contain hand-written quotes. They must be replaced with excerpts from the seeded reviews.
- This proves that a reviewer wrote the words, not that the reviewer was genuine or typical.

## Acceptance

- A test where the model returns an invented quote ends with no quote on the card.
- A test covers a real quote attributed to the wrong review or competitor.
- The battlecard page, Markdown export and PDF never print an empty pair of quotation marks.
