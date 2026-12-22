"""Lead sources (ADR 0002) and stage history (ADR 0016)."""

import sqlite3
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from database.db import init_schema, query_rows
from modules.prospect_pipeline import REMOVED, get_pipeline, remove_expired_post_text, set_stage, upsert_leads

_POST = {
    "username": "u1", "post_url": "https://reddit.com/1", "created_at": "2026-01-01", "competitor_name": "HubSpot",
    "urgency_score": 0.8, "complaint_summary": "too pricey", "company_signals": ["Acme"], "suggested_angle": "flat",
}


@pytest.fixture()
def client():
    from backend.main import app

    init_schema()
    return TestClient(app)


@pytest.fixture()
def reddit(monkeypatch):
    """Reddit allowed and configured; ``search`` decides what each search does."""
    import praw

    import modules.hot_prospect_finder as finder

    monkeypatch.setenv("REDDIT_COMMERCIAL_AGREEMENT", "true")
    monkeypatch.setenv("REDDIT_CLIENT_ID", "x")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "x")
    monkeypatch.setattr(finder.time, "sleep", lambda _: None)

    def use(search):
        monkeypatch.setattr(praw, "Reddit", lambda **_: SimpleNamespace(
            subreddit=lambda name: SimpleNamespace(search=lambda *a, **k: search(name))))

    return use


# ── Blocked is not empty ──────────────────────────────────────────────────────


def test_reddit_is_off_without_an_agreement(client, monkeypatch) -> None:
    from config import COMPETITORS
    from ingestion.scraper_g2 import ScrapingError
    from ingestion.scraper_reddit import scrape_posts

    monkeypatch.delenv("REDDIT_COMMERCIAL_AGREEMENT", raising=False)
    result = client.post("/api/prospects/scan")
    assert result.status_code == 503 and "switched off" in result.json()["detail"]
    assert client.get("/api/prospects/sources").json()["reddit"]["available"] is False
    assert get_pipeline()["leads"] == [], "sample leads must not enter a live pipeline"
    with pytest.raises(ScrapingError, match="switched off"):
        scrape_posts(COMPETITORS[0], ["CRM"])


def test_every_search_failing_is_an_error(client, reddit) -> None:
    def blocked(_):
        raise RuntimeError("403 Forbidden")

    reddit(blocked)
    result = client.post("/api/prospects/scan")
    assert result.status_code == 503 and "403" in result.json()["detail"]


def test_one_working_search_and_no_posts_is_an_empty_list(client, reddit) -> None:
    calls = []

    def mostly_blocked(name):
        calls.append(name)
        if len(calls) > 1:
            raise RuntimeError("403 Forbidden")
        return []

    reddit(mostly_blocked)
    result = client.post("/api/prospects/scan")
    assert result.status_code == 200 and result.json() == []


@pytest.mark.parametrize(("text", "switching"), [
    ("We are leaving Salesforce this quarter", True),
    ("Thinking of leaving. Reviews were right.", True),
    ("I am leaving a review for other admins", False),
    ("Just leaving my honest feedback here", False),
    ("Leaving a review: we are switching from Salesforce", True),
])
def test_leaving_a_review_is_not_leaving(text, switching) -> None:
    from modules.hot_prospect_finder import score_urgency

    assert (score_urgency({"post_text": text}) >= 0.4) is switching


# ── Import ────────────────────────────────────────────────────────────────────


def test_import_goes_through_the_stages_and_keeps_them(client) -> None:
    soon = (date.today() + timedelta(days=20)).isoformat()
    csv = f"Account,Competitor,Renewal Date,Notes\nAcme,hubspot,{soon},CFO is unhappy\n\"Beta, Inc\",Salesforce,,\n"
    result = client.post("/api/prospects/import", json={"csv": csv}).json()
    assert result == {"imported": 2, "rejected": []}
    acme, beta = client.get("/api/prospects/pipeline").json()["leads"]
    assert (acme["username"], acme["competitor_name"], acme["urgency_score"], acme["note"]) == (
        "Acme", "HubSpot", 0.9, "CFO is unhappy")
    assert (beta["username"], beta["renewal_date"], beta["source"], beta["post_url"]) == ("Beta, Inc", None, "import", "")

    moved = client.post("/api/prospects/stage", json={"id": acme["id"], "status": "contacted", "note": "Called"})
    assert moved.json()["status"] == "contacted"
    result = client.post("/api/prospects/import", json={"csv": csv}).json()
    assert result["imported"] == 2
    leads = client.get("/api/prospects/pipeline").json()["leads"]
    assert len(leads) == 2 and (leads[0]["status"], leads[0]["note"]) == ("contacted", "Called")


def test_import_explains_rejected_rows(client) -> None:
    csv = ("\ufeffaccount;competitor;renewal_date\nAcme;HubSpot;2026-05-01\nBeta;Nope;\n;HubSpot;\n"
           "Gamma;HubSpot;03/04/2026\n")
    result = client.post("/api/prospects/import", json={"csv": csv}).json()
    assert result["imported"] == 1
    assert [(r["row"], r["reason"].split()[0]) for r in result["rejected"]] == [(3, "'Nope'"), (4, "no"), (5, "renewal")]


@pytest.mark.parametrize("csv", ["name,city\nAcme,Lima\n", "\n \n"])
def test_unreadable_files_are_refused(client, csv) -> None:
    result = client.post("/api/prospects/import", json={"csv": csv})
    assert result.status_code == 422


def test_demo_mode_takes_no_real_accounts(client, monkeypatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    result = client.post("/api/prospects/import", json={"csv": "account,competitor\nAcme,HubSpot\n"})
    assert result.status_code == 409


def test_imported_accounts_are_not_sent_back_to_the_crm() -> None:
    from outputs.crm_sync import push_leads

    result = push_leads(SimpleNamespace(name="hubspot"), [{"username": "Acme", "source": "import"}])
    assert result.summary()["skipped"] == 1


# ── Storage ───────────────────────────────────────────────────────────────────


def test_old_leads_keep_stage_and_note(tmp_path, monkeypatch) -> None:
    path = tmp_path / "old.db"
    monkeypatch.setenv("DATABASE_URL", str(path))
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE prospect_leads (
                post_url TEXT PRIMARY KEY, username TEXT NOT NULL, competitor_name TEXT, created_at TEXT,
                urgency_score REAL NOT NULL DEFAULT 0, complaint_summary TEXT, company_signals TEXT,
                suggested_angle TEXT, status TEXT NOT NULL DEFAULT 'new', note TEXT, first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL, status_changed_at TEXT, is_synthetic INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX idx_leads_status ON prospect_leads(status, urgency_score);
            INSERT INTO prospect_leads (post_url, username, status, note, first_seen, last_seen, status_changed_at)
            VALUES ('https://a', 'u1', 'replied', 'Wants a demo', '2026-01-01', '2026-01-02', '2026-01-05'),
                   ('https://b', 'u2', 'new', NULL, '2026-01-03', '2026-01-03', NULL);
        """)
    conn.close()
    init_schema()
    init_schema()       # runs at every start
    rows = query_rows("SELECT external_id, source, status, note FROM prospect_leads ORDER BY external_id")
    assert [tuple(r.values()) for r in rows] == [
        ("https://a", "reddit", "replied", "Wants a demo"), ("https://b", "reddit", "new", None)]
    history = query_rows("SELECT stage, changed_at FROM lead_stage_history ORDER BY changed_at")
    assert [tuple(r.values()) for r in history] == [("new", "2026-01-03"), ("replied", "2026-01-05")]
    assert query_rows("SELECT name FROM sqlite_master WHERE name = 'prospect_leads_old'") == []


def test_stage_history_records_each_change_once() -> None:
    init_schema()
    lead = upsert_leads([_POST])[0]
    set_stage(lead["id"], "contacted", user="rep@example.com")
    set_stage(lead["id"], "contacted", "only the note changed")
    set_stage(lead["id"], "opportunity", user="rep@example.com")
    upsert_leads([_POST])
    rows = query_rows("SELECT stage, changed_by FROM lead_stage_history ORDER BY id")
    assert [tuple(r.values()) for r in rows] == [
        ("new", None), ("contacted", "rep@example.com"), ("opportunity", "rep@example.com")]


def test_post_text_is_removed_after_the_retention_period(monkeypatch) -> None:
    monkeypatch.setenv("REDDIT_RETENTION_DAYS", "30")
    init_schema()
    today = date(2026, 3, 1)
    old = upsert_leads([_POST], seen_on=today - timedelta(days=31))[0]
    set_stage(old["id"], "contacted", "Asked for pricing")
    upsert_leads([{**_POST, "post_url": "https://reddit.com/2"}], seen_on=today - timedelta(days=30))
    upsert_leads([{**_POST, "post_url": "https://reddit.com/3", "is_synthetic": True}], seen_on=date(2025, 1, 1))
    upsert_leads([{"source": "import", "external_id": "a", "username": "Acme"}], seen_on=date(2025, 1, 1))

    assert remove_expired_post_text(today) == 1
    leads = {lead["id"]: lead for lead in get_pipeline()["leads"]}
    cleared = leads[old["id"]]
    assert (cleared["username"], cleared["complaint_summary"], cleared["company_signals"]) == (REMOVED, "", [])
    assert (cleared["post_url"], cleared["status"], cleared["note"]) == (_POST["post_url"], "contacted", "Asked for pricing")
    assert sorted(lead["username"] for lead in leads.values()) == ["Acme", REMOVED, "u1", "u1"]
    assert remove_expired_post_text(today) == 0
