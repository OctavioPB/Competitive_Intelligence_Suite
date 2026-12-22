# 0008: Ask picks SQL, whole-corpus or hybrid search

- **Status:** Accepted. Hybrid search is built but not the default until the evaluation supports it
- **Date:** 2026-12-21
- **Research:** [2.4](../RESEARCH.md#24-ask-rivalsense)

## Context

Ask finds the 8 reviews closest in meaning to the question. It can miss exact terms such as "SSO", and it cannot count, because 8 reviews are a sample. Any similarity above zero counts as a source, so unrelated reviews can be cited.

## Decision

| Question | Method |
|---|---|
| Counts, shares, trends, comparisons | Claude calls fixed, parameterised queries: `count_reviews`, `topic_share`, `sentiment_trend`, `compare_competitors` |
| Anything else, and the reviews in scope fit the budget | Send all of them |
| Anything else, over the budget | Hybrid search |

- **Budget:** 50,000 tokens to start, as a named constant. Anthropic's guidance allows about 200,000, but at the default model's price that is about $0.60 per uncached question, against about $0.15 for 50,000. The demo corpus is roughly 20,000.
- **Hybrid search:** SQLite FTS5 keyword ranking plus the stored vectors, merged by reciprocal rank fusion. FTS5 is available in the project's Python build. It also replaces the hand-written keyword fallback.
- **Weak matches:** below a minimum score, Ask says that no review answers the question. The cut-off comes from the unanswerable questions in [0006](0006-quality-evaluation-set.md).
- **Tools are read-only,** take validated competitor names, and are limited to a few calls per question. Claude never writes SQL.
- **Citations:** use the API's citations feature, which returns the passage cited. Confirm first that it works together with tools; if not, keep `[n]` markers and check them in code.
- **Embeddings:** keep `all-MiniLM-L6-v2`. Change it only if another model wins on the question set at acceptable CPU speed. The `model` column already allows re-indexing.
- The UI shows which method answered, and how many reviews it read.

## Alternatives

- **Let Claude write SQL.** Rejected: harder to secure, and wrong queries look convincing.
- **Add a vector database or `sqlite-vec`.** Rejected: a NumPy scan is sufficient at thousands of reviews.
- **Always send everything.** Rejected: cost grows with every review collected.
- **Add a reranker now.** Deferred: another model to host, for a gain not yet measured here.

## Consequences

- Counting questions get exact answers that match the dashboards, because both use the same definitions ([0004](0004-metrics-computed-in-code.md)).
- `utils/llm.py` needs a tool-loop helper.
- The keyword index must stay in sync with the reviews.
- Without an API key, Ask still returns matching reviews.

## Acceptance

- Hybrid search finds more of the expected reviews than today's search on the question set. If not, keep today's search.
- Counting answers match SQL exactly.
- Unanswerable questions get a refusal, not a guess.

## Implementation notes

- **Claude chooses the method,** not a separate classifier. Every question gets the reviews and the four counting tools; the prompt says never to count from the sources.
- **Whole-corpus is on now.** It contains every review, so it cannot find fewer than search does. The demo corpus is about 32,000 tokens by our estimate (3.5 characters per token), or roughly $0.10 for the first question. The reviews come first in the prompt and are cached, so follow-up questions within minutes cost much less.
- **Hybrid search waits for evidence,** as the acceptance rule requires. Meaning-only search stays the default; set `ASK_RANKING=hybrid` to try the other. `scripts/run_eval.py` compares them ([0006](0006-quality-evaluation-set.md)).
- **Keyword search replaced the hand-written score** when no embedding model is installed.
- **The keyword index stays in step through triggers.** `INSERT OR REPLACE` on `processed_reviews` would skip one of them, so it must not be used there.
- **`count_reviews` can count a word or phrase,** such as SSO, through the same index. It matches whole words and their inflected forms, not parts of words. The phrase is quoted, so it cannot carry query syntax.
- **Limits:** at most three rounds of queries and six queries per question. Bad arguments go back to Claude as an error it can correct.
- **The answer is checked by code.** Sentences with a percentage or a review count that is in neither the sources nor the query results are removed. Quotation marks around a passage that is in no source are removed too.
- **Citations stay as `[n]` markers.** Whether the API's citations feature works together with tools could not be confirmed without an API key.
- **The weak-match cut-off is 0 for now** (`MIN_SIMILARITY`). It needs the unanswerable questions from the evaluation.
- **Untested against real Claude.** `scripts/check_claude.py` now includes a counting question.
