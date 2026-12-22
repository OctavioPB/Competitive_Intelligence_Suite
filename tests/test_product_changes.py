"""Product-page snapshots and stale battlecards (ADR 0011). No network, no Claude."""

import json
from datetime import date

import pytest

from modules import product_changes as pc

URL = "https://example.com/changelog"
BASE = ["Faster imports for large contact files.", "Calendar shows time zones for participants."]
SHIPPED = "Lead scoring is here: rank every lead automatically."
DAY0, LATER = date(2026, 1, 1), date(2026, 2, 1)


@pytest.fixture()
def db():
    from database.db import init_schema

    init_schema()


@pytest.fixture()
def card(monkeypatch):
    current = {"feature_gaps": [{"gap": "AI-powered lead scoring"}],
               "objections": [{"objection": "They are cheaper", "counter": "Support costs extra on their side"}]}
    monkeypatch.setattr("modules.battlecard_generator.load_cached_battlecard", lambda name: current)
    return current


def _answer(monkeypatch, *changes):
    prompts = []

    def fake(system, user):
        prompts.append(user)
        return [{"kind": "feature", "aspect": "features", "summary": "s", "undoes": [], **c} for c in changes]

    monkeypatch.setattr(pc, "_call_claude", fake)
    return prompts


def _alerts():
    from modules.trigger_alerts import check_triggers

    return [(a.trigger_type, a.evidence_summary) for a in check_triggers(["Pipedrive"])]


def _ship(blocks=(SHIPPED, *BASE), day=LATER):
    pc.record_page_check("Pipedrive", URL, BASE, DAY0)
    return pc.record_page_check("Pipedrive", URL, list(blocks), day)


# ── Extraction ────────────────────────────────────────────────────────────────


def test_page_noise_is_ignored():
    from ingestion.scraper_product_pages import extract_blocks

    def page(day, banner, quote):
        return (f"<html><body><nav><li>Products and solutions menu</li></nav>"
                f"<div class='cookie-banner'><p>{banner}</p></div><main><h2>Release notes for everyone</h2>"
                f"<ul><li><p>Lead scoring is now available</p></li></ul><p>Published {day}</p></main>"
                f"<div class='testimonials'><p>{quote}</p></div></body></html>")

    one = extract_blocks(page("January 3, 2026", "We use cookies on this site", "Great product, says Ana"))
    two = extract_blocks(page("3 days ago", "Your privacy matters to us", "Loved it, says Luis"))
    assert one == two == ["Release notes for everyone", "Lead scoring is now available"]


def test_feeds_are_read_by_entry_and_entities_refused():
    from ingestion.scraper_product_pages import extract_blocks

    feed = ("<?xml version='1.0'?><rss><channel><title>Changelog of the product</title><item><title>Lead scoring"
            "</title><description>&lt;p&gt;Rank every lead.&lt;/p&gt;</description></item></channel></rss>")
    assert extract_blocks(feed) == ["Lead scoring: Rank every lead."]
    assert extract_blocks(feed.replace("<rss>", "<!DOCTYPE x [<!ENTITY a 'b'>]><rss>")) == []


# ── Snapshots ─────────────────────────────────────────────────────────────────


def test_two_identical_checks_store_one_row(db):
    from database.db import query_rows

    first = pc.record_page_check("Pipedrive", URL, BASE, DAY0)
    again = pc.record_page_check("Pipedrive", URL, BASE[::-1], LATER)       # order alone is not a change
    rows = query_rows("SELECT first_seen, last_seen FROM page_snapshots")
    assert (first["status"], again["status"]) == ("first", "unchanged")
    assert rows == [{"first_seen": "2026-01-01", "last_seen": "2026-02-01"}]


# ── Alerts ────────────────────────────────────────────────────────────────────


def test_shipping_a_listed_gap_raises_one_stale_alert(db, card, monkeypatch):
    _ship()
    prompts = _answer(monkeypatch, {"excerpt": SHIPPED, "undoes": [1, 1, 99]})
    assert pc.classify_pending("Pipedrive") == 1
    assert pc.classify_pending("Pipedrive") == 0                            # read once only
    assert "1. (gap) AI-powered lead scoring" in prompts[0] and "<outside" in prompts[0]

    stale = [e for t, e in _alerts() if t == "battlecard_stale"]
    assert len(stale) == 1
    assert "AI-powered lead scoring" in stale[0] and SHIPPED in stale[0]
    assert [t for t, _ in _alerts()].count("product_change") == 1

    card["feature_gaps"] = []                                               # the card was corrected
    assert not [t for t, _ in _alerts() if t == "battlecard_stale"]


def test_unrelated_and_meaningless_changes_raise_no_stale_alert(db, card, monkeypatch):
    dark = "Dark mode is available on every plan."
    _ship([dark, *BASE])
    _answer(monkeypatch, {"excerpt": dark})
    pc.classify_pending("Pipedrive")
    assert [t for t, _ in _alerts()] == ["product_change"]

    pc.record_page_check("Pipedrive", URL, [dark, *BASE, "Meet us at the spring conference."], date(2026, 3, 1))
    _answer(monkeypatch)
    pc.classify_pending("Pipedrive")
    assert _alerts() == []


def test_invented_excerpts_are_dropped(db, card, monkeypatch):
    _ship()
    _answer(monkeypatch, {"excerpt": "Lead scoring now beats every rival.", "undoes": [1]},
            {"kind": "removal", "excerpt": SHIPPED, "undoes": [1]})         # it was added, not removed
    pc.classify_pending("Pipedrive")
    assert _alerts() == []


def test_a_new_page_raises_nothing_during_its_trial(db, card, monkeypatch):
    _ship(day=date(2026, 1, 5))
    _answer(monkeypatch, {"excerpt": SHIPPED, "undoes": [1]})
    pc.classify_pending("Pipedrive")
    page = pc.get_product_overview("Pipedrive")["pages"][0]
    assert page["in_trial"] and page["versions"][0]["changes"][0]["excerpt"] == SHIPPED
    assert _alerts() == []


def test_without_a_key_changes_stay_unclassified(db, card):
    _ship()
    assert pc.classify_pending("Pipedrive") == 0
    assert pc.get_product_overview("Pipedrive")["pages"][0]["versions"][0]["changes"] is None
    assert _alerts() == []


def test_a_failed_answer_is_tried_again(db, card, monkeypatch):
    _ship()

    def broken(system, user):
        raise RuntimeError("bad answer")

    monkeypatch.setattr(pc, "_call_claude", broken)
    assert pc.classify_pending("Pipedrive") == 0
    _answer(monkeypatch, {"excerpt": SHIPPED})
    assert pc.classify_pending("Pipedrive") == 1


def test_stale_alert_is_internal(db, monkeypatch):
    from modules import trigger_alerts as ta

    def never(alert):
        raise AssertionError("no outreach for an internal alert")

    monkeypatch.setattr(ta, "_call_claude_outreach", never)
    text = ta.generate_outreach(ta.Alert(trigger_type="battlecard_stale", competitor="Pipedrive", evidence_summary="e"))
    assert text.startswith("Internal:")


# ── Ingestion, settings, API ──────────────────────────────────────────────────


def test_blocked_page_is_reported_and_the_rest_go_on(db, monkeypatch):
    from ingestion import run_signals

    def fetch(url):
        if "blocked" in url:
            raise run_signals.FetchError("blocked by an anti-bot wall")
        return BASE

    monkeypatch.setattr(run_signals, "fetch_blocks", fetch)
    report = run_signals.check_competitor(
        {"name": "Pipedrive", "product_pages": ["https://blocked.example", URL]}, DAY0)
    assert report["product"] == [{"url": URL, "status": "first", "added": 0, "removed": 0}]
    assert "anti-bot" in report["errors"][0]


def test_settings_validate_product_pages():
    from modules.settings_store import SettingsError, validate_competitor

    base = {"name": "Acme", "reddit_keywords": ["acme"]}
    assert validate_competitor({**base, "product_pages": [URL]})["product_pages"] == [URL]
    for bad in (["http://example.com"], [URL] * 6):
        with pytest.raises(SettingsError):
            validate_competitor({**base, "product_pages": bad})


def test_sample_page_and_endpoint(db, card):
    from fastapi.testclient import TestClient

    from backend.main import app
    from database.db import query_rows
    from ingestion.signal_fixtures import seed_market_signals

    seed_market_signals()
    client = TestClient(app)
    body = client.get("/api/signals/product", params={"competitor": "Pipedrive"}).json()
    assert body["pages"][0]["is_synthetic"] and len(body["pages"][0]["versions"]) == 1
    assert {t for t, _ in _alerts()} >= {"product_change", "battlecard_stale"}
    stored = query_rows("SELECT changes FROM page_snapshots WHERE changes IS NOT NULL")
    assert json.loads(stored[0]["changes"])[0]["kind"] == "feature"
    unknown = client.get("/api/signals/product", params={"competitor": "Nobody"})
    assert unknown.status_code >= 400
