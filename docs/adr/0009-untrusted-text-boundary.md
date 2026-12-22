# 0009: Text from outside never triggers an action

- **Status:** Proposed
- **Date:** 2026-12-21
- **Research:** [3.1](../RESEARCH.md#31-mcp-server)

## Context

Reviews, posts, news and competitor pages are written by strangers and may contain instructions aimed at an AI model. Of the prompts that receive review or post text, only Ask tells Claude to ignore them. Today the possible damage is misleading text, because no model output triggers an action. Tools and an MCP server would change that. Research on prompt injection finds that filtering alone is often bypassed, and recommends limiting what a model can do after reading untrusted text.

## Decision

1. **A model call that reads outside text may only return text or read-only queries.** It has no tool that writes, sends or fetches an arbitrary address.
2. **A person approves every outgoing action:** outreach, CRM writes and publishing. They see the exact content first. Existing Slack alerts and the weekly digest remain automatic, because they go to a fixed destination set by an admin.
3. **Model output is data.** Code validates competitor names, IDs, categories and links before use. The UI renders it as text, not HTML.
4. **Prompts mark outside text** as data and say to ignore instructions in it. One shared helper does this for every module. It is an extra layer, not the protection.
5. **Private data stays separate.** A call that reads outside text does not also receive CRM notes or deal details, unless a new ADR allows it.

## Alternatives

- **Detect malicious text with a classifier.** Rejected as the main defence: it can be bypassed.
- **Trust the model to resist.** Rejected: improving, but not a guarantee.
- **A full CaMeL-style system.** Rejected for now: justified for agents that act, which this product does not have.

## Consequences

- No autonomous outreach. Reps keep one approval step.
- Rule 5 limits some useful combinations, such as writing outreach from both call notes and reviews.
- New features must state which outside text they read.

## Acceptance

- Tests place an instruction inside a review and confirm that code-level checks hold: no unknown IDs, no unverified quotes, no action taken.
- Every prompt that includes outside text uses the shared helper.
