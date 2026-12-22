# 0005: Use schema-enforced responses and read them by block type

- **Status:** Accepted (2026-12-21). Live check with a real key still to do.
- **Date:** 2026-12-21
- **Research:** [1.4](../RESEARCH.md#14-smaller-correctness-fixes)
- **Replaces if accepted:** the repair call in [engineering decision 7](../ENGINEERING_DECISIONS.md)

## Context

`call_claude` returns `content[0].text`. Current Claude models think by default, so the first block may not be text and the call would fail. Some calls allow only 300 to 600 output tokens, which thinking would also use. Both problems block an upgrade from the default model, `claude-sonnet-4-6`.

JSON is requested in the prompt, and broken output triggers a second call to repair it. The API can now enforce a schema, and the installed SDK (0.98.1) supports it.

## Decision

1. `utils/llm.py` stays the only path to Claude.
2. Text responses join all `text` blocks and ignore other types.
3. Add a structured call that takes a schema and returns validated data. JSON modules move to it one at a time.
4. Check `stop_reason` before using any output. Truncated, refused or schema-failed responses raise a specific error, and never return partial data.
5. Retry a schema failure once with the same request, then fail. Remove the repair prompt when the last module has moved.
6. Give each call enough output room for thinking plus the answer, and set effort explicitly where the model supports it.
7. Record the model and a prompt version with every stored result.
8. **Do not change the default model here.** That needs evidence from [0006](0006-quality-evaluation-set.md).

A schema guarantees shape, not truth. Quotes still go through [0001](0001-verified-quotes-only.md) and numbers through [0004](0004-metrics-computed-in-code.md).

## Alternatives

- **Keep prompting for JSON.** Rejected: it costs a second call on failure, and the repair can change content.
- **Force a tool call to obtain JSON.** Rejected: several current models reject forced tool use.
- **Upgrade the model at the same time.** Rejected: two changes at once would hide which one caused a difference.

## Consequences

- Schemas move from prompt text into code, where tests can use them.
- Tests that mock the repair path need replacing.
- If `ANTHROPIC_MODEL` names a model without schema support, the call must fail with a clear message.

## Acceptance

- Tests cover a response that starts with a thinking block, a truncated one, a refusal and a schema failure.
- Each migrated module works with the default model and with one current model, checked manually with a real key.

## Implementation notes

Decisions made while building, on 2026-12-21:

- **All modules moved at once,** not one at a time. They shared the same repair helper, and keeping both paths would have left dead code. The repair prompt is gone.
- **Schemas are pydantic models** next to each prompt. The API enforces the shape, and the model checks it again on arrival.
- **Room for thinking** is a fixed 8,000 tokens on top of each answer budget. Unused room is not billed.
- **Effort is set to `high`.** That is what the default model already used, so behaviour does not change. Newer models default to `medium`, so leaving it out would have changed results silently on an upgrade.
- **Only a schema failure is retried.** A truncated or refused answer raises at once, because the same request would most likely end the same way.
- **The prompt version is a hash of the prompt text,** so nobody can forget to update it. Battlecards, churn results and digests store it with the model name. Topic names and alert drafts do not yet.
- **Errors reach the user** as "Claude's answer could not be used, try again" (HTTP 502). Topic names and alert drafts fall back to their non-AI version instead.

**Not verified:** no API key was available. `python scripts/check_claude.py` runs the four main prompts once and saves nothing. Run it with the default model and with one current model to close the second acceptance point.
