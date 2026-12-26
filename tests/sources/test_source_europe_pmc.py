"""Tests of program/lib/source_europe_pmc.py. Every preprint here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def row(number: object, title: str, doi: str | None = None) -> dict:
    return {"id": number, "source": "PPR", "doi": doi, "title": title, "firstPublicationDate": "2026-11-19"}


class TestEuropePmc(SourceCase):
    ID = "europe-pmc"

    def test_preprints_and_one_version_of_each(self):
        self.answer("search", {"resultList": {"result": [
            row("PPR2", "Coral &lt;i&gt;reef&lt;/i&gt; counts", "10.5555/rs.1/v2"), row("PPR1", "Coral reef counts", "10.5555/rs.1/v1"),
            row("PPR3", "Counts of coral"), row(None, "Coral reef without a number"), row("PPR5", ["Coral reef"]), row("PPR4", "Engines of rockets")]}})
        items = self.ask("coral reef counts").items
        self.assertEqual([(one["locator"], one["url"], one["title"], one["date"], one["description"]) for one in items], [
            ("10.5555/rs.1/v2", "https://europepmc.org/article/PPR/PPR2", "Coral reef counts", "2026-11-19", "preprint"),
            ("https://europepmc.org/article/PPR/PPR3", "https://europepmc.org/article/PPR/PPR3", "Counts of coral",
             "2026-11-19", "preprint")])

    def test_only_preprints_are_asked_for(self):
        self.answer("search", {"resultList": {"result": []}})
        self.ask("coral OR x-ray")
        self.assertEqual(self.sent("search")[0], {"query": ['TITLE_ABS:"coral" AND TITLE_ABS:"x-ray" AND SRC:PPR'],
                                                  "format": ["json"], "resultType": ["lite"], "pageSize": ["20"]})
