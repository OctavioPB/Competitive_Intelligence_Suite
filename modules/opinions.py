"""Every opinion in a review, one row each, on one taxonomy (ADR 0007).

Not switched on: no page reads these rows. The extractor exists so that
``scripts/run_eval.py`` can compare it with the current pipeline on labelled
reviews; the ADR says what it must beat before any module uses it.

The taxonomy is the Win/Loss one, so reviews and deals share a vocabulary.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from database.db import get_conn, init_schema, query_rows
from modules.quotes import find_excerpt
from modules.review_population import CUSTOMER_REVIEW
from modules.winloss import CATEGORIES
from utils.llm import LLMConfigError, call_structured, provenance
from utils.untrusted import outside

logger = logging.getLogger(__name__)

POLARITY = {"negative": -1, "neutral": 0, "positive": 1}
KINDS = ("complaint", "praise", "wish", "switch", "comparison")
_MIN_QUOTE = 8              # "Great UI" is an opinion; the 20 of quotes.py is for display
_WORKERS = 4

_SYSTEM_PROMPT = """\
You read one customer review of a software product and list every opinion in it.

Rules:
- One entry per opinion. A sentence that praises one thing and criticises another holds two
- quote is copied character for character from the review, as short as still makes sense
- aspect is what the opinion is about: {aspects}
- kind is complaint, praise, wish (something missing they want), switch (moving to or from another \
product) or comparison (with another product)
- other_product and direction only for switch (from, to) and comparison (better, worse, seen from the \
reviewed product); otherwise null
- An empty list is right for a review without opinions
""".format(aspects=", ".join(f"{k} ({v})" for k, v in CATEGORIES.items()))

_USER_PROMPT_TEMPLATE = "Reviewed product: {competitor}\n\n{review}\n\nList the opinions now."


class _Opinion(BaseModel):
    aspect: Literal["pricing", "features", "support", "ux", "reliability", "integrations", "other"]
    sub_aspect: str = Field(description="Two to four words, e.g. per-seat pricing")
    polarity: Literal["negative", "neutral", "positive"]
    kind: Literal["complaint", "praise", "wish", "switch", "comparison"]
    other_product: str | None
    direction: Literal["from", "to", "better", "worse"] | None
    quote: str = Field(description="Exact excerpt of the review")


class ReviewOpinions(BaseModel):
    opinions: list[_Opinion]


def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def prompt_for(competitor: str, text: str) -> str:
    return _SYSTEM_PROMPT + _USER_PROMPT_TEMPLATE.format(competitor=competitor, review=outside(text, "review"))


def generated_by(model: str | None = None) -> dict[str, str]:
    return provenance(_SYSTEM_PROMPT, _USER_PROMPT_TEMPLATE, model=model)


def _call_claude(system: str, user: str, model: str | None) -> list[dict[str, Any]]:
    answer = call_structured(system, user, ReviewOpinions, max_tokens=3000, label="Opinions", model=model)
    return answer.model_dump()["opinions"]


def extract(competitor: str, text: str, model: str | None = None) -> tuple[list[dict[str, Any]], int]:
    """(opinions whose quote is in the review, how many were dropped because it is not)."""
    user = _USER_PROMPT_TEMPLATE.format(competitor=competitor, review=outside(text, "review"))
    raw = _call_claude(_SYSTEM_PROMPT, user, model)
    kept: dict[tuple, dict[str, Any]] = {}
    rejected = 0
    for o in raw:
        quote = find_excerpt(o["quote"], text, _MIN_QUOTE)
        if quote is None:
            rejected += 1
            continue
        paired = o["kind"] in ("switch", "comparison")
        kept.setdefault((o["aspect"], o["polarity"], o["kind"], quote), {
            "aspect": o["aspect"], "sub_aspect": o["sub_aspect"].strip()[:60] or None,
            "polarity": POLARITY[o["polarity"]], "kind": o["kind"],
            "other_product": o["other_product"] if paired else None,
            "direction": o["direction"] if paired else None, "quote": quote,
        })
    return list(kept.values()), rejected


def pending(model: str | None = None, competitor: str | None = None) -> list[dict[str, Any]]:
    """Customer reviews never read, changed since, or read by another model or prompt."""
    init_schema()
    by = generated_by(model)
    rows = query_rows(
        f"SELECT p.review_id, p.competitor_name, p.review_text, p.is_synthetic, r.text_hash, r.model, r.prompt_version "
        f"FROM processed_reviews p LEFT JOIN review_opinion_runs r ON r.review_id = p.review_id "
        f"WHERE p.review_id IS NOT NULL AND {CUSTOMER_REVIEW} AND (:c IS NULL OR p.competitor_name = :c) "
        "ORDER BY p.review_id", {"c": competitor})
    return [
        r for r in rows
        if (r["text_hash"], r["model"], r["prompt_version"])
        != (text_hash(r["review_text"]), by["model"], by["prompt_version"])
    ]


def store(review: dict[str, Any], opinions: list[dict[str, Any]], rejected: int, by: dict[str, str]) -> None:
    """Replace everything known about one review, in one transaction."""
    with closing(get_conn()) as conn, conn:
        conn.execute("DELETE FROM review_opinions WHERE review_id = ?", (review["review_id"],))
        conn.executemany(
            "INSERT INTO review_opinions (review_id, aspect, sub_aspect, polarity, kind, other_product, direction, "
            "quote, is_synthetic) VALUES (:review_id, :aspect, :sub_aspect, :polarity, :kind, :other_product, "
            ":direction, :quote, :is_synthetic)",
            [{**o, "review_id": review["review_id"], "is_synthetic": review["is_synthetic"]} for o in opinions],
        )
        conn.execute(
            "INSERT OR REPLACE INTO review_opinion_runs (review_id, text_hash, model, prompt_version, rejected, "
            "processed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (review["review_id"], text_hash(review["review_text"]), by["model"], by["prompt_version"], rejected,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )


def process(reviews: list[dict[str, Any]], model: str | None = None,
            progress: Callable[[int, int], None] = lambda done, total: None) -> dict[str, int]:
    """Read and store these reviews. One that fails stays pending and does not stop the rest."""
    by = generated_by(model)
    counts = {"reviews": 0, "opinions": 0, "rejected": 0, "failed": 0}

    def read(review: dict[str, Any]) -> tuple[dict[str, Any], Any]:
        try:
            return review, extract(review["competitor_name"], review["review_text"], model)
        except LLMConfigError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Review %s was not read: %s", review["review_id"], exc)
            return review, None

    with ThreadPoolExecutor(_WORKERS) as pool:
        for done, (review, result) in enumerate(pool.map(read, reviews), start=1):
            if result is None:
                counts["failed"] += 1
            else:
                opinions, rejected = result
                store(review, opinions, rejected, by)
                counts["reviews"] += 1
                counts["opinions"] += len(opinions)
                counts["rejected"] += rejected
            progress(done, len(reviews))
    return counts
