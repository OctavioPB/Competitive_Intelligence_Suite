# 0002: Replace Reddit prospecting with first-party leads

- **Status:** Accepted (2026-12-21). CRM reader not built.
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

## Implementation notes

The owner's questions were still open. These defaults were chosen on 2026-12-21, and each can be changed later:

- **No Reddit agreement is assumed.** Reddit stays off until `REDDIT_COMMERCIAL_AGREEMENT=true` is set. The switch covers both lead scans and Reddit reviews, because the same terms apply to both.
- **No paid agreement is recommended** until someone has used the import and still misses Reddit.
- **CSV import comes first, and no CRM is read yet.** Every CRM can export a CSV, so no choice between HubSpot and Salesforce was needed.
- **Live mode never shows sample leads.** Before, a scan without credentials wrote five sample leads into the live pipeline. It now returns an error with the reason. Demo mode still uses the samples.
- **The import matches on `external_id`,** or on account plus competitor when there is none. Notes are imported once. After that they belong to the rep. Rows with a problem are listed with the reason, and the rest are imported.
- **Dates must be YYYY-MM-DD.** `03/04/2026` means different days in different countries, so it is rejected and not guessed.
- **Urgency of an imported account** depends on how soon it renews: 0.9 within 30 days, 0.7 within 90, 0.5 within 180, 0.2 later, 0.3 with no date and 0.1 once past. These steps are a guess, like the Reddit score. [0016](0016-learned-lead-scoring.md) covers replacing them.
- **Reddit text and usernames are deleted 30 days** after a scan last found the post (`REDDIT_RETENTION_DAYS`). Reddit's allowed period could not be confirmed, so check it against the agreement.
- **Imported accounts are not pushed to the CRM,** and their notes never reach a prompt.

**Not covered:** the retention rule applies to leads. Reddit posts already stored as reviews are not deleted.
