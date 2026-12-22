# 0011: Watch product pages with snapshots; flag stale battlecards

- **Status:** Accepted, not yet run on a real page
- **Date:** 2026-12-21
- **Research:** [3.3](../RESEARCH.md#33-product-change-watcher)

## Context

RivalSense tracks prices and jobs but not product releases. A battlecard can therefore claim a gap the competitor has already closed, which embarrasses the rep in front of the buyer.

## Decision

1. **Reuse the pricing-snapshot pattern** in a new `page_snapshots` table: fetch, extract text blocks, normalise, hash, and store a row only when something changes.
2. **Admins choose the pages** per competitor in Settings: changelog, release notes, status page, key product pages. Prefer an official feed or API over HTML.
3. **Claude classifies only the difference:** feature, removal, limit, positioning, incident or no meaningful change. It also gives the aspect and an exact excerpt, verified as in [0001](0001-verified-quotes-only.md).
4. **Add two alert types,** using the existing alert history:
   - `product_change`, for a meaningful change;
   - `battlecard_stale`, when a change appears to close a gap or answer an objection on the current card.
5. **A stale alert is a suggestion.** It shows the card's claim next to the excerpt. The card is never edited automatically.
6. **Blocked pages are reported,** following the scraping rules. Checks run daily at most.

## Alternatives

- **Use a hosted monitoring service.** Rejected: adds cost and a dependency for a pattern the code already has.
- **Compare screenshots.** Rejected: noisy, and hard to turn into text evidence.
- **Send whole pages to Claude each day.** Rejected: most days nothing changed.
- **Regenerate battlecards on every change.** Rejected: reps lose trust in cards that change without explanation.

## Consequences

- Cookie banners, dates and rotating testimonials will cause false changes. Each page needs a short trial before its alerts are switched on.
- A changelog shows what was announced, not what works well.
- Without an API key, changes are stored and shown unclassified, and no stale alerts are raised.
- `scripts/check_live_sources.py` should cover the new pages.

## Acceptance

- Two identical checks store one row.
- A fixture where a competitor ships a feature listed as a gap raises one `battlecard_stale` alert.
- An unrelated change raises none.

## Implementation notes

- **The trial is automatic.** A page raises no alerts for changes found in its first 14 days (`TRIAL_DAYS`). They are still shown under Market Signals, marked as a trial, so an admin can see whether the page is noisy.
- **No page is configured by default.** Which pages are worth watching is a choice for each competitor, and none was checked against a live site while building this. Add them in Settings, then run `scripts/check_live_sources.py`.
- **Noise is removed before hashing:** menus, headers, footers, forms, cookie banners, testimonials, dates and "3 days ago". Order alone is not a change. RSS and Atom feeds are read entry by entry. A feed that declares a DTD is refused, because that is how entity-expansion attacks work.
- **What the card claims** means its feature gaps and its counters to objections. Claude gets them numbered and returns numbers, so it cannot invent a claim. It is told to leave a claim out when unsure.
- **The excerpt is checked by code** against the added text, or the removed text for a removal. A change whose excerpt fails is dropped.
- **A stale alert clears when the card changes.** If the claim is no longer on the current card, the alert stops being raised.
- **`battlecard_stale` is internal.** It has no outreach draft, by template or by Claude.
- **Failed classification is retried** at the next check, for changes from the last 14 days.
- **The sample changelog was classified by hand,** so the demo needs no API key. It is flagged as sample data.
