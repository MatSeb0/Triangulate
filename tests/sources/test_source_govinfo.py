"""Tests of program/lib/source_govinfo.py. Every document here is invented."""

from __future__ import annotations

import json

from support.source_case import SourceCase

KEY = "invented-key-0123456789"


def document(kind: str, package: str, title: str = "Glass kettle", part: str | None = None, *, text: bool = True, **changes) -> dict:
    links = dict({"pdfLink": "https://api.govinfo.gov/x/pdf"}, **({"txtLink": "https://api.govinfo.gov/x/htm"} if text else {}))
    return dict({"title": title, "packageId": package, "granuleId": part, "dateIssued": "2031-02-04", "collectionCode": kind, "download": links}, **changes)


class TestGovInfo(SourceCase):
    ID = "govinfo"

    def setUp(self) -> None:
        super().setUp()
        self.env.set_env("DATA_GOV_API_KEY", KEY)

    def found(self, *others: dict, courts: tuple = (), query: str = "glass kettle", n: int = 9) -> list:
        self.use(self.source)
        self.answer("search", {"results": list(others)}, {"results": list(courts)})
        return self.ask(query, n=n).items

    def asked(self) -> list[str]:
        return [json.loads(r["body"])["query"].partition(" and ")[2] for r in self.t.requests]

    def many(self, number: int) -> list[dict]:
        return [document("CRPT", "CRPT-190hrpt%d" % k, "Glass kettle %d" % k) for k in range(number)]

    def test_each_kind_with_the_address_that_opens(self):
        rows = self.found(document("BILLS", "BILLS-190hr7ih", "Glass Kettle Act"),
                          document("CFR", "CFR-2031-title90-vol2", "Glass kettle lids.", "CFR-2031-title90-vol2-sec70-12"),
                          document("CPRT", "CPRT-190HPRT7", "Glass kettle print", text=False),
                          courts=(document("USCOURTS", "USCOURTS-xyd-1_31-cv-00007", "Brellin v. Kettle", "USCOURTS-xyd-1_31-cv-00007-2", text=False),))
        self.assertEqual([(row["url"].partition("/pkg/")[2], row["title"], row["description"]) for row in rows], [
            ("BILLS-190hr7ih/html/BILLS-190hr7ih.htm", "Glass Kettle Act", "bill, as introduced, BILLS-190hr7ih"),
            ("CFR-2031-title90-vol2/pdf/CFR-2031-title90-vol2-sec70-12.pdf", "90 CFR 70.12, Glass kettle lids.",
             "Code of Federal Regulations, the rules in force, CFR-2031-title90-vol2-sec70-12"),
            ("CPRT-190HPRT7/pdf/CPRT-190HPRT7.pdf", "Glass kettle print", "document of a committee of the Congress, CPRT-190HPRT7"),
            ("USCOURTS-xyd-1_31-cv-00007/pdf/USCOURTS-xyd-1_31-cv-00007-2.pdf", "Brellin v. Kettle",
             "decision of a federal court, USCOURTS-xyd-1_31-cv-00007-2")])
        self.assertEqual((rows[0]["date"], rows[0]["url"].partition("/content")[0]), ("2031-02-04", "https://www.govinfo.gov"))

    def test_what_is_sent(self):
        self.found(*self.many(6), courts=tuple(self.many(3)), query="the U.S. glass kettle lids 2031 section 230 of law")
        self.assertEqual(self.asked(), ["(glass near/5 kettle) and lids and section"] * 2)
        body = json.loads(self.t.requests[0]["body"])
        self.assertEqual((body["pageSize"], body["offsetMark"], body["sorts"]), (36, "*", [{"field": "score", "sortOrder": "DESC"}]))
        self.assertNotIn("FR or", body["query"].replace("CFR or", ""))
        self.assertIn("collection:(USCOURTS)", json.loads(self.t.requests[1]["body"])["query"])
        self.assertTrue(all(dict(r["headers"])["X-Api-Key"] == KEY and KEY.encode() not in r["body"] for r in self.t.requests))

    def test_a_number_names_a_section_and_a_year_does_not(self):
        for query, sent in (("section 230 immunity", "(section near/5 230) and immunity"), ("kettle law 2031", "(kettle near/5 law)"), ("kettle", "(kettle)")):
            with self.subTest(query=query):
                self.found(*self.many(6), courts=tuple(self.many(3)), query=query)
                self.assertEqual(self.asked(), [sent] * 2)

    def test_fewer_words_only_when_all_give_little(self):
        self.answer("search", {"results": self.many(1)}, {"results": self.many(6)}, {"results": self.many(3)})
        self.ask("glass kettle lids", n=9)
        self.assertEqual(self.asked(), ["(glass near/5 kettle) and lids", "(glass near/5 kettle)", "(glass near/5 kettle) and lids"])

    def test_the_subject_in_the_title_comes_first(self):
        rows = self.found(document("CHRG", "CHRG-190hhrg1", "Lids"), document("CHRG", "CHRG-190hhrg2", "Glass"), document("CHRG", "CHRG-190hhrg3"))
        self.assertEqual([row["url"][-5] for row in rows], ["3", "2", "1"])

    def test_of_a_bill_the_last_text_and_of_a_case_one_decision(self):
        case = [document("USCOURTS", "USCOURTS-xyd-1", "Brellin v. Kettle", "USCOURTS-xyd-1-%d" % k, text=False) for k in (4, 5)]
        rows = self.found(document("BILLS", "BILLS-190hr7ih"), document("BILLS", "BILLS-190hr7enr", dateIssued="2031-05-06"),
                          document("BILLS", "BILLS-190hr7eh", dateIssued="2031-03-04"), courts=tuple(case))
        self.assertEqual([row["url"].rpartition("/")[2] for row in rows], ["BILLS-190hr7enr.htm", "USCOURTS-xyd-1-4.pdf"])
        self.assertIn("as passed by both chambers", rows[0]["description"])

    def test_a_row_of_another_form_costs_only_itself(self):
        good = document("CRPT", "CRPT-190hrpt1")
        odd = [dict(good, **{name: value}) for name in ("title", "packageId", "dateIssued", "collectionCode", "download") for value in (None, 7)]
        self.assertEqual(len(self.found(*odd, dict(good, packageId="../x"), dict(good, collectionCode="FR"), good)), 1)

    def test_without_the_key_or_a_subject_nothing_is_asked(self):
        self.assertEqual((self.ask("what is it in the U.S.").items, self.t.requests), ([], []))
        self.env.set_env("DATA_GOV_API_KEY", None)
        self.assertEqual((self.ask("glass kettle").outcome, self.t.requests), ("no-key", []))

    def test_another_form_and_a_refusal(self):
        self.answer("search", {"message": "x"})
        self.assertEqual(self.ask("glass kettle").outcome, "invalid-body")
        self.use(self.source)
        self.answer("search", {}, status=403)
        self.assertEqual((self.ask("glass kettle").outcome, self.ask("glass kettle").outcome, len(self.t.requests)), ("refused", "over-budget", 1))
