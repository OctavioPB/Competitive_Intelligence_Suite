# 0010: Offer a read-only MCP server over the existing API

- **Status:** Proposed
- **Date:** 2026-12-21
- **Research:** [3.1](../RESEARCH.md#31-mcp-server)

## Context

Reps increasingly work inside AI assistants, and Klue and Crayon already connect to them through the Model Context Protocol. RivalSense's API accepts only a browser session cookie, which does not suit an assistant.

## Decision

1. **Build a thin local MCP server** that runs on the user's machine and calls the RivalSense HTTP API. It holds no business logic and never opens the database.
2. **Expose five tools:** `get_battlecard`, `get_pain_points`, `search_reviews`, `what_changed`, `list_alerts`. Review search needs a new read-only endpoint.
3. **Add personal access tokens.** Users create and revoke them in Settings. Only a hash is stored, as with sessions. Tokens expire.
4. **Allow tokens on a fixed list of routes.** Checking for `GET` is not enough: `GET /api/prospects/demo` writes leads to the pipeline, for example. Every other route rejects tokens.
5. **Every result includes** the evidence reference, its date and `is_synthetic`.
6. **Results are marked as outside text,** following [0009](0009-untrusted-text-boundary.md).

## Alternatives

- **Read the database directly.** Rejected: bypasses sign-in and duplicates logic.
- **A hosted remote server.** Deferred: needs OAuth and public HTTPS. Reconsider when users ask for it.
- **Allow writing back, as Klue does.** Rejected for now: the assistant may have read untrusted text.
- **Reuse the session cookie.** Rejected: too broad, and awkward to revoke for one tool.

## Consequences

- Users must install something locally, which limits reach at first.
- Once data enters an assistant, RivalSense cannot control where it goes. Tell users this when they create a token.
- The assistant's *other* tools may be able to act. RivalSense can only label its content.
- Tokens add a new credential to protect. Apply the existing login throttling to failed tokens.

## Acceptance

- Tests confirm that a token is refused on every route outside the list, including new ones.
- Revoked and expired tokens stop working immediately.
- No tool returns an unverified quote ([0001](0001-verified-quotes-only.md)).
