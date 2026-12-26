"""Tests of program/lib/source_nvd.py, and of the rule that says which queries are about a security record. Every
record and product here is invented."""

from __future__ import annotations

import source_epss
import source_github_advisories
import source_nvd
from support.source_case import SourceCase

PAGE = "https://services.nvd.nist.gov/rest/json/cves/2.0?cveId="
METRICS = {"cvssMetricV2": [{"source": "a@example.org", "type": "Primary", "cvssData": {"version": "2.0", "baseScore": 5.0}}],
           "cvssMetricV31": [{"source": "b@example.org", "type": "Secondary", "cvssData": {"version": "3.1", "baseScore": 7.1}},
                             {"source": "nvd@example.org", "type": "Primary", "cvssData": {"version": "3.1", "baseScore": 9.8}}]}


def record(number: int, **changes) -> dict:
    return {"cve": dict({"id": "CVE-2031-%d" % number, "published": "2031-02-03T10:15:09.143", "vulnStatus": "Analyzed",
                         "descriptions": [{"lang": "es", "value": "Texto"}, {"lang": "en", "value": "Reefd reads too far"}],
                         "metrics": {}}, **changes)}


def answer(*records) -> dict:
    return {"totalResults": len(records), "vulnerabilities": list(records)}


class TestWhichQueries(SourceCase):
    ID = "nvd"

    # The query, then whether NVD, the GitHub advisories and EPSS are asked. The last five are near misses.
    QUESTIONS = (
        ("Is CVE-2031-10001 exploited in the wild", (True, True, True)),
        ("\u8106\u5f31\u6027CVE-2031-10001\u306e\u5f71\u97ff", (True, True, True)),
        ("versiones de reefd afectadas por cve\u20112031\u201110001", (True, True, True)),
        ("GHSA-2abc-3def-4ghj versiones afectadas", (False, True, False)),
        ("compare (CVE-2031-10001) with CVE-2031-123456", (True, True, True)),
        ("social vulnerability index of coastal housing", (False, False, False)),
        ("food security policy and trade exploits", (False, False, False)),
        ("history of the CVE program since 1999", (False, False, False)),
        ("Cabo Verde escudo CVE 2031 exchange rate", (False, False, False)),
        ("part number ACVE-2031-10001 datasheet", (False, False, False)),
    )

    def test_ten_questions(self):
        for query, expected in self.QUESTIONS:
            with self.subTest(query=query):
                self.assertEqual(tuple(module.wants(query) for module in
                                       (source_nvd, source_github_advisories, source_epss)), expected)

    def test_a_query_that_is_not_for_it_sends_nothing(self):
        result = self.ask("social vulnerability index of coastal housing")
        self.assertEqual((result.outcome, result.items, self.t.requests), ("ok", [], []))

    def test_identifiers(self):
        self.assertEqual(source_nvd.cves("cve-2031-10001, CVE\u20112031\u2011123456 and CVE-2031-10001; CVE-2031-12"),
                         ["CVE-2031-10001", "CVE-2031-123456"])


class TestNvd(SourceCase):
    ID = "nvd"

    def test_a_record_and_its_line_in_the_cisa_catalog(self):
        self.answer("cves", answer(record(10001, metrics=METRICS, cisaExploitAdd="2031-02-05",
                                          cisaVulnerabilityName="Reefd Out-of-Bounds Read")))
        items = self.ask("Is CVE-2031-10001 exploited").items
        self.assertEqual(self.sent("cves"), [{"cveId": ["CVE-2031-10001"]}])
        self.assertEqual([(row["url"], row["title"], row["date"], row["description"]) for row in items], [
            (PAGE + "CVE-2031-10001", "CVE-2031-10001: Reefd reads too far", "2031-02-03",
             "NVD record, Analyzed, CVSS 3.1: 9.8 (nvd@example.org), in the CISA catalog of exploited vulnerabilities since 2031-02-05"),
            ("https://www.cisa.gov/known-exploited-vulnerabilities-catalog?field_cve=CVE-2031-10001",
             "CISA catalog of known exploited vulnerabilities: CVE-2031-10001, Reefd Out-of-Bounds Read", "2031-02-05",
             "listed as exploited")])

    def test_a_record_with_odd_values(self):
        odd = record(10003, metrics={"cvssMetricV31": [3, {"cvssData": []}]}, descriptions="x", vulnStatus=4, published=None)
        self.answer("cves", answer({"cve": 3}, {"cve": {"id": "CVE-1&x=2"}}, odd))
        items = self.ask("CVE-2031-10003").items
        self.assertEqual([(row["title"], row["date"], row["description"]) for row in items],
                         [("CVE-2031-10003", None, "NVD record")])
