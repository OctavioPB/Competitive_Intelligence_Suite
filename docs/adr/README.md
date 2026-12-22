# Architecture decision records

These records turn [RESEARCH.md](../RESEARCH.md) into decisions the code can follow. Each states one decision, what was rejected and what it costs.

**Accepted means approved and built,** except where the status says what is still missing. Proposed means not built. On 2026-12-21 the project owner approved building the remaining records on their recommended decisions. Choices made while building are under *Implementation notes* in each record.

| ADR | Decision | Status | Stage | Depends on |
|---|---|---|---|---|
| [0001](0001-verified-quotes-only.md) | Show a customer quote only if code finds it in a stored review | **Accepted** | 1 | – |
| [0002](0002-replace-reddit-leads.md) | Replace Reddit prospecting with first-party leads | **Accepted**, CRM reader not built | 1 | Owner's answer on Reddit terms |
| [0003](0003-statistical-evidence-for-trends-and-alerts.md) | Trends and alerts must pass a statistical test | **Accepted** | 1 | – |
| [0004](0004-metrics-computed-in-code.md) | Code computes every metric, over a stated population | **Accepted** | 1 | 0003 |
| [0005](0005-structured-llm-responses.md) | Use schema-enforced responses and read them by block type | **Accepted**, live check pending | 1 | – |
| [0006](0006-quality-evaluation-set.md) | Measure output quality on labelled real reviews | **Accepted**, reviews still to be labelled | 2 | – |
| [0007](0007-aspect-level-opinions.md) | Store opinions per aspect, on a shared taxonomy | Proposed: extractor built, switched off | 2 | 0001, 0005, 0006 |
| [0008](0008-ask-retrieval-modes.md) | Ask picks SQL, whole-corpus or hybrid search | **Accepted**, hybrid search waits for 0006 | 2 | 0006 |
| [0009](0009-untrusted-text-boundary.md) | Text from outside never triggers an action | **Accepted** | 1 | – |
| [0010](0010-read-only-mcp-server.md) | Offer a read-only MCP server over the existing API | **Accepted** | 3 | 0001, 0009 |
| [0011](0011-product-change-snapshots.md) | Watch product pages with snapshots; flag stale battlecards | **Accepted**, no real page checked yet | 3 | 0009 |
| [0012](0012-switching-map.md) | Build the switching map only if enough comparisons exist | Proposed, waits for 0007 | 3 | 0007 |
| [0013](0013-measure-win-loss-impact.md) | Record who gave each deal reason, and measure battlecard impact | **Accepted**, 6 and 7 wait for deals | 3 | – |
| [0014](0014-event-impact-estimates.md) | Report event impact as an estimate against controls | Proposed, waits for data | 4 | 0004, 0007 |
| [0015](0015-ai-visibility-tracking.md) | Track AI-assistant visibility with a fixed question panel | Proposed, needs a budget | 4 | – |
| [0016](0016-learned-lead-scoring.md) | Learn lead scores from outcomes once there are enough | Step 1 **accepted** | 4 | 0002 |
| [0017](0017-techniques-not-adopted.md) | Techniques we will not adopt | **Accepted** | – | – |

**Earlier decisions affected.** 0005 replaced the repair call in [engineering decision 7](../ENGINEERING_DECISIONS.md). 0008 changed decision 6, and 0007 would change it further. Update that file when the code changes, not before.

**Research items without their own record.** Change detection (2.3) is in 0003. Source mix and selection bias (2.5) are in 0004. The bug list (1.4) is split between 0003, 0004 and 0005.

## Adding a record

Use the next number and these headings: Context, Decision, Alternatives, Consequences, Acceptance. Never rewrite an accepted record; add a new one that supersedes it.

Status values: Proposed, Accepted, Rejected, Superseded by NNNN.
