# Testing and CI

> Technical reference for [RivalSense · Competitive Intelligence Suite](../README.md).

## Running Tests

```bash
pytest tests/ -v
# 312 tests, ~90 seconds
```

Tests use fixture-based mock data throughout. No real API calls are made, and every test runs against its own empty SQLite file (`tests/conftest.py`), so results never depend on your local database. Patch targets for lazy imports use the source module path (e.g. `outputs.slack_webhook.post_message`), not the calling module path.

### Checks that need a person

These cost money or reach real sites, so neither `pytest` nor CI runs them:

| Command | When |
|---|---|
| `python scripts/check_claude.py` | After changing a prompt, a schema or the model. Paid; asks first |
| `python scripts/run_eval.py …` | Before adopting a prompt, model or search method. Needs labelled reviews ([ADR 0006](adr/0006-quality-evaluation-set.md)); `opinions` and `ask` are paid and ask first |
| `python scripts/check_live_sources.py` | After adding a source or a product page |

### Continuous integration

`.github/workflows/ci.yml` runs on every pull request, on pushes to `master`, and on demand (*Actions → CI → Run workflow*):

| Job | What it checks |
|-----|----------------|
| **Lint** | `ruff check .` — syntax errors, undefined names, unused imports/variables (rules in `ruff.toml`; style is not enforced) |
| **Backend tests** | Full `pytest` suite on Python 3.11, with CPU-only torch, spaCy `en_core_web_sm` and a cached sentence-transformer model |
| **Frontend** | `npm ci && npm run build` — strict TypeScript check plus the production Vite build |

Run the same checks locally before pushing:

```bash
ruff check .
pytest
cd frontend && npm run build
```

### Other workflows and automation

| File | When | What it does |
|------|------|--------------|
| `workflows/live-sources.yml` | Mondays + on demand | Runs `scripts/check_live_sources.py` against the real sites (pricing pages, job boards, App Store; G2 informational). Fails — and GitHub emails the owner — when a source that should work returns nothing, i.e. a scraper broke because a site changed. |
| `workflows/codeql.yml` | PRs to `master`, pushes, weekly | GitHub CodeQL security analysis for Python and TypeScript (results under *Security → Code scanning*). |
| `workflows/claude-code-review.yml` | Every non-draft PR from this repo | Claude reviews the diff and posts inline comments plus a summary, following the rules in `CLAUDE.md`. |
| `workflows/claude.yml` | `@claude` in an issue, PR comment or review | Claude answers, reviews or implements the request (on a `claude/…` branch). Only owners, members and collaborators can trigger it. |
| `dependabot.yml` | Weekly (Actions monthly) | Grouped minor/patch update PRs for pip, npm and GitHub Actions. |

The two Claude workflows need an `ANTHROPIC_API_KEY` repository secret (*Settings → Secrets and variables → Actions*) and the Claude GitHub app installed on the repo — `/install-github-app` in Claude Code does both. Until the secret exists the PR review is skipped with a notice (no red check), and `@claude` mentions do nothing useful.
