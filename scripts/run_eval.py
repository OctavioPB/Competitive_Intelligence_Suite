"""Measure output quality on labelled real reviews (ADR 0006). Run by hand; not part of pytest.

    python scripts/run_eval.py agreement                    # do two people agree?
    python scripts/run_eval.py pipeline                     # score of the current pipeline
    python scripts/run_eval.py opinions --model claude-haiku-5-5   # paid: the extractor of ADR 0007
    python scripts/run_eval.py opinions --run opinions-claude-haiku-5-5-tune.json   # score it again, free
    python scripts/run_eval.py search                       # meaning-only against hybrid search (ADR 0008)
    python scripts/run_eval.py ask                          # paid: counts and refusals of Ask
    python scripts/run_eval.py shares                       # complaint shares corrected with the labels

Use --split final only for a decision; adjust prompts on the default, tune.
"""

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluation import labels, scoring  # noqa: E402
from modules import ask, opinions  # noqa: E402
from modules.evidence_stats import rate_interval  # noqa: E402
from modules.review_counts import run_query  # noqa: E402
from modules.winloss import CATEGORIES, categorize  # noqa: E402
from utils import llm  # noqa: E402
from utils.llm_cost import confirm, estimate  # noqa: E402

RUNS_DIR = Path(labels.__file__).parent / "runs"
NEUTRAL_BAND = 0.05             # VADER's own convention for a neutral score
MIN_QUOTES_VERIFIED = 0.95      # ADR 0007
_UNNAMED = ("misc", "insufficient_data")


class EvalError(Exception):
    """Stops the run with a message."""


# ── Data ──────────────────────────────────────────────────────────────────────


def reference(split: str | None, allow_sample: bool) -> list[tuple[str, dict, list[dict]]]:
    """(hash, stored review, the reference annotator's opinions) for the labelled reviews of a split."""
    annotators = labels.load()
    if not annotators:
        raise EvalError("No labels yet. Start with: python scripts/label_reviews.py sheet")
    first = annotators[min(annotators)]
    stored = labels.stored_reviews()
    wanted = [h for h in sorted(first) if split is None or labels.split_of(h) == split]
    missing = [h for h in wanted if h not in stored]
    if missing:
        print(f"{len(missing)} labelled reviews are not in this database and are left out: "
              + ", ".join(h[:10] for h in missing[:10]))
    rows = [(h, stored[h], first[h]) for h in wanted if h in stored]
    _refuse_sample([r for _, r, _ in rows], allow_sample)
    if not rows:
        raise EvalError(f"None of the labelled reviews of the '{split}' split are in this database.")
    return rows


def _refuse_sample(reviews: list[dict], allow_sample: bool) -> None:
    if not any(r["is_synthetic"] for r in reviews):
        return
    if not allow_sample:
        raise EvalError("These reviews are sample data. A score on them says nothing about real quality.")
    print("*** SAMPLE DATA: these figures only show that the script works. They are not a quality score. ***")


def questions(split: str) -> list[dict]:
    if not labels.QUESTIONS_PATH.exists():
        raise EvalError(f"No questions yet. Write {labels.QUESTIONS_PATH.name} as described in evaluation/GUIDELINES.md")
    found = json.loads(labels.QUESTIONS_PATH.read_text(encoding="utf-8"))
    return [q for q in found if q["split"] == split]


# ── Opinions ──────────────────────────────────────────────────────────────────


def pipeline_opinions(review: dict) -> list[dict]:
    """What the current pipeline says about a review: one topic, one score."""
    if (review["topic_cluster"] or 0) < 0 or not review["topic_label"] or review["topic_label"] in _UNNAMED:
        return []
    score = review["sentiment_score"] or 0.0
    polarity = 0 if abs(score) < NEUTRAL_BAND else (1 if score > 0 else -1)
    return [{"aspect": categorize(review["topic_label"]), "polarity": polarity}]


def _aspects(found: list[dict]) -> set:
    return {o["aspect"] for o in found}


def _aspect_polarity(found: list[dict]) -> set:
    return {(o["aspect"], o["polarity"]) for o in found}


def _overall(found: list[dict]) -> int:
    total = sum(o["polarity"] for o in found)
    return (total > 0) - (total < 0)


def _show(name: str, value: float, limits: tuple[float, float]) -> None:
    print(f"  {name:<34} {value:6.3f}   95% interval {limits[0]:.3f} to {limits[1]:.3f}")


def score(expected: list[list[dict]], found: list[list[dict]]) -> dict[str, list]:
    """Per measure, the items the scoring functions take. Prints each score."""
    items = {
        "aspect": [(_aspects(e), _aspects(f)) for e, f in zip(expected, found)],
        "aspect and polarity": [(_aspect_polarity(e), _aspect_polarity(f)) for e, f in zip(expected, found)],
    }
    for name, pairs in items.items():
        _show(f"F1, {name}", scoring.f1(pairs), scoring.interval(pairs, scoring.f1))
    same = [float(_overall(e) == _overall(f)) for e, f in zip(expected, found)]
    _show("overall polarity right", scoring.mean(same), scoring.interval(same, scoring.mean))
    return items


def run_agreement(args: argparse.Namespace) -> None:
    annotators = labels.load()
    names = sorted(annotators)
    if len(names) < 2:
        raise EvalError("Agreement needs labels from two annotators.")
    a, b = annotators[names[0]], annotators[names[1]]
    both = sorted(a.keys() & b.keys())
    if not both:
        raise EvalError("The two annotators have no review in common.")
    print(f"{names[0]} and {names[1]}, {len(both)} reviews in common")
    if len(both) < 50:
        print("  Fewer than the 50 the ADR asks for; read the figures with care.")
    score([a[h] for h in both], [b[h] for h in both])
    print(f"  {'kappa, overall polarity':<34} {scoring.kappa([_overall(a[h]) for h in both], [_overall(b[h]) for h in both]):6.3f}")
    for aspect in CATEGORIES:
        k = scoring.kappa([aspect in _aspects(a[h]) for h in both], [aspect in _aspects(b[h]) for h in both])
        print(f"  {'kappa, mentions ' + aspect:<34} {k:6.3f}")


def run_pipeline(args: argparse.Namespace) -> None:
    rows = reference(args.split, args.allow_sample)
    print(f"Current pipeline, {args.split} split, {len(rows)} reviews")
    score([e for _, _, e in rows], [pipeline_opinions(r) for _, r, _ in rows])


def predict(rows: list[tuple[str, dict, list[dict]]], model: str) -> dict:
    """Run the extractor. The saved run holds no review text."""

    def one(row):
        review_hash, review, _ = row
        try:
            found, rejected = opinions.extract(review["competitor_name"], review["review_text"], model)
        except llm.LLMConfigError:
            raise
        except Exception as exc:  # noqa: BLE001 — one failure must not waste the calls already paid for
            print(f"  {review_hash[:10]} failed and counts as no opinions: {exc}")
            return review_hash, {"opinions": [], "kept": 0, "rejected": 0, "failed": True}
        return review_hash, {
            "opinions": [{"aspect": o["aspect"], "polarity": o["polarity"], "kind": o["kind"]} for o in found],
            "kept": len(found), "rejected": rejected,
        }

    with ThreadPoolExecutor(4) as pool:
        return {"generated_by": opinions.generated_by(model), "reviews": dict(pool.map(one, rows))}


def run_opinions(args: argparse.Namespace) -> None:
    rows = reference(args.split, args.allow_sample)
    if args.run:
        run = json.loads((RUNS_DIR / Path(args.run).name).read_text(encoding="utf-8"))
        unread = [h for h, _, _ in rows if h not in run["reviews"]]
        if unread:
            raise EvalError(f"The run covers other reviews: {len(unread)} of this split are not in it.")
    else:
        chars = sum(len(opinions.prompt_for(r["competitor_name"], r["review_text"])) for _, r, _ in rows)
        if not confirm(estimate(args.model, chars, len(rows), 1000), args.yes):
            raise EvalError("Stopped; nothing was spent.")
        run = predict(rows, args.model)
        RUNS_DIR.mkdir(exist_ok=True)
        path = RUNS_DIR / f"opinions-{re.sub(r'[^a-z0-9.-]', '_', args.model)}-{args.split}.json"
        path.write_text(json.dumps(run, indent=1), encoding="utf-8")
        print(f"Saved to {path}")

    expected = [e for _, _, e in rows]
    print(f"Current pipeline, {args.split} split, {len(rows)} reviews")
    before = score(expected, [pipeline_opinions(r) for _, r, _ in rows])
    print(f"Opinions, {run['generated_by']['model']}, prompt {run['generated_by']['prompt_version']}")
    found = [run["reviews"][h] for h, _, _ in rows]
    after = score(expected, [f["opinions"] for f in found])

    print("Difference (opinions minus pipeline)")
    better = []
    for name in before:
        change, limits = scoring.difference(before[name], after[name], scoring.f1)
        _show(f"F1, {name}", change, limits)
        better.append(limits[0] > 0)
    kept, rejected = sum(f["kept"] for f in found), sum(f["rejected"] for f in found)
    verified = kept / (kept + rejected) if kept + rejected else 0.0
    _show("quotes found in the review", verified, rate_interval(kept, kept + rejected) or (0.0, 0.0))
    passed = all(better) and verified >= MIN_QUOTES_VERIFIED
    print(f"Rule of ADR 0007: {'met' if passed else 'not met'} on the {args.split} split."
          + ("" if args.split == "final" else " Only the final split decides."))


# ── Ask ───────────────────────────────────────────────────────────────────────


def run_search(args: argparse.Namespace) -> None:
    found = questions(args.split)
    stored = labels.stored_reviews()
    _refuse_sample(list(stored.values()), args.allow_sample)
    hashes = {r["review_id"]: h for h, r in stored.items()}
    usable = [q for q in found if q["kind"] == "text" and set(q["relevant"]) & stored.keys()]
    if not usable:
        raise EvalError("No question of this split has its reviews in this database.")
    print(f"{len(usable)} questions, share of the expected reviews among the {ask.TOP_K} found")
    recalls = {}
    for ranking in ("semantic", "hybrid"):
        recalls[ranking] = []
        for q in usable:
            sources, method = ask.search(q["question"], q["competitor"], ranking=ranking)
            if method != ranking:
                raise EvalError("sentence-transformers is needed to compare the two searches.")
            recalls[ranking].append(
                scoring.recall(set(q["relevant"]) & stored.keys(), [hashes.get(s["review_id"]) for s in sources]))
        _show(ranking, scoring.mean(recalls[ranking]), scoring.interval(recalls[ranking], scoring.mean))
    change, limits = scoring.difference(recalls["semantic"], recalls["hybrid"], scoring.mean)
    _show("hybrid minus semantic", change, limits)
    print("Hybrid finds more: set ASK_RANKING=hybrid." if limits[0] > 0 else "No clear gain: keep semantic.")

    def top(q):
        sources, _ = ask.search(q["question"], q["competitor"], ranking="semantic")
        return sources[0]["score"] if sources else 0.0

    cut = scoring.best_cutoff([top(q) for q in usable], [top(q) for q in found if q["kind"] == "unanswerable"])
    if cut:
        print(f"Suggested MIN_SIMILARITY in modules/ask.py: {cut[0]:.3f} (balanced accuracy {cut[1]:.2f})")


def run_ask(args: argparse.Namespace) -> None:
    found = [q for q in questions(args.split) if q["kind"] in ("count", "unanswerable")]
    _refuse_sample(list(labels.stored_reviews().values()), args.allow_sample)
    if not found:
        raise EvalError("This split has no counting or unanswerable questions.")
    chars = sum(len(ask._source_block(ask.whole_corpus(q["competitor"]) or [])) or 20_000 for q in found) * 2
    if not confirm(estimate(llm.MODEL, chars, len(found), 2500), args.yes):
        raise EvalError("Stopped; nothing was spent.")
    right: dict[str, list[bool]] = {"count": [], "unanswerable": []}
    for q in found:
        result = ask.ask(q["question"], q["competitor"])
        answer = result["answer"] or ""
        if q["kind"] == "count":
            expected, _ = run_query("count_reviews", q["count"])
            ok = re.search(rf"(?<![\d.,]){expected['matching']}(?![\d]|[.,]\d)", answer.replace(",", "")) is not None
        else:
            ok = not result["cited"]        # a refusal cites nothing
        right[q["kind"]].append(ok)
        print(f"  {'ok  ' if ok else 'MISS'} {q['question']}")
    for kind, results in right.items():
        if results:
            _show(f"{kind} questions right", scoring.mean(results), rate_interval(sum(results), len(results)))


# ── Corrected shares ──────────────────────────────────────────────────────────


def run_shares(args: argparse.Namespace) -> None:
    from database.db import query_rows

    rows = reference(None, args.allow_sample)
    human = {h: e for h, _, e in rows}
    read = {r["review_id"] for r in query_rows("SELECT review_id FROM review_opinion_runs")}
    if not read:
        raise EvalError("This needs the model's opinions on the other reviews: python scripts/extract_opinions.py")
    by_review: dict[int, list[dict]] = {}
    for o in query_rows("SELECT review_id, aspect, polarity FROM review_opinions"):
        by_review.setdefault(o["review_id"], []).append(o)

    def complains(found: list[dict], aspect: str) -> float:
        return float((aspect, -1) in _aspect_polarity(found))

    stored = labels.stored_reviews()
    for name in sorted({r["competitor_name"] for r in stored.values()}):
        ids = {h: r["review_id"] for h, r in stored.items() if r["competitor_name"] == name and r["review_id"] in read}
        labelled = [h for h in ids if h in human]
        others = [h for h in ids if h not in human]
        print(f"{name}: {len(labelled)} labelled reviews, {len(others)} read only by the model")
        for aspect, label in CATEGORIES.items():
            result = scoring.corrected_share(
                [complains(human[h], aspect) for h in labelled],
                [complains(by_review.get(ids[h], []), aspect) for h in labelled],
                [complains(by_review.get(ids[h], []), aspect) for h in others],
            )
            if result is None:
                print(f"  Not enough labels for an interval (at least {scoring.MIN_LABELS_FOR_CORRECTION} needed).")
                break
            _show(f"complain about {label.lower()}", *result)


COMMANDS = {
    "agreement": run_agreement, "pipeline": run_pipeline, "opinions": run_opinions,
    "search": run_search, "ask": run_ask, "shares": run_shares,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--split", choices=("tune", "final"), default="tune")
    parser.add_argument("--model", default=llm.MODEL)
    parser.add_argument("--run", help="score a saved run instead of calling Claude")
    parser.add_argument("--allow-sample", action="store_true", help="accept sample data, to try the script")
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    args = parser.parse_args(argv)
    try:
        COMMANDS[args.command](args)
    except (EvalError, labels.LabelError, llm.LLMConfigError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
