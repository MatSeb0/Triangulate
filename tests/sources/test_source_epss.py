"""Tests of program/lib/source_epss.py. Every score here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


class TestEpss(SourceCase):
    ID = "epss"

    def test_a_score_keeps_its_date_in_the_address_the_title_and_the_description(self):
        self.answer("epss", {"data": [
            {"cve": "CVE-2031-10001", "epss": "0.431000000", "percentile": "0.970000000", "date": "2031-02-06"},
            {"cve": "CVE-2031-10002", "epss": "0.5", "percentile": "0.6"},
            {"cve": "CVE-1&x", "epss": "0.5", "percentile": "0.6", "date": "2031-02-06"},
            {"cve": "CVE-2031-10003", "epss": {}, "percentile": "0.6", "date": "2031-02-06"}]})
        items = self.ask("CVE-2031-10001 or CVE-2031-10002").items
        self.assertEqual(self.sent("epss"), [{"cve": ["CVE-2031-10001,CVE-2031-10002"]}])
        self.assertEqual([(row["url"], row["title"], row["date"], row["description"]) for row in items], [
            ("https://api.first.org/data/v1/epss?cve=CVE-2031-10001&date=2031-02-06",
             "EPSS score of CVE-2031-10001 on 2031-02-06", "2031-02-06",
             "EPSS 0.431000000, percentile 0.970000000, on 2031-02-06; the score changes daily")])

    def test_no_identifier_no_request(self):
        self.assertEqual((self.ask("OpenSSL CVE").items, self.t.requests), ([], []))
