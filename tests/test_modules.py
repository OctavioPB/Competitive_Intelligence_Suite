"""Module tests — one class per module, added per sprint.

Sprint 2: TestPainPointRadar
Sprint 3: TestSentimentTimeline, TestFeatureWishMiner
Sprint 4: TestBattlecardGenerator
Sprint 5: TestTriggerAlerts, TestHotProspectFinder
"""

import json
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# ── Sprint 2 — Pain Point Radar ───────────────────────────────────────────────



def _insert_reviews(rows: list[dict]) -> None:
    """Write processed_reviews rows into the test's own database."""
    from contextlib import closing

    from database.db import get_conn, init_schema

    init_schema()
    defaults = {"source": "g2", "competitor_name": "Salesforce", "review_text": "text", "rating": 2.0,
                "date": "2026-01-01", "topic_cluster": 1, "topic_label": "Pricing",
                "sentiment_score": -0.5, "is_synthetic": 0}
    with closing(get_conn()) as conn, conn:
        first = conn.execute("SELECT COALESCE(MAX(review_id), 0) + 1 FROM processed_reviews").fetchone()[0]
        for i, row in enumerate(rows, first):
            r = {"review_id": i, **defaults, **row}
            conn.execute(
                f"INSERT INTO processed_reviews ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})",
                tuple(r.values()),
            )


def _topic(label: str, current: int, previous: int, cluster: int, **extra) -> list[dict]:
    """Complaints about one topic in the last 30 days and in the 30 before."""
    base = {"topic_label": label, "topic_cluster": cluster, **extra}
    return [{**base, "date": "2025-12-28"}] * current + [{**base, "date": "2025-11-20"}] * previous


class TestPainPointRadar:
    """Unit tests for modules/pain_point_radar.py."""

    def test_columns_order_and_range(self) -> None:
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(
            _topic("Support", 6, 6, 1, sentiment_score=-0.9)
            + _topic("Pricing", 6, 6, 2, sentiment_score=-0.4)
            + _topic("Mobile", 6, 6, 3, sentiment_score=0.1)
        )
        result = get_pain_points("Salesforce")

        assert list(result.columns) == ["topic_label", "mention_count", "avg_severity", "trend_direction"]
        assert result["topic_label"].tolist() == ["Support", "Pricing", "Mobile"]
        assert result["avg_severity"].is_monotonic_decreasing
        assert result["avg_severity"].between(0, 1).all()
        top_two = get_pain_points("Salesforce", top_n=2)
        assert top_two["topic_label"].tolist() == ["Support", "Pricing"]

    def test_empty_db_returns_empty_df(self) -> None:
        from database.db import init_schema
        from modules.pain_point_radar import get_pain_points

        init_schema()
        result = get_pain_points("UnknownCompetitor")

        assert result.empty
        assert "topic_label" in result.columns

    def test_trends_need_evidence(self) -> None:
        """2 → 3, 5 → 10 and 0 → 3 used to be "rising". None of them is evidence of a change."""
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(
            _topic("Outage", 20, 1, 1) + _topic("Pricing", 10, 5, 2) + _topic("Mobile", 3, 2, 3)
            + _topic("New", 3, 0, 4) + _topic("Fixed bug", 1, 20, 5) + _topic("Support", 20, 21, 6)
        )
        trends = get_pain_points("Salesforce").set_index("topic_label")["trend_direction"].to_dict()

        assert trends == {
            "Outage": "rising", "Pricing": "stable", "Mobile": "insufficient_data",
            "New": "insufficient_data", "Fixed bug": "declining", "Support": "stable",
        }

    def test_more_reviews_overall_is_not_a_trend(self) -> None:
        """Twice the reviews with the same topic mix: every share is unchanged."""
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(_topic("Pricing", 40, 20, 1) + _topic("Support", 40, 20, 2))
        result = get_pain_points("Salesforce")

        assert set(result["trend_direction"]) == {"stable"}

    def test_praise_and_news_are_not_pain(self) -> None:
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(
            _topic("Loved it", 5, 5, 1, rating=5.0, sentiment_score=0.8)
            + _topic("Press", 5, 5, 2, source="newsapi", rating=None)
            + _topic("Unrated praise", 2, 2, 3, rating=None, sentiment_score=0.4)
            + _topic("Unrated complaint", 2, 2, 4, rating=None, sentiment_score=-0.4)
            + _topic("Pricing", 2, 2, 5, rating=3.0, sentiment_score=0.3)
        )
        result = get_pain_points("Salesforce")

        assert set(result["topic_label"]) == {"Unrated complaint", "Pricing"}

    def test_a_handful_of_reviews_cannot_top_the_list(self) -> None:
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(
            _topic("One angry review", 1, 0, 1, sentiment_score=-1.0)
            + _topic("Outage", 30, 30, 2, sentiment_score=-0.7)
            + _topic("Mobile", 30, 30, 3, sentiment_score=0.2)
        )
        result = get_pain_points("Salesforce")

        assert result["topic_label"].tolist() == ["Outage", "One angry review", "Mobile"]
        assert result["mention_count"].tolist() == [60, 1, 60]      # the raw count is still shown

    def test_other_competitors_do_not_shift_the_window(self) -> None:
        from modules.pain_point_radar import get_pain_points

        _insert_reviews(
            _topic("Outage", 20, 1, 1) + _topic("Support", 10, 25, 2)
            + [{"competitor_name": "HubSpot", "date": "2026-12-01", "topic_label": "Tiers"}]
        )
        result = get_pain_points("Salesforce").set_index("topic_label")["trend_direction"]

        assert result["Outage"] == "rising" and "Tiers" not in result


# ── Sprint 3 — Sentiment Timeline ─────────────────────────────────────────────

# Fixture: raw sentiment rows (one per review, before aggregation)
_TIMELINE_RAW = pd.DataFrame(
    {
        "month": [
            "2025-06", "2025-06", "2025-06",
            "2025-07", "2025-07",
            "2025-08", "2025-08", "2025-08",
            "2025-09", "2025-09",
        ],
        "sentiment_score": [
            -0.60, -0.50, -0.70,   # 2025-06: avg ≈ -0.600
            -0.40, -0.30,           # 2025-07: avg = -0.350
            -0.20, -0.10, -0.30,   # 2025-08: avg ≈ -0.200
            -0.45, -0.55,           # 2025-09: avg = -0.500
        ],
    }
)

# Fixture: news rows returned by the second query_df call inside fetch_news_events
_NEWS_RAW = pd.DataFrame(
    {
        "month": ["2025-07", "2025-09"],
        "headline": ["Salesforce announces price hike", "Major Salesforce outage reported"],
        "sentiment_score": [-0.80, -0.90],
    }
)


class TestSentimentTimeline:
    """Unit tests for modules/sentiment_timeline.py."""

    @patch("modules.sentiment_timeline.fetch_news_events", return_value=[])
    @patch("modules.sentiment_timeline.query_df")
    def test_returns_required_columns(self, mock_query, mock_events) -> None:
        """build_timeline() must return all seven required columns."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = _TIMELINE_RAW.copy()
        result = build_timeline("Salesforce", months=18)

        required = {"month", "competitor", "avg_sentiment", "stddev", "review_count", "top_event", "event_url"}
        assert required.issubset(result.columns), f"Missing: {required - set(result.columns)}"

    @patch("modules.sentiment_timeline.fetch_news_events", return_value=[])
    @patch("modules.sentiment_timeline.query_df")
    def test_avg_sentiment_within_range(self, mock_query, mock_events) -> None:
        """avg_sentiment must be within [-1.0, 1.0] for all rows."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = _TIMELINE_RAW.copy()
        result = build_timeline("Salesforce")

        assert (result["avg_sentiment"] >= -1.0).all(), "avg_sentiment below -1"
        assert (result["avg_sentiment"] <= 1.0).all(), "avg_sentiment above 1"

    @patch("modules.sentiment_timeline.fetch_news_events", return_value=[])
    @patch("modules.sentiment_timeline.query_df")
    def test_months_filter_limits_rows(self, mock_query, mock_events) -> None:
        """months=2 should return at most 2 distinct calendar months."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = _TIMELINE_RAW.copy()
        result = build_timeline("Salesforce", months=2)

        assert len(result) <= 2, (
            f"Expected ≤ 2 month rows with months=2, got {len(result)}"
        )

    @patch("modules.sentiment_timeline.fetch_news_events", return_value=[])
    @patch("modules.sentiment_timeline.query_df")
    def test_stddev_nonnegative(self, mock_query, mock_events) -> None:
        """stddev must be ≥ 0 for all rows."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = _TIMELINE_RAW.copy()
        result = build_timeline("Salesforce")

        assert (result["stddev"] >= 0.0).all(), "stddev must be non-negative"

    @patch("modules.sentiment_timeline.fetch_news_events", return_value=[])
    @patch("modules.sentiment_timeline.query_df")
    def test_empty_db_returns_empty_df(self, mock_query, mock_events) -> None:
        """When no data exists, build_timeline() returns an empty DataFrame."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = pd.DataFrame()
        result = build_timeline("UnknownCompetitor")

        assert result.empty
        assert "month" in result.columns

    @patch("modules.sentiment_timeline.fetch_news_events")
    @patch("modules.sentiment_timeline.query_df")
    def test_news_events_overlay_populates_top_event(self, mock_query, mock_events) -> None:
        """Months with a news event must have top_event populated."""
        from modules.sentiment_timeline import build_timeline

        mock_query.return_value = _TIMELINE_RAW.copy()
        mock_events.return_value = [
            {"month": "2025-07", "headline": "Price hike announced", "url": None, "sentiment_score": -0.8},
        ]

        result = build_timeline("Salesforce")

        july_row = result[result["month"] == "2025-07"]
        assert not july_row.empty, "Expected a row for 2025-07"
        assert july_row["top_event"].iloc[0] == "Price hike announced"

    def test_news_marks_events_but_is_not_averaged_in(self) -> None:
        from modules.sentiment_timeline import build_timeline

        _insert_reviews([
            {"sentiment_score": 0.4, "date": "2025-12-05"},
            {"sentiment_score": -1.0, "date": "2025-12-06", "source": "newsapi", "review_text": "Outage"},
        ])
        row = build_timeline("Salesforce").iloc[0]

        assert (row["avg_sentiment"], row["review_count"], row["top_event"]) == (0.4, 1, "Outage")

    @patch("modules.sentiment_timeline.query_df")
    def test_fetch_news_events_returns_worst_per_month(self, mock_query) -> None:
        """fetch_news_events() must return exactly one (worst) event per month."""
        from modules.sentiment_timeline import fetch_news_events

        mock_query.return_value = _NEWS_RAW.copy()
        result = fetch_news_events("Salesforce", ("2025-06-01", "2025-09-30"))

        assert len(result) == 2, "Expected one event per month"
        months = {e["month"] for e in result}
        assert months == {"2025-07", "2025-09"}
        required_keys = {"month", "headline", "url", "sentiment_score"}
        for event in result:
            assert required_keys.issubset(event.keys()), f"Missing keys in event: {event}"


# ── Sprint 3 — Feature Wish Miner ─────────────────────────────────────────────

# Fixture: two distinct wish clusters separated in embedding space.
# Phrases 0 and 1 should cluster together; phrase 2 is orthogonal.
_WISH_FIXTURE = pd.DataFrame(
    {
        "wish_phrases": [
            json.dumps(["I wish the mobile app had offline mode"]),
            json.dumps(["would be nice if they added offline support for the mobile app"]),
            json.dumps(["I wish pricing was more transparent and predictable"]),
        ]
    }
)


def _mock_model_factory() -> MagicMock:
    """Return a SentenceTransformer mock with deterministic normalized embeddings.

    Phrases 0 and 1 (mobile/offline) → vectors that yield cosine sim ≥ 0.80.
    Phrase 2 (pricing) → orthogonal vector (cosine sim = 0).
    """
    import numpy as np

    mock_model = MagicMock()

    # Encoding order matches the flattened phrase list: [phrase0, phrase1, phrase2]
    # Using unit vectors: dot(v0, v1) = 0.95 ≥ 0.80 → same cluster
    # dot(v0, v2) = 0.0 < 0.80 → different cluster
    mock_model.encode.return_value = np.array(
        [
            [1.0, 0.0, 0.0],          # phrase 0
            [0.951, 0.309, 0.0],       # phrase 1 — cos_sim with phrase 0 ≈ 0.951
            [0.0, 1.0, 0.0],           # phrase 2 — orthogonal
        ],
        dtype=float,
    )
    return mock_model


class TestFeatureWishMiner:
    """Unit tests for modules/feature_wish_miner.py."""

    @pytest.fixture(autouse=True)
    def _clear_embedding_caches(self):
        """Results are memoised on input text — reset so each test sees its own mock."""
        from modules import feature_wish_miner as fwm

        fwm._cluster_phrases.cache_clear()
        fwm._best_feature_matches.cache_clear()
        yield
        fwm._cluster_phrases.cache_clear()
        fwm._best_feature_matches.cache_clear()

    @patch("modules.feature_wish_miner._get_model")
    @patch("modules.feature_wish_miner.query_df")
    def test_returns_required_columns(self, mock_query, mock_get_model) -> None:
        """extract_wishes() output must have the three required columns."""
        from modules.feature_wish_miner import extract_wishes

        mock_query.return_value = _WISH_FIXTURE.copy()
        mock_get_model.return_value = _mock_model_factory()

        result = extract_wishes("Salesforce")

        required = {"wish_phrase_cluster", "count", "sample_quotes"}
        assert required.issubset(result.columns), f"Missing: {required - set(result.columns)}"

    @patch("modules.feature_wish_miner._get_model")
    @patch("modules.feature_wish_miner.query_df")
    def test_two_distinct_phrases_form_two_clusters(self, mock_query, mock_get_model) -> None:
        """Orthogonal phrases must yield separate clusters."""
        from modules.feature_wish_miner import extract_wishes

        mock_query.return_value = _WISH_FIXTURE.copy()
        mock_get_model.return_value = _mock_model_factory()

        result = extract_wishes("Salesforce")

        # Phrases 0+1 merge (cos_sim ≈ 0.95 ≥ 0.80); phrase 2 is separate → 2 clusters
        assert len(result) == 2, (
            f"Expected 2 clusters (1 mobile/offline + 1 pricing), got {len(result)}"
        )

    @patch("modules.feature_wish_miner._get_model")
    @patch("modules.feature_wish_miner.query_df")
    def test_cluster_count_reflects_merged_phrases(self, mock_query, mock_get_model) -> None:
        """The merged cluster must report count=2 (both mobile/offline phrases)."""
        from modules.feature_wish_miner import extract_wishes

        mock_query.return_value = _WISH_FIXTURE.copy()
        mock_get_model.return_value = _mock_model_factory()

        result = extract_wishes("Salesforce")

        # Sorted by count desc — largest cluster is first
        assert result.iloc[0]["count"] == 2, (
            f"Mobile/offline cluster should have count=2, got {result.iloc[0]['count']}"
        )

    @patch("modules.feature_wish_miner._get_model")
    @patch("modules.feature_wish_miner.query_df")
    def test_empty_db_returns_empty_df(self, mock_query, mock_get_model) -> None:
        """When no wish phrases exist, extract_wishes() returns an empty DataFrame."""
        from modules.feature_wish_miner import extract_wishes

        mock_query.return_value = pd.DataFrame()
        result = extract_wishes("UnknownCompetitor")

        assert result.empty
        assert "wish_phrase_cluster" in result.columns

    @patch("modules.feature_wish_miner._get_model")
    def test_flag_own_features_adds_columns(self, mock_get_model) -> None:
        """flag_own_features() must add your_product_has_it and matched_feature."""
        import numpy as np

        from modules.feature_wish_miner import flag_own_features

        wish_df = pd.DataFrame(
            {
                "wish_phrase_cluster": ["offline mobile support", "transparent pricing"],
                "count": [2, 1],
                "sample_quotes": [[], []],
            }
        )

        mock_model = MagicMock()
        # wish embeddings: shape (2, 2); feature embeddings: shape (1, 2)
        # sim(wish0, feature0) = 0.95 ≥ 0.45 → covered
        # sim(wish1, feature0) = 0.10 < 0.45 → gap
        mock_model.encode.side_effect = [
            np.array([[1.0, 0.0], [0.0, 1.0]]),   # wish embeddings
            np.array([[0.95, 0.31]]),               # feature embeddings (normalized)
        ]
        mock_get_model.return_value = mock_model

        result = flag_own_features(wish_df, ["offline mobile"])

        assert "your_product_has_it" in result.columns, "Missing your_product_has_it"
        assert "matched_feature" in result.columns, "Missing matched_feature"
        assert result["your_product_has_it"].dtype == bool or result["your_product_has_it"].dtype == object

    @patch("modules.feature_wish_miner._get_model")
    def test_empty_own_features_flags_nothing(self, mock_get_model) -> None:
        """With an empty own_feature_list, every cluster must be flagged as a gap."""
        from modules.feature_wish_miner import flag_own_features

        wish_df = pd.DataFrame(
            {
                "wish_phrase_cluster": ["offline mobile support"],
                "count": [3],
                "sample_quotes": [[]],
            }
        )
        result = flag_own_features(wish_df, own_feature_list=[])

        assert not result["your_product_has_it"].any(), (
            "No features should be covered when own_feature_list is empty"
        )


# ── Sprint 4 — Battlecard Generator ───────────────────────────────────────────

_PAIN_FIXTURE_5 = pd.DataFrame(
    {
        "topic_label": [
            "pricing_costs", "support_response", "learning_curve",
            "mobile_app", "integration",
        ],
        "mention_count": [45, 30, 25, 18, 15],
        "avg_severity": [0.86, 0.82, 0.79, 0.70, 0.65],
        "trend_direction": ["rising", "stable", "stable", "declining", "stable"],
    }
)

_VALID_BATTLECARD_JSON = json.dumps(
    {
        "competitor": "Salesforce",
        "generated_at": "2025-12-01T10:00:00+00:00",
        "objections": [
            {
                "objection": "Salesforce has deeper enterprise features",
                "evidence": "pricing_costs — 45 mentions, severity 0.86",
                "counter": "We deliver 80% of Salesforce's feature depth at 40% of the cost with flat-rate pricing.",
                "proof_quote": "The per-seat licensing cost was killing our margins — we had to find an alternative.",
            }
        ],
        "feature_gaps": [
            {
                "gap": "offline mobile access",
                "frequency": 18,
                "your_advantage": "Full offline mode on iOS and Android — no signal required.",
            }
        ],
        "recommended_pitch": (
            "73% of Salesforce customers cite cost and complexity as their top complaints. "
            "Our flat-rate pricing eliminates surprise renewals, and onboarding takes 2 weeks, not 3 months."
        ),
    }
)


class TestBattlecardGenerator:
    """Unit tests for modules/battlecard_generator.py."""

    @pytest.fixture(autouse=True)
    def _tables(self):
        from database.db import init_schema

        init_schema()       # the generator looks up reviews to quote from

    @patch("modules.battlecard_generator._save_battlecard")
    @patch("modules.battlecard_generator._call_claude")
    @patch("modules.battlecard_generator.extract_wishes")
    @patch("modules.battlecard_generator.get_pain_points")
    def test_returns_valid_schema(
        self, mock_pain, mock_wishes, mock_claude, mock_save
    ) -> None:
        """generate_battlecard() must return a dict with all required top-level keys."""
        from modules.battlecard_generator import generate_battlecard

        mock_pain.return_value = _PAIN_FIXTURE_5.copy()
        mock_wishes.return_value = pd.DataFrame()
        mock_claude.return_value = _VALID_BATTLECARD_JSON

        result = generate_battlecard("Salesforce")

        for key in ("competitor", "generated_at", "objections", "feature_gaps", "recommended_pitch"):
            assert key in result, f"Missing key: {key}"
        assert result["competitor"] == "Salesforce"
        assert isinstance(result["objections"], list)
        assert isinstance(result["feature_gaps"], list)

    @patch("modules.battlecard_generator._save_battlecard")
    @patch("modules.battlecard_generator._call_claude")
    @patch("modules.battlecard_generator.extract_wishes")
    @patch("modules.battlecard_generator.get_pain_points")
    def test_repairs_malformed_json(
        self, mock_pain, mock_wishes, mock_claude, mock_save
    ) -> None:
        """When the first response is invalid JSON, a second repair call must succeed."""
        from modules.battlecard_generator import generate_battlecard

        mock_pain.return_value = _PAIN_FIXTURE_5.copy()
        mock_wishes.return_value = pd.DataFrame()
        # First call: malformed JSON.  Second call (repair): valid JSON.
        mock_claude.side_effect = ["{ invalid json {{", _VALID_BATTLECARD_JSON]

        result = generate_battlecard("Salesforce")

        assert "competitor" in result
        assert mock_claude.call_count == 2, (
            "Expected exactly 2 API calls: initial + repair"
        )

    @patch("modules.battlecard_generator._save_battlecard")
    @patch("modules.battlecard_generator._call_claude")
    @patch("modules.battlecard_generator.extract_wishes")
    @patch("modules.battlecard_generator.get_pain_points")
    def test_raises_when_repair_also_fails(
        self, mock_pain, mock_wishes, mock_claude, mock_save
    ) -> None:
        """generate_battlecard() must raise ValueError if both JSON parse attempts fail."""
        from modules.battlecard_generator import generate_battlecard

        mock_pain.return_value = _PAIN_FIXTURE_5.copy()
        mock_wishes.return_value = pd.DataFrame()
        mock_claude.side_effect = ["{ broken {{", "still broken {{"]

        with pytest.raises(ValueError, match="Failed to parse battlecard JSON"):
            generate_battlecard("Salesforce")

    def test_battlecard_to_markdown_has_required_sections(self) -> None:
        """battlecard_to_markdown() must include all structural sections."""
        from modules.battlecard_generator import battlecard_to_markdown

        card = json.loads(_VALID_BATTLECARD_JSON)
        md = battlecard_to_markdown(card)

        assert "Salesforce" in md, "Competitor name missing"
        assert "Recommended Pitch" in md, "'Recommended Pitch' section missing"
        assert "Objection Handlers" in md, "'Objection Handlers' section missing"
        assert "Feature Gaps" in md, "'Feature Gaps' section missing"
        assert "pricing_costs" in md or "enterprise" in md.lower(), (
            "Objection content missing"
        )

    @patch("modules.battlecard_generator.generate_battlecard")
    def test_refresh_all_battlecards_calls_each_competitor(
        self, mock_generate
    ) -> None:
        """refresh_all_battlecards() must call generate_battlecard once per competitor."""
        from config import COMPETITORS
        from modules.battlecard_generator import refresh_all_battlecards

        mock_generate.return_value = json.loads(_VALID_BATTLECARD_JSON)

        refresh_all_battlecards()

        assert mock_generate.call_count == len(COMPETITORS), (
            f"Expected {len(COMPETITORS)} calls, got {mock_generate.call_count}"
        )
        called_names = {call.args[0] for call in mock_generate.call_args_list}
        expected_names = {c["name"] for c in COMPETITORS}
        assert called_names == expected_names

    @patch("modules.battlecard_generator._save_battlecard")
    @patch("modules.battlecard_generator._call_claude")
    @patch("modules.battlecard_generator.extract_wishes")
    @patch("modules.battlecard_generator.get_pain_points")
    def test_empty_pain_data_still_generates(
        self, mock_pain, mock_wishes, mock_claude, mock_save
    ) -> None:
        """generate_battlecard() must not crash when pain_df is empty."""
        from modules.battlecard_generator import generate_battlecard

        mock_pain.return_value = pd.DataFrame()
        mock_wishes.return_value = pd.DataFrame()
        mock_claude.return_value = _VALID_BATTLECARD_JSON

        result = generate_battlecard("Salesforce")

        assert "competitor" in result
        # The user prompt was still constructed and the API was called
        assert mock_claude.call_count == 1


# ── Sprint 5 — Trigger Alerts ─────────────────────────────────────────────────


class TestTriggerAlerts:
    """Unit tests for modules/trigger_alerts.py."""

    @staticmethod
    def _reviews(recent: int, baseline: int, recent_score: float = 0.0, baseline_score: float = 0.0) -> list[dict]:
        """``recent`` reviews in the last 7 days and ``baseline`` in the 30 before."""
        def spread(n, day, score):
            return [{"date": day, "sentiment_score": score + (0.1 if i % 2 else -0.1)} for i in range(n)]

        return spread(recent, "2025-12-30", recent_score) + spread(baseline, "2025-12-10", baseline_score)

    def test_sentiment_drop_fires_alert(self) -> None:
        from modules.trigger_alerts import check_triggers

        _insert_reviews(self._reviews(10, 40, recent_score=-0.6, baseline_score=0.4))
        alerts = check_triggers(["Salesforce"])

        assert [a.trigger_type for a in alerts] == ["sentiment_drop"]
        assert "+0.40 to -0.60" in alerts[0].evidence_summary

    def test_sentiment_drop_needs_enough_reviews_and_a_real_fall(self) -> None:
        from modules.trigger_alerts import check_triggers

        _insert_reviews(self._reviews(9, 40, recent_score=-0.6, baseline_score=0.4))
        _insert_reviews([{**r, "competitor_name": "HubSpot"}
                         for r in self._reviews(10, 40, recent_score=0.6, baseline_score=-0.4)])
        alerts = check_triggers(["Salesforce", "HubSpot"])

        assert alerts == []

    def test_a_blocked_source_is_not_a_sentiment_drop(self) -> None:
        """Happy reviews come from one source; when it is blocked, nobody changed their mind."""
        from modules.trigger_alerts import check_triggers

        happy = [{**r, "source": "app_store"} for r in self._reviews(0, 30, baseline_score=0.8)]
        _insert_reviews(self._reviews(10, 30, recent_score=-0.5, baseline_score=-0.5) + happy)
        alerts = check_triggers(["Salesforce"])

        assert alerts == []

    def test_negative_news_fires_alert(self) -> None:
        """A newsapi record containing a negative keyword must fire a negative_news Alert."""
        from modules.trigger_alerts import check_triggers

        _insert_reviews([{"source": "newsapi", "rating": None, "date": "2025-12-28",
                          "review_text": "Major Salesforce outage affecting enterprise customers"}])
        alerts = check_triggers(["Salesforce"])

        assert [a.trigger_type for a in alerts] == ["negative_news"]
        assert "outage" in alerts[0].evidence_summary.lower()

    def test_news_keywords_match_whole_words(self) -> None:
        from modules.trigger_alerts import check_triggers

        _insert_reviews([{"source": "newsapi", "rating": None,
                          "review_text": "Salesforce hackathon drew thousands of developers"}])
        alerts = check_triggers(["Salesforce"])

        assert alerts == []

    def test_review_spike_fires_alert(self) -> None:
        from modules.trigger_alerts import check_triggers

        _insert_reviews(self._reviews(15, 15))
        alerts = check_triggers(["Salesforce"])

        assert [a.trigger_type for a in alerts] == ["review_spike"]
        assert "15 reviews" in alerts[0].evidence_summary and "3.5" in alerts[0].evidence_summary

    def test_small_or_first_batches_are_not_spikes(self) -> None:
        """3 reviews against 1.4 expected passed the old 2× rule; so did a first import."""
        from modules.trigger_alerts import check_triggers

        _insert_reviews(self._reviews(3, 6))
        _insert_reviews([{**r, "competitor_name": "HubSpot"} for r in self._reviews(50, 0)])
        alerts = check_triggers(["Salesforce", "HubSpot"])

        assert alerts == []

    def test_generate_outreach_template_returns_string(self) -> None:
        """generate_outreach(llm=False) must return a non-empty string for all trigger types."""
        from modules.trigger_alerts import Alert, generate_outreach

        for trigger_type in ("sentiment_drop", "negative_news", "review_spike"):
            alert = Alert(
                trigger_type=trigger_type,
                competitor="Salesforce",
                evidence_summary="Test evidence",
            )
            result = generate_outreach(alert, llm=False)
            assert isinstance(result, str) and result.strip(), (
                f"Expected non-empty string for trigger_type={trigger_type}"
            )
            assert "Salesforce" in result, "Competitor name must appear in outreach template"

    @patch("modules.trigger_alerts._call_claude_outreach")
    def test_generate_outreach_llm_calls_claude(self, mock_claude) -> None:
        """generate_outreach(llm=True) must invoke _call_claude_outreach."""
        from modules.trigger_alerts import Alert, generate_outreach

        mock_claude.return_value = "Here's your personalised outreach draft."
        alert = Alert(
            trigger_type="sentiment_drop",
            competitor="Salesforce",
            evidence_summary="Test evidence",
        )

        result = generate_outreach(alert, llm=True)

        mock_claude.assert_called_once_with(alert)
        assert result == "Here's your personalised outreach draft."

    def test_alert_slack_payload_has_required_blocks(self) -> None:
        """The Slack payload for an alert must contain a 'blocks' list."""
        from modules.trigger_alerts import Alert, _build_slack_payload

        alert = Alert(
            trigger_type="negative_news",
            competitor="HubSpot",
            evidence_summary="News article with ['outage'] keyword.",
            outreach_draft="Hi, I saw the news about HubSpot...",
        )
        payload = _build_slack_payload(alert)

        assert "blocks" in payload, "Slack payload must have a 'blocks' key"
        assert isinstance(payload["blocks"], list)
        assert len(payload["blocks"]) >= 3

        # Header block must mention the competitor
        header_text = payload["blocks"][0].get("text", {}).get("text", "")
        assert "HubSpot" in header_text

    @patch("outputs.slack_webhook.post_message")
    def test_send_slack_alert_skips_when_no_webhook(self, mock_post, monkeypatch) -> None:
        """send_slack_alert() must not call post_message when SLACK_WEBHOOK_URL is unset."""
        from modules.trigger_alerts import Alert, send_slack_alert

        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        alert = Alert(
            trigger_type="review_spike",
            competitor="Pipedrive",
            evidence_summary="Spike detected.",
        )

        send_slack_alert(alert)

        mock_post.assert_not_called()


# ── Sprint 5 — Hot Prospect Finder ────────────────────────────────────────────


class TestHotProspectFinder:
    """Unit tests for modules/hot_prospect_finder.py."""

    def test_score_urgency_in_range(self) -> None:
        """score_urgency() must always return a float in [0.0, 1.0]."""
        from modules.hot_prospect_finder import score_urgency

        posts = [
            {},
            {"post_text": "", "created_at": "", "upvotes": 0, "num_comments": 0, "sentiment_score": 0.0},
            {
                "post_text": "switching from Salesforce — looking for alternative",
                "created_at": "2025-12-28",
                "upvotes": 100,
                "num_comments": 50,
                "sentiment_score": -0.9,
            },
        ]
        for post in posts:
            score = score_urgency(post)
            assert 0.0 <= score <= 1.0, f"Score {score} out of range for post: {post}"

    def test_score_urgency_switching_phrase_adds_points(self) -> None:
        """A post with an explicit switching phrase must score higher than one without."""
        from modules.hot_prospect_finder import score_urgency

        with_phrase = {
            "post_text": "switching from Salesforce to something better",
            "created_at": "2020-01-01",
            "upvotes": 0,
            "num_comments": 0,
            "sentiment_score": 0.0,
        }
        without_phrase = {
            "post_text": "Salesforce is a popular CRM tool",
            "created_at": "2020-01-01",
            "upvotes": 0,
            "num_comments": 0,
            "sentiment_score": 0.0,
        }
        assert score_urgency(with_phrase) > score_urgency(without_phrase), (
            "Post with switching phrase must score higher"
        )

    def test_score_urgency_no_signals_returns_zero(self) -> None:
        """A benign post with no signals must score 0.0."""
        from modules.hot_prospect_finder import score_urgency

        post = {
            "post_text": "Salesforce released a new feature today.",
            "created_at": "2020-01-01",
            "upvotes": 0,
            "num_comments": 0,
            "sentiment_score": 0.0,
        }
        assert score_urgency(post) == 0.0

    @patch("modules.pain_point_radar.get_pain_points")
    def test_enrich_lead_adds_required_fields(self, mock_pain) -> None:
        """enrich_lead() must add complaint_summary, company_signals, and suggested_angle."""
        from modules.hot_prospect_finder import enrich_lead

        mock_pain.return_value = _PAIN_FIXTURE_5.copy()

        lead = {
            "post_text": "Switching from Salesforce. The pricing is terrible and Microsoft keeps asking us to switch.",
            "competitor_name": "Salesforce",
            "post_id": "abc123",
            "username": "test_user",
            "post_url": "https://reddit.com/r/test",
            "created_at": "2025-12-20",
            "upvotes": 10,
            "num_comments": 5,
            "sentiment_score": -0.65,
        }

        result = enrich_lead(lead)

        assert "complaint_summary" in result, "Missing complaint_summary"
        assert "company_signals" in result, "Missing company_signals"
        assert "suggested_angle" in result, "Missing suggested_angle"
        assert isinstance(result["complaint_summary"], str) and result["complaint_summary"]
        assert isinstance(result["company_signals"], list)
        assert "Salesforce" in result["suggested_angle"] or "pricing" in result["suggested_angle"]

    def test_scan_reddit_raises_without_credentials(self, monkeypatch) -> None:
        """scan_reddit() must raise RuntimeError when Reddit credentials are absent."""
        from modules.hot_prospect_finder import scan_reddit

        monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
        monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)

        with pytest.raises(RuntimeError, match="REDDIT_CLIENT_ID"):
            scan_reddit(["Salesforce"], ["CRM"])
