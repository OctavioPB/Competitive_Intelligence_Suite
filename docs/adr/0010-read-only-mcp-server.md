# 0010: Offer a read-only MCP server over the existing API

- **Status:** Accepted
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

## Implementation notes

- **One file for the user.** `mcp_server/rivalsense_mcp.py` needs only the `mcp` package, which is not a backend dependency. It uses the 2.x Python SDK, and was tested over stdio with a real MCP client against a copy of the demo database.
- **Allowed routes** are listed once, in `modules/api_tokens.py`. A test walks every route the app serves and expects 403 outside the list, so a new route is refused until someone adds it on purpose.
- **A request with a bearer token is judged only by the token.** A session cookie sent along with it does not widen what it can do.
- **Search writes nothing.** The Ask page builds missing embeddings when it searches. `GET /api/reviews/search` does not; reviews the pipeline has not embedded yet are found by keyword only, or not at all.
- **Token life:** 30, 90 (default) or 365 days, at most 10 per user. A password change or account removal deletes the user's tokens.
- **Throttling differs from sign-in.** After five bad tokens from an address, further bad ones get 429. Valid tokens keep working, and password sign-in counts separately. A token is 256 random bits, so guessing is not the risk; an old token in a forgotten assistant locking out a whole office would be.
- **The server refuses plain `http://`** except on the same machine, and does not follow redirects, so the token cannot leave unencrypted or reach another host.
- **Outreach drafts are left out** of `list_alerts`. They are generated text, not evidence.
- **Opening a card through an assistant is not logged** by the usage log of [0013](0013-measure-win-loss-impact.md). Count it separately if that experiment is run.
