# Architecture

> Technical reference for [RivalSense · Competitive Intelligence Suite](../README.md).

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 1 — INGESTION                                            │
│  G2 · Capterra · Trustpilot · App Store · Reddit · NewsAPI      │
│  ingestion/run_ingestion.py  →  SQLite: reviews                 │
│  Pricing pages · job boards (Greenhouse/Lever/Ashby/Workday)    │
│  Changelog, release-notes and status pages                      │
│  ingestion/run_signals.py  →  pricing_snapshots, page_snapshots,│
│                               job_postings                      │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 2 — NLP PIPELINE                                         │
│  BERTopic · VADER + sentence-transformers · spaCy NER           │
│  pipeline/run_pipeline.py  →  SQLite: processed_reviews         │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 3 — INTELLIGENCE MODULES                                 │
│  modules/{pain_point_radar,sentiment_timeline,…}.py             │
│  M04, M07, M08, M09 call Claude API                             │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 4 — API + FRONTEND                                       │
│  FastAPI (backend/main.py) · React 18 + Vite (frontend/)        │
│  Slack webhooks · SendGrid email · CSV/JSON export              │
└─────────────────────────────────────────────────────────────────┘
```

## Project Structure

```
rivalsense/
├── config.py                  # COMPETITORS list — add new competitors here
│
├── ingestion/
│   ├── run_ingestion.py       # CLI orchestrator (--use-fixtures for synthetic data)
│   ├── fixtures.py            # Deterministic synthetic review generator
│   ├── run_signals.py         # Pricing + product pages, job boards → market-signal tables
│   ├── signal_fixtures.py     # Sample pricing change + hiring waves for the demo DB
│   ├── history_fixtures.py    # Earlier battlecard version + two weekly digests for the demo
│   ├── browser.py             # Static fetch → headless Chromium fallback, anti-bot wall detection
│   ├── structured_reviews.py  # schema.org JSON-LD review parser (G2, Capterra)
│   ├── scraper_g2.py
│   ├── scraper_capterra.py
│   ├── scraper_appstore.py    # Apple's public customer-reviews feed
│   ├── scraper_pricing.py     # Price points with plan + unit context
│   ├── scraper_product_pages.py # Text blocks of changelogs, feeds and status pages
│   ├── scraper_jobs.py        # Greenhouse · Lever · Ashby · Workday job boards
│   ├── scraper_trustpilot.py
│   ├── scraper_reddit.py
│   └── scraper_newsapi.py
│
├── pipeline/
│   ├── run_pipeline.py        # CLI orchestrator
│   ├── topic_model.py         # BERTopic training + inference
│   ├── topic_labeler.py       # Readable topic names (Claude, or keyword fallback)
│   ├── sentiment.py           # VADER + sentence-transformer blend
│   └── entity_extractor.py   # spaCy NER
│
├── modules/
│   ├── evidence_stats.py          # Tests behind every trend, spike and sentiment change
│   ├── review_population.py       # One definition of "customer review" and "complaint"; period comparisons
│   ├── quotes.py                  # Checks model quotes against stored reviews
│   ├── review_evidence.py         # Reviews behind a pain point / month + data-provenance stats
│   ├── market_signals.py          # M10 — pricing diffs, role classification, hiring signals
│   ├── product_changes.py         # Product-page versions, what changed, stale battlecard claims
│   ├── alert_history.py           # Stored alerts with status; de-duplicates ongoing signals
│   ├── lead_sources.py            # Where leads come from: CSV import, Reddit permission check
│   ├── prospect_pipeline.py       # Leads kept across scans with a pipeline stage and note
│   ├── change_tracker.py          # What changed: review windows, battlecard + digest diffs
│   ├── competitor_compare.py      # All competitors side by side
│   ├── settings_store.py          # Competitors + own features in the DB (seeded from config.py)
│   ├── api_tokens.py              # Personal access tokens and the routes they may read
│   ├── auth.py                    # Users, scrypt passwords, sessions, login throttling
│   ├── winloss.py                 # Deals and the deal-reason vs review-complaint cross-check
│   ├── ask.py                     # Whole corpus or search, cited answers, checks on the answer
│   ├── review_counts.py           # Fixed counting queries Claude may call
│   ├── opinions.py                # One row per opinion in a review (ADR 0007, switched off)
│   ├── battlecard_usage.py        # Opt-in log of which card version was opened
│   ├── pain_point_radar.py        # M01
│   ├── sentiment_timeline.py      # M02
│   ├── feature_wish_miner.py      # M03
│   ├── battlecard_generator.py    # M04 — Claude API
│   ├── trigger_alerts.py          # M05 — Claude API (optional)
│   ├── hot_prospect_finder.py     # M06 — optional Reddit scan, urgency score
│   ├── churn_reason_intelligence.py # M07 — Claude API
│   ├── digest_generator.py        # M08 — Claude API
│   └── outreach_composer.py       # M09 — Claude API
│
├── backend/
│   ├── main.py                # FastAPI app + router registration
│   ├── deps.py                # Shared helpers: competitor validation, JSON-safe floats
│   ├── auth_deps.py           # Sign-in plumbing: current user, admin check, AUTH_DISABLED
│   └── routers/               # One router per module (REST endpoints) + auth, settings, winloss, ask
│
├── frontend/
│   ├── src/
│   │   ├── App.tsx            # Sign-in gate + page routing
│   │   ├── pages/             # One page component per module
│   │   ├── components/        # Nav, Footer, KpiCard, Eyebrow, …
│   │   ├── services/api.ts    # All HTTP calls — no fetch in components
│   │   ├── stores/appStore.ts # Zustand (competitor, outreach prefill)
│   │   ├── hooks/             # useTheme, useToast
│   │   ├── utils/download.ts  # File download + CSV escaping
│   │   └── styles/            # tokens.css (OPB design tokens), shared.ts (shared style objects)
│   ├── index.html
│   └── vite.config.ts         # Proxies /api/* → FastAPI :8000
│
├── outputs/
│   ├── crm_export.py          # CSV + JSON with CRM-canonical columns (scripts)
│   ├── crm_sync.py            # Push leads to HubSpot (contact + note) / Salesforce (Lead)
│   ├── pdf_export.py          # Battlecard → PDF (weasyprint) or print-ready HTML
│   ├── slack_webhook.py       # Block Kit payload helper
│   └── email_digest.py        # SendGrid weekly digest
│
├── scheduler/
│   └── jobs.py                # APScheduler: daily scrape, market signals, alert check (new alerts only), weekly digest
│
├── evaluation/
│   ├── GUIDELINES.md          # How to label reviews and write questions
│   ├── labels.py              # Sampling, spreadsheet in and out, labels without review text
│   └── scoring.py             # F1, intervals, agreement, corrected shares
│
├── mcp_server/
│   └── rivalsense_mcp.py      # Read-only MCP server; runs on the user's machine
│
├── scripts/
│   ├── seed_demo_db.py        # Generates rivalsense_demo.db
│   ├── create_user.py         # Create an account / reset a password from the server
│   ├── check_claude.py        # Sends each prompt once with a real key (manual, costs money)
│   └── check_live_sources.py  # Hits every real source once (weekly Live sources workflow)
│
├── utils/
│   ├── llm.py                 # The only path to Claude: retries, text and schema-enforced calls
│   ├── untrusted.py           # Marks reviews, posts and headlines as outside text in prompts
│   ├── llm_cost.py            # Price estimate shown before a script spends money
│   └── embeddings.py          # Process-wide sentence-transformer singleton
│
├── database/
│   ├── schema.sql             # reviews, processed_reviews, digests, pricing_snapshots, page_snapshots,
│   │                          # job_postings, alert_history, prospect_leads, lead_stage_history, competitors, own_features,
│   │                          # users, sessions, api_tokens, deals, battlecard_usage, review_embeddings, review_fts (keyword index),
│   │                          # review_opinions, review_opinion_runs
│   └── db.py                  # SQLite helpers (query_df, query_rows, execute, executemany)
│
└── tests/
    ├── test_features.py        # 13 tests (data provenance, topic names, evidence)
    ├── test_integrations.py    # 16 tests (battlecard export, HubSpot / Salesforce sync)
    ├── test_signals.py         # 31 tests (pricing diffs, job boards, review sources, new alerts)
    ├── test_workflow.py        # 17 tests (alert history, Slack de-dup, pipeline, what changed, compare)
    ├── test_platform.py        # 28 tests (auth, settings, win/loss, Ask RivalSense)
    ├── test_pipeline.py        # 21 tests
    ├── test_leads.py           # 17 tests (sources, CSV import, retention, stage history)
    ├── test_ask.py            # 22 tests (counting queries, whole corpus, search, answer checks)
    ├── test_evaluation.py     # 20 tests (opinion extraction, labels, scores, the eval script)
    ├── test_mcp.py            # 9 tests (access tokens, allowed routes, MCP tools)
    ├── test_product_changes.py # 13 tests (page snapshots, classification, stale battlecards)
    ├── test_winloss.py         # 9 tests (reason source, win-rate range, battlecard usage)
    ├── test_llm.py             # 23 tests (unusable answers, schemas, outside text)
    ├── test_evidence.py        # 32 tests (false-alarm rates, verified quotes, computed figures)
    └── test_modules.py         # 43 tests (all modules)
```

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Language | Python 3.11+ |
| NLP | `sentence-transformers` (all-MiniLM-L6-v2), `BERTopic`, `spaCy` (en_core_web_sm), `vaderSentiment` |
| LLM | Anthropic Claude API (`claude-sonnet-4-6`) |
| Database | SQLite → PostgreSQL (via `DATABASE_URL`) |
| Frontend | React 18 + TypeScript 5.5 + Vite 5 |
| API | FastAPI + Uvicorn |
| Scraping | PRAW (Reddit), requests + BeautifulSoup, Playwright (headless Chromium, optional), newsapi-python, public ATS JSON (Greenhouse/Lever/Ashby/Workday), App Store RSS |
| Scheduling | APScheduler |
| Alerts | Slack Webhooks, SendGrid |
| Export | pandas, weasyprint (PDF/HTML battlecards) |
| Testing | pytest, unittest.mock |
