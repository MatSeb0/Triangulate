"""Tests of program/lib/source_owid.py. Every chart here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def chart(slug: str, title: str, subtitle: str = "Measured in tonnes.", places: tuple = ("Brellin", "Norland")) -> dict:
    return {"title": title, "subtitle": subtitle, "source": "Reef Office (2031)", "type": "chart", "availableEntities": list(places),
            "updatedAt": "2031-02-03T08:00:00.000Z", "url": "https://ourworldindata.org/grapher/" + slug}


class TestOurWorldInData(SourceCase):
    ID = "our-world-in-data"

    def found(self, *rows: object, query: str = "kelp harvest") -> list[str]:
        self.use(self.source)
        self.answer("search", {"results": list(rows)})
        return [row["title"] for row in self.ask(query).items]

    def test_a_chart_is_told_with_the_address_of_its_table(self):
        self.answer("search", {"results": [chart("kelp-harvest", "Kelp harvest"), chart("sea?item=kelp&unit=t", "Kelp harvest, all")]})
        rows = self.ask("kelp harvest").items
        self.assertEqual((rows[0]["url"], rows[0]["title"], rows[0]["date"], rows[0]["description"]), (
            "https://ourworldindata.org/grapher/kelp-harvest", "Kelp harvest", "2031-02-03",
            "chart, its table: https://ourworldindata.org/grapher/kelp-harvest.csv . Source: Reef Office (2031). Measured in tonnes."))
        self.assertIn(" https://ourworldindata.org/grapher/sea.csv?item=kelp&unit=t ", rows[1]["description"])

    def test_a_long_query_is_cut(self):
        self.answer("search", {"results": []})
        self.ask("how much kelp harvest per person in Brellin since the storms")
        self.assertEqual(self.sent("search")[0], {"q": ["much kelp harvest per person"], "type": ["charts"], "hitsPerPage": ["20"]})
        self.assertEqual([row["q"][0] for row in self.sent("search")][1:], ["much kelp harvest", "much kelp"])

    def test_a_country_of_the_chart_counts_but_is_not_enough(self):
        self.assertEqual(self.found(chart("kelp", "Kelp"), chart("cod", "Cod"), query="kelp Brellin"), ["Kelp"])
        self.assertEqual(self.found(chart("kelp", "Kelp", places=("Norland",)), query="kelp Brellin"), [])

    def test_a_row_of_another_form_costs_only_itself(self):
        good = chart("kelp-harvest", "Kelp harvest")
        odd = [dict(good, url=7), dict(good, url="https://elsewhere.example.org/kelp"), dict(good, title=None), 7]
        self.assertEqual(self.found(*odd, good), ["Kelp harvest"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("search", {"hits": []})
        self.assertEqual(self.ask("kelp harvest").outcome, "invalid-body")
