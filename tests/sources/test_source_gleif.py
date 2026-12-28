"""Tests of program/lib/source_gleif.py. Every company here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def company(number: int, name: str, *, category: str = "GENERAL", form: str | None = None, status: str = "ACTIVE", others: tuple = (),
            parent: str | None = None) -> dict:
    links = {"lei-record": parent} if parent else {"reporting-exception": "https://api.gleif.org/x"}
    return {"id": "9999%016d" % number, "attributes": {
        "entity": {"legalName": {"name": name}, "otherNames": [{"name": other} for other in others], "transliteratedOtherNames": [],
                   "legalAddress": {"country": "NO"}, "legalForm": {"id": "8888", "other": form}, "status": status, "category": category,
                   "registeredAs": "77-%d" % number},
        "registration": {"status": "LAPSED", "lastUpdateDate": "2031-02-03T07:00:00Z"}}, "relationships": {"direct-parent": {"links": links}}}


class TestGleif(SourceCase):
    ID = "gleif"

    def found(self, *rows: object, query: str = "Brellin Kelp") -> list[str]:
        self.use(self.source)
        self.answer("records", {"data": list(rows)})
        return [row["title"] for row in self.ask(query).items]

    def test_a_company_is_told_with_its_country_its_number_and_its_parent(self):
        self.answer("records", {"data": [company(1, "BRELLIN KELP AS", others=("Brellin Tang",), parent="https://api.gleif.org/p")]})
        row = self.ask("Brellin Kelp").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://api.gleif.org/api/v1/lei-records/99990000000000000001", "BRELLIN KELP AS", "2031-02-03",
            "company, NO, active, number 77-1 in its national register, its entry here is lapsed, parent: https://api.gleif.org/p, "
            "also called Brellin Tang"))

    def test_only_the_name_is_sent(self):
        self.answer("records", {"data": []})
        self.ask("annual revenue of the company Brellin Kelp Holding")
        self.assertEqual(self.sent("records"), [
            {"filter[entity.names]": ["Brellin Kelp Holding"], "page[size]": ["50"]}, {"filter[entity.names]": ["Brellin Kelp"], "page[size]": ["50"]}])

    def test_what_belongs_to_a_person_is_dropped(self):
        rows = [company(1, "Mr A Brellin Kelp"), company(2, "Brellin Kelp Settlement"), company(3, "The Brellin Kelp Family Trust"),
                company(4, "Brellin Kelp", category="SOLE_PROPRIETOR"), company(5, "Brellin Kelp 1990", form="TRUST"),
                company(6, "Brellin Kelp Ltd", others=("Mrs B Brellin Kelp",))]
        self.assertEqual(self.found(*rows, company(7, "Brellin Kelp Fund", category="FUND", form="Unit trust")), ["Brellin Kelp Fund"])

    def test_a_company_that_is_called_as_a_person_stays(self):
        names = ["Dr. Brellin Kelp GmbH", "Mr. Brellin Kelp Group Limited", "MS&AD Brellin Kelp", "Bank for Brellin Kelp Settlements", "Trustees of Brellin Kelp University"]
        self.assertEqual(sorted(self.found(*[company(number, name) for number, name in enumerate(names, 1)], company(9, "Brellin Kelp", form="REAL ESTATE INVESTMENT TRUST"),
                                           company(10, "Dr. A Brellin Kelp"), company(11, "Brellin Kelp", form="e.K."))), sorted([*names, "Brellin Kelp"]))

    def test_the_name_is_sent_first_as_it_was_written(self):
        for query in ("AT&T", "1&1", "Country Garden"):
            self.assertEqual(self.found(company(1, query + " AS"), company(2, "Garden T AS"), query=query), [query + " AS"])
            self.assertEqual(self.sent("records")[0]["filter[entity.names]"], [query])

    def test_a_name_without_every_word_is_dropped(self):
        self.assertEqual(self.found(company(1, "Brellin Cod"), company(2, "Tang", others=("Brellin Kelp",))), ["Tang"])

    def test_the_active_ones_and_the_nearest_name_come_first(self):
        self.assertEqual(self.found(company(1, "Brellin Kelp", status="INACTIVE"), company(2, "Brellin Kelp Holding"), company(3, "Brellin Kelp AS")),
                         ["Brellin Kelp AS", "Brellin Kelp Holding", "Brellin Kelp"])

    def test_a_row_of_another_form_costs_only_itself(self):
        good = company(1, "Brellin Kelp AS")
        odd = [dict(good, **{name: 7}) for name in ("id", "attributes", "relationships")] + [7, {}, company(2, "Brellin Kelp", category="OTHER")]
        self.assertEqual(self.found(*odd, good), ["Brellin Kelp AS"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("records", {"items": []})
        self.assertEqual(self.ask("Brellin Kelp").outcome, "invalid-body")
