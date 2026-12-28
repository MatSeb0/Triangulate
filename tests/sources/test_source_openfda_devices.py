"""Tests of program/lib/source_openfda_devices.py. Every report here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def report(number: int, words: str, *, device: dict | None = None, **changes) -> dict:
    return dict({"mdr_report_key": str(number), "date_received": "20260304", "event_type": "Malfunction", "report_source_code": "Voluntary report",
                 "device": [dict({"brand_name": "Brellin Warm", "generic_name": "THERMOMETER, FOREHEAD", "manufacturer_d_name": "Brellin Ltd"},
                                 **(device or {}))],
                 "mdr_text": [{"text_type_code": "Additional Manufacturer Narrative", "text": "Nothing was returned."},
                              {"text_type_code": "Description of Event or Problem", "text": words}]}, **changes)


NONE = {"error": {"code": "NOT_FOUND", "message": "No matches found!"}}


class TestOpenfdaDevices(SourceCase):
    ID = "openfda-devices"
    TEXT = "The forehead reading was low while my son had a fever."
    PAGE = "https://api.fda.gov/device/event.json?search=mdr_report_key:"

    def found(self, *rows: dict, query: str = "forehead thermometer reading") -> list[str]:
        self.use(self.source)
        self.answer("events", {"results": list(rows)}, {"results": []})
        return [row["url"].removeprefix(self.PAGE) for row in self.ask(query).items]

    def test_a_report_is_told_as_a_report(self):
        self.answer("events", {"results": [report(5, "The forehead reading\\was low.")]}, {"results": []})
        row = self.ask("forehead thermometer reading").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            self.PAGE + "5", "Brellin Warm, Brellin Ltd", "2026-03-04",
            "voluntary report, not proof of the cause, event: Malfunction. The forehead reading was low."))

    def test_every_word_is_asked_for_first_among_what_people_sent(self):
        self.answer("events", {"results": []})
        self.ask("X-ray thermometers")
        fields = "(device.brand_name:%s OR device.generic_name:%s OR mdr_text.text:%s)"
        words = " AND ".join([fields % (("x",) * 3), fields % (("ray",) * 3), fields % (("thermometer*",) * 3)])
        named = " AND (device.brand_name:x OR device.generic_name:x OR device.brand_name:ray OR device.generic_name:ray)"
        sent = self.sent("events")
        self.assertEqual([row["search"][0] for row in sent[:2]], [words + named + ' AND report_source_code:"Voluntary report"', words + named])
        self.assertEqual((sent[0]["sort"], sent[0]["limit"], len(sent)), (["date_received:desc"], ["25"], 4))

    def test_nothing_found_is_not_a_failure(self):
        self.answer("events", NONE, status=404)
        got = self.ask("forehead thermometer")
        self.assertEqual((got.outcome, got.items, len(self.sent("events"))), ("ok", [], 2))
        self.use(self.source)
        self.answer("events", b"gone", status=404)
        self.assertEqual(self.ask("forehead thermometer").outcome, "not-found")

    def test_the_same_words_are_given_once_and_the_nearest_first(self):
        self.assertEqual(self.found(report(5, "The forehead strap broke."), report(6, self.TEXT), report(7, self.TEXT), report(6, "Another.")), ["6", "5"])

    def test_a_report_without_words_or_on_something_else_is_dropped(self):
        away = report(6, "The strap broke.", device={"generic_name": "WATCH"})
        self.assertEqual(self.found(report(5, " "), away, report(7, self.TEXT)), ["7"])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [dict(report(6, self.TEXT), **{name: value})
               for name in ("mdr_report_key", "date_received", "device", "mdr_text", "report_source_code") for value in (None, 7, [])]
        self.assertEqual(self.found(*odd, {}, report(5, self.TEXT)), ["5"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("events", {"meta": {}})
        self.assertEqual(self.ask("forehead thermometer").outcome, "invalid-body")
