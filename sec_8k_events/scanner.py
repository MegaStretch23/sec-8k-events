"""Core: EDGAR daily index -> each 8-K's SGML header + filing index page -> one record per filing.

Standard library only. SEC EDGAR requires a User-Agent that identifies you (name + email)
and allows 10 requests/second; this client paces itself at ~7.5/s.

Per 8-K you get what a summary table does not carry:
  * item CODES (2.02, 5.02, 1.05 ...) mapped from the ITEM INFORMATION lines of the SEC's own header;
  * the exhibit list from the filing index page: type, description, direct URL;
  * the event date (CONFORMED PERIOD OF REPORT) next to the filed date, and the lag in days;
  * a category and a 0-5 severity from the most serious item.
A title EDGAR does not print maps to no code, never to a guess.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin

EDGAR_BASE = "https://www.sec.gov"
DAILY_INDEX_FMT = EDGAR_BASE + "/Archives/edgar/daily-index/{year}/QTR{q}/form.{ymd}.idx"
TICKERS_URL = EDGAR_BASE + "/files/company_tickers.json"
RATE_LIMIT_S = 0.13
HEADER_MAX_BYTES = 64_000

ITEMS = {
    "1.01": "Entry into a Material Definitive Agreement", "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership", "1.04": "Mine Safety - Reporting of Shutdowns and Patterns of Violations",
    "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets", "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation or an Obligation under an Off-Balance Sheet Arrangement of a Registrant",
    "2.04": "Triggering Events That Accelerate or Increase a Direct Financial Obligation or an Obligation under an Off-Balance Sheet Arrangement",
    "2.05": "Costs Associated with Exit or Disposal Activities", "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Failure to Satisfy a Continued Listing Rule or Standard; Transfer of Listing",
    "3.02": "Unregistered Sales of Equity Securities", "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Changes in Registrant's Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements or a Related Audit Report or Completed Interim Review",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers: Compensatory Arrangements of Certain Officers",
    "5.03": "Amendments to Articles of Incorporation or Bylaws; Change in Fiscal Year",
    "5.04": "Temporary Suspension of Trading Under Registrant's Employee Benefit Plans",
    "5.05": "Amendment to Registrant's Code of Ethics, or Waiver of a Provision of the Code of Ethics",
    "5.06": "Change in Shell Company Status", "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Director Nominations", "6.01": "ABS Informational and Computational Material",
    "6.02": "Change of Servicer or Trustee", "6.03": "Change in Credit Enhancement or Other External Support",
    "6.04": "Failure to Make a Required Distribution", "6.05": "Securities Act Updating Disclosure",
    "7.01": "Regulation FD Disclosure", "8.01": "Other Events", "9.01": "Financial Statements and Exhibits",
}
CATEGORY = {"2.02": "earnings", "5.02": "leadership", "1.01": "deal", "1.02": "deal", "2.01": "deal", "5.01": "deal",
            "1.03": "distress", "2.04": "distress", "2.05": "distress", "2.06": "distress", "3.01": "distress",
            "4.01": "distress", "4.02": "distress", "1.05": "cyber", "2.03": "capital", "3.02": "capital",
            "3.03": "capital", "5.03": "governance", "5.07": "governance", "5.08": "governance",
            "7.01": "disclosure", "8.01": "other", "9.01": "exhibits"}
SEVERITY = {"1.03": 5, "4.02": 5, "1.05": 4, "2.04": 4, "3.01": 4, "5.01": 4, "2.06": 3, "4.01": 3, "2.01": 3,
            "5.02": 3, "1.01": 2, "1.02": 2, "2.02": 2, "2.05": 2, "2.03": 2, "3.02": 2, "3.03": 2, "5.03": 1,
            "5.07": 1, "7.01": 1, "8.01": 1, "9.01": 0}
_INDEX_LINE_RE = re.compile(r"^(\S+)\s+(.+?)\s+(\d+)\s+(\d{8})\s+(\S+)$")


class SecThrottled(RuntimeError):
    """EDGAR kept answering 403/429 after the allowed pauses."""


class Client:
    def __init__(self, user_agent: str, pause_s: float = 600, pauses_max: int = 2):
        if not user_agent or "@" not in user_agent:
            raise ValueError('EDGAR needs a User-Agent with a contact, e.g. "Your Name you@example.com"')
        self.ua, self.pause_s, self.pauses_max, self._last = user_agent, pause_s, pauses_max, 0.0

    def get(self, url: str, max_bytes: int = 0) -> bytes:
        """max_bytes > 0 reads only that much and closes (an 8-K submission file can be megabytes; its header is not)."""
        pauses = 0
        while True:
            wait = RATE_LIMIT_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept-Encoding": "identity"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self._last = time.monotonic()
                    return r.read(max_bytes) if max_bytes else r.read()
            except urllib.error.HTTPError as e:
                self._last = time.monotonic()
                if e.code in (403, 429) and "daily-index" not in url:
                    if pauses >= self.pauses_max:
                        raise SecThrottled(url)
                    pauses += 1
                    time.sleep(self.pause_s)
                    continue
                raise


# ---------- daily index ----------
def _json_index_as_form_idx(raw: bytes) -> str:
    """EDGAR stopped publishing daily-index/form.<ymd>.idx after 2026-12-04; index.<ymd>.json carries the same rows.
    Render it in the form.idx fixed-width layout so parse_index stays the one parser."""
    out = ["Form Type   Company Name                                                  CIK         Date Filed  File Name", "-" * 140]
    rows = json.loads(raw.decode("utf-8", "replace"))
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        form = str(r.get("formType") or "").strip()
        name = " ".join(str(r.get("companyName") or "").split())[:60] or "-"
        cik = str(r.get("cik") or "").strip()
        ymd = str(r.get("dateFiled") or "").replace("-", "").strip()
        fn = str(r.get("fileName") or "").strip()
        if form and cik.isdigit() and len(ymd) == 8 and ymd.isdigit() and fn:
            out.append(f"{form.ljust(max(12, len(form) + 2))}{name.ljust(62)}{cik.ljust(12)}{ymd.ljust(12)}{fn}")
    return "\n".join(out) + "\n"


def _daily_index_text(fetch, url: str) -> str:
    """form.<ymd>.idx text, else the same layout from index.<ymd>.json; neither = HTTPError 403/404 (weekend / holiday)."""
    try:
        return fetch(url).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        json_url = re.sub(r"/form\.(\d{8})\.idx$", r"/index.\1.json", url)
        if e.code not in (403, 404) or json_url == url:
            raise
        try:
            return _json_index_as_form_idx(fetch(json_url))
        except urllib.error.HTTPError as e2:
            if e2.code in (403, 404):
                raise e from None
            raise


def quarter_for(d: dt.date) -> int:
    return (d.month - 1) // 3 + 1


def parse_index(text: str, include_amendments: bool = True) -> list:
    out, in_data = [], False
    for raw in text.splitlines():
        if raw.startswith("---"):
            in_data = True
            continue
        if not in_data or not raw.strip():
            continue
        m = _INDEX_LINE_RE.match(raw.rstrip())
        if not m:
            continue
        form, name, cik, ymd, fname = m.groups()
        if form != "8-K" and not (include_amendments and form == "8-K/A"):
            continue
        acc = re.search(r"(\d{10}-\d{2}-\d{6})\.txt$", fname)
        if not acc:
            continue
        out.append({"form": form, "cik": cik.zfill(10), "company": name.strip(), "accession": acc.group(1),
                    "filed_date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}",
                    "txt_url": urljoin(EDGAR_BASE, "/Archives/" + fname.lstrip("/"))})
    return out


def fetch_daily(client: Client, d: dt.date, include_amendments: bool = True) -> list:
    url = DAILY_INDEX_FMT.format(year=d.year, q=quarter_for(d), ymd=d.strftime("%Y%m%d"))
    try:
        text = _daily_index_text(client.get, url)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return []  # weekend / federal holiday: EDGAR publishes no index
        raise
    return parse_index(text, include_amendments)


def collect_window(client: Client, end: dt.date, lookback_days: int, include_amendments: bool = True) -> list:
    """Newest day first; one filing appears once (deduplicated by accession number)."""
    out, seen = [], set()
    for i in range(lookback_days):
        for f in fetch_daily(client, end - dt.timedelta(days=i), include_amendments):
            if f["accession"] not in seen:
                seen.add(f["accession"])
                out.append(f)
    return out


# ---------- per filing ----------
def folder_url(cik: str, accession: str) -> str:
    return f"{EDGAR_BASE}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s.lower())).strip()


def code_for(title: str):
    """EDGAR's item title -> item code, by the title's first four words. Unknown title -> None."""
    t = _norm(title)
    best, blen = None, 0
    for code, name in ITEMS.items():
        k = " ".join(_norm(name).split()[:4])
        if t.startswith(k) and len(k) > blen:
            best, blen = code, len(k)
    return best


def _iso(ymd: str) -> str:
    return f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"


def parse_header(text: str) -> dict:
    """The SGML header at the top of every EDGAR submission file."""
    head = text.split("</SEC-HEADER>", 1)[0]
    items = []
    for m in re.finditer(r"ITEM INFORMATION:\s*(.+)", head):
        code = code_for(m.group(1).strip())
        if code and code not in items:
            items.append(code)
    period = re.search(r"CONFORMED PERIOD OF REPORT:\s*(\d{8})", head)
    acc = re.search(r"<ACCEPTANCE-DATETIME>(\d{14})", head)
    sic = re.search(r"STANDARD INDUSTRIAL CLASSIFICATION:\s*(.+?)\s*\[(\d+)\]", head)
    state = re.search(r"STATE OF INCORPORATION:\s*(\S+)", head)
    a = acc.group(1) if acc else None
    return {"items": items,
            "event_date": _iso(period.group(1)) if period else None,
            "accepted_at": f"{_iso(a)}T{a[8:10]}:{a[10:12]}:{a[12:]}" if a else None,
            "sic": sic.group(1).strip() if sic else None, "sic_code": sic.group(2) if sic else None,
            "state_inc": state.group(1) if state else None}


class _FileTable(HTMLParser):
    """Rows of every <table class="tableFile"> on a filing index page: list of cells, each (text, first href)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._in, self._row, self._cell = [], False, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "tableFile" in (a.get("class") or ""):
            self._in = True
        elif self._in and tag == "tr":
            self._row = []
        elif self._in and tag == "td" and self._row is not None:
            self._cell = ["", None]
        elif tag == "a" and self._cell is not None and self._cell[1] is None:
            self._cell[1] = a.get("href")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell[0] += data

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None and self._row is not None:
            self._row.append((" ".join(self._cell[0].split()), self._cell[1]))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        elif tag == "table":
            self._in = False


def parse_filing_index(html_text: str, base: str = EDGAR_BASE) -> list:
    """Exhibit list from the filing's -index.htm. XBRL plumbing (EX-101.*, extracted instance, graphics) is dropped."""
    p = _FileTable()
    p.feed(html_text)
    out = []
    for cells in p.rows:
        if len(cells) < 4:
            continue
        desc, href, typ = cells[1][0], cells[2][1], cells[3][0]
        if not href or not typ:
            continue
        if "/ix?doc=" in href:
            href = href.split("/ix?doc=", 1)[1]
        if typ.upper().startswith(("EX-101", "EX-100")) or typ.upper() in ("XML", "GRAPHIC", "ZIP", "JSON", "EXCEL"):
            continue
        out.append({"type": typ, "description": desc, "url": urljoin(base, href)})
    return out


def classify(items: list):
    """(category, severity) from the most severe item; 9.01 (exhibits attached) counts only when it is alone."""
    real = [i for i in items if i != "9.01"] or items
    if not real:
        return "other", 0
    top = max(real, key=lambda i: SEVERITY.get(i, 0))
    return CATEGORY.get(top, "other"), SEVERITY.get(top, 0)


def load_tickers(client: Client) -> dict:
    d = json.loads(client.get(TICKERS_URL).decode("utf-8", "replace"))
    out = {}
    for row in d.values():
        out.setdefault(str(row["cik_str"]).zfill(10), []).append(row["ticker"])
    return out


def build_record(f: dict, header: dict, exhibits: list, tickers: dict) -> dict:
    cat, sev = classify(header["items"])
    press = next((e["url"] for e in exhibits if e["type"].upper().startswith("EX-99")), None)
    lag = None
    if header["event_date"]:
        lag = (dt.date.fromisoformat(f["filed_date"]) - dt.date.fromisoformat(header["event_date"])).days
    base = folder_url(f["cik"], f["accession"])
    return {"form": f["form"], "isAmendment": f["form"].endswith("/A"), "cik": f["cik"], "company": f["company"],
            "tickers": tickers.get(f["cik"], []), "accession": f["accession"], "filedDate": f["filed_date"],
            "eventDate": header["event_date"], "acceptedAt": header["accepted_at"], "lagDays": lag,
            "items": header["items"], "itemTitles": [ITEMS[i] for i in header["items"]],
            "category": cat, "severity": sev, "sic": header["sic"], "sicCode": header["sic_code"],
            "stateOfIncorporation": header["state_inc"], "exhibits": exhibits, "pressReleaseUrl": press,
            "filingIndexUrl": f"{base}{f['accession']}-index.htm"}


def parse_filing(client: Client, f: dict, tickers: dict, with_exhibits: bool = True) -> dict:
    header = parse_header(client.get(f["txt_url"], HEADER_MAX_BYTES).decode("utf-8", "replace"))
    exhibits = []
    if with_exhibits:
        url = f"{folder_url(f['cik'], f['accession'])}{f['accession']}-index.htm"
        exhibits = parse_filing_index(client.get(url).decode("utf-8", "replace"))
    return build_record(f, header, exhibits, tickers)
