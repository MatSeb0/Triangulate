"""Tests of program/lib/source_github_advisories.py. Every advisory and package here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def advisory(**changes) -> dict:
    return dict({"ghsa_id": "GHSA-2abc-3def-4ghj", "cve_id": "CVE-2031-10001", "type": "reviewed", "severity": "high",
                 "html_url": "https://github.com/advisories/GHSA-2abc-3def-4ghj", "summary": "Reefd reads too far",
                 "published_at": "2031-02-04T00:00:00Z", "withdrawn_at": None, "vulnerabilities": [
                     {"package": {"ecosystem": "pip", "name": "reefd"}, "vulnerable_version_range": ">= 1.0, < 1.4",
                      "first_patched_version": "1.4"}, 5, {"package": None}]}, **changes)


class TestAdvisories(SourceCase):
    ID = "github-advisories"

    def test_packages_and_the_version_that_corrects(self):
        self.answer("advisories", [advisory()])
        items = self.ask("CVE-2031-10001 and ghsa-2ABC-3def-4ghj").items
        self.assertEqual(self.sent("advisories"), [{"cve_id": ["CVE-2031-10001"]}, {"ghsa_id": ["GHSA-2abc-3def-4ghj"]}])
        self.assertEqual([(row["url"], row["title"], row["date"], row["description"]) for row in items], [
            ("https://github.com/advisories/GHSA-2abc-3def-4ghj", "CVE-2031-10001: Reefd reads too far", "2031-02-04",
             "advisory reviewed by GitHub, high, pip reefd >= 1.0, < 1.4, corrected in 1.4")])

    def test_a_copy_of_the_nvd_record_is_left_out(self):
        self.answer("advisories", [advisory(type="unreviewed")])
        self.assertEqual(self.ask("CVE-2031-10001").items, [])

    def test_a_withdrawn_advisory_says_so(self):
        self.answer("advisories", [advisory(withdrawn_at="2031-03-01T00:00:00Z", vulnerabilities=[], cve_id=None)])
        row = self.ask("GHSA-2abc-3def-4ghj").items[0]
        self.assertEqual((row["title"], row["description"]), ("GHSA-2abc-3def-4ghj: Reefd reads too far",
                                                              "advisory reviewed by GitHub, withdrawn, high"))

    def test_no_identifier_no_request(self):
        self.assertEqual((self.ask("OpenSSL CVE").items, self.t.requests), ([], []))
