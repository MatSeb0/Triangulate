"""Tests of program/lib/source_federal_register.py. Every document here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def document(number: str, **changes) -> dict:
    return dict({"title": "Rule " + number, "type": "Rule", "publication_date": "2026-02-03",
                 "agency_names": ["Reef Agency", None],
                 "pdf_url": "https://www.govinfo.gov/content/pkg/FR-2026-02-03/pdf/%s.pdf" % number}, **changes)


class TestFederalRegister(SourceCase):
    ID = "federal-register"

    def test_a_document_is_read_at_govinfo(self):
        self.answer("documents", {"count": 9, "results": [document("2026-%05d" % k) for k in range(4)]})
        items = self.ask("U.S. coral reef rule").items
        self.assertEqual(len(items), 4)
        self.assertEqual((items[0]["url"], items[0]["title"], items[0]["date"], items[0]["description"]), (
            "https://www.govinfo.gov/content/pkg/FR-2026-02-03/html/2026-00000.htm", "Rule 2026-00000", "2026-02-03",
            "Rule, Reef Agency"))
        self.assertEqual(self.sent("documents")[0]["conditions[term]"], ["coral reef rule"])

    def test_a_document_without_its_official_copy_is_left_out(self):
        self.answer("documents", {"count": 3, "results": [
            document("x", pdf_url=None), document("x", pdf_url="https://evil.example.org/a.pdf"),
            document("2026-00001")]})
        self.assertEqual(len(self.ask("FDA coral reef").items), 1)

    def test_only_a_query_on_that_country_is_asked(self):
        for query, asked in (("coral reef rule", False), ("coral reef rule Argentina", False), ("bring us coral reef",
            False),
                             ("Latin American coral reef", False), ("US coral reef", True),
                             ("United States coral reef", True),
                             ("arrecifes coral Estados Unidos", True), ("NOAA coral reef", True),
                             ("federal register reef coral", True)):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("documents", {"count": 0})
                result = self.ask(query)
                self.assertEqual((result.outcome, result.items, bool(self.t.requests)), ("ok", [], asked))
                self.assertEqual(self.source.module.wants(query), asked)

    def test_letters_that_are_also_something_else(self):
        """The initials of some bodies need the country or a word of the law beside them."""
        for query, asked in (("CMS WordPress reef", False), ("EPA DHA omega-3", False), ("reef video 5 SEC", False),
                             ("DOT reef painting", False), ("EPA rule reef water", True),
                             ("SEC disclosure regulation", True),
                             ("US EPA reef water", True), ("FDA reef food", True)):
            with self.subTest(query=query):
                self.assertEqual(self.source.module.wants(query), asked)

    def test_a_redirect_to_the_page_that_asks_for_access_cuts_the_source(self):
        """The site sends programs it does not serve to another host: nothing more is asked in the run (connect.py)."""
        for status in (200, 404):
            with self.subTest(status=status):
                self.use(self.source)
                self.answer("documents", status=302, headers=[("Location",
                                                               "https://unblock.federalregister.example.gov/")])
                self.t.paths["/"] = [(status, [], b"<html>Request access</html>")]
                first = self.ask("US coral reef")
                count = len(self.t.requests)
                self.assertEqual((first.outcome, first.items), ("refused", []))
                self.ask("US reef fish")
                self.assertEqual(len(self.t.requests), count)

    def test_an_odd_row_does_not_lose_the_others(self):
        self.answer("documents", {"count": 2, "results": [document("2026-00001", pdf_url=3), document("2026-00002")]})
        self.assertEqual(len(self.ask("US coral reef").items), 1)
