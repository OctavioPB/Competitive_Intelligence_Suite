# 0005: Use schema-enforced responses and read them by block type

- **Status:** Proposed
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
