"""Ask RivalSense: answer questions from the stored reviews, citing them (ADR 0008).

1. Reading. If every review in scope fits ``CORPUS_BUDGET_TOKENS``, Claude gets
   them all. Otherwise it gets the best matches from :func:`search`, which uses
   the pipeline's sentence vectors, a keyword index, or both.
2. Counting. Claude calls the fixed queries in ``modules/review_counts.py``; it
   never writes SQL and never counts from the text it was given.
3. Checking. Citations that point to no source, figures found in no data and
   quotation marks around text no source contains are removed. Without an API
   key the matching reviews are returned on their own ("retrieval" mode).
"""

from __future__ import annotations

import logging
import os
import re
from contextlib import closing
from typing import Any

from database.db import get_conn, init_schema, query_rows
from modules.quotes import MIN_QUOTE_CHARS, find_excerpt
from modules.review_counts import TOOLS, QueryError, fts_phrase, run_query
from utils.embeddings import EMBEDDING_MODEL_NAME
from utils.untrusted import outside

logger = logging.getLogger(__name__)

TOP_K = 8
# Up to this size every review in scope is sent. At $3 per million input tokens a
# full budget costs about $0.15 for the first question; repeats within minutes are cached.
CORPUS_BUDGET_TOKENS = 50_000
_CHARS_PER_TOKEN = 3.5          # on the safe side for English
_MAX_REVIEW = 2000              # characters, when all reviews are sent
MIN_SIMILARITY = 0.0            # to be set from the unanswerable questions in the evaluation (ADR 0006)
_FUSE_DEPTH = 50
_RRF_K = 60
_SNIPPET = 600
_HISTORY_TURNS = 4
_BATCH = 256

_STOPWORDS = frozenset(
    "a an and are as at be but by can do does for from has have how i in is it its of on or "
    "our so that the their them they this to was we what when where which who why will with "
    "you your about than then there these those into out more most very".split()
)

_SYSTEM_PROMPT = """\
You are RivalSense, a competitive-intelligence analyst. Answer the user's question
using ONLY the numbered sources and the results of the query tools.

Rules:
- Cite every claim with the number of the review(s) that support it, like [2] or [1][4].
- Figures from a query tool need no [n].
- If neither answers the question, say so plainly — never invent facts,
  numbers or quotes.
- Never count, average or estimate shares from the sources. For "how many", "what share",
  "is it rising" or a comparison, call a query tool and give its numbers unchanged.
- Say "no clear change" when a tool reports a stable trend or not enough data.
- Sources from newsapi are headlines about a competitor, not customers.
- Use quotation marks only for words copied exactly from a source.
- Be concise: 2–5 short paragraphs or a short bulleted list.
- If sources are marked SAMPLE, say once that the answer is based on sample data.
"""


# ── Index ─────────────────────────────────────────────────────────────────────


def _model():
    from utils.embeddings import get_embedding_model  # raises ImportError without sentence-transformers

    return get_embedding_model()


def _encode(texts: list[str]):
    import numpy as np

    vectors = _model().encode(texts, batch_size=64, show_progress_bar=False, normalize_embeddings=True)
    return np.asarray(vectors, dtype="float32")


def store_vectors(review_ids: list[int], vectors) -> None:
    """Save (already computed) vectors for reviews — used by the pipeline."""
    import numpy as np

    vectors = np.asarray(vectors, dtype="float32")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors = vectors / np.where(norms == 0, 1, norms)
    with closing(get_conn()) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO review_embeddings (review_id, model, vector) VALUES (?, ?, ?)",
            [(int(i), EMBEDDING_MODEL_NAME, v.tobytes()) for i, v in zip(review_ids, vectors)],
        )


def ensure_index() -> int:
    """Embed every processed review that has no vector yet. Returns how many were added."""
    init_schema()
    missing = query_rows(
        """
        SELECT p.review_id, p.review_text FROM processed_reviews p
        LEFT JOIN review_embeddings e ON e.review_id = p.review_id AND e.model = ?
        WHERE e.review_id IS NULL AND p.review_id IS NOT NULL
        """,
        (EMBEDDING_MODEL_NAME,),
    )
    for start in range(0, len(missing), _BATCH):
        chunk = missing[start:start + _BATCH]
        store_vectors([r["review_id"] for r in chunk], _encode([r["review_text"] for r in chunk]))
    if missing:
        logger.info("Ask index: embedded %d reviews.", len(missing))
    return len(missing)


# ── Retrieval ─────────────────────────────────────────────────────────────────


def _rows(competitor: str | None) -> list[dict[str, Any]]:
    sql = """
        SELECT p.review_id, p.competitor_name, p.source, p.date, p.rating, p.sentiment_score,
               p.topic_label, p.review_text, p.is_synthetic, e.vector
        FROM processed_reviews p
        LEFT JOIN review_embeddings e ON e.review_id = p.review_id AND e.model = :model
    """
    params: dict[str, Any] = {"model": EMBEDDING_MODEL_NAME}
    if competitor:
        sql += " WHERE p.competitor_name = :c"
        params["c"] = competitor
    return query_rows(sql, params)


def _keyword_ranking(question: str, competitor: str | None, limit: int) -> list[tuple[int, float]]:
    """(review_id, score) by BM25 over the keyword index, best first."""
    terms = dict.fromkeys(t for t in re.findall(r"\w+", question.lower()) if t not in _STOPWORDS and len(t) > 1)
    if not terms:
        return []
    rows = query_rows(
        "SELECT p.review_id, bm25(review_fts) AS rank FROM review_fts JOIN processed_reviews p ON p.id = review_fts.rowid "
        "WHERE review_fts MATCH :q AND (:c IS NULL OR p.competitor_name = :c) AND p.review_id IS NOT NULL "
        "ORDER BY rank LIMIT :n",
        {"q": " OR ".join(fts_phrase(t) for t in terms), "c": competitor, "n": limit},
    )
    return [(r["review_id"], -r["rank"]) for r in rows]


def _semantic_ranking(question: str, rows: list[dict[str, Any]]) -> list[tuple[int, float]]:
    """(review_id, cosine similarity), best first. Raises ImportError when there is nothing to compare."""
    indexed = [r for r in rows if r["vector"] is not None]
    if not indexed:
        raise ImportError("no vectors")
    import numpy as np

    matrix = np.vstack([np.frombuffer(r["vector"], dtype="float32") for r in indexed])
    scores = (matrix @ _encode([question])[0]).tolist()
    ranked = sorted(zip((r["review_id"] for r in indexed), scores), key=lambda x: -x[1])
    return [(i, s) for i, s in ranked if s > MIN_SIMILARITY]


def _fuse(*rankings: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: only positions count, so the two scales need no tuning."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for position, (review_id, _) in enumerate(ranking[:_FUSE_DEPTH], start=1):
            scores[review_id] = scores.get(review_id, 0.0) + 1 / (_RRF_K + position)
    return sorted(scores.items(), key=lambda x: -x[1])


def _dedupe_key(row: dict[str, Any]) -> str:
    # Syndicated or re-posted reviews repeat word for word: cite each text once.
    return re.sub(r"\s+", " ", row["review_text"]).strip().lower()


def _source(n: int, r: dict[str, Any], score: float | None, max_chars: int) -> dict[str, Any]:
    text = r["review_text"]
    return {
        "n": n,
        "review_id": int(r["review_id"]),
        "competitor": r["competitor_name"],
        "source": r["source"],
        "date": r["date"],
        "rating": r["rating"],
        "sentiment": None if r["sentiment_score"] is None else round(float(r["sentiment_score"]), 3),
        "topic": r["topic_label"],
        "text": text if len(text) <= max_chars else text[:max_chars].rsplit(" ", 1)[0] + "…",
        "score": None if score is None else round(float(score), 4),
        "is_synthetic": bool(r["is_synthetic"]),
    }


def search(
    question: str, competitor: str | None = None, k: int = TOP_K, *, build_index: bool = True,
    ranking: str | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Top-k reviews for the question. Returns (sources, "semantic" | "hybrid" | "keyword").

    ``ranking`` picks "semantic" or "hybrid" (default: ASK_RANKING). Without
    embeddings the keyword index answers alone. ``build_index=False`` writes
    nothing: reviews not embedded yet have no similarity score.
    """
    method = ranking or os.getenv("ASK_RANKING", "semantic").lower()
    try:
        if build_index:
            ensure_index()
        rows = _rows(competitor)
        ranked = _semantic_ranking(question, rows)
        if method == "hybrid":
            ranked = _fuse(ranked, _keyword_ranking(question, competitor, _FUSE_DEPTH))
        else:
            method = "semantic"
    except ImportError:
        method = "keyword"
        rows = _rows(competitor)
        ranked = _keyword_ranking(question, competitor, _FUSE_DEPTH)

    by_id = {r["review_id"]: r for r in rows}
    sources, seen = [], set()
    for review_id, score in ranked:
        row = by_id.get(review_id)
        if row is None or (key := _dedupe_key(row)) in seen:
            continue
        seen.add(key)
        sources.append(_source(len(sources) + 1, row, score, _SNIPPET))
        if len(sources) == k:
            break
    return sources, method


def whole_corpus(competitor: str | None = None) -> list[dict[str, Any]] | None:
    """Every review in scope, newest first, or None if they do not fit the budget."""
    rows = sorted((r for r in _rows(competitor) if r["review_id"] is not None),
                  key=lambda r: (r["date"] or "", r["review_id"]), reverse=True)
    sources, seen = [], set()
    for row in rows:
        if (key := _dedupe_key(row)) not in seen:
            seen.add(key)
            sources.append(_source(len(sources) + 1, row, None, _MAX_REVIEW))
    if len(_source_block(sources)) / _CHARS_PER_TOKEN > CORPUS_BUDGET_TOKENS:
        return None
    return sources


# ── Answer ────────────────────────────────────────────────────────────────────


def _source_block(sources: list[dict[str, Any]]) -> str:
    lines = []
    for s in sources:
        meta = f"{s['competitor']} · {s['source']} · {s['date'] or 'no date'}"
        if s["rating"] is not None:
            meta += f" · {s['rating']:.0f}/5"
        if s["is_synthetic"]:
            meta += " · SAMPLE"
        lines.append(f"[{s['n']}] ({meta})\n{outside(s['text'], 'review')}")
    return "\n\n".join(lines)


def clean_citations(answer: str, n_sources: int) -> tuple[str, list[int]]:
    """Drop [n] markers that point to no source; return the text and the cited numbers."""
    cited: list[int] = []

    def keep(m: re.Match) -> str:
        n = int(m.group(1))
        if 1 <= n <= n_sources:
            if n not in cited:
                cited.append(n)
            return m.group(0)
        return ""

    return re.sub(r"\[(\d{1,3})\]", keep, answer).strip(), cited


def _numbers(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [n for item in items for n in _numbers(item)]


def _check_quotes(answer: str, sources: list[dict[str, Any]]) -> str:
    """Remove the quotation marks around a passage no source contains: it is a paraphrase."""

    def check(m: re.Match) -> str:
        passage = m.group(1)
        if len(passage) < MIN_QUOTE_CHARS or any(find_excerpt(passage.rstrip(".,;"), s["text"]) for s in sources):
            return m.group(0)
        logger.warning("Removed quotation marks from a passage that is in no source.")
        return passage

    return re.sub(r"[“\"]([^“”\"\n]+)[”\"]", check, answer)


def ask(question: str, competitor: str | None = None, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Answer a question from the reviews. Never raises for a missing API key.

    ``method`` in the result is "whole" when Claude read every review in scope,
    else the search method; ``queries`` lists the counts it asked the database for.
    """
    from utils.llm import LLMConfigError, call_with_tools, drop_unsupported_statistics

    init_schema()
    base = {"question": question, "competitor": competitor, "queries": []}
    sources = whole_corpus(competitor)
    if sources == []:
        return {**base, "sources": [], "method": "none", "reviews_read": 0, "mode": "none", "cited": [],
                "answer": "There are no stored reviews for this scope yet."}
    if sources is None:
        sources, method = search(question, competitor)
        reading = f"SOURCES: the {len(sources)} best matches for the question, not all stored reviews."
        if not sources:
            return {**base, "sources": [], "method": method, "reviews_read": 0, "mode": "none", "cited": [],
                    "answer": "No stored review matches this question. Try other words or another competitor."}
    else:
        method, reading = "whole", f"SOURCES: all {len(sources)} different reviews and headlines in scope, newest first."

    convo = ""
    for turn in (history or [])[-_HISTORY_TURNS:]:
        role = "User" if turn.get("role") == "user" else "RivalSense"
        convo += f"{role}: {str(turn.get('content', ''))[:1000]}\n"
    scope = f"Competitor in scope: {competitor}." if competitor else "Scope: all competitors."
    context = f"{scope}\n{reading}\n\n{_source_block(sources)}"
    prompt = (
        (f"Conversation so far:\n{convo}\n" if convo else "")
        + f"Question: {question}\n\nAnswer the question now, citing sources as [n]."
    )
    queries: list[str] = []
    figures: list[float] = [float(len(sources))]

    def run_tool(name: str, arguments: Any) -> tuple[str, bool]:
        try:
            result, description = run_query(name, arguments)
        except QueryError as exc:
            return str(exc), True
        queries.append(description)
        figures.extend(_numbers(result))
        return outside(result, "database"), False       # topic names come from reviews

    try:
        raw = call_with_tools(_SYSTEM_PROMPT, context, prompt, TOOLS, run_tool, max_tokens=1200, label="Ask RivalSense")
    except LLMConfigError:
        if method == "whole":
            sources, method = search(question, competitor)
        if not sources:
            return {**base, "sources": [], "method": method, "reviews_read": 0, "mode": "none", "cited": [],
                    "answer": "No stored review matches this question. Try other words or another competitor."}
        return {**base, "sources": sources, "method": method, "reviews_read": len(sources),
                "answer": None, "mode": "retrieval", "cited": []}

    # Line by line, so that lists keep their shape.
    known = f"{context}\n{prompt}"
    lines = [(line, drop_unsupported_statistics(line, known, figures)) for line in raw.split("\n")]
    checked = "\n".join(new for old, new in lines if new or not old.strip())
    answer, cited = clean_citations(_check_quotes(checked, sources), len(sources))
    if not answer:
        answer = "The answer contained only figures that are not in the data, so it was discarded. Try rephrasing."
    # Sending every review back would bury the ones behind the answer.
    shown = [s for s in sources if s["n"] in cited] if method == "whole" else sources
    return {**base, "sources": shown, "method": method, "reviews_read": len(sources), "queries": queries,
            "answer": answer, "mode": "claude", "cited": cited}
