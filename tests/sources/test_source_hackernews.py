"""Tests of program/lib/source_hackernews.py. Every story here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase


def story(number: int, title: str, **changes) -> dict:
    return dict({"objectID": str(number), "title": title, "url": "https://reefs.example.org/%d" % number, "points": 40,
                 "num_comments": 9, "created_at": "2026-03-04T10:00:00Z", "author": "brellin"}, **changes)


class TestHackerNews(SourceCase):
    ID = "hacker-news-api"

    def ask(self, query, *, n=connect.MAX_LEADS):
        """With the number of results that the program asks for."""
        return super().ask(query, n=n)

    def test_a_story_gives_its_page_and_its_discussion(self):
        self.answer("search", {"hits": [story(1, "Passkeys and account recovery")]}, {"hits": []})
        items = self.ask("passkeys account recovery").items
        self.assertEqual([(row["url"], row["date"]) for row in items], [
            ("https://reefs.example.org/1", None), ("https://news.ycombinator.com/item?id=1", "2026-03-04")])
        self.assertEqual([row["description"] for row in items], [
            "linked from Hacker News, points: 40, comments: 9", "discussion among users, points: 40, comments: 9"])
        self.assertEqual(self.sent("search")[0], {
            "query": ["passkeys account recovery"], "tags": ["story"], "restrictSearchableAttributes": ["title"],
            "numericFilters": ["points>=3"], "hitsPerPage": ["20"]})

    def test_a_story_without_talk_or_without_a_page(self):
        self.answer("search", {"hits": [story(1, "Account recovery", num_comments=2),
                                        story(2, "Ask: account recovery", num_comments=1, url=None)]}, {"hits": []})
        self.assertEqual([row["url"] for row in self.ask("account recovery").items],
                         ["https://reefs.example.org/1", "https://news.ycombinator.com/item?id=2"])

    def test_a_long_query_is_shortened(self):
        self.answer("search", {"hits": []})
        self.ask("who maintains the compression library after the backdoor of 2024")
        self.assertEqual([row["query"][0] for row in self.sent("search")], [
            "maintains compression library after", "maintains compression library", "maintains compression"])
