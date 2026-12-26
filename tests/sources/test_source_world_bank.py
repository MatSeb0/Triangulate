"""Tests of program/lib/source_world_bank.py. The series here are invented; the countries are real names."""

from __future__ import annotations

import source_world_bank
from support.source_case import SourceCase

HEAD = {"page": 1, "pages": 1}
HEAD_OF_THREE = {"page": 1, "pages": 3}


def series(*pairs) -> list:
    return [HEAD, [{"id": code, "name": name, "sourceNote": "Note of " + name} for code, name in pairs]]


def countries(**names) -> list:
    rows = [{"iso2Code": iso, "name": name, "region": {"id": "LCN"}} for iso, name in names.items()]
    return [HEAD, rows + [{"iso2Code": "1W", "name": "World", "region": {"id": "NA"}},
                          {"iso2Code": "ZH", "name": "Africa Eastern", "region": {"id": "NA"}}]]


class TestWorldBank(SourceCase):
    ID = "world-bank"

    def setUp(self) -> None:
        super().setUp()
        source_world_bank._lists.clear()
        self.addCleanup(source_world_bank._lists.clear)
        self.answer("countries", countries(AR="Argentina", GN="Guinea", GW="Guinea-Bissau", TR="Turkiye",
                                           US="United States", KR="Korea, Rep."))
        self.answer("countries_es", countries(AR="Argentina", US="Estados Unidos"))
        self.answer("indicators", series(("RE.EF.MA", "Reef workers, male (% of men)"), ("RE.EF.TO",
            "Reef workers, total (% of all workers)"),
                                         ("RE.PC", "Reefs per capita")), series(), series())
        self.answer("indicators_es", series(("RE.ES", "Arrecifes de coral per cápita (cantidad)")), series(), series())

    def urls(self, query: str) -> list:
        return [found["url"].split("/v2/country/")[1] for found in self.ask(query).items]

    def test_a_series_is_its_table_of_values_the_whole_first(self):
        items = self.ask("reef worker rate Argentina 2024").items
        self.assertEqual([found["url"] for found in items], [
            "https://api.worldbank.org/v2/country/AR/indicator/RE.EF.TO?format=json&per_page=500",
            "https://api.worldbank.org/v2/country/AR/indicator/RE.EF.MA?format=json&per_page=500"])
        self.assertEqual((items[0]["title"], items[0]["description"]), (
            "Reef workers, total (% of all workers): Argentina (World Bank)",
            "Note of Reef workers, total (% of all workers)"))

    def test_the_countries_of_the_query(self):
        for query, where in (("reef workers Guinea-Bissau", "GW"), ("reef workers Guinea", "GN"),
                             ("reef workers Turkey", "TR"),
                             ("reef workers in the U.S.", "US"), ("reef workers South Korea", "KR"), ("reef workers",
                                 "all")):
            with self.subTest(query=query):
                self.assertEqual(self.urls(query)[0].split("/")[0], where)
        self.assertIn("mrnev=1", self.urls("reef workers")[0])

    def test_the_common_name_of_a_country_that_the_bank_calls_otherwise(self):
        self.use(self.source)
        self.answer("countries", countries(SK="Slovak Republic", HK="Hong Kong SAR, China", KG="Kyrgyz Republic", LA="Lao PDR", SY="Syrian Arab Republic"))
        self.answer("indicators", series(("RE.PC", "Reefs per capita")))
        for name, where in (("Slovakia", "SK"), ("Hong Kong", "HK"), ("Kyrgyzstan", "KG"), ("Laos", "LA"), ("Syria", "SY")):
            with self.subTest(name=name):
                self.assertEqual(self.urls("reefs per capita " + name)[0].split("/")[0], where)

    def test_spanish_when_english_has_not_every_word(self):
        self.assertEqual(self.urls("arrecifes per cápita Argentina"), ["AR/indicator/RE.ES?format=json&per_page=500"])

    def test_a_query_that_no_series_answers(self):
        for query in ("best treatment of migraine", "reef painters union history", "Argentina 2024", "statistics"):
            with self.subTest(query=query):
                result = self.ask(query)
                self.assertEqual((result.outcome, result.items), ("ok", []))

    def test_the_lists_are_read_once(self):
        for _ in range(3):
            self.ask("reef workers")
        self.assertEqual(len(self.t.requests), 2)

    def test_a_list_that_fails_is_not_kept(self):
        self.use(self.source)
        self.answer("countries", [HEAD, []])
        self.assertEqual(self.ask("reef workers").outcome, "invalid-body")
        self.assertEqual(source_world_bank._lists, {})

    def test_every_page_that_the_list_says_it_has(self):
        """Four pages today would lose series if the number were fixed at three; a wild number stops at a cap."""
        for pages, asked in ((4, 4), (10 ** 6, source_world_bank.MAX_PAGES), (None, 1), (True, 1)):
            with self.subTest(pages=pages):
                source_world_bank._lists.clear()
                self.use(self.source)
                self.answer("countries", countries(AR="Argentina"))
                self.answer("indicators", *[[{"pages": pages}, series(("RE.P%d" % k, "Reef divers %d" % k))[1]]
                                            for k in range(asked)])
                self.assertEqual(len(self.ask("reef divers", n=3).items), min(3, asked))
                self.assertEqual(len(self.sent("indicators")), asked)

    def test_a_run_resumed_ten_times_has_calls_left(self):
        self.use(self.source)
        self.answer("countries", countries(AR="Argentina"))
        self.answer("countries_es", countries(AR="Argentina"))
        for name in ("indicators", "indicators_es"):
            self.answer(name, [HEAD_OF_THREE, series(("RE.PC", "Reefs per capita"))[1]])
        for _ in range(10):
            source_world_bank._lists.clear()     # each command is a process of its own
            self.assertEqual(self.ask("migraine treatment").outcome, "ok")

    def test_an_odd_row_does_not_lose_the_others(self):
        self.use(self.source)
        odd = [{"iso2Code": "XA", "name": "Odd", "region": None}, {"iso2Code": 3, "name": "Odd",
                                                                   "region": {"id": "LCN"}}, None]
        self.answer("countries", [HEAD, odd + countries(AR="Argentina")[1]])
        self.answer("indicators", [HEAD, [None, {"id": None, "name": "x"}, {"id": "RE.XX", "name": None}]
                                   + series(("RE.EF", "Reef workers"))[1]])
        self.assertEqual(self.urls("reef workers Argentina"), ["AR/indicator/RE.EF?format=json&per_page=500"])
