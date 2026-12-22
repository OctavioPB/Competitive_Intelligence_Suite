"""Extract every opinion from new or changed reviews into review_opinions (ADR 0007).

Paid: one Claude call per review. No page uses the result yet; see the ADR.

    python scripts/extract_opinions.py --competitor HubSpot --limit 50
    python scripts/extract_opinions.py --model claude-haiku-5-5
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules import opinions  # noqa: E402
from modules.settings_store import competitor_names  # noqa: E402
from utils import llm  # noqa: E402
from utils.llm_cost import confirm, estimate  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--competitor", choices=competitor_names())
    parser.add_argument("--limit", type=int, help="read at most this many reviews")
    parser.add_argument("--model", default=llm.MODEL)
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    args = parser.parse_args()

    reviews = opinions.pending(args.model, args.competitor)[:args.limit]
    if not reviews:
        print("Every review was already read with this model and prompt.")
        return 0
    chars = sum(len(opinions.prompt_for(r["competitor_name"], r["review_text"])) for r in reviews)
    if not confirm(estimate(args.model, chars, len(reviews), 1000), args.yes):
        return 1
    try:
        result = opinions.process(reviews, args.model, lambda d, n: print(f"\r{d}/{n}", end="", flush=True))
    except llm.LLMConfigError as exc:
        print(exc)
        return 1
    print(f"\n{result['reviews']} reviews read, {result['opinions']} opinions stored, "
          f"{result['rejected']} dropped (quote not in the review), "
          f"{result['failed']} reviews failed")
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
