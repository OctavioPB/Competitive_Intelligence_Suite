# 0017: Techniques we will not adopt

- **Status:** Accepted
- **Date:** 2026-12-21
- **Research:** [section 4](../RESEARCH.md#4-considered-and-not-recommended)

## Context

These ideas came up in the research and will come up again. Recording the reasons avoids repeating the discussion.

## Decision

| Technique | Why not | Do instead | Reconsider if |
|---|---|---|---|
| Detecting fake reviews from their text | People score about 51%, close to chance, and language models do no better | Flag duplicates and bursts; show verified-buyer status when the source gives it | A method is proven on current models |
| Simulated buyers | They exaggerate differences between groups, and add invented evidence | Interview real buyers ([0013](0013-measure-win-loss-impact.md)) | They are validated against our own buyers |
| Time-series foundation models | No clear winner over classical methods, and our series are short | The tests in [0003](0003-statistical-evidence-for-trends-and-alerts.md) | We hold hundreds of long series that need forecasting |
| Autonomous outreach | Outside text plus the power to send is the riskiest combination | Drafts approved by a person ([0009](0009-untrusted-text-boundary.md)) | Never for messages based on outside text |
| Working around blocked sites | Against project rules, and unreliable | License the data, or report the source as blocked | A licence is agreed |
| Vector database | A direct scan is sufficient at thousands of reviews | NumPy plus FTS5 ([0008](0008-ask-retrieval-modes.md)) | Search time becomes noticeable to users |

Moving to PostgreSQL is a separate question, driven by several people writing at once and not by search. It is not decided here.

## Consequences

- Fake reviews remain a known limitation. The product should say that it reports what reviewers wrote.
- Some features that demo well are left out on purpose.
- Anyone proposing one of these should bring evidence that its "reconsider if" condition is met.

## Implementation notes

- Nothing to build. Accepting the record means a proposal for one of these techniques starts from its "reconsider if" column.
