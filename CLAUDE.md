# RivalSense — notes for coding agents

Competitive intelligence suite: Python ingestion + NLP pipeline + intelligence
modules behind a FastAPI backend, React 18 + Vite frontend. README.md has the full
architecture; this file is the short list of rules.

## Commands

```bash
pytest                         # 312 tests, ~90 s — no network, no real API calls
ruff check .                   # rules in ruff.toml (bugs only, no style)
cd frontend && npm run build   # strict tsc + vite build
python scripts/check_live_sources.py   # hits the real websites; not part of CI on PRs
```

Demo stack: `DEMO_MODE=true uvicorn backend.main:app` + `npm run dev` in `frontend/`
(Vite proxies `/api` to 127.0.0.1:8000). Demo data lives in `rivalsense_demo.db`,
built by `scripts/seed_demo_db.py`; databases are git-ignored.

## Layout

- `ingestion/` scrapers → `reviews`; `run_signals.py` → `pricing_snapshots`, `page_snapshots`, `job_postings`
- `pipeline/` NLP (BERTopic, sentiment, spaCy) → `processed_reviews`
- `modules/` one file per feature (M01–M10); `backend/routers/` one router per module
- `frontend/src/services/api.ts` is the only place that calls the API
- Competitors and own features: read them through `modules.settings_store`
  (`competitors()`, `competitor_names()`, `own_features()`), never `config.py` —
  config only seeds a new database; admins edit them in Settings

## Rules

- **Tests never touch the network, Claude or a real DB.** `tests/conftest.py` gives
  every test its own empty SQLite file and blanks `ANTHROPIC_API_KEY`; call
  `init_schema()` when a test needs tables. Mock HTTP (see `tests/test_integrations.py`).
  Never call anything with a side effect inside an `assert` (CodeQL flags it, and
  `python -O` would skip the call): `result = client.post(...)`, then `assert result…`.
- **Sample data is always flagged.** Fixture/seeded rows set `is_synthetic = 1`;
  live checks refuse to run in `DEMO_MODE`; sample leads never reach a CRM.
- **Validate competitor names** with `backend.deps.known_competitor` before they reach
  SQL, file names or prompts. SQL is always parameterised.
- **Time windows anchor on the latest stored date** (`MAX(date)` per competitor), not
  on today, so fixture data behaves like live data.
- **Quality claims** about sentiment, topics or Ask need `scripts/run_eval.py` on labelled real reviews.
  Never commit review text; `evaluation/labels/` holds hashes and positions only.
- **Counting reviews:** build SQL from `modules/review_population.py` (`CUSTOMER_REVIEW`,
  `COMPLAINT`, `IN_CURRENT`…) and compare periods with `compare_periods`. Anything called
  rising, falling or a spike must come from `modules/evidence_stats.py`.
- **Model output is never a source of numbers or quotes.** Compute figures in code; pass
  quotes through `modules.quotes.verify_quote`, and render them with `displayable_quote`.
- **Scrapers:** a blocked source raises `ScrapingError` and ingestion carries on with
  the others. Do not add anti-bot evasion (stealth flags, captcha solving, fake
  fingerprints) — G2 and Capterra are reported as blocked by design.
- **Claude calls** go through `utils/llm.py`: `call_claude` for text, `call_structured` with a
  pydantic model for data. Wrap reviews, posts, headlines and pages with
  `utils.untrusted.outside()`; a call that reads them gets no tool that can write or send.
- **Reading rows for JSON:** use `database.db.query_rows` (NULL stays None). `query_df`
  turns all-NULL columns into NaN, which is truthy and breaks JSON responses.
- **Alerts and leads keep state** in `alert_history` / `prospect_leads`; never reset a
  status or note on re-scan, and only Slack-notify rows from `pending_notifications`.
- **Auth:** every `/api` route needs a session (middleware in `backend/main.py`);
  admin-only routes use `Depends(require_admin)`. Tests run with `AUTH_DISABLED=true`
  unless they set it to false (see `tests/test_platform.py`).
- **Access tokens** work only on the routes in `modules/api_tokens.TOKEN_PATHS`. Add one only if it writes
  nothing and calls no outside service.
- **Frontend:** colours come from CSS tokens in `styles/tokens.css` (they flip in dark
  mode); shared styles in `styles/shared.ts`.
