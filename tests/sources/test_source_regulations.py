"""Tests of program/lib/source_regulations.py. Every comment, name and docket here is invented."""

from __future__ import annotations

import json

from support.source_case import SourceCase

KEY = "invented-key-0123456789"
TEXT = "The glass kettle limits would close our two kilns."


def found(number: int, words: str = "a <mark><em>glass</em></mark> <mark><em>kettle</em></mark>&hellip;&nbsp;under the limits", **changes) -> dict:
    return {"id": "KTL-2031-0007-%04d" % number, "type": "comments", "attributes": dict(
        {"agencyId": "KTL", "title": "Comment %d" % number, "postedDate": "2031-02-04T05:00:00Z", "withdrawn": False,
         "highlightedContent": "%s %d" % (words, number)}, **changes)}


def comment(text: str | None = TEXT, *, title: str = "Comment submitted by Brellin Kilns Ltd", **changes) -> dict:
    return {"data": {"attributes": dict({"agencyId": "KTL", "title": title, "postedDate": "2031-02-04T05:00:00Z", "comment": text, "subtype": None,
                                         "organization": None, "firstName": None, "lastName": None, "category": None}, **changes)}}


class TestRegulations(SourceCase):
    ID = "regulations"

    def setUp(self) -> None:
        super().setUp()
        self.env.set_env("DATA_GOV_API_KEY", KEY)

    def one(self, answer: dict, *, query: str = "glass kettle limits") -> dict:
        self.use(self.source)
        self.answer("comments", {"data": [found(1)]})
        self.answer("comment", answer)
        item, = self.ask(query).items
        return item

    def test_a_comment_of_an_organization(self):
        item = self.one(comment("Dear agency,<br/>" + TEXT))
        self.assertEqual((item["url"], item["title"], item["date"], item["description"], item["extract"]), (
            "https://www.regulations.gov/comment/KTL-2031-0007-0001", "Comment of Brellin Kilns Ltd on KTL-2031-0007", "2031-02-04",
            "public comment to KTL, signed by an organization. Dear agency, " + TEXT, "Dear agency,\n" + TEXT))

    def test_what_is_sent(self):
        self.answer("comments", {"data": [found(1)]})
        self.answer("comment", comment())
        self.ask("public comments on U.S. glass kettles limits rule")
        self.assertEqual([r["target"].partition("?")[0] for r in self.t.requests], ["/v4/comments", "/v4/comments/KTL-2031-0007-0001"])
        self.assertEqual(self.sent("comments")[0], {"filter[searchTerm]": ["glass kettles limits"], "page[size]": ["50"]})
        self.assertTrue(all(dict(r["headers"])["X-Api-Key"] == KEY and KEY not in r["target"] for r in self.t.requests))

    def test_without_the_key_nothing_is_asked(self):
        self.env.set_env("DATA_GOV_API_KEY", None)
        self.assertEqual((self.ask("glass kettle").outcome, self.t.requests), ("no-key", []))

    def test_a_query_without_a_subject_asks_nothing(self):
        self.assertEqual((self.ask("public comments on the proposed rule").items, self.t.requests), ([], []))

    def test_the_name_of_a_person_is_taken_out(self):
        for more in (dict(title="Comment from Orla Quenby"), dict(title="My view", firstName="Orla", lastName="Quenby"),
                     dict(title="Comment from Orla Quenby", organization="Self"),
                     dict(title="My view", firstName="Orla", lastName="Quenby", organization="Orla Quenby")):
            with self.subTest(more=more):
                item = self.one(comment(TEXT + " So says Orla M. Quenby.<br/>Sincerely,<br/>O. Quenby<br/>Kiln Town", **more))
                self.assertEqual((item["title"], item["extract"]), ("Comment that names no organization on KTL-2031-0007", TEXT + " So says [name]."))
                self.assertIn("one opinion", item["description"])
        for text, more in ((TEXT + "<br/>Orla Quenby<br/>Kiln Town, OH", dict(title="Anonymous Comment")), (TEXT + "<br/>- Ms. Quenby", dict(title="Comment from Quenby, Orla")),
                           (TEXT + " Orla Quenby", dict(title="A view", organization="Orla Quenby")), (TEXT + " My husband Tom Quenby agrees.", dict(title="Comment from Orla Quenby")),
                           ("I am Orla Quenby and I drink tea. " + TEXT, dict(title="Tea"))):
            with self.subTest(text=text):
                item = self.one(comment(text, **more))
                self.assertNotIn("Quenby", json.dumps(item))
                self.assertIn(TEXT, item["extract"])
        self.assertEqual(self.one(comment("My name is Orla Quenby and I drink tea. " + TEXT, title="Tea"))["extract"],
                         "My name is [name] and I drink tea. " + TEXT)

    def test_addresses_and_telephones_are_taken_out(self):
        item = self.one(comment(TEXT + " Write to kiln@brellin.example.org or 12 Old Kiln Road, or call (555) 010-0199. It costs 1,200,000 dollars."))
        self.assertEqual(item["extract"], TEXT + " Write to [contact] or [contact], or call [contact]. It costs 1,200,000 dollars.")

    def test_who_signs_as_the_agency_says_it(self):
        for more, who in ((dict(title="A view", organization="Quenby Tea Trust"), "Quenby Tea Trust"),
                          (dict(title="Comment submitted by Brellin", subtype="Company/Organization Comment"), "Brellin")):
            with self.subTest(who=who):
                self.assertEqual(self.one(comment(**more))["title"], "Comment of %s on KTL-2031-0007" % who)
        self.assertIn("to KTL, from: Kiln Industry. ", self.one(comment(category="Kiln Industry - K0007"))["description"])

    def test_of_an_attached_file_the_passages_are_kept(self):
        item = self.one(comment("See attached."))
        self.assertEqual(item["extract"], "See attached.\na glass kettle\nunder the limits 1")
        self.assertIn("with passages of its attached file", item["description"])

    def test_what_is_not_on_the_subject_or_was_sent_twice_is_not_opened(self):
        self.answer("comments", {"data": [
            found(1, "a glass lamp under the limits"), found(2, withdrawn=True), found(3, highlightedContent=None),
            found(4, "a glass kettle limits " * 9), found(5, "a glass kettle limits " * 9), {"id": 7}, dict(found(6), attributes=3)]})
        self.answer("comment", comment())
        self.assertEqual([row["url"][-4:] for row in self.ask("glass kettle limits").items], ["0004"])
        self.assertEqual(len(self.t.requests), 2)

    def test_at_most_eight_are_opened(self):
        self.answer("comments", {"data": [found(k, "%d glass kettle limits" % k) for k in range(12)]})
        self.answer("comment", comment())
        self.assertEqual((len(self.ask("glass kettle limits", n=10).items), len(self.t.requests)), (8, 9))

    def test_a_comment_of_another_form_or_gone_costs_only_itself(self):
        self.answer("comments", {"data": [found(k, "%d glass kettle limits" % k) for k in range(4)]})
        self.answer("comment", {"data": None}, {"data": {"attributes": 7}})
        self.answer("comment", status=404)
        self.answer("comment", comment())
        result = self.ask("glass kettle limits")
        self.assertEqual((result.outcome, [row["url"][-4:] for row in result.items]), ("ok", ["0003"]))

    def test_another_form_and_a_refusal(self):
        self.answer("comments", {"errors": []})
        self.assertEqual(self.ask("glass kettle").outcome, "invalid-body")
        self.use(self.source)
        self.answer("comments", {}, status=403)
        self.assertEqual((self.ask("glass kettle").outcome, self.ask("glass kettle").outcome, len(self.t.requests)), ("refused", "over-budget", 1))
