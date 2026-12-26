"""Tests of program/lib/source_stackexchange.py. Every question here is invented."""

from __future__ import annotations

import connect
import source_stackexchange
from support.source_case import SourceCase


def question(number: int, title: str, **changes) -> dict:
    return dict({"link": "https://law.stackexchange.com/questions/%d/a" % number, "title": title, "tags": ["rent"],
                 "creation_date": 1700000000, "answer_count": 2, "score": 5, "content_license": "CC BY-SA 4.0",
                 "owner": {"display_name": "Brellin"}}, **changes)


class TestStackExchange(SourceCase):
    ID = "stack-exchange-api"

    def ask(self, query, *, n=connect.MAX_LEADS):
        """With the number of results that the program asks for."""
        return super().ask(query, n=n)

    def test_the_subject_of_the_query_chooses_the_sites(self):
        for query, sites in (("landlord deposit return", ["law"]), ("nginx rate limit", ["serverfault"]),
                             ("landlords and mortgages", ["law", "money"]), ("Postgres replication lag", ["dba"]),
                             ("invented thing", ["stackoverflow"])):
            with self.subTest(query=query):
                self.use(self.source)
                self.answer("search", {"items": []})
                self.assertEqual((self.ask(query).outcome, self.ask(query).items), ("ok", []))
                self.assertEqual(list(dict.fromkeys(row["site"][0] for row in self.sent("search"))), sites)

    def test_a_question_is_told_as_posts_of_users(self):
        self.answer("search", {"items": [question(1, "Landlord didn&#39;t return the deposit")], "quota_remaining": 200})
        items = self.ask("landlord deposit return deadline").items
        self.assertEqual(self.sent("search")[0], {"q": ["landlord deposit return"], "site": ["law"], "order": ["desc"],
                                                  "sort": ["relevance"], "answers": ["1"], "pagesize": ["30"]})
        self.assertEqual((items[0]["title"], items[0]["date"], items[0]["description"]), (
            "Landlord didn't return the deposit", "2023-11-14", "posts of users, answers: 2, score: 5, CC BY-SA 4.0"))
        self.assertNotIn("Brellin", str(items))

    def test_a_question_on_something_else_is_left_out(self):
        """The service also finds words in the answers. Without a site for the subject, three words are asked for."""
        self.answer("search", {"items": [question(1, "How to split a raster"), question(2, "Deposit of a landlord"),
                                         question(3, "Rent", tags=["landlord", "deposit", 7]), question(4, None)]})
        self.assertEqual([row["url"][-3:] for row in self.ask("landlord deposit return").items], ["2/a", "3/a"])
        self.use(self.source)
        self.answer("search", {"items": [question(1, "Coloured glass"), question(2, "Coloured glass bottles")]})
        self.assertEqual([row["url"][-3:] for row in self.ask("coloured glass bottles").items], ["2/a"])

    def test_the_pause_and_the_quota_of_the_service_are_kept(self):
        self.answer("search", {"items": [], "backoff": 12}, {"items": []})
        self.ask("landlord deposit return")
        self.assertEqual((len(self.t.requests), self.env.slept), (2, [12.0]))
        for limit in ({"backoff": 3600}, {"quota_remaining": 0}):
            with self.subTest(limit=limit):
                self.use(self.source)
                self.answer("search", dict(limit, items=[]))
                self.assertEqual((self.ask("landlord deposit return").outcome, len(self.t.requests)), ("rate-limited", 1))

    def test_the_pause_is_kept_when_the_search_has_its_leads(self):
        """The search stops at its last lead, before the module could read what comes after it."""
        full = [question(number, "Landlord and deposit") for number in range(9)]
        self.answer("search", {"items": full, "backoff": 12})
        self.assertEqual(len(self.ask("landlord deposit return").items), connect.MAX_LEADS)
        self.ask("landlord deposit return")
        self.assertEqual((len(self.t.requests), self.env.slept), (2, [12.0]))
        for limit in ({"backoff": 3600}, {"quota_remaining": 0}):
            with self.subTest(limit=limit):
                self.use(self.source)
                self.answer("search", dict(limit, items=full))
                self.assertEqual(len(self.ask("landlord deposit return").items), connect.MAX_LEADS)
                self.assertEqual((self.ask("landlord deposit return").outcome, len(self.t.requests)), ("over-budget", 1))

    def test_a_refusal_ends_the_requests(self):
        """A caller that asks too much gets status 400, with throttle_violation in the text."""
        self.answer("search", {"error_id": 502, "error_name": "throttle_violation"}, status=400)
        self.assertEqual(self.ask("landlord deposit return").outcome, "refused")
        self.assertEqual((self.ask("landlord deposit return").outcome, len(self.t.requests)), ("over-budget", 1))

    def test_no_word_leads_to_too_many_sites(self):
        self.assertLessEqual(len(source_stackexchange._sites("law tax linux database disease".split())), 2)
