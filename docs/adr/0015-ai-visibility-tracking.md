# 0015: Track AI-assistant visibility with a fixed question panel

- **Status:** Proposed. Not built: needs a budget decision
- **Date:** 2026-12-21
- **Research:** [3.6](../RESEARCH.md#36-ai-assistant-visibility-tracker)

## Context

Buyers ask AI assistants which product to choose. Commercial visibility scores exist, but recent studies show they are noisy: the first item differs between two answers to the same prompt 32% of the time, and with 20 questions a mid-visibility brand must move about 18 points to show a real change.

## Decision

If built, it follows these rules:

1. **A fixed panel of at least 50 buyer questions,** written without naming a brand and versioned. Changing the panel starts a new series.
2. **Spend on more questions** before repeated runs.
3. **Report each assistant separately,** with its model version. A model change starts a new series.
4. **Report how often a brand is mentioned** and how often it comes first, each with an interval calculated over questions.
5. **Run monthly.** Call a change real only when the interval for the difference excludes zero.
6. **Use official APIs,** and check their terms. Do not automate consumer apps. State that API answers may differ from what buyers see.
7. **Keep it out of alerts and battlecards.** It measures how assistants describe products, not what customers think.

## Alternatives

- **One combined score.** Rejected: it hides disagreement between assistants, which is larger than the variation within one.
- **Daily tracking.** Rejected: costs more and mostly records noise.
- **Buy an existing tool.** Reasonable if a customer needs this soon, and probably cheaper than building.

## Consequences

- It adds other AI providers, their keys and their costs to a Claude-only system.
- It sits further from the product's core, which is customer evidence. That is why it waits.

## Reconsider when

Stage 3 is complete, or a customer asks for it with a budget.

## Implementation notes

- Not started. It needs paid accounts with the assistants to be tracked, a question list agreed with marketing, and a recurring budget. These are the owner's choices, not technical ones.
