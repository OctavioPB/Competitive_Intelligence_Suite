# Labelling guidelines

For the people who label reviews. The labels decide whether RivalSense's sentiment, topics and answers are right, so consistency matters more than speed.

## Steps

1. The person running the evaluation gives you a sheet (`python scripts/label_reviews.py sheet`). It opens in any spreadsheet program.
2. Fill in the last four columns. **One row is one opinion.** For a second opinion, copy the row below itself.
3. If a review has no opinion about the product, write `none` under *aspect* and leave the rest empty.
4. Save as CSV and hand it back. It is imported with `python scripts/label_reviews.py import a1 file.csv`, using a code for you, not your name.

Do not discuss reviews with the other annotator until both sheets are in.

## Columns

| Column | Write | Meaning |
|---|---|---|
| aspect | `pricing` | Price, contract, renewal, plan limits, value for money |
| | `features` | What the product can or cannot do |
| | `support` | Help from people: support, onboarding, account managers |
| | `ux` | How easy it is to learn and use |
| | `reliability` | Outages, bugs, speed, lost data |
| | `integrations` | Connecting to other tools, import, export, API |
| | `other` | None of these |
| polarity | `negative`, `neutral`, `positive` | How the reviewer feels about it |
| kind | `complaint` | Something is bad |
| | `praise` | Something is good |
| | `wish` | Something is missing and they want it |
| | `switch` | They are moving to or from another product |
| | `comparison` | Better or worse than another product |
| quote | text copied from the review | The shortest part that shows the opinion. Copy and paste it; do not retype |

## Difficult cases

- **Two opinions in one sentence** are two rows. "Great pipeline view, but support takes a week" is `features` positive and `support` negative.
- **The same opinion twice** in a review is one row.
- **A missing feature** is a `wish` with `negative` polarity if they complain about it, `neutral` if they only suggest it.
- **"Too expensive for what it does"** is `pricing`, not `features`.
- **"The dashboard is confusing"** is `ux`. "There is no dashboard" is `features`.
- **"The sync is slow"** is `integrations` if it is about another tool, otherwise `reliability`.
- **Judge what is written,** not the star rating.
- **Sarcasm** gets the meaning, not the words.

If two annotators often disagree on a case that is not here, add it before anyone judges a model.

## Questions for Ask

`evaluation/questions.json` holds 40 to 50 questions. `relevant` lists the hashes of the reviews that answer the question, from the first column of the sheet.

```json
[
  {"question": "What do people say about SSO?", "competitor": "HubSpot", "kind": "text", "split": "tune", "relevant": ["3f0a..."]},
  {"question": "How many HubSpot complaints mention support?", "competitor": null, "kind": "count", "split": "final",
   "count": {"competitor": "HubSpot", "complaints_only": true, "mentions": "support"}},
  {"question": "What do reviewers say about HubSpot's office dog?", "competitor": null, "kind": "unanswerable", "split": "tune"}
]
```

Write them the way a salesperson would ask. Put about 40% in `tune` and the rest in `final`.
