"""Tests of program/lib/source_arxiv.py. Every preprint and person here is invented."""

from __future__ import annotations

from support.source_case import SourceCase

ENTRY = """<entry><id>http://arxiv.org/abs/%s</id><title>%s</title><published>2025-06-08T01:33:05Z</published>
<summary>Reefs were
 counted. They grew by 4%%.</summary><arxiv:primary_category term="cs.CV"/>%s</entry>"""


def feed(*entries: str) -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom" '
            'xmlns:arxiv="http://arxiv.org/schemas/atom"><title>query</title>%s</feed>' % "".join(entries)).encode()


class TestArxiv(SourceCase):
    ID = "arxiv"

    def test_preprints_and_the_doi_of_the_published_version(self):
        self.answer("query", feed(
            ENTRY % ("2506.00001v3", "Coral\n  reef counts", ""),
            ENTRY % ("2506.00002v1", "Reef counts by coral divers", "<arxiv:doi>10.5555/REEF.2</arxiv:doi>"
                                                                     "<arxiv:journal_ref>Reefs 3</arxiv:journal_ref>"),
            ENTRY % ("q-bio/0601001v1", "Counts of coral", ""), ENTRY % ("2506.00003v1", "Matrix norms", "")))
        items = self.ask("coral reef counts").items
        self.assertEqual([(row["locator_kind"], row["locator"], row["title"], row["date"], row["description"]) for row in items], [
            ("arxiv", "2506.00001", "Coral reef counts", "2025-06-08", "preprint, cs.CV"),
            ("doi", "10.5555/reef.2", "Reef counts by coral divers", "2025-06-08", "preprint, cs.CV, Reefs 3"),
            ("arxiv", "q-bio/0601001", "Counts of coral", "2025-06-08", "preprint, cs.CV")])
        self.assertEqual({row["summary"] for row in items}, {"Reefs were counted. They grew by 4%."})
        self.assertEqual(self.sent("query"), [{"search_query": ["all:coral AND all:reef AND all:counts"],
                                               "max_results": ["20"], "sortBy": ["relevance"]}])

    def test_no_word_acts_as_an_operator_and_the_interval_is_kept(self):
        self.answer("query", feed())
        self.ask('ti:coral ANDNOT x-ray "C++" (reef)')
        self.assertEqual(self.sent("query")[0]["search_query"],
                         ['all:ti AND all:coral AND all:ANDNOT AND all:"x-ray" AND all:"C++" AND all:reef'])
        self.assertTrue(self.env.slept and min(self.env.slept) >= 3.0)

    def test_an_error_entry_is_no_result(self):
        self.answer("query", feed("<entry><id>http://arxiv.org/api/errors#coral_reef</id><title>coral reef error</title></entry>"))
        self.assertEqual(self.ask("coral reef").items, [])
