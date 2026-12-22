# Research: strengthening RivalSense

*21 December 2026. Based on the code at `d2440bd`, a read-only analysis of `rivalsense_demo.db`, and a review of recent papers, competitor products and data-source policies.*

The decisions that follow from this research are in [docs/adr](adr/README.md).

## Summary

RivalSense's promise is evidence a sales rep can repeat to a buyer. The most valuable research is therefore about making that evidence trustworthy; new features come second.

1. **Fix invented quotes first.** Battlecards ask Claude for a customer quote about each pain point without giving it the reviews behind it, so live-generated quotes are made up ([1.1](#11-battlecard-quotes-are-invented)).
2. **Plan for losing Reddit.** Public API access reportedly closes in March 2027. Hot Prospect Finder depends on it entirely ([1.2](#12-reddit-access-is-ending)).
3. **Stop showing noise as signal.** On the demo data, 14 of 23 topics show a rising or declining arrow. One survives a significance test ([1.3](#13-most-trend-arrows-are-noise)).
4. **Change the unit of analysis** from "a review with one topic and one score" to "an opinion about one aspect, with its quote". This one change improves seven existing modules ([2.1](#21-aspect-level-opinion-extraction)).
5. **Then add features** that build on it: an MCP server, a who-beats-whom map, a product-change watcher and measured battlecard impact ([section 3](#3-new-features)).

### Priorities

Value and effort are my estimates. Effort is relative: S = one module, M = several modules or a new table, L = a new subsystem.

| # | Proposal | Type | Value | Effort | Depends on |
|---|---|---|---|---|---|
| 1.1 | Verified quotes in battlecards and churn | Fix | Very high | S | – |
| 1.2 | Reddit exit plan | Risk | Very high | M | – |
| 1.3 | Significance-gated trends and alerts | Fix | High | S | – |
| 1.4 | Smaller correctness fixes | Fix | High | S | – |
| 2.1 | Aspect-level opinion extraction | Core | Very high | L | 2.2 to validate |
| 2.2 | Labelled evaluation set, with error-corrected estimates | Core | High | M | – |
| 2.3 | Better change detection | Core | Medium | M | 1.3 |
| 2.4 | Ask: hybrid search, whole-corpus and counting modes | Core | High | M | – |
| 2.5 | Source-mix and selection-bias controls | Core | Medium | S | – |
| 3.1 | MCP server | Feature | High | M | 1.1 |
| 3.2 | Head-to-head and switching map | Feature | High | M | 2.1 |
| 3.3 | Product-change watcher | Feature | High | M | – |
| 3.4 | Win/loss that measures impact | Feature | High | M | deal volume |
| 3.5 | Impact of competitor events | Feature | Medium | M | 2.3 |
| 3.6 | AI-assistant visibility tracker | Feature | Medium | M | – |
| 3.7 | Learned lead scoring | Feature | Medium | S | 1.2, outcomes |

### How to read the evidence

- **Code** and **measured** claims were checked in this repository. The demo database is entirely synthetic, so its numbers show how the *methods* behave, not what the market looks like.
- Sources marked † were seen only through search summaries or secondary coverage. Check the original before relying on them.
- Some 2026 papers cited here are preprints without peer review.

---

## 1. Fix first

### 1.1 Battlecard quotes are invented

**What the code does.** `battlecard_generator.py` builds its pain points from topic names, counts and severity only. The only customer wording in the prompt is short feature-wish fragments, listed separately. The system prompt then asks for a `proof_quote` that "must feel authentic, as if written by an actual frustrated customer". The UI and the PDF export both show the result in quotation marks.

Churn Intelligence is better but still unsafe: it sends 120-character review fragments, asks for "verbatim-style" quotes and never checks them.

**Why it matters.** A rep who repeats an invented quote to a buyer loses the deal's trust, and the product's. There may also be legal exposure. The US rule on fake reviews and testimonials ([16 CFR 465.2](https://www.law.cornell.edu/cfr/text/16/465.2)) covers testimonials attributed to people who do not exist. How it applies to a sales document about a *competitor* is a question for counsel, but the FTC sent its first [warning letters under the rule in December 2025](https://www.arnoldporter.com/en/perspectives/blogs/consumer-products-and-retail-navigator/2026/01/ftc-warning-letters-over-consumer-review-rule)†.

**Proposal.**

1. Send the most relevant reviews for each pain point, each with its `review_id`.
2. Have Claude return `{review_id, quote}`, not free text.
3. In code, check that the quote is a substring of that review after normalising whitespace and quote marks. Drop it if not. A missing quote is better than a false one.
4. Link each quote to its source, date and rating, and carry `is_synthetic` through to the card and the PDF.
5. Label or regenerate cards already stored.

Exact matching needs no second model call. For paraphrased claims, where matching cannot work, research comparing the two approaches recommends [drafting first and then attaching and checking citations](https://arxiv.org/abs/2509.21557) for high-stakes use.

**Done when:** a test proves that a quote absent from the reviews never reaches a card.

### 1.2 Reddit access is ending

**What is reported.** According to [PPC Land's coverage of Reddit's 30 September 2026 posts](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/):

| Date | Change |
|---|---|
| 31 Oct 2026 | No new public API access requests |
| 13 Nov 2026 | RSS feeds end |
| 12 Jan 2027 | Access starts closing for unregistered apps |
| March 2027 | Public access closes for all remaining apps |

Partners with written agreements are exempt. Reddit's replacement platform, Devvit, does not support Python. Separately, Reddit's policy is quoted as requiring [explicit written approval for commercial use](https://prowlo.com/blog/reddit-data-api)†, which sales prospecting very likely is. Reddit's own pages blocked automated reading, so **confirm all of this in r/redditdev and the Responsible Builder Policy**.

**What breaks.** Hot Prospect Finder (M06) has no other source. The outreach prefill, CRM push and digest "top lead" are fed by it. Review ingestion loses one source of several.

**Proposal.**

- **Now:** check whether the app is registered, and whether its use is approved as commercial.
- **Decide:** negotiate an agreement, or retire Reddit prospecting.
- **Replace the lead source with first-party signals.** Open CRM opportunities that name a competitor, renewal dates, call notes and inbound forms identify a real company. Reddit usernames never did.
- **Keep public sources as market evidence.** Hacker News has a [public search API](https://hn.algolia.com/api); I found no clear terms for commercial reuse, so check before building.
- **Review retention.** Reddit is quoted as recommending that stored user content be [deleted within 48 hours](https://prowlo.com/blog/reddit-data-api)†, while `prospect_leads` keeps it indefinitely.

Do not switch to third-party Reddit scrapers. That would conflict with the project's rule against working around blocked sources.

### 1.3 Most trend arrows are noise

**What the code does.** `pain_point_radar.py` marks a topic "rising" or "declining" when mentions change by more than 10%, however few there are. The review-spike alert fires at twice the expected volume, with no minimum count.

**Measured.** I simulated topics whose true rate never changes:

| Average mentions per 30 days | Wrongly shown as rising or declining |
|---|---|
| 5 | 87% |
| 10 | 82% |
| 20 | 75% |
| 50 | 61% |
| 100 | 48% |

| Average reviews per 30 days | Spike alert fires with no real change |
|---|---|
| 3 | 25% |
| 12 | 11% |
| 30 | 3% |
| 60 | 0.4% |

On the demo data:

- 14 of 23 topics show an arrow.
- 2 pass an exact test on raw counts (p < 0.05).
- 1 passes once overall review volume is accounted for: Salesforce's "Terrible / Outage / Awful", the crisis the demo seeds on purpose. HubSpot's "Custom / Enterprise / Attribution" went from 4 to 16 mentions, but its total reviews rose from 8 to 21, so its share barely moved (p = 0.62).

**Proposal.**

- **Trends:** compare a topic's *share* of reviews. Given `x` mentions now, `y` before, and total reviews `N1` and `N2`, test `x` against Binomial(`x + y`, `N1 / (N1 + N2)`). SciPy is already installed.
- **Many topics at once:** apply a Benjamini–Hochberg correction per competitor.
- **Spikes:** use a predictive test that knows the baseline is uncertain. With `b` reviews in the 30-day baseline, compare the 7-day count with a negative binomial (`r = b + 0.5`, `p = 30/37`). In simulation at a 1% threshold, false alarms stayed below 1% at every volume tested.
- **Ranking:** shrink small topics towards the competitor's average, so that 5 angry reviews do not outrank 80 moderately negative ones. This is [empirical Bayes ranking](https://ideas.repec.org/a/sae/jedbes/v14y1989i1p29-46.html)†. The wider warning about over-reading rankings is [Goldstein and Spiegelhalter (1996)](https://ideas.repec.org/a/bla/jorssa/v159y1996i3p385-409.html)†.
- **Interface:** add a fourth state, "not enough data".

**The trade-off.** Small samples hide real changes too. With a true *doubling* of mentions, the exact test detects 37% of cases at 10 mentions a month, 70% at 20 and 98% at 50. The honest answer for small topics is a longer window, not a looser threshold.

### 1.4 Smaller correctness fixes

| Where | Problem | Fix |
|---|---|---|
| `churn_reason_intelligence.py` | "Worsening" means average sentiment below −0.35. That is a level, not a trend. | Compare two periods in SQL |
| `churn_reason_intelligence.py` | Claude computes `mention_pct` | Claude assigns the category; code counts |
| `pain_point_radar.py` | Praise counts as pain. "Excellent / Outstanding / Highly" (average rating 4.6) can appear, and Win/Loss uses up to 20 topics as "complaints" | Require negative opinions, not just low rank |
| `sentiment.py` | `compute_sentiment_delta` gives the first review its full score as its delta. The docstring promises 0. | Leave empty windows at 0 |
| `trigger_alerts.py` | The −0.5 sentiment-drop threshold ignores sample size | Test the mean, with a minimum count |
| `trigger_alerts.py` | News keywords match inside words: "hack" matches "hackathon" | Word boundaries now, classification later |
| `sentiment_timeline.py` | News articles are averaged into *customer* sentiment. The digest already excludes them. | Exclude `newsapi` |
| `utils/llm.py` | Returns `content[0].text`. Current Claude models think by default, so the first block may not be text. | Select the text block; raise the small `max_tokens` limits (300 to 600), which thinking also uses |
| `utils/llm.py` | Prompted JSON plus a repair call | Use the API's [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), keeping a failure path |

The first `utils/llm.py` item blocks any upgrade from the current default, `claude-sonnet-4-6`.

---

## 2. Strengthen the core

### 2.1 Aspect-level opinion extraction

**The limitation.** Each review gets one topic and one sentiment score. "Great pipeline view, but support takes a week" becomes one near-neutral point in one cluster. The knock-on effects:

- Topic clusters are trained per competitor, so Salesforce's topics cannot be compared directly with HubSpot's.
- Retraining can reshuffle clusters, which breaks "new topic" and trend comparisons over time.
- Feature wishes rely on regular expressions such as `need…` and `missing…`.
- Win/Loss maps topic *names* to categories by keyword.

On the demo data, the sentiment score correlates only weakly with the star rating (Spearman 0.25, 405 rated reviews), and 55% of 2-star reviews score as positive. The data is synthetic, so confirm this on real reviews.

**The research.** Aspect-based sentiment analysis extracts each opinion separately.

- A study of [13 datasets, 8 subtasks and 6 LLMs](https://arxiv.org/abs/2412.02279) found that fine-tuned LLMs set a new state of the art. With examples in the prompt only, they match fine-tuned small models on some subtasks.
- [Plain prompts often beat elaborate ones](https://arxiv.org/html/2412.12564v1)† in zero-shot use.
- LLM topic discovery is easier to read than classic topic models, but on specialised data it tends to produce [overly general topics unless a person supervises it](https://arxiv.org/abs/2502.14748). That favours a reviewed, fixed taxonomy over fully automatic topics.

**Proposal.** One extraction pass per review, stored in a new table:

```sql
CREATE TABLE IF NOT EXISTS review_opinions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id     INTEGER NOT NULL REFERENCES reviews(id),
    aspect        TEXT    NOT NULL,   -- shared taxonomy: pricing, support, reliability, ...
    sub_aspect    TEXT,               -- e.g. "per-seat pricing"
    polarity      INTEGER NOT NULL,   -- -1 | 0 | 1
    kind          TEXT    NOT NULL,   -- complaint | praise | wish | switch | comparison
    other_product TEXT,               -- for switch / comparison
    direction     TEXT,               -- from | to | better | worse
    quote         TEXT    NOT NULL,   -- verified substring of the review
    model         TEXT    NOT NULL,
    prompt_version TEXT   NOT NULL,
    is_synthetic  INTEGER NOT NULL DEFAULT 0
);
```

- Start the taxonomy from the existing Win/Loss categories, so deals and reviews finally share one vocabulary.
- **Keep BERTopic as a discovery tool.** Run it on opinions that fit no category, and let an admin promote new aspects.
- Keep the current pipeline as the offline and no-key fallback.

**What it improves:** Pain Points, Feature Wishes, Churn, Battlecards, Compare, Win/Loss and What Changed.

**Cost.** For 10,000 reviews at an assumed 700 input and 300 output tokens each, Claude Haiku 5.5 ($0.10 / $0.50 per million tokens) costs about **$2.20**, or about **$1.10** through the Batch API. Only new reviews need processing after that. This changes README decision 6 ("Claude used only for generation"), so record it as a deliberate decision.

**Go/no-go:** adopt it if it clearly beats the current pipeline on the labelled set in 2.2. Test a small and a larger model; do not assume the cheap one is enough.

### 2.2 Labelled evaluation set, with error-corrected estimates

**The gap.** The 163 tests check that the code runs correctly. Nothing measures whether sentiment, topics or answers are *right*. Every other proposal here needs that yardstick.

**Proposal.**

1. Label 200 to 300 real reviews: aspects, polarity, wishes and switching intent. Sample across competitors, sources and ratings. Have two people label a subset to see how far humans agree.
2. Write 40 to 50 questions for Ask, with the reviews that answer them. Include some that cannot be answered.
3. Report accuracy per aspect, and run it whenever a model or prompt changes. Keep it outside `pytest`, which must never call the API.

**The advance worth using.** *Prediction-powered inference* combines a few human labels with many model labels, and gives valid confidence intervals even when the model is biased.

- [PPI++](https://arxiv.org/abs/2311.01453) is designed never to do worse than using the human labels alone.
- [Confidence-driven inference](https://arxiv.org/abs/2408.15204) sends a person the items the model is least sure about. It cut human labelling by more than 25% in three text tasks.

For RivalSense, "38% of complaints are about pricing" becomes "38%, between 33% and 43%, corrected for model error". I did not find a competitor making that claim, though I did not search for it specifically. The guarantees are for large samples, so treat intervals from very small label sets with caution.

### 2.3 Better change detection

**The problem.** Checking a fixed threshold every day, across several competitors and signals, guarantees false alarms eventually. The 7-day deduplication hides repeats without reducing them.

**The research.**

- [E-detectors](https://arxiv.org/abs/2203.03532)† detect changes in a stream without assuming a distribution, and bound how often false alarms occur.
- For many streams, [Dandapanthula and Ramdas](https://arxiv.org/abs/2501.04130) prove that the usual false-discovery guarantees cannot hold under continuous monitoring. They propose controlling errors relative to monitoring time.

**Proposal, in order of complexity:**

1. The tests from 1.3. These may be enough.
2. A CUSUM on weekly complaint share and mean sentiment. It catches slow declines that a 7-day window misses.
3. E-detectors, if alert volume grows with more competitors.

Express the setting as something a user understands: "about one false alert per competitor per quarter". Alert dismissals in `alert_history` are free feedback for tuning it.

### 2.4 Ask RivalSense

**Current limits.** Ask retrieves 8 reviews by meaning alone. It can miss exact terms such as "SSO" or "API v3". It cannot answer counting questions ("how many mention pricing since June?"), because 8 reviews are not the corpus.

**Proposal.**

1. **Send everything when it fits.** Anthropic suggests [skipping retrieval below about 200,000 tokens](https://www.anthropic.com/engineering/contextual-retrieval) and caching the prompt. The demo corpus is roughly 20,000 tokens, ten times smaller.
2. **Hybrid search beyond that.** Combine SQLite's built-in FTS5 keyword search with the existing vectors, using [reciprocal rank fusion](https://simonwillison.net/2024/Oct/4/hybrid-full-text-search-and-vector-search-with-sqlite/)†. In Anthropic's tests, combining contextual embeddings with keyword search cut failed retrievals from 5.7% to 2.9%, and reranking took it to 1.9%. Those corpora were long documents split into chunks. Reviews are short and self-contained, so expect less benefit from the "contextual" part.
3. **Route counting questions to SQL.** Give Claude a few fixed, parameterised queries (count, share, trend, compare) instead of free SQL.
4. **Refuse weak matches.** Today any similarity above zero counts as a source.
5. **Check claims.** The API's [citations feature](https://platform.claude.com/docs/en/build-with-claude/citations) returns the exact passage cited, which is stronger than parsing `[n]`. It cannot be combined with structured outputs in one request.

**Embeddings.** `all-MiniLM-L6-v2` is old. [EmbeddingGemma](https://arxiv.org/pdf/2509.20354)† and [Qwen3-Embedding-0.6B](https://arxiv.org/pdf/2506.05176)† are stronger small models, but one developer measured Qwen3 at [about a second per query on CPU](https://lilting.ch/en/articles/qwen3-embedding-qdrant-cpu-benchmark)†. Decide with the question set from 2.2. A vector extension is unnecessary at this scale.

### 2.5 Source-mix and selection-bias controls

**The research.** People with extreme opinions review more. A study of [over 280 million reviews on 25 platforms](https://marketing.unibocconi.eu/publications/polarity-online-reviews-prevalence-drivers-and-implications)† found most platforms strongly polarised, to differing degrees. Average ratings are therefore [biased estimates of quality](https://aisel.aisnet.org/misq/vol41/iss2/8)†.

**Why it matters here.** If one source is blocked for a week, the mix changes and "sentiment" moves with no change in customers. G2 and Capterra are blocked by design, so this will happen.

**Proposal.**

- Weight sources to a fixed mix when comparing periods, and show the mix next to the number.
- Compare a competitor with *itself over time* on the same source first, and with others second.
- Write "of reviewers who complained", never "of customers". The roadmap's "41% of Salesforce churners" cannot be supported by review data.

---

## 3. New features

### 3.1 MCP server

**What.** Expose RivalSense to AI assistants, so a rep can ask from the tool they already use.

**Why now.** Both leading vendors have done it: [Crayon](https://www.crayon.co/blog/crayon-launches-first-competitive-intelligence-mcp-server)† and [Klue](https://klue.com/blog/introducing-klue-mcp-server), whose December 2025 launch also lets AI workflows write content back.

**First version.** Read-only tools over existing modules: `get_battlecard`, `get_pain_points`, `search_reviews`, `what_changed` and `list_alerts`. Return evidence links and the `is_synthetic` flag with everything.

**Security.** Reviews are written by strangers and can carry hidden instructions. Of the prompts that receive review text, only Ask tells the model to ignore them. The research consensus is structural: once a model has read untrusted text, [it should not be able to trigger consequential actions](https://arxiv.org/html/2506.08837v3)†. So:

- Keep this server read-only.
- Require human approval for every send or CRM write.
- Add the "ignore instructions" rule to the other prompts as a minor extra layer.
- Use per-user tokens. The current session cookie does not suit this.

### 3.2 Head-to-head and switching map

**What.** Reviews often say "we moved from X to Y because…" or "better reporting than Z". Collected, these show who wins customers from whom, and why. Pain points only show who is disliked.

**How.** The `switch` and `comparison` opinions from 2.1 provide the data. [Comparative opinion extraction](https://aclanthology.org/2021.emnlp-main.322)† is an established task. For each aspect, a Bradley–Terry model turns pairwise "A beat B" counts into a ranking with uncertainty.

**Output.** A flow diagram of switching, plus a table per aspect: "On support, HubSpot is preferred to Salesforce in 14 of 18 comparisons."

**Risk.** Explicit comparisons are rare in everyday reviews, and inferring implicit ones [still gives modest results](https://arxiv.org/abs/2601.13575). **Count them in real data before building.** Below roughly 30 per pair of competitors, show the quotes and skip the model.

### 3.3 Product-change watcher

**What.** Track competitors' changelogs, release notes, status pages and key product pages. `planning/BUSINESS.md` lists this as something the system does not do.

**How.** Reuse the pricing-snapshot pattern: fetch, normalise, hash, store only changes. Claude then classifies each change (feature, removal, limit, positioning) and links it to an aspect.

**Why it is valuable.** It joins up with data you already have:

- **Stale-battlecard warning.** "They shipped SSO on 3 March. Your card still lists it as a gap." This may be the most useful alert in the product, because it stops a rep from being wrong in front of a buyer.
- **Hiring to shipping.** Integration hiring followed by an integration release. Research finds that job-posting changes are [associated with later firm performance](https://pubsonline.informs.org/doi/10.1287/mnsc.2019.3450)†, more so for growth roles than replacements. The current hiring alert cannot tell those apart.
- **Incidents.** Status pages report outages before reviews do.

Respect each site's terms, and report blocked pages as the scrapers already do.

### 3.4 Win/loss that measures impact

**The problem with rep-entered reasons.** Clozd, which sells win/loss interviews, says reps are [wrong about the real reason 85% of the time](https://www.clozd.com/blog/win-loss-analysis-whats-the-best-source-of-win-loss-data). The page gives no sample or method and the vendor has an interest, so take the direction rather than the number. The four Win/Loss readings (contested, strength, proven, untapped) rest entirely on this field.

**Proposal.**

1. Record **who gave the reason** (rep or buyer), and weight buyer reasons higher.
2. Send a two-question form to the buyer after each closed deal.
3. Show win rates with uncertainty. With 3 wins in 5 deals, the plausible range is very wide, and a bare "60%" misleads.
4. Log whether the battlecard was opened for each deal, then estimate its effect with a hierarchical Bayesian model that shares information across competitors.

**Caution.** Reps may open cards more often for difficult deals, so a simple comparison can make good cards look bad. Randomising the *rollout*, by team or by competitor, gives a credible answer. `BUSINESS.md` names win rate as the main commercial effect and says it cannot currently be measured; this is how to measure it.

### 3.5 Impact of competitor events

**What.** Answer "did their price rise actually hurt them?" The timeline shows events above a curve and leaves the reader to assume the cause.

**How.**

- [Bayesian structural time series](https://projecteuclid.org/euclid.aoas/1430226092)† predicts what would have happened without the event, using other series as controls.
- [Synthetic difference-in-differences](https://www.aeaweb.org/doi/10.1257/aer.20190159)† does this for panels of units.

**Limits.** With three competitors there are few controls, and a rival's price rise may affect them too. Track 8 to 10 companies in the category as controls, use weekly complaint share by aspect, and say "consistent with" rather than "caused". Start with a before/after chart and an interval.

### 3.6 AI-assistant visibility tracker

**What.** Buyers now ask assistants "what is the best CRM for a small team?" Track how often you and your competitors are named, and for what.

**The research shows how to avoid a misleading metric:**

- The first-ranked item differs between two answers to the same prompt [32% of the time](https://arxiv.org/abs/2611.30819).
- In a [2,016-answer study](https://arxiv.org/abs/2612.20318), the brand explained 51% of the variation and its fit with the chosen questions 30%. With 20 questions, a mid-visibility brand must move about 18 points to show a real change.
- More questions help more than repeating the same ones. Changing model versions also reorders brands.

**Proposal.** Use 50 or more fixed buyer questions, monthly, with several assistants. Record the model version, show intervals, and restart the baseline when a model changes. Check each provider's terms.

**Assessment.** It is easy to demo, but it sits further from the core value of customer evidence. Build it after 3.1 to 3.4.

### 3.7 Learned lead scoring

Urgency is a hand-set sum: 0.4 for a phrase, 0.3 for sentiment, and so on. "Leaving" matches "leaving a review". The pipeline already records outcomes (contacted, replied, opportunity, dismissed), which are training labels.

- **Now:** replace phrase matching with intent classification: evaluating, complaining, already switched, or irrelevant.
- **From roughly 100 to 200 outcomes:** fit a regularised logistic regression and calibrate it, so that "0.7" means about 7 in 10.
- Do this for the new lead sources in 1.2, not for Reddit.

---

## 4. Considered and not recommended

| Idea | Why not |
|---|---|
| **Detecting fake reviews from their text** | People score [50.8%, about chance, and LLMs do no better](https://arxiv.org/abs/2506.13313). Use metadata instead: verified-buyer flags, bursts, duplicates. |
| **Simulated buyers** (LLM "respondents") | They [exaggerate differences between groups](https://www.pewresearch.org/data-labs/2026/09/30/how-well-synthetic-samples-replicate-public-opinion.md)†, and would add invented evidence to a product that needs less of it. |
| **Time-series foundation models** | [No clear winner over classical methods](https://arxiv.org/abs/2610.00589) in a controlled comparison, and 18 noisy monthly points are too few for any model. |
| **Autonomous outreach agents** | Untrusted input plus the power to send is the riskiest combination (3.1). Keep a person in the loop. |
| **Getting around G2 or Capterra blocks** | Against project rules. License the data if it is needed. |
| **Vector database or PostgreSQL for search** | Not needed at thousands of reviews. Move to PostgreSQL for concurrency, when that hurts. |

---

## 5. Suggested order

**Stage 1: make it trustworthy.** 1.1, 1.3 and 1.4, plus the Reddit decision in 1.2, which has an outside deadline. No new infrastructure.

**Stage 2: build the foundation.** The labelled set (2.2), then opinion extraction (2.1) measured against it. Source-mix controls (2.5) and Ask (2.4) can run in parallel.

**Stage 3: extend.** MCP server (3.1) and product-change watcher (3.3) first, because neither depends on data volume. Then the switching map (3.2) and win/loss impact (3.4), once real counts justify them.

**Stage 4: explore.** Event impact (3.5), AI visibility (3.6), advanced change detection (2.3) and learned lead scoring (3.7).

### Cheap checks before committing

| Question | Check | Changes the plan if |
|---|---|---|
| Is extraction better than today's pipeline? | Both on 200 labelled real reviews | The gain is small: keep the pipeline and fix 1.4 only |
| Are there enough comparisons for 3.2? | Search real reviews for rival names, read 100 | Under about 30 per pair: show quotes only |
| Can Reddit stay? | Check registration and ask about commercial terms | Approved and affordable: keep M06 as it is |
| Is hybrid search worth it? | 40 to 50 questions, current against hybrid | No measurable gain: keep it simple |
| Is there enough deal data for 3.4? | Count closed deals per competitor per quarter | Under about 20: report ranges, skip the model |

The cut-offs in this table are practical starting points, not published standards.

### Positioning

Klue and Crayon already offer AI-generated battlecards, alerts and AI integrations, so matching them feature by feature is a weak position. A stronger one follows from stages 1 and 2: **every claim links to a real review, every number shows its uncertainty, and the system says when it does not know.** The evidence drill-down, `is_synthetic` flags and blocked-source reporting already point that way.

---

## Appendix: how the measurements were made

- **Trend simulation:** 400,000 pairs of Poisson counts with equal rates, classified with the rule in `_classify_trend`. Power figures use 100,000 pairs and a two-sided exact binomial test at 5%.
- **Spike simulation:** Poisson counts for a 30-day baseline and a 7-day window at the same daily rate, with the current 2× rule and with the negative binomial test.
- **Demo trends:** 30-day windows anchored on each competitor's latest date, excluding the `misc` cluster. The volume-adjusted test was run on the two topics that passed the raw-count test. No multiple-comparison correction was applied.
- **Simulation limit:** real reviews arrive in bursts, which makes false alarms *more* likely than shown here.
- **Prices:** Anthropic list prices as of December 2026. Token counts per review are assumptions; measure them on a sample.
