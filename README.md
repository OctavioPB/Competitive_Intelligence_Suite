# RivalSense · Competitive Intelligence Suite

> **Turn public reviews, news, prices and job posts about your competitors into next steps for your sales team.**

[![CI](https://github.com/OctavioPB/Competitive_Intelligence_Suite/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/OctavioPB/Competitive_Intelligence_Suite/actions/workflows/ci.yml)
![Status: Working prototype](https://img.shields.io/badge/status-Working%20prototype-C8982A?style=flat-square)
![Python 3.11](https://img.shields.io/badge/Python%203.11-003366?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-003366?style=flat-square)
![React 18](https://img.shields.io/badge/React%2018-003366?style=flat-square)
![TypeScript](https://img.shields.io/badge/TypeScript-003366?style=flat-square)
![BERTopic](https://img.shields.io/badge/BERTopic-003366?style=flat-square)
![Claude](https://img.shields.io/badge/Claude-003366?style=flat-square)
![License: Proprietary](https://img.shields.io/badge/license-Proprietary-555555?style=flat-square)

RivalSense collects what the public says about your competitors, finds the patterns, and delivers sales-ready output: weak points, battlecards, alerts and prospects who are thinking of switching.

## The problem

The best arguments against a competitor are already public, in its customers' reviews. Reading thousands of them, plus news, price changes and job boards, takes more time than any sales team has. Battlecards end up outdated and based on anecdotes.

## What it does

| Feature | What it gives you |
|---|---|
| **Pain Point Radar** | Competitors' most common complaints, ranked by severity and trend |
| **Sentiment Timeline** | 18 months of customer sentiment, with news events overlaid |
| **Battlecards** | AI-written objection handling and pitch per competitor, exportable to PDF |
| **Trigger alerts** | Sentiment drops, negative news, price changes and hiring waves, also in Slack |
| **Hot prospects** | Your open opportunities against each competitor, soonest renewal first and tracked through stages |
| **Ask RivalSense** | Questions answered from stored reviews, with each answer citing its sources |
| **Win / loss log** | Why deals are won or lost, compared with what reviews say |

Ten modules and several daily-work views are described in [Features](docs/FEATURES.md). Every number links back to the reviews behind it, and synthetic data is always labelled.

## How it works

```mermaid
flowchart LR
    A[Reviews · social<br/>news · prices · jobs] --> B[Topics, sentiment<br/>and entities]
    B --> C[Ten intelligence<br/>modules]
    C --> D[Web app]
    C --> E[Slack · email<br/>CRM · PDF]
```

Most of the analysis runs locally. Claude is used only where text has to be written or classified, such as battlecards and outreach.

## Quick start

You need Python 3.11 and Node.js. The demo needs no API keys (Windows PowerShell):

```powershell
git clone https://github.com/OctavioPB/Competitive_Intelligence_Suite.git
cd Competitive_Intelligence_Suite
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m spacy download en_core_web_sm
.\demo.ps1
```

For live data, see [Setup](docs/SETUP.md).

## Built with

Python · FastAPI · React · TypeScript · SQLite · BERTopic · sentence-transformers · spaCy · Claude

## Status and limits

- Working prototype with 312 automated tests. One database serves one client.
- G2 and Capterra block automated access. RivalSense detects this and skips them instead of working around it.
- CRM sync with HubSpot and Salesforce has been tested against simulated services only.

The complete list is in [Engineering decisions](docs/ENGINEERING_DECISIONS.md#known-limitations).

## Documentation

| Document | What you will find |
|---|---|
| [Features](docs/FEATURES.md) | The ten modules and the daily-work views |
| [Setup](docs/SETUP.md) | Demo and live modes, configuration, accounts, adding a competitor |
| [Architecture](docs/ARCHITECTURE.md) | Layers, structure and full tech stack |
| [Engineering decisions](docs/ENGINEERING_DECISIONS.md) | Why it is built this way, and its limitations |
| [Development](docs/DEVELOPMENT.md) | Tests and continuous integration |

## License

Proprietary. See [LICENSE](LICENSE).

---

<div align="center">

**OPB** · *From Pipeline to Decision*

[Octavio Pérez Bravo](https://github.com/OctavioPB) · Data & AI Strategy Architect

</div>
