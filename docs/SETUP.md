# Setup and configuration

> Technical reference for [RivalSense · Competitive Intelligence Suite](../README.md).

## Quick Start

### Demo mode (no API keys needed, ~10 seconds)

```powershell
git clone https://github.com/OctavioPB/Competitive_Intelligence_Suite.git
cd Competitive_Intelligence_Suite

python -m venv .venv
.venv\Scripts\activate

pip install -r requirements.txt
python -m spacy download en_core_web_sm

# Launch React + FastAPI stack (builds rivalsense_demo.db on first run)
.\demo.ps1
```

On first open the app asks you to **create the first admin account** (allowed only from the
machine running the API). For a single-user local setup you can skip sign-in with
`AUTH_DISABLED=true`.

### Live mode (requires API keys)

```powershell
cp .env.example .env
# Fill in ANTHROPIC_API_KEY, NEWSAPI_KEY, REDDIT_CLIENT_ID/SECRET, SLACK_WEBHOOK_URL

python ingestion/run_ingestion.py   # ~30–60 min first run
python pipeline/run_pipeline.py
python ingestion/run_signals.py     # pricing pages, product pages + job boards, ~2 min

# Optional: headless Chromium for JavaScript-rendered pages (HubSpot pricing, G2)
playwright install chromium

.\demo.ps1 -Demo:$false
```

## Environment Variables

Copy `.env.example` to `.env` and populate:

```bash
# LLM — required for M04, M07, M08, M09
ANTHROPIC_API_KEY=sk-ant-...

# Data sources
NEWSAPI_KEY=...
REDDIT_COMMERCIAL_AGREEMENT=false   # true only with written approval from Reddit; Reddit is off otherwise
REDDIT_RETENTION_DAYS=30            # post text and usernames of leads are deleted after this
REDDIT_CLIENT_ID=...
REDDIT_CLIENT_SECRET=...
REDDIT_USER_AGENT=rivalsense/1.0

# Alerts
SLACK_WEBHOOK_URL=https://hooks.slack.com/...

# Optional
SENDGRID_API_KEY=...     # weekly email digest
DIGEST_EMAIL=...         # recipient for scheduled digest
ANTHROPIC_MODEL=...      # override the Claude model for every module
ASK_RANKING=semantic     # or hybrid: Ask search when the reviews do not all fit (ADR 0008)
ENABLE_SCHEDULER=false   # run daily scrape / alerts / weekly digest inside the API process
BATTLECARD_USAGE_LOG=false   # true records who opens which battlecard; check employee-data rules first
CORS_ORIGINS=...         # extra browser origins allowed to call the API directly

# CRM sync (optional) — "Send to HubSpot / Salesforce" on the Prospects page
HUBSPOT_ACCESS_TOKEN=...       # private app; scopes crm.objects.contacts.read + write
SALESFORCE_INSTANCE_URL=...    # https://yourcompany.my.salesforce.com
SALESFORCE_ACCESS_TOKEN=...    # or SALESFORCE_CLIENT_ID + SALESFORCE_CLIENT_SECRET (client-credentials flow)
DATABASE_URL=rivalsense.db

# Toggle demo mode (uses rivalsense_demo.db, skips APScheduler)
DEMO_MODE=false

# Authentication (see Authentication below)
AUTH_DISABLED=false            # true = no sign-in; every request acts as a local admin
RIVALSENSE_SETUP_TOKEN=...     # lets the first admin be created from another machine
COOKIE_SECURE=false            # true when served over HTTPS
```

## Adding a Competitor

1. As an admin, open **Settings → Add competitor** (`name` and Reddit keywords required; G2 / Trustpilot slugs, pricing pages, product pages, job board, App Store id and Capterra URL optional — each one switches on a source). `config.py` only holds the defaults a new database starts with.
2. `python ingestion/run_ingestion.py --competitor "Name"` to collect data (`--use-fixtures` has sample data only for the three built-in competitors)
3. `python pipeline/run_pipeline.py --competitor "Name"` to process it
4. Regenerate battlecards if needed

## Authentication

Every `/api` route requires a signed-in user, except the four used to sign in (`/api/auth/status|login|logout|setup`).

- **Accounts.** Passwords are hashed with scrypt and a per-user salt. Sessions are random 32-byte tokens in an `HttpOnly`, `SameSite=Strict` cookie; only their SHA-256 is stored. Sessions last 14 days; changing a password signs that account out everywhere.
- **Roles.** `admin` edits Settings and manages users; `member` uses everything else and can read Settings.
- **First admin.** Created from the sign-in screen only by a direct request from the API's own machine, or anywhere with `RIVALSENSE_SETUP_TOKEN`; or with `python scripts/create_user.py you@company.com "Your Name" --role admin`.
- **Brute force.** Five failed logins for an email or a client address lock further attempts for 15 minutes.
- **Local single-user.** `AUTH_DISABLED=true` turns sign-in off (every request acts as a local admin).

## Connect an AI assistant (MCP)

Lets an assistant such as Claude Desktop or Claude Code read RivalSense. It cannot change anything.

1. In RivalSense, open **Settings → Access tokens** and create a token.
2. On your own computer, get [`mcp_server/rivalsense_mcp.py`](../mcp_server/rivalsense_mcp.py) and run `pip install "mcp>=2.4,<3"`.
3. Add the server to your assistant's MCP configuration:

```json
{
  "mcpServers": {
    "rivalsense": {
      "command": "python",
      "args": ["/path/to/rivalsense_mcp.py"],
      "env": { "RIVALSENSE_URL": "https://your-rivalsense-server", "RIVALSENSE_TOKEN": "rsp_..." }
    }
  }
}
```

For RivalSense on the same machine, use `http://127.0.0.1:8000`. With `AUTH_DISABLED=true` no token is needed.

Reviews and web pages are written by strangers, and RivalSense can only label them as such. Be careful about combining this server with tools that can send or delete things.
