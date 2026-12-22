# Engineering decisions

> Technical reference for [RivalSense · Competitive Intelligence Suite](../README.md).

## Engineering Decisions

### 1. SQLite over PostgreSQL for the prototype

SQLite ships with Python, requires zero infra, and the `DATABASE_URL` variable allows a one-line migration to Postgres when needed. `db.py` wraps every query in `query_df()` (returns a DataFrame) and `executemany()` so the caller never touches a connection object. The demo DB is a SQLite file generated locally by `scripts/seed_demo_db.py` (database files are git-ignored) — stakeholders can run the prototype with no server.

### 2. MAX(date) anchor for all time-windowed SQL

Every query with a relative window (`'-7 days'`, `'-30 days'`) anchors on `MAX(date)` from the dataset rather than `datetime.now()`:

```sql
date >= date(
    (SELECT MAX(date) FROM processed_reviews WHERE competitor_name = ?),
    '-7 days')
```

This means fixture data with dates ending in 2025-12 always produces meaningful signals regardless of when the query runs. Using `date('now', ...)` would return empty results the moment the fixture data ages past the window. The rule applies to every module with a window — pain-point trends, trigger alerts, churn analysis and the digest — and the anchor is always scoped to the competitor being analysed.

### 3. Two-mode database: DEMO_MODE vs DATABASE_URL

`database/db.py` reads `DEMO_MODE` at call time (not import time). When `DEMO_MODE=true` it returns `rivalsense_demo.db`; otherwise it uses `DATABASE_URL`. Relative paths resolve against the repo root, so the app finds the same file whatever directory it is launched from. This means the seeder script (`seed_demo_db.py`) can target the demo DB by setting `DATABASE_URL=rivalsense_demo.db` when it starts — no monkey-patching required.

### 4. Lazy imports to avoid circular dependencies and selective loading

Module-level imports of heavy dependencies (PRAW, sentence-transformers, pain_point_radar) would create circular chains and load ~2 GB of model weights on cold start. Functions that need them import inside their body:

```python
def enrich_lead(lead: dict) -> dict:
    from modules.pain_point_radar import get_pain_points  # lazy
    ...
```

### 5. Module-level lazy model cache for sentence-transformers

Without a cache, `SentenceTransformer("all-MiniLM-L6-v2")` would reload 90 MB of weights on every call. A module-level singleton solves this:

```python
# utils/embeddings.py — shared by the pipeline (sentiment, BERTopic) and M03
@lru_cache(maxsize=1)
def get_embedding_model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("all-MiniLM-L6-v2")
```

The pipeline embeds each review once per run and passes the vectors to topic training, topic inference and sentiment scoring. The Feature Wish Miner memoises its clustering on the exact phrase list, so repeat requests skip the model entirely and new reviews invalidate the cache automatically.

### 6. Claude writes and picks queries; it does not process reviews

Claude is called for battlecards, outreach and alert drafts, churn categories, digests, topic names, product-page changes and Ask. Every other intelligence function — topic clustering, sentiment scoring, entity extraction, urgency scoring — runs entirely local. This keeps the marginal cost of a demo under $0.20 and makes the app functional with `ANTHROPIC_API_KEY` absent for the analytical modules.

**Ask** sends every review in scope when they fit 50,000 tokens, and the best matches otherwise. Counts come from four fixed queries in `modules/review_counts.py` that Claude may call; it never writes SQL, and figures that come from neither the reviews nor a query are removed from the answer ([ADR 0008](adr/0008-ask-retrieval-modes.md)).

All LLM calls go through `call_claude()` in `utils/llm.py`, which retries rate limits, connection errors and 5xx responses with exponential backoff (3 attempts). Non-retryable errors such as a bad API key fail immediately; a missing key is reported to the UI as a clear 503 message. The model is set in one place (`utils.llm.MODEL`, overridable with `ANTHROPIC_MODEL`).

### 7. Schema-enforced answers

Modules that need data from Claude call `call_structured()` with a pydantic model. The API enforces the schema and the model checks it again. An answer that is cut off, refused or off-schema is never used: a schema failure is retried once, and anything else raises `LLMResponseError`, which the API reports as a 502. A schema guarantees shape, not truth, so decisions 19 and 20 still apply. Details: [ADR 0005](adr/0005-structured-llm-responses.md).

### 8. Stub battlecards for demo — no API cost at seeding time

`seed_demo_db.py` writes pre-built `_STUB_BATTLECARDS` JSON objects to `outputs/battlecards/`. Only the prose is written by hand: quotes, complaint counts and trends are looked up in the seeded reviews, and seeding fails if a quote is not in one. They are loaded by `load_cached_battlecard()` identically to Claude-generated cards. Regenerating live costs ~$0.06 for all three competitors; stubs cost zero and are reproducible.

### 9. Trends and alerts must pass a statistical test

A topic used to be "rising" when mentions grew by more than 10%, even from 2 to 3. Now `modules/evidence_stats.py` decides, for Pain Points, What Changed, Compare, Churn, the digest and alerts:

| Signal | Test |
|---|---|
| Topic trend | Exact binomial test on the topic's *share* of reviews, corrected across the competitor's topics (Benjamini–Hochberg, 10%). Under 10 complaints in both windows together: "not enough data" |
| Review spike | Last 7 days against a negative binomial built from the 30 days before; alert below 1% |
| Sentiment drop | Permutation test within each source, last 7 days vs the 30 before; at least 10 reviews in each; alert below 1% and only if the average fell by 0.05 or more |

In simulated daily checks with no real change, those alert levels give 0.2–0.5 false alerts per competitor per quarter for each type. `tests/test_evidence.py` keeps the rates under target. To make the demo fire, `seed_demo_db.py` adds 15 positive Salesforce reviews in the month before the bad week. Details: [ADR 0003](adr/0003-statistical-evidence-for-trends-and-alerts.md).

### 10. Topic names are written for humans

BERTopic names a cluster after its raw top tokens (`connectors_the_getting_than`). After topic assignment the pipeline renames every cluster in `pipeline/topic_labeler.py`:

- With `ANTHROPIC_API_KEY`: one Claude call per competitor turns each cluster's keywords and sample reviews into a 2–4 word name ("Per-Seat Pricing").
- Without it: the cluster's most distinctive keywords and adjacent-word phrases, ignoring stop words, generic review vocabulary, the competitor's name and anything seen in under 20% of the cluster's reviews ("Critical issue / Premium support").

Names are de-duplicated because modules group by `topic_label`. To rename an existing database without retraining: `python pipeline/run_pipeline.py --relabel`.

### 11. Synthetic data is always labelled

Live ingestion falls back to fixture reviews when a scraper is blocked, so every row carries `is_synthetic` (set by the fixture generator and the demo seeder; older databases are back-filled by `init_schema()`). `GET /api/meta/data-status` reports the synthetic share per competitor, the UI shows a banner whenever any data is synthetic, and evidence lists tag each sample review.

### 12. Every aggregate links to its evidence

`GET /api/reviews?competitor=&topic=&month=&sort=&limit=` returns the reviews behind a number. In the UI, clicking a Pain Point Radar row or a Sentiment Timeline month opens them, most negative first.

### 13. Exports go where the sales team works

- **Battlecard PDF.** `GET /api/battlecard/export` renders the cached battlecard. With weasyprint (Linux/macOS, or Windows + GTK) the server returns a PDF; otherwise it returns the same branded page as print-ready HTML and the UI opens the browser's print dialog ("Save as PDF"), so the button works on every machine.
- **CRM sync.** `POST /api/crm/push` creates the selected Prospects in HubSpot (a lead-stage Contact plus a Note with complaint, urgency and suggested angle) or Salesforce (a Lead). Leads found in public posts have no e-mail, so the post URL — stored in the standard Website field — is the de-duplication key: re-sending a lead never creates a second record. Sample leads are never sent: the push is refused in demo mode, and the server drops any lead whose URL belongs to the built-in fixtures, whatever flag the browser sends.

### 14. Market signals beyond reviews

- **Pricing pages.** `scraper_pricing.py` extracts *price points* — a price plus the plan name before it and the unit after it ("Professional: $90 /mo/seat") — and `market_signals.record_pricing_check` stores a new version only when that set changes, with what was added and removed. Comparing price points instead of raw HTML ignores rotating banners and markup churn. A change in the last 14 days raises a `pricing_change` alert ("Professional: $90 /mo/seat → $100 /mo/seat").
- **Job boards.** `scraper_jobs.py` reads the public JSON behind Greenhouse, Lever, Ashby and Workday career sites (no keys). Roles are classified by function from title and department; product names such as "Sales Cloud" are ignored so a Sales Cloud engineer counts as engineering. A `hiring_signal` alert fires when ≥5 new roles and ≥25 % of new roles are support/success, or ≥3 new engineering roles are about integrations/APIs. Workday lists newest first, so it is read back 30 days only.
- **Product pages.** `scraper_product_pages.py` keeps the text of a changelog, feed or status page without menus, banners and dates, and `product_changes.py` stores a version only when it changed. Claude reads only the difference, and every excerpt it returns must be on the page. A change that seems to undo a claim on the current battlecard raises `battlecard_stale`; the card itself is never edited. New pages raise no alerts for 14 days ([ADR 0011](adr/0011-product-change-snapshots.md)).
- **Static first, headless second.** `browser.fetch_html` tries plain HTTP and only renders with Playwright when the static HTML lacks the content (HubSpot's pricing needs it; Salesforce and Pipedrive do not — their headless view is actually emptier).

### 15. Blocked sources are reported, not worked around

G2 (DataDome) and Capterra (Cloudflare) serve a challenge page to both plain requests and headless Chromium. `browser.bot_wall` names the protection, the scraper raises `ScrapingError("… blocked by DataDome")`, and ingestion carries on: every source is independent, and fixtures are used only when *all* live sources return nothing. The browser deliberately does not disguise automation. For rated reviews that load reliably, the App Store's official RSS feed is used instead.

### 16. Alerts and leads have memory

`check_triggers` recomputes alerts from the data on every scan, which is right for detection but wrong for a workflow: the scheduler used to post the same sentiment drop to Slack every day it lasted. `alert_history` now stores each detection. A detection with the same competitor, type and `dedupe_key` (a headline, a price-change date, "support" vs "integrations" hiring) seen within the last 7 days updates the existing row; anything else is a new alert. The daily job sends only rows never notified — and marks nothing as notified while `SLACK_WEBHOOK_URL` is unset, so configuring Slack later still delivers them. Statuses (new / seen / dismissed) survive re-scans; a dismissed alert comes back only as a new episode after a week without the signal. Leads work the same way, keyed by source and the source's own id: seeing a lead again refreshes its data but never the stage or note a rep set, and every stage change is kept.

### 17. BERTopic minimum data requirement

BERTopic requires at least 100 documents to produce coherent clusters. Below that, `train_topics()` logs a warning and all reviews receive `topic_label='insufficient_data'`. The fixture generator produces ~126 reviews per competitor to stay above this threshold.

### 18. APScheduler guarded by a module-level boolean

`start_scheduler()` in `scheduler/jobs.py` checks a module-level `_scheduler_started` flag before creating the `BackgroundScheduler`. Without this guard, repeated calls would spawn duplicate scheduler threads and register duplicate jobs. The scheduler is opt-in: the FastAPI lifespan starts it only when `ENABLE_SCHEDULER=true`, and never when `DEMO_MODE=true`. Ingestion skips reviews that are already stored, so the daily job is safe to re-run.

### 19. The model writes, code counts

Claude classifies and writes prose. Every count, share, trend, sentiment change and timestamp on a battlecard, churn analysis or digest is computed here, and a sentence stating a percentage or a number of reviewers that was not in the prompt is removed (`utils.llm.drop_unsupported_statistics`). Figures written any other way in prose are not caught.

"Customer review" means every source except `newsapi`; a complaint is a rating of 3 or lower or, with no rating, a sentiment score below 0. Both are defined once, in `modules/review_population.py`. Comparisons between two periods average within each source and use the same source weights in both, so a blocked scraper cannot look like customers changing their mind. Details: [ADR 0004](adr/0004-metrics-computed-in-code.md).

### 20. Quotes are shown only if they are in a stored review

The prompt contains real reviews with their ids. Claude returns an id and an excerpt, and `modules/quotes.py` keeps it only if it is an exact excerpt of that review, for that competitor, ignoring only whitespace and quote-mark style. Otherwise the objection stays without a quote. Every quote shows its source, date, rating and whether it is sample data. Details: [ADR 0001](adr/0001-verified-quotes-only.md).

### 21. Text from outside is marked and cannot trigger anything

Reviews, posts and headlines may contain instructions aimed at the model. `utils/untrusted.outside()` puts them in a tag they cannot close, and `utils/llm.py` adds the rule to ignore instructions inside it. That is an extra layer. The protection is that a call reading such text has no tool that can act, a person sends every message, and code checks each id, category and quote that comes back. Details: [ADR 0009](adr/0009-untrusted-text-boundary.md).

### 22. Assistants read through a token with a fixed route list

`mcp_server/rivalsense_mcp.py` runs on the user's machine and calls the API with a personal access token. The token works only on the routes in `modules/api_tokens.TOKEN_PATHS`; allowing every `GET` would be wrong, because `GET /api/prospects/demo` writes leads. Results are marked as outside text and always say when data is sample data ([ADR 0010](adr/0010-read-only-mcp-server.md)).

## Known Limitations

| Limitation | Detail |
|------------|--------|
| **Scraping rate limits** | G2 and Trustpilot throttle at <1 req/s. Use `--use-fixtures` for offline development. |
| **Numbers changed on 2026-12-21** | Pain points, sentiment, trends and alerts follow new definitions from this date (decisions 9, 19 and 20). Do not read the step as a market shift. Digests stored earlier keep their old figures; battlecard quotes and churn results saved earlier are hidden until regenerated. |
| **Small changes stay invisible** | At 10 complaints a month even a doubling is usually reported as "no clear change". Use a longer window. Reviews also arrive in bursts, which the tests do not model, so expect somewhat more false alerts than in simulation. |
| **Monthly timeline is not mix-adjusted** | Period comparisons hold the source mix fixed; the 18-month curve is a plain monthly average, so a blocked source can move it. |
| **Reviewers are not customers** | Shares are of reviewers who complained, not of customers or churned accounts. |
| **BERTopic minimum** | Topic labels show as `insufficient_data` below 100 reviews per competitor. |
| **Reddit is off by default** | Its terms are reported to require written approval for commercial use. Set `REDDIT_COMMERCIAL_AGREEMENT=true` only with an agreement ([ADR 0002](adr/0002-replace-reddit-leads.md)). |
| **SQLite concurrency** | Single writer. Migrate to PostgreSQL via `DATABASE_URL` for multi-user production. |
| **Exposing the app** | Sign-in is built in, but serve it behind HTTPS (set `COOKIE_SECURE=true`) and create the first admin before opening the port. There is no password-reset email: admins reset passwords in Settings or with `scripts/create_user.py --reset`. |
| **One client per database** | Competitors, features, users and data live in one SQLite file. Serving several clients means one deployment (or `DATABASE_URL`) per client. |
| **G2 and Capterra block automated access** | Both serve an anti-bot challenge (DataDome / Cloudflare) even to headless Chromium. The scrapers detect it and skip the source; ingestion continues with the others. For G2 data at scale, use G2's own data products rather than scraping. |
| **Fixtures only when every source fails** | `run_ingestion.py` stores synthetic reviews for a competitor only if no live source returned anything; they are flagged and the UI banner says so. |
| **Pipedrive has no job board configured** | No public ATS feed was found for Pipedrive's careers site; add `careers` in `config.py` if one appears. |
| **Pricing labels are heuristic** | Plan names are inferred from the text around each price. Labels stay stable between checks (which is what change detection needs) but can be imperfect on unusual layouts. |
| **weasyprint on Windows** | Without GTK the server cannot render PDFs; the Download PDF button falls back to the browser's print dialog. |
| **CRM sync tested against mocks only** | HubSpot and Salesforce calls are covered by unit tests with a fake HTTP session; run one push against a sandbox portal / org before relying on it. |
