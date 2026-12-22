# 0002: Replace Reddit prospecting with first-party leads

- **Status:** Proposed. Needs the owner's answers below.
- **Date:** 2026-12-21
- **Research:** [1.2](../RESEARCH.md#12-reddit-access-is-ending)

## Context

Hot Prospect Finder reads only from Reddit. Press coverage says public API access starts closing for unregistered apps on 12 January 2027 and closes for everyone else in March 2027, except partners with written agreements. Reddit's policy is also quoted as requiring written approval for commercial use. Reddit's own pages could not be read, so these facts need confirming.

The current failure would be silent. `scan_reddit` logs each failed search and continues, so a closed API looks like "no leads found".

## Decision

1. **Assume access ends.** Stop investing in Reddit-specific features.
2. **Put leads behind a source interface.** Each source returns the same lead shape plus a `source` name, as review scrapers already do.
3. **Make first-party data the main source.** Start with a CSV import of open opportunities that name a competitor: account, competitor, renewal date and notes. A CRM reader can follow. The existing CRM link only writes, so reading needs new permissions.
4. **Report a blocked source as blocked.** If every search fails, the API returns an error state and never an empty list. This applies now, whatever happens with Reddit.
5. **Keep Reddit only under a written agreement** that covers commercial use.
6. **Limit retention.** Store the link, competitor, stage and the rep's note. Delete stored post text and username when they pass the retention period the source allows.

Leads currently use `post_url` as their primary key. First-party leads have none, so the table needs a generated ID with `(source, external_id)` unique. Existing stages and notes must survive the migration.

## Questions for the owner

- Is the Reddit app registered, and is its use approved as commercial?
- Is a paid agreement worth pursuing for this feature?
- Which CRM should be read first?

## Alternatives

- **Third-party Reddit scrapers.** Rejected: conflicts with the rule against working around blocked sources.
- **Move to Reddit's Devvit platform.** Rejected: reported not to support Python, and it is built for apps inside Reddit.
- **Swap in another forum.** Not as the main source: users stay anonymous, and commercial terms are unclear.
- **Remove the module.** The fallback if no first-party data is available.

## Consequences

- Leads become real companies with known owners, which Reddit never offered.
- The feature changes from finding strangers to prioritising known accounts. The README and UI copy must say so.
- CRM data is confidential. It must not reach a prompt without a deliberate decision.
- Reddit reviews also disappear from sentiment. [0004](0004-metrics-computed-in-code.md) stops that from looking like a change in customer opinion.

## Acceptance

- With Reddit returning errors, the page says the source is unavailable.
- A CSV import creates leads that go through the existing stages.
- After migration, every existing lead keeps its stage and note.
