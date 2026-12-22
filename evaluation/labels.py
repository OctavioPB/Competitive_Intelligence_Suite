"""Labelled reviews (ADR 0006): sample them, fill them in as a spreadsheet, store them without text.

Git holds only ``evaluation/labels/<annotator>.json``: a hash per review, and
quotes as character positions. The text stays in the local database, because it
belongs to its authors. Positions count in the review with runs of whitespace
collapsed to one space (``clean``).
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from database.db import query_rows
from modules.opinions import KINDS, POLARITY, text_hash
from modules.quotes import find_excerpt
from modules.review_population import CUSTOMER_REVIEW
from modules.settings_store import competitor_names
from modules.winloss import CATEGORIES

LABELS_DIR = Path(__file__).parent / "labels"
QUESTIONS_PATH = Path(__file__).parent / "questions.json"
SHEET_COLUMNS = ["hash", "competitor", "source", "date", "rating", "review",
                 "aspect", "polarity", "kind", "quote"]
NO_OPINION = "none"
_MIN_QUOTE = 3


class LabelError(ValueError):
    """The message names the row to fix."""


def clean(text: str) -> str:
    return " ".join(text.split())


def split_of(review_hash: str) -> str:
    """'tune' (40%) or 'final' (60%), fixed by the text, so nobody can move a review across."""
    return "tune" if int(review_hash[:8], 16) % 10 < 4 else "final"


def stored_reviews() -> dict[str, dict[str, Any]]:
    """Every customer review in the active database, by hash."""
    rows = query_rows(
        "SELECT review_id, competitor_name, source, date, rating, review_text, topic_label, topic_cluster, "
        f"sentiment_score, is_synthetic FROM processed_reviews WHERE {CUSTOMER_REVIEW} ORDER BY review_id DESC")
    return {text_hash(r["review_text"]): r for r in rows}


def sample(total: int, *, allow_sample_data: bool = False) -> list[tuple[str, dict[str, Any]]]:
    """The same number of reviews per competitor, drawn at random within each.

    Order comes from the hash: random with respect to the content, and the same
    for every annotator, so the first 50 of two sheets are the same 50. Drawing
    by source or rating as well would break the corrected estimates, which need
    a plain random sample of each competitor's reviews.
    """
    reviews = stored_reviews()
    if not allow_sample_data and any(r["is_synthetic"] for r in reviews.values()):
        reviews = {h: r for h, r in reviews.items() if not r["is_synthetic"]}
        if not reviews:
            raise LabelError("This database holds only sample data. Labels need real reviews.")
    per_competitor = {
        name: sorted(h for h, r in reviews.items() if r["competitor_name"] == name) for name in competitor_names()
    }
    rounds = zip(*(h + [None] * (max(map(len, per_competitor.values())) - len(h)) for h in per_competitor.values()))
    picked = [h for group in rounds for h in group if h is not None]
    return [(h, reviews[h]) for h in picked[:total]]


def write_sheet(path: Path, picked: list[tuple[str, dict[str, Any]]]) -> None:
    """A CSV for a spreadsheet. One row per review; copy a row to add another opinion."""
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(SHEET_COLUMNS)
        for review_hash, r in picked:
            text = clean(r["review_text"])
            # A cell starting with one of these runs as a formula in a spreadsheet.
            text = f"'{text}" if text[:1] in "=+-@" else text
            writer.writerow([review_hash, r["competitor_name"], r["source"], r["date"], r["rating"], text, "", "", "", ""])


def read_sheet(path: Path) -> list[dict[str, Any]]:
    """Labels from a filled-in sheet. Reviews without any label are skipped as not done yet."""
    reviews = stored_reviews()
    found: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for number, row in enumerate(csv.DictReader(f), start=2):
            aspect = (row.get("aspect") or "").strip().lower()
            if not aspect:
                continue
            review = reviews.get(row["hash"])
            if review is None:
                raise LabelError(f"Row {number}: this review is not in the active database")
            entry = found.setdefault(row["hash"], {"review": row["hash"], "opinions": []})
            if aspect == NO_OPINION:
                continue
            entry["opinions"].append(_opinion(number, aspect, row, review["review_text"]))
    return [found[h] for h in sorted(found)]


def _opinion(number: int, aspect: str, row: dict[str, str], text: str) -> dict[str, Any]:
    polarity, kind = (row.get("polarity") or "").strip().lower(), (row.get("kind") or "").strip().lower()
    for value, allowed, column in (
        (aspect, CATEGORIES, "aspect"), (polarity, POLARITY, "polarity"), (kind, KINDS, "kind"),
    ):
        if value not in allowed:
            raise LabelError(f"Row {number}: {column} must be one of {', '.join(allowed)}")
    quote = find_excerpt(row.get("quote") or "", text, _MIN_QUOTE)
    if quote is None:
        raise LabelError(f"Row {number}: the quote is not copied exactly from the review")
    start = clean(text).index(quote)
    return {"aspect": aspect, "polarity": POLARITY[polarity], "kind": kind, "quote": [start, start + len(quote)]}


def save(annotator: str, labels: list[dict[str, Any]], directory: Path = LABELS_DIR) -> Path:
    if not re.fullmatch(r"[a-z0-9_-]{1,20}", annotator):
        raise LabelError("Annotator: a short code such as a1. It goes into git, so do not use a name.")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{annotator}.json"
    path.write_text(json.dumps(labels, indent=1) + "\n", encoding="utf-8")
    return path


def load(directory: Path = LABELS_DIR) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """{annotator: {review hash: opinions}}. The first annotator, by name, is the reference."""
    return {
        path.stem: {e["review"]: e["opinions"] for e in json.loads(path.read_text(encoding="utf-8"))}
        for path in sorted(directory.glob("*.json"))
    }
