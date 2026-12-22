# RivalSense: an academic review

| Language | PDF | Source |
|---|---|---|
| English | [Thesis.pdf](Thesis.pdf) | [Thesis.html](Thesis.html) |
| Español | [Thesis-esp.pdf](Thesis-esp.pdf) | [Thesis-esp.html](Thesis-esp.html) |

The review describes the repository on 22 December 2026 (branch `feature/adr-stage-1`).
All screenshots show sample data.

## Repeat the measurements

```bash
python docs/thesis/measurements.py [path/to/demo.db]
```

It takes about 80 seconds, opens the database read-only and calls no outside service.
The simulated results repeat exactly. Results on the sample database change a little
each time the database is seeded.

## Rebuild a PDF

Edit the HTML, open it in Edge or Chrome and print to PDF: Letter size, no margins,
background graphics on. Fonts load from the internet. To find content that does not fit
its page, open the file with `?check` at the end of the address: it prints `OVERFLOW[]`
when everything fits.
