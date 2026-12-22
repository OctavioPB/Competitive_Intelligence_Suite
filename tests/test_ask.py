"""Ask: counting queries, whole corpus or search, and checks on the answer (ADR 0008)."""

import json
from types import SimpleNamespace

import pytest

import modules.ask as ask_mod
import utils.llm as llm
from modules.review_counts import TOOLS, QueryError, run_query

_REVIEWS = [
    # competitor, source, rating, sentiment, date, topic, text
    ("HubSpot", "g2", 1, -0.6, "2026-01-03", "Pricing", "SSO costs extra and the contact tiers doubled our bill."),
    ("HubSpot", "g2", 2, -0.4, "2026-01-02", "Pricing", "The price jumped at renewal without any warning at all."),
    ("HubSpot", "trustpilot", 5, 0.8, "2026-01-01", "Email", "A lesson in good design, the email builder is lovely."),
    ("HubSpot", "newsapi", None, -0.9, "2026-01-03", "Pricing", "HubSpot raises prices, SSO included in the bundle."),
    ("Salesforce", "g2", 1, -0.7, "2026-01-01", "Support", "Support took nine days to answer a simple question."),
]


@pytest.fixture(autouse=True)
def corpus(monkeypatch):
    from database.db import executemany, init_schema

    def no_model():
        raise ImportError

    monkeypatch.setattr(ask_mod, "_model", no_model)
    init_schema()
    executemany(
        "INSERT INTO processed_reviews (review_id, competitor_name, source, rating, sentiment_score, date, topic_label, "
        "topic_cluster, review_text, is_synthetic) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 0)",
        [(i, *row) for i, row in enumerate(_REVIEWS, start=1)],
    )


@pytest.fixture()
def claude(monkeypatch):
    """Answer with the given raw responses; returns the requests as they were sent."""
    requests = []

    def queue(*responses):
        pending = list(responses)

        def create(**kwargs):
            requests.append({**kwargs, "messages": list(kwargs["messages"])})
            return pending.pop(0)

        monkeypatch.setattr(llm, "get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
        return requests

    return queue


def _usage():
    return SimpleNamespace(input_tokens=1, output_tokens=1)


def _text(text):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=_usage())


def _call(*calls):
    blocks = [SimpleNamespace(type="tool_use", id=f"t{i}", name=n, input=a) for i, (n, a) in enumerate(calls)]
    return SimpleNamespace(content=blocks, stop_reason="tool_use", usage=_usage())


# ── Counting ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("arguments, matching, out_of", [
    ({}, 4, 4),                                                             # news is never a review
    ({"competitor": "hubspot", "complaints_only": True}, 2, 3),
    ({"mentions": "SSO"}, 1, 4),                                            # not "lesson"
    ({"mentions": 'price" OR "support'}, 0, 4),                             # no query syntax gets through
    ({"competitor": "HubSpot", "date_from": "2026-01-02"}, 2, 2),
    ({"source": "trustpilot"}, 1, 1),
])
def test_counts_match_sql(arguments, matching, out_of):
    result, _ = run_query("count_reviews", arguments)
    assert (result["matching"], result["out_of"]) == (matching, out_of)


def test_counts_agree_with_the_dashboards():
    from modules.competitor_compare import compare_competitors
    from modules.pain_point_radar import get_pain_points

    shares, _ = run_query("topic_share", {"competitor": "HubSpot"})
    pricing = get_pain_points("HubSpot").set_index("topic_label").loc["Pricing", "mention_count"]
    assert shares["topics"][0] == {"topic": "Pricing", "complaints": int(pricing), "share_pct": 100.0,
                                   "trend_30d": "insufficient_data"}
    page = {c["name"]: c["reviews_total"] for c in compare_competitors(["HubSpot", "Salesforce"])["competitors"]}
    tool, _ = run_query("compare_competitors", {})
    assert {c["competitor"]: c["reviews"] for c in tool["competitors"] if c["competitor"] in page} == page


@pytest.mark.parametrize("name, arguments", [
    ("drop_tables", {}), ("count_reviews", {"competitor": "Nobody"}), ("count_reviews", {"sql": "1"}),
    ("count_reviews", {"date_from": "soon"}), ("count_reviews", {"mentions": "***"}), ("topic_share", {}),
    ("topic_share", "HubSpot"),
])
def test_bad_queries_are_refused(name, arguments):
    with pytest.raises(QueryError):
        run_query(name, arguments)


def test_no_query_takes_sql_and_all_are_described():
    assert {t["name"] for t in TOOLS} == {"count_reviews", "topic_share", "sentiment_trend", "compare_competitors"}
    assert all(t["description"] and t["input_schema"]["additionalProperties"] is False for t in TOOLS)


# ── Answering ─────────────────────────────────────────────────────────────────


def test_a_counting_question_uses_the_database(claude):
    requests = claude(
        _call(("count_reviews", {"competitor": "HubSpot", "complaints_only": True})),
        _text("67% of HubSpot reviews are complaints, 2 reviews in all. About 90% mention price."),
    )
    result = ask_mod.ask("What share of HubSpot reviews are complaints?")
    assert result["answer"] == "67% of HubSpot reviews are complaints, 2 reviews in all."    # the 90% was invented
    assert result["queries"] == ["HubSpot: complaints: 2 of 3"]
    sent = requests[1]["messages"][-1]["content"][0]
    assert sent["tool_use_id"] == "t0" and '"matching": 2' in sent["content"] and "<outside_text" in sent["content"]


def test_everything_is_read_when_it_fits(claude):
    requests = claude(_text("Pricing hurts [1].\n- “SSO costs extra” is one.\n- “Everybody hates the new pricing” [2]."))
    result = ask_mod.ask("What about pricing?", "HubSpot")
    context, question = requests[0]["messages"][0]["content"]
    assert (result["method"], result["reviews_read"]) == ("whole", 4)
    assert "cache_control" in context and "Support took nine days" not in context["text"]
    assert "What about pricing?" in question["text"] and "What about pricing?" not in context["text"]
    assert [s["n"] for s in result["sources"]] == [1, 2]                    # only what the answer cites
    assert "“SSO costs extra”" in result["answer"]                          # too short to be checked as a quote
    assert "- Everybody hates the new pricing [2]." in result["answer"]     # not a real quote


def test_over_the_budget_it_searches(claude, monkeypatch):
    monkeypatch.setattr(ask_mod, "CORPUS_BUDGET_TOKENS", 20)
    requests = claude(_text("Yes [1]."))
    result = ask_mod.ask("Is SSO included?")
    assert (result["method"], result["reviews_read"]) == ("keyword", 2)
    assert "best matches" in requests[0]["messages"][0]["content"][0]["text"]
    nothing = ask_mod.ask("zzzz qqqq")
    assert nothing["mode"] == "none" and len(requests) == 1


def test_queries_are_limited_and_errors_go_back(claude):
    bad = ("count_reviews", {"competitor": "Nobody"})
    good = ("count_reviews", {})
    requests = claude(_call(bad), _call(*[good] * 6), _call(good), _text("Done."))
    result = ask_mod.ask("How many reviews?")
    first = requests[1]["messages"][-1]["content"][0]
    assert first["is_error"] and "Known:" in first["content"]
    assert len(result["queries"]) == 5                                      # six calls in all, one of them refused
    assert requests[3]["tool_choice"] == {"type": "none"}


# ── Search ────────────────────────────────────────────────────────────────────


def test_hybrid_finds_the_exact_term_that_meaning_misses(monkeypatch):
    import numpy as np

    vectors = {1: [0.1, 1.0], 2: [1.0, 0.0], 3: [0.9, 0.1], 4: [0.2, 1.0], 5: [0.8, 0.2]}
    ask_mod.store_vectors(list(vectors), np.array(list(vectors.values())))
    monkeypatch.setattr(ask_mod, "_encode", lambda texts: np.array([[1.0, 0.0]] * len(texts)))

    semantic, method = ask_mod.search("SSO", k=2)
    assert method == "semantic" and 1 not in [s["review_id"] for s in semantic]
    hybrid, method = ask_mod.search("SSO", k=2, ranking="hybrid")
    assert method == "hybrid" and {1, 4} & {s["review_id"] for s in hybrid}
    monkeypatch.setenv("ASK_RANKING", "hybrid")
    assert ask_mod.search("SSO")[1] == "hybrid"


def test_the_keyword_index_follows_the_reviews():
    from database.db import execute, init_schema, query_rows

    def found(word):
        return len(query_rows("SELECT rowid FROM review_fts WHERE review_fts MATCH ?", (word,)))

    execute("UPDATE processed_reviews SET review_text = 'Okta login fails' WHERE review_id = 1")
    assert (found("okta"), found("doubled")) == (1, 0)
    execute("DELETE FROM processed_reviews WHERE review_id = 1")
    assert found("okta") == 0

    for name in ("insert", "delete", "update"):         # a database from before the index
        execute(f"DROP TRIGGER review_fts_{name}")
    execute("DROP TABLE review_fts")
    init_schema()
    assert found("renewal") == 1
    init_schema()
    assert found("renewal") == 1


def test_rounded_figures_from_code_are_allowed():
    text = "It is 12% of reviews. It is 13% of reviews. In 12.3% of cases."
    assert llm.drop_unsupported_statistics(text, "", [12.34]) == "It is 12% of reviews. In 12.3% of cases."
    assert json.dumps(ask_mod._numbers({"a": [1, {"b": 2.5}], "c": True, "d": "9"})) == "[1.0, 2.5]"
