"""Label real reviews in a spreadsheet, then store the labels without the text (ADR 0006).

    python scripts/label_reviews.py sheet --count 250        # writes evaluation/sheets/reviews.csv
    python scripts/label_reviews.py import a1 filled-in.csv  # writes evaluation/labels/a1.json

For the second annotator use --count 50: it is the start of the same list.
Read evaluation/GUIDELINES.md first. Sheets hold review text and are git-ignored.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluation import labels  # noqa: E402

SHEETS_DIR = Path(labels.__file__).parent / "sheets"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sheet = commands.add_parser("sheet")
    sheet.add_argument("--count", type=int, default=250)
    sheet.add_argument("--out", type=Path, default=SHEETS_DIR / "reviews.csv")
    sheet.add_argument("--allow-sample", action="store_true", help="include sample data, to practise")
    read = commands.add_parser("import")
    read.add_argument("annotator", help="a short code such as a1, not a name")
    read.add_argument("file", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "sheet":
            if args.out.exists():
                print(f"{args.out} already exists and may hold labels. Choose another --out.")
                return 1
            picked = labels.sample(args.count, allow_sample_data=args.allow_sample)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            labels.write_sheet(args.out, picked)
            print(f"{len(picked)} reviews written to {args.out}")
        else:
            found = labels.read_sheet(args.file)
            path = labels.save(args.annotator, found)
            print(f"{len(found)} labelled reviews, {sum(len(e['opinions']) for e in found)} opinions saved to {path}")
    except (labels.LabelError, OSError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
