"""Tests of program/lib/source_pubmed.py. Every work here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def row(title: str, doi: str | None = None, **changes) -> dict:
    ids = [{"idtype": "pubmed", "value": "1"}] + ([{"idtype": "doi", "value": doi}] if doi else [])
    return dict({"title": title, "articleids": ids, "pubdate": "2025 Jun 18", "sortpubdate": "2025/06/18 00:00", "source": "Reef J",
                 "pubtype": ["Journal Article", "Systematic Review"]}, **changes)


class TestPubMed(SourceCase):
    ID = "ncbi-eutilities"

    def test_numbers_then_titles_in_the_order_of_the_search(self):
        self.answer("search", {"esearchresult": {"idlist": ["30", "20", "10", "x&db=gene", 5, "40"]}})
        self.answer("summary", {"result": {"uids": ["10"], "10": row("Reef divers and coral", pubtype=["Retracted Publication"]),
                                           "20": row("Stroke in cities", "10.5555/no"), "40": {"error": "cannot get"},
                                           "30": row("Coral reef counts.", "10.5555/Reef.1")}})
        items = self.ask("coral reef counts").items
        self.assertEqual([(one["locator_kind"], one["locator"], one["url"], one["date"], one["description"]) for one in items], [
            ("doi", "10.5555/reef.1", "https://pubmed.ncbi.nlm.nih.gov/30/", "2025-06-18",
             "Journal Article, Systematic Review, Reef J"),
            ("url", "https://pubmed.ncbi.nlm.nih.gov/10/", "https://pubmed.ncbi.nlm.nih.gov/10/", "2025-06-18",
             "Retracted Publication, Reef J")])
        self.assertEqual(self.sent("search")[0], {"db": ["pubmed"], "term": ["coral reef counts"], "retmax": ["20"],
                                                  "sort": ["relevance"], "retmode": ["json"]})
        self.assertEqual(self.sent("summary")[0]["id"], ["30,20,10,40"])

    def test_no_day_that_the_journal_does_not_state(self):
        """sortpubdate gives 2020/10/01 for October of 2020 and may give any day for a bare year."""
        for text, day in (("2020 Oct", "2020-10"), ("2020", "2020"), ("2020 Oct-Dec", "2020"), ("2020 Winter", "2020"),
                          ("2020 Oct 1-15", "2020-10"), ("2020 Oct 5", "2020-10-05"), ("Autumn", None), (None, None), (7, None)):
            with self.subTest(text=text):
                self.use(self.source)
                self.answer("search", {"esearchresult": {"idlist": ["1"]}})
                self.answer("summary", {"result": {"1": row("Coral reef counts", pubdate=text, sortpubdate="2020/10/01 00:00")}})
                self.assertEqual([one["date"] for one in self.ask("coral reef counts").items], [day])

    def test_an_odd_row_does_not_lose_the_others(self):
        good = row("Coral reef counts")
        odd = [row("Coral reef one", articleids=7), row("Coral reef two", pubtype="Review"), row({"a": 1}), 3, None, ["x"]]
        self.answer("search", {"esearchresult": {"idlist": [str(k) for k in range(8)]}})
        self.answer("summary", {"result": dict({str(k): one for k, one in enumerate(odd)}, **{"7": good})})
        result = self.ask("coral reef counts")
        self.assertEqual((result.outcome, [one["title"] for one in result.items]), ("ok", ["Coral reef two", "Coral reef counts"]))

    def test_a_study_that_is_free_whole_says_where(self):
        self.answer("search", {"esearchresult": {"idlist": ["1", "2"]}})
        ids = lambda value: [{"idtype": "pubmed", "value": "1"}, {"idtype": "pmc", "value": value}]  # noqa: E731
        self.answer("summary", {"result": {"1": row("Coral reef counts", articleids=ids("PMC7654000")), "2": row("Counts of coral reef", articleids=ids("x/../1"))}})
        self.assertEqual([one["description"] for one in self.ask("coral reef counts").items], [
            "the whole study is free: https://pmc.ncbi.nlm.nih.gov/articles/PMC7654000/, Journal Article, Systematic Review, Reef J",
            "Journal Article, Systematic Review, Reef J"])

    def test_nothing_found_asks_for_no_titles(self):
        self.answer("search", {"esearchresult": {"idlist": []}})
        result = self.ask("coral reef counts divers")
        self.assertEqual((result.outcome, result.items, self.sent("summary")), ("ok", [], []))
        self.assertEqual([one["term"] for one in self.sent("search")], [["coral reef counts divers"], ["coral reef counts"]])

    def test_no_contact_is_sent(self):
        self.answer("search", {"esearchresult": {"idlist": []}})
        self.ask("coral reef")
        for name in ("email", "tool", "api_key"):
            self.assertNotIn(name, self.sent("search")[0])
