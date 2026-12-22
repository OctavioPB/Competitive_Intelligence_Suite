# Modules and views

> Technical reference for [RivalSense · Competitive Intelligence Suite](../README.md).

## Modules

| # | Module | What it does |
|---|--------|-------------|
| M01 | **Pain Point Radar** | Clusters competitor reviews by topic (BERTopic), ranks complaints by severity, and shows a trend only when it is more than chance |
| M02 | **Sentiment Timeline** | 18-month customer-review sentiment per competitor, with NewsAPI events marked but not averaged in |
| M03 | **Feature Wish Miner** | Extracts feature requests from reviews, clusters semantically, flags gaps your product already covers |
| M04 | **Battlecard Generator** | Claude-powered objection handler + pitch per competitor, with quotes and figures checked against stored reviews; exported as PDF/Markdown |
| M05 | **Trigger Alerts** | Detects sentiment drops, negative news, review spikes, pricing-page changes and hiring waves; drafts outreach with one click |
| M06 | **Hot Prospect Finder** | Ranks accounts that use a competitor. Import open opportunities as CSV (soonest renewal first); Reddit posts are an optional source that needs an agreement |
| M07 | **Churn Intelligence** | Sorts what unhappy reviewers complain about into 5 categories, with counted shares, trends and verified quotes |
| M08 | **Intelligence Digest** | Claude-synthesised weekly executive brief across all competitors — one page, three action bullets each |
| M09 | **Outreach Composer** | Generates personalised email, LinkedIn DM, and cold call bullets from a prospect's complaint |
| M10 | **Market Signals** | Watches competitor pricing pages for price changes, product pages for releases that may make a battlecard wrong, and job boards for support or integration hiring waves |

Daily-workflow views on top of the modules:

| View | What it does |
|------|-------------|
| **What Changed** | This period vs the one before for one competitor: review volume, sentiment and rating, new / rising / fading complaint topics, battlecard version diff, digest diff, new alerts, pricing changes and new roles — summarised as a few highlights |
| **Compare** | Every competitor side by side: monthly sentiment overlay, 30-day sentiment and rating, top pain points, cached complaint categories, active alerts, last price change, support hiring share |
| **Alert history** | Alerts are stored with a status (new / seen / dismissed); an ongoing signal stays one alert and reaches Slack once |
| **Prospect pipeline** | Every lead found is kept with a stage (new → contacted → replied → opportunity, or not a fit) and a note |
| **Ask RivalSense** | Questions over the stored reviews. Claude reads all of them when they fit, or the best matches when they do not, and cites them as [n]. Counts come from the database, and the page shows which were used. Without an API key it returns the matching reviews |
| **Win / Loss** | Reps log why each deal was won or lost; each reason area is set against the share of that competitor's review complaints (contested / their strength / proven angle / untapped). Conclusions need at least 10 deals, win rates show their likely range, and a buyer's own reason can be added next to the rep's |
| **Settings** | Competitors (and all their sources) and your own features, edited in the UI and stored per database; admins also manage user accounts |
| **AI assistants (MCP)** | Claude and other assistants can read battlecards, pain points, reviews, changes and alerts through a small read-only server on the user's computer, with a personal access token. Setup in [SETUP.md](SETUP.md#connect-an-ai-assistant-mcp) |
