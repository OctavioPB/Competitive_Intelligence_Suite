"""ADR 0013: who gave the reason, honest win rates, and opt-in battlecard usage."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from database.db import init_schema, query_rows


@pytest.fixture()
def client():
    from backend.main import app

    init_schema()
    return TestClient(app)


@pytest.mark.parametrize(("won", "deals", "expected"), [
    (3, 5, (0.21, 0.91)), (0, 4, (0.0, 0.44)), (4, 4, (0.56, 1.0)), (0, 0, None),
])
def test_win_rate_interval(won, deals, expected) -> None:
    from modules.evidence_stats import rate_interval

    result = rate_interval(won, deals)
    assert (result and tuple(round(x, 2) for x in result)) == expected


def test_interval_covers_the_true_rate() -> None:
    import numpy as np

    from modules.evidence_stats import rate_interval

    rng = np.random.default_rng(5)
    hits = []
    for rate in (0.2, 0.5, 0.7):
        for won in rng.binomial(12, rate, 400):
            low, high = rate_interval(int(won), 12)
            hits.append(low <= rate <= high)
    assert np.mean(hits) > 0.92


def test_existing_deals_become_rep_reasons(tmp_path, monkeypatch) -> None:
    from modules.winloss import winloss_insights

    path = tmp_path / "old.db"
    monkeypatch.setenv("DATABASE_URL", str(path))
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE deals (id INTEGER PRIMARY KEY AUTOINCREMENT, competitor_name TEXT NOT NULL,
                outcome TEXT NOT NULL, reason_category TEXT NOT NULL, reason_text TEXT, deal_name TEXT, amount REAL,
                closed_on TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL, is_synthetic INTEGER NOT NULL DEFAULT 0);
            INSERT INTO deals (competitor_name, outcome, reason_category, amount, closed_on, created_at)
            VALUES ('HubSpot', 'lost', 'pricing', 500, '2026-01-01', 'x'), ('HubSpot', 'won', 'ux', 900, '2026-01-02', 'x');
        """)
    conn.close()
    init_schema()
    assert {r["reason_source"] for r in query_rows("SELECT reason_source FROM deals")} == {"rep"}
    data = winloss_insights("HubSpot")
    assert (data["won"], data["lost"], data["amount_lost"], data["buyer_reasons"]) == (1, 1, 500, 0)


def test_buyer_reason_wins_and_the_rep_reason_is_kept(client) -> None:
    deal = client.post("/api/winloss/deals", json={
        "competitor": "HubSpot", "outcome": "lost", "reason_category": "pricing", "reason_text": "Too expensive"}).json()
    assert deal["reason_source"] == "rep" and deal["rep_reason"] is None
    url = f"/api/winloss/deals/{deal['id']}/buyer-reason"
    updated = client.post(url, json={"reason_category": "support", "reason_text": "Nobody called back"}).json()
    assert (updated["reason_category"], updated["reason_source"]) == ("support", "buyer")
    assert updated["rep_reason"] == {"category": "pricing", "label": "Pricing & contract", "text": "Too expensive"}
    data = client.get("/api/winloss", params={"competitor": "HubSpot"}).json()
    assert data["buyer_reasons"] == 1 and [c["category"] for c in data["categories"] if c["lost"]] == ["support"]
    assert data["win_rate_interval"][0] == 0 and data["deals"] == 1

    result = client.post(url, json={"reason_category": "vibes"})
    assert result.status_code == 422
    result = client.post("/api/winloss/deals/999/buyer-reason", json={"reason_category": "ux"})
    assert result.status_code == 404


def test_demo_deals_give_counts_and_no_readings(client) -> None:
    from ingestion.history_fixtures import seed_deals

    assert seed_deals() == 12
    for name in ("Salesforce", "HubSpot", "Pipedrive"):
        data = client.get("/api/winloss", params={"competitor": name}).json()
        assert data["deals"] and data["win_rate_interval"]
        assert {c["reading"] for c in data["categories"]} <= {None}


def test_usage_is_off_by_default_and_never_shows_people(client, monkeypatch) -> None:
    body = {"competitor": "HubSpot", "card_version": "2026-01-01T00:00:00"}
    monkeypatch.delenv("BATTLECARD_USAGE_LOG", raising=False)
    assert client.post("/api/battlecard/usage", json=body).json() == {"recorded": False}
    assert query_rows("SELECT * FROM battlecard_usage") == []

    monkeypatch.setenv("BATTLECARD_USAGE_LOG", "true")
    assert client.post("/api/battlecard/usage", json=body).json() == {"recorded": True}
    deal = client.post("/api/winloss/deals", json={
        "competitor": "HubSpot", "outcome": "won", "reason_category": "ux", "used_battlecard": True}).json()
    assert query_rows("SELECT deal_id FROM battlecard_usage WHERE action = 'deal'") == [{"deal_id": deal["id"]}]
    summary = client.get("/api/battlecard/usage").json()
    assert summary["enabled"] and sum(v["views"] for v in summary["versions"]) == 1
    assert "local@localhost" not in str(summary)
