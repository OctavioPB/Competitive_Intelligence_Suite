"""Send each Claude prompt once with a real key and report whether the answer is usable.

Tests never call the API, so this is the manual check for ADR 0005. Nothing is
saved. Run it after changing a prompt, a schema or the model:

    python scripts/check_claude.py
    ANTHROPIC_MODEL=claude-opus-5-6 python scripts/check_claude.py

Uses the active database (DEMO_MODE=true for the demo data).
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules import battlecard_generator as bg  # noqa: E402
from modules import churn_reason_intelligence as churn  # noqa: E402
from modules import digest_generator as digest  # noqa: E402
from modules import outreach_composer as outreach  # noqa: E402
from modules.pain_point_radar import get_pain_points  # noqa: E402
from modules.quotes import candidate_reviews, verify_quote  # noqa: E402
from modules.settings_store import competitor_names  # noqa: E402
from utils import llm  # noqa: E402
from utils.untrusted import outside  # noqa: E402


def _battlecard(name: str) -> str:
    pains = get_pain_points(name, top_n=3)
    reviews = {t: candidate_reviews(name, t) for t in pains.get("topic_label", [])}
    sent = [r for rows in reviews.values() for r in rows]
    draft = bg._call_claude(bg._SYSTEM_PROMPT, bg._build_user_prompt(name, pains, [], reviews))
    quotes = [o for o in draft["objections"] if o["proof_quote"]]
    good = sum(verify_quote(o["proof_quote"], o["review_id"], name, sent) is not None for o in quotes)
    return f"{len(draft['objections'])} objections, {good} of {len(quotes)} quotes verified"


def _churn(name: str) -> str:
    topics = [{"topic_label": t} for t in get_pain_points(name, top_n=5).get("topic_label", [])]
    reviews = {t["topic_label"]: candidate_reviews(name, t["topic_label"], 2) for t in topics}
    draft = churn._call_claude(churn._SYSTEM_PROMPT, churn._build_user_prompt(name, topics, reviews))
    sent = [r for rows in reviews.values() for r in rows]
    good = sum(verify_quote(q["quote"], q["review_id"], name, sent) is not None for q in draft["quotes"])
    return f"{len(draft['topics'])} of {len(topics)} topics placed, {good} of {len(draft['quotes'])} quotes verified"


def _digest(name: str) -> str:
    facts = {**digest._sentiment(name), "top_pain": digest._top_pain(name)}
    prompt = digest._USER_PROMPT_TEMPLATE.format(
        competitor_lines=digest._fact_lines(name, facts), alert_summary="none", lead_summary="none")
    return digest._call_claude(digest._SYSTEM_PROMPT, prompt)["overall_theme"]


def _outreach(name: str) -> str:
    prompt = outreach._USER_PROMPT_TEMPLATE.format(
        username=outside("Test prospect", "username"), competitor=name,
        complaint=outside("Renewal went up again and support takes days to answer.", "post"),
        pain_lines=outreach._get_pain_context(name), pitch="(none)")
    draft = outreach._call_claude(outreach._SYSTEM_PROMPT, prompt)
    return f"subject '{draft['email']['subject']}', LinkedIn message {len(draft['linkedin_dm'])} characters"


def _ask(name: str) -> str:
    from modules.ask import ask

    result = ask("How many reviews are complaints, and what is the main one?", name)
    if not result["queries"]:
        raise RuntimeError("Claude answered a counting question without querying the database")
    return f"{result['reviews_read']} reviews read, {len(result['queries'])} queries, {len(result['cited'])} citations"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    args = parser.parse_args()

    checks = {"Battlecard": _battlecard, "Churn": _churn, "Digest": _digest, "Outreach": _outreach, "Ask": _ask}
    name = competitor_names()[0]
    demo = os.getenv("DEMO_MODE", "false").lower() == "true"
    print(f"Model {llm.MODEL} · {name} · {'demo' if demo else 'live'} database")
    if not args.yes and input(f"This makes {len(checks)} or more paid API calls. Continue? [y/N] ").strip().lower() != "y":
        return 1

    failed = 0
    for label, check in checks.items():
        try:
            print(f"  ok    {label}: {check(name)}")
        except Exception as exc:  # noqa: BLE001 — report every check
            failed += 1
            print(f"  FAIL  {label}: {type(exc).__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
