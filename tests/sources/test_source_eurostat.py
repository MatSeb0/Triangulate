"""Tests of program/lib/source_eurostat.py. Every table here is invented."""

from __future__ import annotations

import json

from support.source_case import SourceCase

FILES = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/%s?format=tsv&compressed=true"
TABLE = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/3.0/data/dataflow/ESTAT/%s/1.0?format=csvdata&compress=false"


def table(code: str, title: str, about: str = "It counts them.") -> dict:
    return {"id": "x" + code, "title": {"en": title, "de": "Riffe"}, "description": {"en": about}, "modified": "2031-02-03T00:00:00Z",
            "distributions": [{"access_url": ["https://ec.europa.eu/eurostat/databrowser/view/%s/default/table" % code]}, {"access_url": [FILES % code]}]}


class TestEurostat(SourceCase):
    ID = "eurostat"

    def results(self, *rows: object) -> dict:
        return {"result": {"count": len(rows), "results": list(rows)}}

    def found(self, *rows: object, query: str = "reef workers") -> list[str]:
        self.use(self.source)
        self.answer("search", self.results(*rows))
        return [row["title"] for row in self.ask(query).items]

    def test_a_table_is_told_with_its_code_and_how_to_ask_for_less(self):
        self.answer("search", self.results(table("reef_10", "Reef workers")))
        row = self.ask("reef workers").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            TABLE % "reef_10", "Reef workers", "2031-02-03", "table reef_10 of Eurostat (if it is refused as too large, add for example "
            "&c[geo]=ES&c[TIME_PERIOD]=ge:2020 ). It counts them."))

    def test_a_country_is_a_filter_of_the_table_and_not_a_word(self):
        self.answer("search", self.results(table("reef_10", "Reef workers")))
        row = self.ask("rate of reef workers in Greece and Spain, latest data").items[0]
        self.assertEqual(row["url"], TABLE % "reef_10" + "&c[geo]=EL,ES")
        self.assertIn("add for example &c[TIME_PERIOD]=ge:2020 )", row["description"])
        sent = self.sent("search")[0]
        self.assertEqual((sent["q"], json.loads(sent["facets"][0])), (["reef AND workers"], {"catalog": ["estat"]}))

    def test_a_country_that_a_table_may_lack(self):
        for query, part in (("reef workers Spain United Kingdom", "&c[geo]=ES"), ("reef workers United Kingdom", "&c[geo]=UK")):
            self.use(self.source)
            self.answer("search", self.results(table("reef_10", "Reef workers")))
            row = self.ask(query).items[0]
            self.assertEqual(row["url"], TABLE % "reef_10" + part)
            self.assertIn("if it answers http-400, it lacks one of the countries", row["description"])

    def test_a_table_that_was_discontinued_or_is_on_something_else_is_dropped(self):
        gone = dict(table("reef_09", "Reef workers, old"))
        del gone["distributions"]
        self.assertEqual(self.found(gone, table("cod_10", "Cod")), [])

    def test_first_the_title_with_more_of_the_words(self):
        self.assertEqual(self.found(table("a_10", "Workers"), table("b_10", "Reef workers")), ["Reef workers", "Workers"])

    def test_a_query_with_only_a_place_asks_nothing(self):
        self.assertEqual((self.ask("Spain statistics").items, self.t.requests), ([], []))

    def test_a_row_of_another_form_costs_only_itself(self):
        good = table("reef_10", "Reef workers")
        odd = [dict(good, **{name: value}) for name in ("title", "description", "distributions") for value in (7, [7])]
        self.assertEqual(self.found(*odd, 7, good), ["Reef workers"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("search", {"results": []})
        self.assertEqual(self.ask("reef workers").outcome, "invalid-body")
