"""Tests of program/lib/source_nhtsa.py. Every complaint here is invented."""

from __future__ import annotations

import source_nhtsa
from support.source_case import SourceCase


def models(*names: str) -> dict:
    return {"count": len(names), "results": [{"modelYear": "2019", "make": "HONDA", "model": name} for name in names]}


def complaint(number: int, words: str, **changes) -> dict:
    return dict({"odiNumber": number, "summary": words, "components": "ELECTRICAL SYSTEM", "dateComplaintFiled": "03/04/2026",
                 "vin": "1XXXX00X0XX"}, **changes)


def complaints(*rows: dict) -> dict:
    return {"count": len(rows), "results": list(rows)}


class TestNhtsa(SourceCase):
    ID = "nhtsa"
    TEXT = "The battery drains when the car is parked for two days."
    PAGE = "https://api.nhtsa.gov/complaints/odinumber?odinumber="

    def found(self, *rows: dict, query: str = "2019 Honda CR-V battery") -> list[str]:
        self.use(self.source)
        self.answer("models", models("CR-V"))
        self.answer("complaints", complaints(*rows))
        return [row["url"].removeprefix(self.PAGE) for row in self.ask(query).items]

    def test_a_complaint_is_told_with_its_car_and_its_words(self):
        self.answer("models", models("CR-V"))
        self.answer("complaints", complaints(complaint(11, self.TEXT)))
        row = self.ask("2019 Honda CR-V battery").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            self.PAGE + "11", "2019 HONDA CR-V: ELECTRICAL SYSTEM", "2026-03-04", "complaint of an owner, not checked. " + self.TEXT))
        self.assertEqual(self.sent("models"), [{"modelYear": ["2019"], "make": ["HONDA"], "issueType": ["c"]}])
        self.assertEqual(self.sent("complaints"), [{"make": ["HONDA"], "model": ["CR-V"], "modelYear": ["2019"]}])

    def test_only_a_query_with_a_year_and_a_make_is_for_it(self):
        for query, wanted in (("2019 Honda CR-V battery", True), ("battery of a chevy Bolt 2019", True), ("2019 Land Rover Defender", True),
                              ("Honda CR-V battery", False), ("2019 battery prices", False), ("model 20195 Honda", False),
                              ("2020 smart lock battery problems", False), ("2015 mini split heat pump noise", False), ("2015 Mini Cooper clutch", True),
                              ("2019 Ram 1500 gearbox", True), ("2021 Genesis car battery", True)):
            self.assertEqual(source_nhtsa.wants(query), wanted, query)

    def test_the_model_is_the_one_that_the_query_names(self):
        listed = ["CIVIC SEDAN SI", "CIVIC SEDAN", "CR-V", "CR-V", "CR-V HYBRID", "MODEL 3", "MODEL Y", "GRAND CHEROKEE", "CHEROKEE", " "]
        for query, wanted in (("crv", ["CR-V", "CR-V HYBRID"]), ("CR V hybrid", ["CR-V HYBRID"]), ("Civic", ["CIVIC SEDAN", "CIVIC SEDAN SI"]),
                              ("Model Y", ["MODEL Y"]), ("grand cherokee", ["GRAND CHEROKEE"]), ("Accord", [])):
            self.assertEqual(source_nhtsa._models(query, listed), wanted, query)

    def test_a_car_that_is_not_listed_has_no_complaints(self):
        self.answer("models", models("ACCORD"))
        got = self.ask("2019 Honda CR-V battery")
        self.assertEqual((got.outcome, got.items, self.sent("complaints")), ("ok", [], []))

    def test_the_fault_is_looked_for_in_every_complaint(self):
        """A model may have more of them than the rows that are read of a common answer."""
        other = [complaint(number, "The paint peels.", components="STRUCTURE") for number in range(100, 700)]
        self.assertEqual(self.found(*other, complaint(11, self.TEXT)), ["11"])

    def test_a_car_with_thousands_of_complaints(self):
        """Those with the most faults: the answer is over the limit of the others."""
        self.assertEqual(self.found(*[complaint(number, "The paint peels. " * 60, components="STRUCTURE") for number in range(100, 2600)], complaint(11, self.TEXT)), ["11"])

    def test_the_nearest_comes_first_and_without_a_fault_all_stay(self):
        rows = (complaint(12, "The battery died."), complaint(11, self.TEXT))
        self.assertEqual(self.found(*rows, query="2019 Honda CR-V battery drain problems"), ["11", "12"])
        self.assertEqual(self.found(*rows, query="complaints of owners of the 2019 Honda CR V"), ["12", "11"])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [complaint(12, self.TEXT, **{name: None}) for name in ("odiNumber", "summary", "components", "dateComplaintFiled")]
        self.assertEqual(self.found(*odd, {}, complaint(11, self.TEXT)), ["11"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("models", {"message": "x"})
        self.assertEqual(self.ask("2019 Honda CR-V").outcome, "invalid-body")
        self.use(self.source)
        self.answer("models", models("CR-V"))
        self.answer("complaints", {"results": {}})
        self.assertEqual(self.ask("2019 Honda CR-V").outcome, "invalid-body")

    def test_a_service_that_does_not_answer_in_time_is_down(self):
        self.answer("models", models("CR-V"))
        self.answer("complaints", status=504)
        self.assertEqual(self.ask("2019 Honda CR-V").outcome, "down")
