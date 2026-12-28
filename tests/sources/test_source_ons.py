"""Tests of program/lib/source_ons.py. Every page here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def page(uri: str, title: str, kind: str = "dataset_landing_page", day: str = "2031-01-16T00:00:00.000Z", edition: str = "",
         summary: str = "Counts by region.") -> dict:
    return {"type": kind, "uri": uri, "title": title, "release_date": day, "edition": edition, "summary": summary, "keywords": ["sea"]}


class TestOns(SourceCase):
    ID = "ons-uk"

    def found(self, *rows: object, query: str = "reef workers") -> list[str]:
        self.use(self.source)
        self.answer("search", {"items": list(rows)})
        return [row["title"] for row in self.ask(query).items]

    def test_a_dataset_is_told_with_its_last_release(self):
        self.answer("search", {"items": [page("/reefs/datasets/workers", "Reef workers")]})
        row = self.ask("reef workers in the UK").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://www.ons.gov.uk/reefs/datasets/workers", "Reef workers", "2031-01-16",
            "dataset of the ONS, last release 2031-01-16. Counts by region."))
        self.assertEqual(self.sent("search"), [{"q": ["reef workers"], "content_type": [kind], "limit": ["50"]} for kind in (
            "dataset_landing_page", "timeseries", "bulletin")])

    def test_each_kind_has_its_place(self):
        """A bulletin of each month would fill one list for all."""
        self.answer("search", {"items": [page("/d%d" % n, "Reef workers %d" % n) for n in range(3)]}, {"items": [page("/s", "Reef workers", "timeseries")]},
                    {"items": [page("/b/%d" % n, "Reef workers", "bulletin", edition=str(n)) for n in range(50)]})
        self.assertEqual([row["title"] for row in self.ask("reef workers").items], ["Reef workers 0", "Reef workers", "Reef workers, 0", "Reef workers 1", "Reef workers 2"])

    def test_the_day_is_that_of_london(self):
        self.answer("search", {"items": [page("/reefs/datasets/workers", "Reef workers", day="2031-07-15T23:00:00.000Z")]})
        self.assertEqual(self.ask("reef workers").items[0]["date"], "2031-07-16")

    def test_a_series_gives_the_address_of_its_figures(self):
        self.answer("search", {"items": [page("/reefs/timeseries/ab12/rf", "Reef workers", "timeseries", summary="")]})
        self.assertEqual(self.ask("reef workers").items[0]["description"], "series of the ONS, last release 2031-01-16, its table: "
                         "https://www.ons.gov.uk/generator?format=csv&uri=/reefs/timeseries/ab12/rf .")

    def test_of_a_bulletin_only_the_newest_edition_is_given(self):
        editions = [page("/reefs/bulletins/workers/%d" % year, "Reef workers", "bulletin", "%d-03-01T09:30:00.000Z" % year, str(year))
                    for year in (2029, 2031, 2030)]
        self.assertEqual(self.found(*editions), ["Reef workers, 2031"])

    def test_a_page_with_few_of_the_words_is_dropped_and_the_best_title_comes_first(self):
        """The service gives pages with any of the words."""
        self.assertEqual(self.found(page("/a", "Workers", summary="At the reef."), page("/b", "Sea", summary="Reef workers."), page("/c", "Workers"),
                                    page("/d", "Reef workers")), ["Reef workers", "Workers"])

    def test_a_row_of_another_form_costs_only_itself(self):
        good = page("/reefs", "Reef workers")
        odd = [dict(good, **{name: 7}) for name in ("type", "uri", "title", "release_date", "keywords")] + [dict(good, type="release"), 7, {}]
        self.assertEqual(self.found(*odd, good), ["Reef workers"])

    def test_a_query_with_only_the_country_asks_nothing(self):
        self.assertEqual((self.ask("United Kingdom").items, self.t.requests), ([], []))

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("search", {"results": []})
        self.assertEqual(self.ask("reef workers").outcome, "invalid-body")
