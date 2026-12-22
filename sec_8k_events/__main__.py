"""CLI: python -m sec_8k_events --user-agent "Your Name you@example.com" """
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import __version__
from .scanner import ITEMS, Client, SecThrottled, collect_window, load_tickers, parse_filing

PAID = "https://apify.com/johnveds15/sec-8k-material-events"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sec_8k_events",
                                 description="Read SEC Form 8-K material events (free EDGAR data).")
    ap.add_argument("--user-agent", default=os.environ.get("SEC_USER_AGENT"),
                    help='required by SEC EDGAR: "Your Name you@example.com" (or env SEC_USER_AGENT)')
    ap.add_argument("--lookback-days", type=int, default=1, help="days of daily indexes to read (default %(default)s)")
    ap.add_argument("--end-date", help="YYYY-MM-DD, default today (UTC)")
    ap.add_argument("--items", help="comma list of item codes to keep, e.g. 1.05,4.02,3.01")
    ap.add_argument("--min-severity", type=int, default=0, help="keep events at or above this severity, 0-5")
    ap.add_argument("--tickers", help="comma list; keep only these companies (needs the SEC ticker map)")
    ap.add_argument("--no-amendments", action="store_true", help="skip 8-K/A")
    ap.add_argument("--no-exhibits", action="store_true", help="skip the exhibit list (one request per filing instead of two)")
    ap.add_argument("--max-filings", type=int, default=0, help="stop after N filings (quick demo); 0 = all")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if not a.user_agent:
        ap.error('--user-agent "Your Name you@example.com" is required by SEC EDGAR')
    want_items = {i.strip() for i in (a.items or "").split(",") if i.strip()}
    unknown = sorted(want_items - set(ITEMS))
    if unknown:
        ap.error(f"unknown 8-K item code(s): {', '.join(unknown)}")
    want_tickers = {t.strip().upper() for t in (a.tickers or "").split(",") if t.strip()}
    end = dt.date.fromisoformat(a.end_date) if a.end_date else dt.datetime.now(dt.timezone.utc).date()
    client = Client(a.user_agent)
    rows = collect_window(client, end, a.lookback_days, not a.no_amendments)
    try:
        tickers = load_tickers(client)
    except Exception as e:  # tickers are an enrichment only; say so, do not hide it
        if want_tickers:
            print(f"FAILED: --tickers needs the SEC ticker map and it could not be read ({e})", file=sys.stderr)
            return 1
        print(f"WARNING: ticker map unavailable ({e}); records carry no tickers", file=sys.stderr)
        tickers = {}
    if want_tickers:
        rows = [f for f in rows if want_tickers & {t.upper() for t in tickers.get(f["cik"], [])}]
    if a.max_filings:
        rows = rows[:a.max_filings]
    recs, failed = [], 0
    for f in rows:
        try:
            r = parse_filing(client, f, tickers, not a.no_exhibits)
        except SecThrottled:
            print("FAILED: EDGAR kept rate-limiting this IP; try later or from another network", file=sys.stderr)
            return 1
        except Exception as e:
            failed += 1
            print(f"skip {f['accession']}: {e}", file=sys.stderr)
            continue
        if r["severity"] < a.min_severity or (want_items and not want_items & set(r["items"])):
            continue
        recs.append(r)
    recs.sort(key=lambda r: (-r["severity"], r["company"]))
    out = {"version": __version__, "window": {"end": end.isoformat(), "lookback_days": a.lookback_days},
           "filings_listed": len(rows), "filings_failed": failed, "events_found": len(recs), "events": recs, "hosted": PAID}
    text = json.dumps(out, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {a.out}: {len(recs)} events from {len(rows)} filings ({failed} failed)")
    else:
        print(text)
    if rows and failed == len(rows):
        print("FAILED: every filing fetch failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
