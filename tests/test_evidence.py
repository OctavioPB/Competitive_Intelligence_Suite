"""ADR 0001, 0003 and 0004: verified quotes, tested trends, and figures computed in code."""

import json

import numpy as np
import pandas as pd
import pytest

from tests.test_modules import _insert_reviews, _topic

_REAL = "Every renewal comes with a surprise cost increase. Support never answers."


# ── Statistics ────────────────────────────────────────────────────────────────


class TestFalseAlarms:
    """Data with no real change must rarely look like change. Seeds are fixed."""

    def test_topic_trends(self) -> None:
        from modules.evidence_stats import TREND_FDR, classify_trends

        rng = np.random.default_rng(1)
        runs = 400
        wrong = 0
        for _ in range(runs):
            now, before = rng.poisson(20, 10), rng.poisson(20, 10)      # ten topics, nothing changed
            trends = classify_trends(list(zip(now.tolist(), before.tolist())), int(now.sum()), int(before.sum()))
            wrong += bool({"rising", "declining"} & set(trends))
        # With no real change, this is exactly the rate the correction controls.
        assert wrong / runs <= TREND_FDR

    @pytest.mark.parametrize("per_month", [6, 30, 120])
    def test_review_spikes_checked_daily_for_a_quarter(self, per_month) -> None:
        from modules.evidence_stats import SPIKE_ALPHA, spike_pvalue

        rng = np.random.default_rng(2)
        runs, episodes = 60, 0
        for _ in range(runs):
            daily = rng.poisson(per_month / 30, 37 + 91)
            last_hit = -99
            for end in range(38, len(daily) + 1):
                recent, baseline = int(daily[end - 7:end].sum()), int(daily[end - 37:end - 7].sum())
                if spike_pvalue(recent, baseline, 7, 30) < SPIKE_ALPHA:
                    episodes += end - last_hit > 7          # a gap over a week is a new alert
                    last_hit = end
        assert episodes / runs <= 1                         # target: about one per quarter

    def test_sentiment(self) -> None:
        from modules.evidence_stats import SENTIMENT_ALPHA, sentiment_change_pvalue

        rng = np.random.default_rng(3)
        runs = 400
        wrong = sum(
            sentiment_change_pvalue(
                {"g2": rng.normal(0.3, 0.4, 8), "reddit": rng.normal(-0.4, 0.4, 6)},
                {"g2": rng.normal(0.3, 0.4, 20), "reddit": rng.normal(-0.4, 0.4, 5)},
                permutations=500,
            ) <= SENTIMENT_ALPHA
            for _ in range(runs)
        )
        assert wrong / runs <= SENTIMENT_ALPHA + 0.03       # room for simulation error


class TestStatistics:
    def test_benjamini_hochberg(self) -> None:
        from modules.evidence_stats import benjamini_hochberg

        result = benjamini_hochberg([0.03, 0.50, 0.04, 0.01], level=0.10)
        assert result == [True, False, True, True]
        assert benjamini_hochberg([]) == []

    def test_trend_follows_share_not_count(self) -> None:
        from modules.evidence_stats import classify_trends

        # More mentions than before, but reviews tripled: the share fell.
        assert classify_trends([(22, 20)], 300, 100) == ["declining"]
        assert classify_trends([(50, 0)], 100, 0) == ["insufficient_data"]

    def test_fixed_mix_ignores_a_shift_between_sources(self) -> None:
        from modules.evidence_stats import compare_fixed_mix

        # Nobody changed their mind; Reddit just wrote more.
        result = compare_fixed_mix({"g2": [0.5] * 2, "reddit": [-0.5] * 18}, {"g2": [0.5] * 18, "reddit": [-0.5] * 2})
        assert result.change == pytest.approx(0)

    def test_no_shared_source_means_no_comparison(self) -> None:
        from modules.evidence_stats import compare_fixed_mix, sentiment_change_pvalue

        result = compare_fixed_mix({"g2": [0.5] * 20}, {"reddit": [-0.5] * 20})
        assert (result.current, result.previous, result.change) == (0.5, -0.5, None)
        assert result.excluded_sources == ("g2", "reddit")
        assert sentiment_change_pvalue({"g2": [0.5] * 20}, {"reddit": [-0.5] * 20}) is None


# ── Quotes ────────────────────────────────────────────────────────────────────


class TestVerifyQuote:
    _SENT = [
        {"review_id": 7, "competitor_name": "Salesforce", "source": "g2", "date": "2025-12-01", "rating": 1.5,
         "is_synthetic": 0, "review_text": "It’s an unreliable   product.\nWe “lost” entire meeting notes twice."},
        {"review_id": 8, "competitor_name": "HubSpot", "source": "g2", "date": None, "rating": None,
         "is_synthetic": 1, "review_text": "The free tier is basically a bait-and-switch."},
    ]

    def _verify(self, quote, review_id=7, competitor="Salesforce"):
        from modules.quotes import verify_quote

        return verify_quote(quote, review_id, competitor, self._SENT)

    def test_exact_excerpt_returns_the_reviews_own_text(self) -> None:
        quote, source = self._verify('"We "lost" entire meeting notes twice."')
        assert quote == "We “lost” entire meeting notes twice."
        assert source == {"review_id": 7, "source": "g2", "date": "2025-12-01", "rating": 1.5, "is_synthetic": False}
        across_lines = self._verify("It's an unreliable product. We")
        assert across_lines[0] == "It’s an unreliable product. We"

    @pytest.mark.parametrize(("quote", "review_id", "competitor"), [
        ("Salesforce ruined our whole quarter.", 7, "Salesforce"),              # invented
        ("We lost entire meeting notes twice.", 7, "Salesforce"),               # almost what they wrote
        ("The free tier is basically a bait-and-switch.", 7, "Salesforce"),     # another review's words
        ("The free tier is basically a bait-and-switch.", 8, "Salesforce"),     # another competitor's review
        ("entire meeting notes twice.", 99, "Salesforce"),                      # review never sent
        ("reliable product. We “lost” entire", 7, "Salesforce"),                # cut out of "unreliable"
        ("meeting notes", 7, "Salesforce"),                                     # too short
        (None, 7, "Salesforce"), ("entire meeting notes twice.", None, "Salesforce"),
    ])
    def test_rejected(self, quote, review_id, competitor) -> None:
        assert self._verify(quote, review_id, competitor) is None


# ── Battlecards ───────────────────────────────────────────────────────────────


@pytest.fixture()
def battlecards(monkeypatch, tmp_path):
    """Generate a Salesforce card from two seeded reviews and whatever the model "returns"."""
    import modules.battlecard_generator as bg

    monkeypatch.setattr(bg, "_BATTLECARD_DIR", tmp_path)
    monkeypatch.setattr(bg, "extract_wishes", lambda c: pd.DataFrame(
        {"wish_phrase_cluster": ["offline mode"], "count": [4], "sample_quotes": [[]]}))
    monkeypatch.setattr(bg, "flag_own_features", lambda df, own: df.assign(your_product_has_it=True))
    _insert_reviews([
        {"review_id": 1, "review_text": _REAL, "is_synthetic": 1},
        {"review_id": 2, "competitor_name": "HubSpot", "review_text": "HubSpot doubled our bill overnight, no warning."},
    ])

    def generate(**objection):
        draft = {
            "competitor": "Wrong", "generated_at": "1999-01-01",
            "objections": [{"pain_point": 1, "objection": "Too risky", "counter": "We migrate you.", **objection}],
            "feature_gaps": [
                {"gap_number": 1, "gap": "Offline mode", "frequency": 900, "your_advantage": "Built in."},
                {"gap_number": 5, "gap": "Time travel", "frequency": 900, "your_advantage": "Built in."},
            ],
            "recommended_pitch": "73% of their customers want out. Renewals keep getting pricier.",
        }
        monkeypatch.setattr(bg, "_call_claude", lambda system, user: json.dumps(draft))
        return bg.generate_battlecard("Salesforce")

    return generate


class TestBattlecards:
    def test_real_quote_is_kept_with_its_source(self, battlecards) -> None:
        from modules.battlecard_generator import battlecard_to_markdown, load_cached_battlecard

        card = battlecards(review_id=1, proof_quote="Every renewal comes with a surprise cost increase.")
        obj = card["objections"][0]
        assert obj["proof_quote"] == "Every renewal comes with a surprise cost increase."
        assert obj["quote_source"]["review_id"] == 1 and obj["quote_source"]["is_synthetic"] is True
        assert load_cached_battlecard("Salesforce") == card
        markdown = battlecard_to_markdown(card)
        assert "surprise cost increase" in markdown and "g2 · 2026-01-01 · 2.0/5 · sample data" in markdown

    @pytest.mark.parametrize(("review_id", "quote"), [
        (1, "Salesforce ruined our whole quarter, honestly."),
        (2, "HubSpot doubled our bill overnight, no warning."),
        (1, "HubSpot doubled our bill overnight, no warning."),
        (None, None),
    ])
    def test_unverified_quote_is_dropped_and_the_objection_stays(self, battlecards, review_id, quote) -> None:
        from modules.battlecard_generator import battlecard_to_markdown

        card = battlecards(review_id=review_id, proof_quote=quote)
        obj = card["objections"][0]
        assert (obj["objection"], obj["proof_quote"], obj["quote_source"]) == ("Too risky", "", None)
        assert '"' not in battlecard_to_markdown(card)

    def test_figures_come_from_the_data(self, battlecards) -> None:
        card = battlecards()
        assert card["competitor"] == "Salesforce" and card["generated_at"] > "2020"
        assert card["objections"][0]["evidence"].startswith("Pricing — 1 complaint, severity 0.75")
        assert [(g["gap"], g["frequency"]) for g in card["feature_gaps"]] == [("Offline mode", 4)]
        assert card["recommended_pitch"] == "Renewals keep getting pricier."

    def test_quotes_saved_before_verification_are_hidden(self, monkeypatch, tmp_path) -> None:
        import modules.battlecard_generator as bg

        monkeypatch.setattr(bg, "_BATTLECARD_DIR", tmp_path)
        old = {"objections": [{"objection": "o", "evidence": "e", "counter": "c", "proof_quote": "Invented words."}]}
        (tmp_path / "salesforce_latest.json").write_text(json.dumps(old), encoding="utf-8")
        card = bg.load_cached_battlecard("Salesforce")
        assert card["objections"][0]["proof_quote"] == ""
        assert "Invented" not in bg.battlecard_to_markdown(old)


def test_unsupported_statistics_are_removed() -> None:
    from utils.llm import drop_unsupported_statistics

    prompt = "Pricing — 45 complaints, severity 0.86. Delta down 12%."
    text = "Raised by 45 reviewers. Up 80 percent! Over 1,000 unhappy customers left. Support is 24/7. It fell 12%."
    result = drop_unsupported_statistics(text, prompt)
    assert result == "Raised by 45 reviewers. Support is 24/7. It fell 12%."
    assert drop_unsupported_statistics(None, prompt) == ""


# ── Churn ─────────────────────────────────────────────────────────────────────


class TestChurn:
    @pytest.fixture()
    def analyse(self, monkeypatch, tmp_path):
        import modules.churn_reason_intelligence as churn

        monkeypatch.setattr(churn, "_CACHE_DIR", tmp_path)

        def run(draft):
            monkeypatch.setattr(churn, "_call_claude", lambda system, user: json.dumps(draft))
            return churn.analyse_competitor("Salesforce")

        return run

    def test_percentages_match_a_direct_count(self, analyse) -> None:
        from database.db import query_rows
        from modules.churn_reason_intelligence import load_cached_analysis

        _insert_reviews(
            [{"review_id": 1, "review_text": _REAL}]
            + [{**r, "review_id": None} for r in
               _topic("Pricing", 29, 1, 1) + _topic("Outage", 5, 25, 2) + _topic("Odd", 4, 4, 3)]
            # Moves the November reviews into the earlier 90 days.
            + [{"review_id": None, "date": "2026-02-25", "rating": 5.0, "sentiment_score": 0.9}]
        )
        data = analyse({
            "topics": [{"topic": 1, "category": "reliability"}, {"topic": 2, "category": "pricing"},
                       {"topic": 3, "category": "nonsense"}, {"topic": 99, "category": "ux"}],
            "quotes": [{"review_id": 1, "quote": "Support never answers. Ever."},
                       {"review_id": 1, "quote": "Every renewal comes with a surprise cost increase."}],
            "buckets": [{"category": "ux", "mention_pct": 100}],
        })
        # Topics are numbered by complaint count: 1 = Pricing (31), 2 = Outage (30), 3 = Odd (8).
        counted = {r["topic_label"]: r["pct"] for r in query_rows("""
            SELECT topic_label, ROUND(100.0 * COUNT(*) / (
                SELECT COUNT(*) FROM processed_reviews WHERE rating <= 3), 1) AS pct
            FROM processed_reviews WHERE rating <= 3 GROUP BY topic_label""")}
        buckets = {b["category"]: b for b in data["buckets"]}
        assert buckets["reliability"]["mention_pct"] == counted["Pricing"]
        assert buckets["pricing"]["mention_pct"] == counted["Outage"]
        assert data["uncategorised_pct"] == counted["Odd"]
        assert buckets["ux"]["mention_pct"] == 0
        assert (data["total_reviews_analysed"], data["total_complaints"]) == (70, 69)
        assert buckets["reliability"]["trend_direction"] == "worsening"
        assert buckets["pricing"]["trend_direction"] == "improving"
        assert buckets["ux"]["trend_direction"] == "insufficient_data"
        # Filed under its own topic's category; the altered one is gone.
        assert buckets["reliability"]["proof_quotes"] == ["Every renewal comes with a surprise cost increase."]
        assert buckets["reliability"]["proof_quote_sources"][0]["review_id"] == 1
        assert load_cached_analysis("Salesforce") == data

    def test_no_complaints_means_zero_not_twenty_percent(self, analyse) -> None:
        _insert_reviews([{"rating": 5.0, "sentiment_score": 0.8}] * 3)
        data = analyse({"topics": []})
        assert {b["mention_pct"] for b in data["buckets"]} == {0.0}
        assert data["total_reviews_analysed"] == 3 and data["total_complaints"] == 0

    def test_results_of_the_old_method_are_not_served(self, monkeypatch, tmp_path) -> None:
        import modules.churn_reason_intelligence as churn

        monkeypatch.setattr(churn, "_CACHE_DIR", tmp_path)
        (tmp_path / "salesforce_latest.json").write_text('{"buckets": [{"mention_pct": 42}]}', encoding="utf-8")
        assert churn.load_cached_analysis("Salesforce") is None


# ── Digest ────────────────────────────────────────────────────────────────────


def test_digest_figures_come_from_the_data(monkeypatch) -> None:
    import modules.digest_generator as dg

    _insert_reviews(_topic("Outage", 15, 0, 1, sentiment_score=-0.8) + _topic("Pricing", 5, 20, 2, sentiment_score=0.2))
    draft = {
        "generated_at": "1999-01-01", "overall_theme": "Lead with uptime. 90% of users are leaving.",
        "per_competitor": [
            {"name": "Salesforce", "sentiment_delta": 0.9, "sentiment_signal": "improving", "top_pain": "Nothing",
             "summary": "A rough month.", "action_bullets": ["Call them.", "Tell them 80% churned."]},
            {"name": "Invented CRM", "sentiment_delta": 1.0},
        ],
        "top_lead": "A lead nobody found",
    }
    monkeypatch.setattr(dg, "_call_claude", lambda system, user: json.dumps(draft))
    digest = dg.generate_digest(["Salesforce", "HubSpot"])

    salesforce, hubspot = digest["per_competitor"]
    assert salesforce["sentiment_delta"] == -0.75 and salesforce["sentiment_signal"] == "declining"
    assert salesforce["top_pain"] == "Outage" and salesforce["action_bullets"] == ["Call them."]
    assert (hubspot["name"], hubspot["sentiment_delta"], hubspot["sentiment_signal"]) == (
        "HubSpot", None, "insufficient_data")
    assert digest["overall_theme"] == "Lead with uptime." and digest["top_lead"] is None
    assert digest["generated_at"] > "2020" and dg.load_latest_digest() == digest


# ── Demo data ─────────────────────────────────────────────────────────────────


def test_demo_quotes_are_excerpts_of_seeded_reviews() -> None:
    import os

    from config import COMPETITORS
    from ingestion.fixtures import generate

    before = os.environ["DATABASE_URL"]
    from scripts.seed_demo_db import _STUB_BATTLECARDS, _build_card

    # Importing the seeder must leave the test on its own database.
    assert os.environ["DATABASE_URL"] == before

    for competitor in COMPETITORS:
        _insert_reviews([
            {k: r[k] for k in ("source", "competitor_name", "review_text", "rating", "date", "is_synthetic")}
            for r in generate(competitor)
        ])
    for name, stub in _STUB_BATTLECARDS.items():
        card = _build_card(stub)
        assert len(card["objections"]) == 5 and card["feature_gaps"], name
        for obj in card["objections"]:
            assert obj["proof_quote"] and obj["quote_source"]["is_synthetic"] is True
            assert obj["quote_source"]["date"] <= card["generated_at"][:10]
