"""Tests of program/lib/source_thehackernews.py. Every article here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase


def article(name: str, title: str, summary: str = "", **changes) -> dict:
    return dict({"title": {"$t": title}, "summary": {"$t": summary}, "published": {"$t": "2026-08-12T23:47:00.002+05:30"},
                 "link": [{"rel": "replies", "href": "http://thehackernews.com/feeds/1"},
                          {"rel": "alternate", "href": "http://thehackernews.com/2026/08/%s.html" % name}]}, **changes)


class TestTheHackerNews(SourceCase):
    ID = "the-hacker-news"

    def ask(self, query, *, n=connect.MAX_LEADS):
        """With the number of results that the program asks for."""
        return super().ask(query, n=n)

    def test_the_articles_with_most_words_of_the_query_come_first(self):
        """The site gives the newest articles with any of the words."""
        self.answer("search", {"feed": {"entry": [
            article("recap", "Weekly recap", "A backdoor of Brellin and more"), article("other", "A flaw in a router"),
            article("late", "Weekly recap", "x" * 400 + " Brellin backdoor"),
            article("main", "Brellin backdoor found in packages")]}})
        items = self.ask("Brellin backdoor packages").items
        self.assertEqual([(row["url"], row["date"]) for row in items], [
            ("https://thehackernews.com/2026/08/main.html", "2026-08-12"),
            ("https://thehackernews.com/2026/08/recap.html", "2026-08-12")])
        self.assertEqual(self.sent("search")[0], {"q": ["Brellin backdoor packages"], "alt": ["json"], "max-results": ["50"]})
        self.assertEqual(len(self.sent("search")), 2)

    def test_only_a_question_on_security_is_for_it(self):
        for query, wanted in (("Brellin ransomware payments", True), ("supply-chain attacks 2026", True),
                              ("is CVE-2031-10001 exploited", True), ("X API prices", False),
                              ("Panama Canal drought", False), ("", False)):
            with self.subTest(query=query):
                self.assertIs(connect._wants(self.source, query), wanted)

    def test_nothing_on_the_subject(self):
        """The feed leaves the list out when nothing is found."""
        self.answer("search", {"feed": {"title": {"$t": "Invented"}}})
        self.assertEqual((self.ask("housing prices zoning").outcome, self.ask("housing prices").items), ("ok", []))

    def test_only_a_page_of_the_site(self):
        self.answer("search", {"feed": {"entry": [
            article("a", "Brellin backdoor", link=[{"rel": "alternate", "href": "http://evil.example.org/a"}]),
            article("b", "Brellin backdoor", link="http://thehackernews.com/b"), article("c", "Brellin backdoor", link=[7])]}})
        self.assertEqual(self.ask("Brellin backdoor").items, [])
