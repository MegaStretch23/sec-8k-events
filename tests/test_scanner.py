import unittest
from sec_8k_events.scanner import (ITEMS, _json_index_as_form_idx, build_record, classify, code_for, parse_filing_index,
                                   parse_header, parse_index)

FIX_HEADER = """<SEC-DOCUMENT>0001234567-26-000123.txt : 20260918
<SEC-HEADER>0001234567-26-000123.hdr.sgml : 20260918
<ACCEPTANCE-DATETIME>20260918163012
ACCESSION NUMBER:\t\t0001234567-26-000123
CONFORMED SUBMISSION TYPE:\t8-K
CONFORMED PERIOD OF REPORT:\t20260916
ITEM INFORMATION:\t\tResults of Operations and Financial Condition
ITEM INFORMATION:\t\tDeparture of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers: Compensatory Arrangements of Certain Officers
ITEM INFORMATION:\t\tFinancial Statements and Exhibits
FILED AS OF DATE:\t\t20260918
FILER:
\tCOMPANY DATA:
\t\tCOMPANY CONFORMED NAME:\t\t\tEXAMPLE CORP
\t\tSTANDARD INDUSTRIAL CLASSIFICATION:\tSERVICES-PREPACKAGED SOFTWARE [7372]
\t\tSTATE OF INCORPORATION:\t\t\tDE
</SEC-HEADER>
<DOCUMENT><TYPE>8-K ... megabytes follow ...
"""
FIX_INDEX_HTML = """<html><body><table class="tableFile" summary="Document Format Files">
<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
<tr><td>1</td><td>FORM 8-K</td><td><a href="/ix?doc=/Archives/edgar/data/1234567/000123456726000123/ex8k.htm">ex8k.htm</a> &nbsp; iXBRL</td><td>8-K</td><td>50000</td></tr>
<tr><td>2</td><td>PRESS  RELEASE</td><td><a href="/Archives/edgar/data/1234567/000123456726000123/ex99-1.htm">ex99-1.htm</a></td><td>EX-99.1</td><td>30000</td></tr>
<tr><td>3</td><td>EMPLOYMENT AGREEMENT</td><td><a href="/Archives/edgar/data/1234567/000123456726000123/ex10-1.htm">ex10-1.htm</a></td><td>EX-10.1</td><td>90000</td></tr>
<tr><td>4</td><td>XBRL SCHEMA FILE</td><td><a href="/Archives/edgar/data/1234567/000123456726000123/x-20260916.xsd">x-20260916.xsd</a></td><td>EX-101.SCH</td><td>3000</td></tr>
</table>
<table class="tableFile" summary="Data Files">
<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
<tr><td>5</td><td>EXTRACTED XBRL INSTANCE DOCUMENT</td><td><a href="/Archives/edgar/data/1234567/000123456726000123/ex8k_htm.xml">ex8k_htm.xml</a></td><td>XML</td><td>3000</td></tr>
</table></body></html>"""
FIX_IDX = """Description: Daily Index of EDGAR Dissemination Feed by Form Type
---------------------------------------------------------------------------
8-K         EXAMPLE CORP                                                  1234567     20260918    edgar/data/1234567/0001234567-26-000123.txt   
8-K/A       OTHER CORP                                                    7654321     20260918    edgar/data/7654321/0007654321-26-000009.txt
4           SOMEBODY                                                      1111111     20260918    edgar/data/1111111/0001111111-26-000001.txt
"""


class T(unittest.TestCase):
    def test_index(self):
        rows = parse_index(FIX_IDX)
        self.assertEqual([r["form"] for r in rows], ["8-K", "8-K/A"])
        self.assertEqual(rows[0]["accession"], "0001234567-26-000123")
        self.assertEqual(rows[0]["cik"], "0001234567")
        self.assertEqual(rows[0]["txt_url"], "https://www.sec.gov/Archives/edgar/data/1234567/0001234567-26-000123.txt")
        self.assertEqual([r["form"] for r in parse_index(FIX_IDX, include_amendments=False)], ["8-K"])

    def test_json_index_fallback(self):
        raw = (b'[{"cik": "1580808", "companyName": "A10 Networks, Inc.", "formType": "8-K", "dateFiled": "20261209",'
               b' "fileName": "edgar/data/1580808/0001193125-26-492023.txt"},'
               b' {"cik": "4977", "companyName": "AFLAC  INC", "formType": "4", "dateFiled": "20261209",'
               b' "fileName": "edgar/data/4977/0000004977-26-000109.txt"}, "junk"]')
        rows = parse_index(_json_index_as_form_idx(raw))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["accession"], rows[0]["company"], rows[0]["filed_date"]),
                         ("0001193125-26-492023", "A10 Networks, Inc.", "2026-12-09"))

    def test_header(self):
        h = parse_header(FIX_HEADER)
        self.assertEqual(h["items"], ["2.02", "5.02", "9.01"])
        self.assertEqual((h["event_date"], h["accepted_at"], h["sic_code"], h["state_inc"]),
                         ("2026-09-16", "2026-09-18T16:30:12", "7372", "DE"))

    def test_header_without_items_invents_nothing(self):
        h = parse_header(FIX_HEADER.replace("ITEM INFORMATION:", "ITEM INFO:"))
        self.assertEqual(h["items"], [])
        self.assertEqual(classify([]), ("other", 0))

    def test_exhibits(self):
        ex = parse_filing_index(FIX_INDEX_HTML)
        self.assertEqual([e["type"] for e in ex], ["8-K", "EX-99.1", "EX-10.1"])
        self.assertEqual(ex[1]["description"], "PRESS RELEASE")
        self.assertTrue(ex[1]["url"].endswith("/ex99-1.htm"))
        self.assertNotIn("/ix?doc=", ex[0]["url"])
        self.assertTrue(ex[0]["url"].startswith("https://www.sec.gov/Archives/"))

    def test_classify(self):
        self.assertEqual(classify(["2.02", "5.02", "9.01"]), ("leadership", 3))
        self.assertEqual(classify(["9.01"]), ("exhibits", 0))
        self.assertEqual(classify(["4.02", "8.01"]), ("distress", 5))

    def test_code_for(self):
        self.assertEqual(code_for("Results of Operations and Financial Condition"), "2.02")
        self.assertEqual(code_for("Departure of Directors or Certain Officers; Election of Directors"), "5.02")
        self.assertIsNone(code_for("Something EDGAR never prints"))
        for code, title in ITEMS.items():
            self.assertEqual(code_for(title), code)

    def test_record(self):
        f = parse_index(FIX_IDX)[0]
        r = build_record(f, parse_header(FIX_HEADER), parse_filing_index(FIX_INDEX_HTML), {"0001234567": ["EXMP"]})
        self.assertEqual((r["category"], r["severity"], r["lagDays"], r["tickers"]), ("leadership", 3, 2, ["EXMP"]))
        self.assertTrue(r["pressReleaseUrl"].endswith("/ex99-1.htm"))
        self.assertEqual(r["filingIndexUrl"],
                         "https://www.sec.gov/Archives/edgar/data/1234567/000123456726000123/0001234567-26-000123-index.htm")


if __name__ == "__main__":
    unittest.main()
