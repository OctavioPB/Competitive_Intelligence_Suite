# Architecture decision records

These records turn [RESEARCH.md](../RESEARCH.md) into decisions the code can follow. Each states one decision, what was rejected and what it costs.

**0001, 0003 and 0004 are Accepted and implemented.** The rest are Proposed: not approved, not built. The project owner moves a record to *Accepted* or *Rejected*.

| ADR | Decision | Status | Stage | Depends on |
|---|---|---|---|---|
| [0001](0001-verified-quotes-only.md) | Show a customer quote only if code finds it in a stored review | **Accepted** | 1 | – |
| [0002](0002-replace-reddit-leads.md) | Replace Reddit prospecting with first-party leads | Proposed | 1 | Owner's answer on Reddit terms |
| [0003](0003-statistical-evidence-for-trends-and-alerts.md) | Trends and alerts must pass a statistical test | **Accepted** | 1 | – |
| [0004](0004-metrics-computed-in-code.md) | Code computes every metric, over a stated population | **Accepted** | 1 | 0003 |
| [0005](0005-structured-llm-responses.md) | Use schema-enforced responses and read them by block type | Proposed | 1 | – |
| [0006](0006-quality-evaluation-set.md) | Measure output quality on labelled real reviews | Proposed | 2 | – |
| [0007](0007-aspect-level-opinions.md) | Store opinions per aspect, on a shared taxonomy | Proposed | 2 | 0001, 0005, 0006 |
| [0008](0008-ask-retrieval-modes.md) | Ask picks SQL, whole-corpus or hybrid search | Proposed | 2 | 0006 |
| [0009](0009-untrusted-text-boundary.md) | Text from outside never triggers an action | Proposed | 1 | – |
| [0010](0010-read-only-mcp-server.md) | Offer a read-only MCP server over the existing API | Proposed | 3 | 0001, 0009 |
| [0011](0011-product-change-snapshots.md) | Watch product pages with snapshots; flag stale battlecards | Proposed | 3 | 0009 |
| [0012](0012-switching-map.md) | Build the switching map only if enough comparisons exist | Proposed | 3 | 0007 |
| [0013](0013-measure-win-loss-impact.md) | Record who gave each deal reason, and measure battlecard impact | Proposed | 3 | – |
| [0014](0014-event-impact-estimates.md) | Report event impact as an estimate against controls | Proposed | 4 | 0004, 0007 |
| [0015](0015-ai-visibility-tracking.md) | Track AI-assistant visibility with a fixed question panel | Proposed | 4 | – |
| [0016](0016-learned-lead-scoring.md) | Learn lead scores from outcomes once there are enough | Proposed | 4 | 0002 |
| [0017](0017-techniques-not-adopted.md) | Techniques we will not adopt | Proposed | – | – |

**Earlier decisions affected.** If accepted, 0007 and 0008 replace [engineering decision 6](../ENGINEERING_DECISIONS.md) ("Claude API used only for generation"), and 0005 replaces the repair call in decision 7. Update that file when the code changes, not before.

**Research items without their own record.** Change detection (2.3) is in 0003. Source mix and selection bias (2.5) are in 0004. The bug list (1.4) is split between 0003, 0004 and 0005.

## Adding a record

Use the next number and these headings: Context, Decision, Alternatives, Consequences, Acceptance. Never rewrite an accepted record; add a new one that supersedes it.

Status values: Proposed, Accepted, Rejected, Superseded by NNNN.
