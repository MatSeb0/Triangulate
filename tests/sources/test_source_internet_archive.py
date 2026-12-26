"""Tests of program/lib/source_internet_archive.py. Every item here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def answer(*rows) -> dict:
    return {"response": {"numFound": len(rows), "docs": list(rows)}}


class TestInternetArchive(SourceCase):
    ID = "internet-archive"

    def test_an_item_is_its_page(self):
        self.answer("search", answer(
            {"identifier": "reefs1901", "title": ["Reefs", "Reefs again"], "date": "1901-01-01T00:00:00Z",
             "creator": ["A. Diver", "B"]},
            {"identifier": "reefs.two", "title": "Reefs two"}, {"identifier": "../evil", "title": "x"},
            {"title": "no name"}))
        items = self.ask("coral reefs").items
        self.assertEqual([(found["url"], found["title"], found["date"], found["description"]) for found in items], [
            ("https://archive.org/details/reefs1901", "Reefs", "1901", "text, A. Diver"),
            ("https://archive.org/details/reefs.two", "Reefs two", None, "text")])

    def test_no_word_is_an_operator_and_no_loan_is_asked(self):
        self.answer("search", answer())
        self.ask('coral) OR mediatype:(movies "reefs" NOT maps')
        self.assertEqual(self.sent("search")[0]["q"], [
            "title:(coral AND mediatype AND movies AND reefs AND maps) AND mediatype:texts AND NOT access-restricted-item:true"])

    def test_never_fewer_than_three_words_of_a_longer_query(self):
        for query, counts in (("coral reefs anchors damage maps divers", [5, 4, 3]), ("coral reefs", [2]), ("reefs",
            [])):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", answer())
                self.ask(query)
                self.assertEqual([sent["q"][0].split(")")[0].count(" AND ") + 1 for sent in self.sent("search")],
                                 counts)

    def test_the_first_of_january_is_only_a_year(self):
        """The service writes a year as its first day."""
        self.answer("search", answer(*[{"identifier": "reef%d" % k, "title": "Reefs", "date": day} for k,
                                       day in enumerate(
            ("1918-01-01T00:00:00Z", "1918-03-04T00:00:00Z", "1918"))]))
        self.assertEqual([found["date"] for found in self.ask("coral reefs").items], ["1918", "1918-03-04", "1918"])

    def test_the_note_says_what_name_is_sent(self):
        self.assertIn("name their AI model", self.source.entry["terms_note"])
