"""Opinion extraction (ADR 0007) and the evaluation tools (ADR 0006). No network, no Claude."""

import csv
import json

import numpy as np
import pytest

from evaluation import labels, scoring
from modules import opinions
from scripts import run_eval

MIXED = "Great pipeline view, but support takes a week."


def _seed(rows, synthetic=0):
    """rows: (competitor, text). Returns nothing; review ids start at 1."""
    from contextlib import closing

    from database.db import get_conn, init_schema

    init_schema()
    with closing(get_conn()) as conn, conn:
        for i, (competitor, text) in enumerate(rows, start=1):
            conn.execute(
                "INSERT INTO reviews (id, source, competitor_name, review_text, rating, date, is_synthetic) "
                "VALUES (?, 'g2', ?, ?, 2, '2026-01-01', ?)", (i, competitor, text, synthetic))
            conn.execute(
                "INSERT INTO processed_reviews (review_id, source, competitor_name, review_text, rating, date, "
                "sentiment_score, topic_label, topic_cluster, is_synthetic) "
                "VALUES (?, 'g2', ?, ?, 2, '2026-01-01', -0.5, 'Support tickets', 1, ?)", (i, competitor, text, synthetic))


def _opinion(aspect, polarity, quote, **more):
    return {"aspect": aspect, "sub_aspect": "x", "polarity": polarity, "kind": "complaint",
            "other_product": None, "direction": None, "quote": quote, **more}


@pytest.fixture()
def claude(monkeypatch):
    def answer(*found):
        monkeypatch.setattr(opinions, "_call_claude", lambda *_: list(found))
    return answer


# ── Extraction ────────────────────────────────────────────────────────────────


def test_a_mixed_review_gives_one_opinion_each_way(claude):
    claude(_opinion("features", "positive", "Great pipeline view", kind="praise", direction="better"),
           _opinion("support", "negative", "support takes a week"),
           _opinion("support", "negative", "support takes a week"),         # repeated
           _opinion("pricing", "negative", "far too expensive"))            # invented
    found, rejected = opinions.extract("HubSpot", MIXED)
    assert [(o["aspect"], o["polarity"]) for o in found] == [("features", 1), ("support", -1)]
    assert rejected == 1
    assert found[0]["direction"] is None                                    # only for switches and comparisons


def test_reprocessing_never_duplicates_and_only_changes_are_pending(claude):
    from database.db import execute, query_rows

    _seed([("HubSpot", MIXED), ("HubSpot", "No opinion here at all.")])
    claude(_opinion("support", "negative", "support takes a week"))
    assert len(opinions.pending()) == 2
    done = opinions.process(opinions.pending())
    assert done == {"reviews": 2, "opinions": 1, "rejected": 1, "failed": 0}
    assert opinions.pending() == []                                         # also the one without opinions
    assert len(opinions.pending(model="another-model")) == 2

    execute("UPDATE processed_reviews SET review_text = ? WHERE review_id = 1", (MIXED + " Really.",))
    assert [r["review_id"] for r in opinions.pending()] == [1]
    opinions.process(opinions.pending())
    assert query_rows("SELECT COUNT(*) AS n FROM review_opinions") == [{"n": 1}]


def test_one_failure_leaves_that_review_pending(monkeypatch):
    _seed([("HubSpot", MIXED), ("HubSpot", "Broken one.")])

    def sometimes(system, user, model):
        if "Broken" in user:
            raise RuntimeError("no answer")
        return []

    monkeypatch.setattr(opinions, "_call_claude", sometimes)
    assert opinions.process(opinions.pending())["failed"] == 1
    assert [r["review_id"] for r in opinions.pending()] == [2]


def test_the_taxonomy_is_the_one_deals_use():
    from typing import get_args

    from modules.winloss import CATEGORIES

    assert set(get_args(opinions._Opinion.model_fields["aspect"].annotation)) == set(CATEGORIES)
    assert set(get_args(opinions._Opinion.model_fields["kind"].annotation)) == set(opinions.KINDS)


# ── Labels ────────────────────────────────────────────────────────────────────


def _fill(path, fill):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = [{**row, **extra} for row in rows for extra in fill(row)]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, labels.SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows(out)


def test_labels_hold_positions_and_never_text(tmp_path):
    _seed([("HubSpot", MIXED.replace(" but", "\n  but")), ("Salesforce", "=1+1 is a formula, not a review.")])
    sheet = tmp_path / "s.csv"
    labels.write_sheet(sheet, labels.sample(10))
    assert "'=1+1" in sheet.read_text(encoding="utf-8-sig")

    def fill(row):
        if row["competitor"] != "HubSpot":
            return [{"aspect": "none"}]
        return [{"aspect": "features", "polarity": "positive", "kind": "praise", "quote": "Great pipeline view"},
                {"aspect": "Support", "polarity": "negative", "kind": "complaint", "quote": "support takes a week"}]

    _fill(sheet, fill)
    path = labels.save("a1", labels.read_sheet(sheet), tmp_path)
    stored = path.read_text(encoding="utf-8")
    assert "pipeline" not in stored and "HubSpot" not in stored
    loaded = labels.load(tmp_path)["a1"]
    assert sorted(map(len, loaded.values())) == [0, 2]
    start, end = loaded[opinions.text_hash(MIXED)][1]["quote"]
    assert labels.clean(MIXED)[start:end] == "support takes a week"


@pytest.mark.parametrize("bad, message", [
    ({"aspect": "price"}, "aspect"), ({"polarity": "bad"}, "polarity"), ({"kind": "rant"}, "kind"),
    ({"quote": "support takes a month"}, "quote"),
])
def test_mistakes_in_a_sheet_name_the_row(tmp_path, bad, message):
    _seed([("HubSpot", MIXED)])
    sheet = tmp_path / "s.csv"
    labels.write_sheet(sheet, labels.sample(10))
    good = {"aspect": "support", "polarity": "negative", "kind": "complaint", "quote": "support takes a week"}
    _fill(sheet, lambda _: [{**good, **bad}])
    with pytest.raises(labels.LabelError, match=f"Row 2: .*{message}"):
        labels.read_sheet(sheet)


def test_sampling_is_balanced_stable_and_refuses_sample_data():
    _seed([("HubSpot", f"HubSpot review number {i}") for i in range(30)]
          + [("Pipedrive", f"Pipedrive review number {i}") for i in range(5)])
    picked = labels.sample(8)
    assert [r["competitor_name"] for _, r in picked].count("Pipedrive") == 4
    assert labels.sample(20)[:8] == picked
    with pytest.raises(labels.LabelError):
        labels.save("Ana Pérez", [])


def test_sample_data_is_not_offered_for_labelling():
    _seed([("HubSpot", MIXED)], synthetic=1)
    with pytest.raises(labels.LabelError):
        labels.sample(5)
    assert len(labels.sample(5, allow_sample_data=True)) == 1


# ── Scores ────────────────────────────────────────────────────────────────────


def test_scores_are_repeatable_and_paired():
    pairs = [({"a"}, {"a"}), ({"a", "b"}, {"a"}), ({"c"}, set())] * 10
    assert scoring.f1(pairs) == pytest.approx(2 * 20 / 60)
    assert scoring.interval(pairs, scoring.f1) == scoring.interval(pairs, scoring.f1)
    same, limits = scoring.difference(pairs, pairs, scoring.f1)
    assert (same, limits) == (0.0, (0.0, 0.0))
    assert scoring.kappa([1, 1, 0, 0], [1, 1, 0, 0]) == 1.0
    assert scoring.kappa([1, 0, 1, 0], [1, 1, 0, 0]) == 0.0
    assert scoring.best_cutoff([0.6, 0.7], [0.1, 0.2]) == (pytest.approx(0.4), 1.0)


def test_corrected_share_covers_the_truth_and_is_tighter_than_labels_alone():
    """200 simulated studies: a biased model, 80 labels, 1,000 unlabelled reviews."""
    rng = np.random.default_rng(1)
    covered, width, plain = 0, [], []
    for _ in range(200):
        truth = rng.random(1080) < 0.30
        model = np.where(truth, rng.random(1080) < 0.95, rng.random(1080) < 0.15)     # says 39%, not 30%
        estimate, (low, high) = scoring.corrected_share(truth[:80], model[:80], model[80:])
        covered += low <= 0.30 <= high
        width.append(high - low)
        plain.append(2 * 1.96 * truth[:80].std(ddof=1) / 80**0.5)
    assert covered / 200 > 0.90
    assert np.mean(width) < 0.8 * np.mean(plain)
    assert scoring.corrected_share([1, 0] * 10, [1, 0] * 10, [1, 0] * 50) is None
    useless, _ = scoring.corrected_share([1, 0] * 30, [1] * 60, [1] * 100)
    assert useless == 0.5


# ── The script ────────────────────────────────────────────────────────────────


@pytest.fixture()
def study(monkeypatch, tmp_path):
    def build(synthetic=0):
        texts = [f"Great pipeline view {i}, but support takes a week." for i in range(40)]
        _seed([("HubSpot", t) for t in texts], synthetic)
        both = [{"aspect": "features", "polarity": 1, "kind": "praise", "quote": [0, 19]},
                {"aspect": "support", "polarity": -1, "kind": "complaint", "quote": [25, 45]}]
        labels.save("a1", [{"review": opinions.text_hash(t), "opinions": both} for t in texts], tmp_path)
        labels.save("a2", [{"review": opinions.text_hash(t), "opinions": both[1:]} for t in texts], tmp_path)

    load = labels.load
    monkeypatch.setattr(labels, "load", lambda: load(tmp_path))
    monkeypatch.setattr(run_eval, "RUNS_DIR", tmp_path / "runs")
    return build


def test_sample_reviews_are_refused(study, capsys):
    study(synthetic=1)
    assert run_eval.main(["pipeline"]) == 1
    assert "sample data" in capsys.readouterr().out
    assert run_eval.main(["pipeline", "--allow-sample"]) == 0
    assert "SAMPLE DATA" in capsys.readouterr().out


def test_opinions_are_compared_with_the_pipeline_and_runs_rescore_the_same(study, claude, capsys):
    study()
    claude(_opinion("features", "positive", "Great pipeline view"), _opinion("support", "negative", "support takes a week"))
    assert run_eval.main(["opinions", "--model", "claude-haiku-5-5", "--yes"]) == 0
    first = capsys.readouterr().out
    assert "roughly $" in first and "Rule of ADR 0007: met on the tune split" in first
    saved = next(run_eval.RUNS_DIR.glob("*.json"))
    assert "pipeline view" not in saved.read_text(encoding="utf-8")

    claude()                                                                # must not be asked again
    assert run_eval.main(["opinions", "--run", saved.name]) == 0
    again = capsys.readouterr().out
    assert again.splitlines() == first.splitlines()[-len(again.splitlines()):]
    assert run_eval.main(["opinions", "--run", saved.name, "--split", "final"]) == 1


def test_invented_quotes_fail_the_rule(study, claude, capsys):
    study()
    claude(_opinion("features", "positive", "Great pipeline view"), _opinion("support", "negative", "support takes a week"),
           _opinion("pricing", "negative", "costs a fortune"))
    assert run_eval.main(["opinions", "--yes"]) == 0
    assert "Rule of ADR 0007: not met" in capsys.readouterr().out


def test_missing_reviews_are_named_and_agreement_is_reported(study, capsys):
    from database.db import execute

    study()
    assert run_eval.main(["agreement"]) == 0
    out = capsys.readouterr().out
    assert "40 reviews in common" in out and "kappa, mentions features" in out
    execute("DELETE FROM processed_reviews WHERE review_id <= 20")
    assert run_eval.main(["pipeline"]) == 0
    assert "not in this database" in capsys.readouterr().out


def test_nothing_is_spent_without_a_yes(study, monkeypatch, capsys):
    study()

    def never(*_):
        raise AssertionError("spent without asking")

    monkeypatch.setattr(opinions, "_call_claude", never)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert run_eval.main(["opinions"]) == 1
    assert "nothing was spent" in capsys.readouterr().out


def test_ask_questions_are_scored_against_sql(study, monkeypatch, tmp_path, capsys):
    study()
    path = tmp_path / "q.json"
    path.write_text(json.dumps([
        {"question": "How many HubSpot reviews?", "competitor": None, "kind": "count", "split": "tune",
         "count": {"competitor": "HubSpot"}},
        {"question": "Office dog?", "competitor": None, "kind": "unanswerable", "split": "tune"}]), encoding="utf-8")
    monkeypatch.setattr(labels, "QUESTIONS_PATH", path)
    answers = {"How many HubSpot reviews?": {"answer": "There are 40 reviews.", "cited": []},
               "Office dog?": {"answer": "They love it [1].", "cited": [1]}}
    monkeypatch.setattr(run_eval.ask, "ask", lambda q, c: answers[q])
    assert run_eval.main(["ask", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "ok   How many HubSpot reviews?" in out and "MISS Office dog?" in out


def test_search_comparison_runs(study, monkeypatch, tmp_path, capsys):
    import modules.ask as ask_mod

    study()
    target = opinions.text_hash("Great pipeline view 7, but support takes a week.")
    path = tmp_path / "q.json"
    path.write_text(json.dumps([
        {"question": "view 7", "competitor": "HubSpot", "kind": "text", "split": "tune", "relevant": [target]},
        {"question": "Office dog?", "competitor": None, "kind": "unanswerable", "split": "tune"}]), encoding="utf-8")
    monkeypatch.setattr(labels, "QUESTIONS_PATH", path)
    monkeypatch.setattr(ask_mod, "_encode", lambda texts: np.array([[1.0, 0.1 * (i % 5)] for i, _ in enumerate(texts)]))
    assert run_eval.main(["search"]) == 0
    out = capsys.readouterr().out
    assert "hybrid minus semantic" in out and "Suggested MIN_SIMILARITY" in out
