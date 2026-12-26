"""Tests of program/lib/source_data_europa.py. Every dataset here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def dataset(name: str, **changes) -> dict:
    return dict({"id": name, "title": {"es": "Arrecifes " + name, "en": "Reefs " + name}, "issued": "2020-01-01",
                 "modified": "2026-03-04T00:00:00+01:00", "country": {"label": "Spain", "id": "es"},
                 "publisher": {"name": "Reef Office"}}, **changes)


def answer(*rows) -> dict:
    return {"result": {"count": len(rows), "results": list(rows)}}


class TestDataEuropa(SourceCase):
    ID = "data-europa"

    def test_the_address_is_the_record(self):
        self.answer("search", answer(dataset("https:-a/b"), dataset("two", title={"es": "Dos"}, modified=None,
                                                                    country=None, publisher=None)))
        items = self.ask("coral reefs").items
        self.assertEqual([(found["url"], found["title"], found["date"], found["description"]) for found in items], [
            ("https://data.europa.eu/api/hub/search/datasets/https%3A-a%2Fb", "Reefs https:-a/b", "2026-03-04",
             "dataset, Spain, Reef Office"),
            ("https://data.europa.eu/api/hub/search/datasets/two", "Dos", "2020-01-01", "dataset")])

    def test_repeated_titles_and_map_services_are_left_out(self):
        one = {"en": "Reefs"}
        self.answer("search", answer(dataset("a", title=one), dataset("b", title=one), dataset("c",
            title={"en": "View service (WMS): Reefs"}),
                                     dataset("d", title=None), dataset("e", id=3)))
        self.assertEqual(len(self.ask("coral reefs").items), 1)

    def test_a_country_is_a_filter_in_two_languages(self):
        for query, words, facets in (("coral reefs Spain", "coral AND reefs", '{"country": ["es"]}'),
                                     ("arrecifes de coral españoles", "arrecifes AND coral", '{"country": ["es"]}'),
                                     ("coral reefs European Union", "coral AND reefs", None),
                                     ("coral reefs Chicago", "coral AND reefs AND chicago", None)):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", answer(*[dataset(str(k)) for k in range(5)]))
                self.ask(query)
                sent = self.sent("search")[0]
                self.assertEqual((sent["q"], sent.get("facets")), ([words], [facets] if facets else None))

    def test_a_word_that_only_looks_like_a_country(self):
        for query in ("hungry reefs", "cypress reefs", "nail polish reefs", "New England reefs",
                      "British Columbia reefs"):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", answer())
                self.ask(query)
                self.assertNotIn("facets", self.sent("search")[0])

    def test_fewer_words_only_for_a_query_on_europe(self):
        for query, calls in (("coral reefs damage anchors Chicago", 1), ("coral reefs damage anchors Greece", 2),
                             ("reefs", 0)):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", answer())
                self.ask(query)
                self.assertEqual(len(self.t.requests), calls)

    def test_an_odd_row_does_not_lose_the_others(self):
        self.answer("search", answer(
            dataset("a", country=[{"label": "Spain"}]), dataset("b", publisher="Office"), dataset("c", title={"en": 3}),
            dataset("d", title=["x"]), dataset("e")))
        result = self.ask("coral reefs")
        self.assertEqual((result.outcome, [found["url"].rsplit("/", 1)[1] for found in result.items]),
                         ("ok", ["a", "b", "e"]))

    def test_whole_names_of_countries(self):
        for query, code in (("polonium reefs", None), ("Norwalk reefs", None), ("Spanish flu reefs", None),
                            ("French Guiana reefs", None), ("Guayana Francesa reefs", None), ("gripe española reefs",
                                None), ("New South Wales reefs", None),
                            ("Polonia reefs", "pl"), ("Norwegian reefs", "no"), ("French reefs", "fr"),
                            ("arrecifes polacos", "pl"), ("Northern Ireland reefs", "gb"), ("Irish reefs", "ie"),
                            ("arrecifes suecos", "se"), ("Italian reefs", "it"), ("Portuguese reefs", "pt")):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", answer())
                self.ask(query)
                self.assertEqual(self.sent("search")[0].get("facets"), ['{"country": ["%s"]}' % code] if code else None)
