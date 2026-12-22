# sec-8k-events

Read **SEC Form 8-K material events** from free EDGAR data: what happened (the SEC's own item codes), when it happened, how late it was filed, and a direct link to every exhibit.

- Python 3.9+, **standard library only** (no `pip install`), JSON output.
- Reads the EDGAR daily index, then for each 8-K the filing header and the filing index page. One record per filing.
- **Item codes come from the SEC's header**, not from the prose: the `ITEM INFORMATION` lines are mapped to `2.02` (earnings), `5.02` (officer or director change), `1.05` (cybersecurity incident), `4.02` (restatement), `3.01` (delisting notice), `1.03` (bankruptcy) and the rest. A title EDGAR does not print maps to no code, never to a guess.
- **Exhibits** with type, description and a direct sec.gov URL (`EX-99.1` press release, `EX-10.x` agreements, `EX-2.1` merger agreement). XBRL plumbing is dropped. `pressReleaseUrl` is the first EX-99 link.
- `eventDate` next to `filedDate`, with `lagDays`; EDGAR's acceptance time; tickers from the SEC's own `company_tickers.json`; SIC industry; state of incorporation.
- A `category` (earnings, leadership, deal, distress, cyber, capital, governance, disclosure, other) and a `severity` from 0 to 5, both set by the most serious item in the filing.
- Not investment advice. Category and severity are a fixed table over item codes (it is in `scanner.py`, about 10 lines), not a judgment of the filing's content.

## Quickstart

```bash
git clone https://github.com/MegaStretch23/sec-8k-events.git
cd sec-8k-events

# EDGAR requires a User-Agent with a contact: "Your Name you@example.com"
python -m sec_8k_events --user-agent "Your Name you@example.com" --end-date 2026-12-21 --out events.json
```

That reads one day (about 80 seconds for 217 filings). Options: `--lookback-days 5`, `--min-severity 4`, `--items 1.05,4.02,3.01`, `--tickers NVDA,AAPL`, `--no-amendments`, `--no-exhibits` (one request per filing instead of two), `--max-filings 25` (quick demo). Env `SEC_USER_AGENT` works instead of `--user-agent`. Tests: `python -m unittest discover -s tests` (offline, hand-written fixtures).

`--min-severity` and `--items` filter after the filing is read, because the item codes are only in the filing itself; `--tickers` filters before, so a watch list is fast.

Exit code 1 means EDGAR throttled you or every filing fetch failed; the tool never prints "0 events" when it could not read the data. A weekend or federal holiday has no daily index and gives 0 filings for that day.

Pacing is about 7.5 requests per second, under EDGAR's limit of 10, two requests per filing.

## Real sample output

Saved run of 2026-12-22 for filings dated 2026-12-21: **217 filings listed, 217 parsed, 0 failed**. All 217 carry at least one item code, 192 a ticker, 95 a press-release link. By category: 53 deal, 49 other, 45 leadership, 25 disclosure, 20 governance, 11 capital, 7 distress, 4 earnings, 3 exhibits only. Full file: [`examples/sample-run-2026-12-21.json`](examples/sample-run-2026-12-21.json).

The nine most severe events that day:

| event date | company | ticker | items | category | severity | lag (days) |
|---|---|---|---|---|---|---|
| 2026-12-16 | Ocean Power Technologies, Inc. | OPTT | 4.02, 8.01, 9.01 | distress | 5 | 5 |
| 2026-12-18 | CLECO POWER LLC | - | 1.01, 5.01, 5.02, 9.01 | deal | 4 | 3 |
| 2026-12-18 | CURIS INC | CRIS | 3.01, 8.01 | distress | 4 | 3 |
| 2026-12-21 | Cherry Hill Mortgage Investment Corp | CHMI | 2.01, 3.01, 5.01, 5.02, 5.03, 9.01 | distress | 4 | 0 |
| 2026-12-17 | ECOMINAS CORP. | ILXP | 5.01, 5.02, 9.01 | deal | 4 | 4 |
| 2026-12-15 | GoPro, Inc. | GPRO | 3.01, 9.01 | distress | 4 | 6 |
| 2026-12-21 | Granite Point Mortgage Trust Inc. | GPMT | 3.01 | distress | 4 | 0 |
| 2026-12-15 | Lulu's Fashion Lounge Holdings, Inc. | LVLU | 3.01 | distress | 4 | 6 |
| 2026-12-21 | Transcode Therapeutics, Inc. | RNAZ | 1.01, 2.04, 3.02, 9.01 | distress | 4 | 0 |

One record, shortened (4.02 is "non-reliance on previously issued financial statements", a restatement notice):

```json
{
  "form": "8-K",
  "company": "Ocean Power Technologies, Inc.",
  "tickers": ["OPTT"],
  "accession": "0001493152-26-057671",
  "filedDate": "2026-12-21",
  "eventDate": "2026-12-16",
  "acceptedAt": "2026-12-21T16:19:40",
  "lagDays": 5,
  "items": ["4.02", "8.01", "9.01"],
  "category": "distress",
  "severity": 5,
  "sic": "ELECTRIC SERVICES",
  "exhibits": [
    {"type": "8-K", "description": "8-K", "url": "https://www.sec.gov/Archives/edgar/data/1378140/000149315226057671/form8-k.htm"},
    {"type": "EX-99.1", "description": "EX-99.1", "url": "https://www.sec.gov/Archives/edgar/data/1378140/000149315226057671/ex99-1.htm"}
  ],
  "pressReleaseUrl": "https://www.sec.gov/Archives/edgar/data/1378140/000149315226057671/ex99-1.htm",
  "filingIndexUrl": "https://www.sec.gov/Archives/edgar/data/1378140/000149315226057671/0001493152-26-057671-index.htm"
}
```

Each record links its `filingIndexUrl` on sec.gov so you can check any row against the filing.

## Limits (read these)

- Severity is a lookup on item codes. A 5.02 for a retiring director and a 5.02 for a fired CEO both score 3. Read the filing before you act.
- The sample is the daily index as EDGAR had published it when the run was made; a filing EDGAR adds to that day later is not in the file.
- `lagDays` uses the header's period of report. Filers sometimes put the filing date there, so a lag of 0 is not proof of a same-day filing.
- A field the header does not carry is `null`, never a guess. 25 of the 217 companies in the sample have no ticker in the SEC's map (subsidiaries, trusts, private issuers of public debt).
- No text of the filing is read: no earnings numbers, no names of the people in a 5.02.

## Don't want to run it yourself?

The same scanner runs hosted on Apify as a pay-per-event Actor, with scheduling, a dataset and an API: **[8-K Scraper: SEC Material Events, Item Codes & Exhibits](https://apify.com/johnveds15/sec-8k-material-events)**. Prices read from the Apify API on 2026-12-22: $0.001 per 8-K filing parsed and $0.001 per event record delivered, so the day above would cost about $0.43. Check the Actor page for the current prices.

## License

MIT. SEC EDGAR data is public.
