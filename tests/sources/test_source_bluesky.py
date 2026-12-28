"""Tests of program/lib/source_bluesky.py. Every post here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase


def post(number: int, text: str, *, author: dict | None = None, record: dict | None = None, **changes) -> dict:
    name = "brellin%d.example.org" % number
    return dict({"uri": "at://did:plc:abc%d/app.bsky.feed.post/3k%d" % (number, number), "likeCount": 4, "replyCount": 2, "labels": [],
                 "author": dict({"did": "did:plc:abc%d" % number, "handle": name, "displayName": "Brellin", "labels": []}, **author or {}),
                 "record": dict({"text": text, "createdAt": "2026-03-04T10:00:00.000Z", "langs": ["en"]}, **record or {})}, **changes)


class TestBluesky(SourceCase):
    ID = "bluesky"
    TEXT = "The kettle of glass broke in a week."

    def found(self, *posts: dict, query: str = "glass kettle broke") -> list[str]:
        self.use(self.source)
        self.answer("search", {"posts": list(posts)})
        return [row["url"].rsplit("/", 1)[1] for row in self.ask(query).items]

    def test_a_post_is_told_with_its_author_its_words_and_its_numbers(self):
        self.answer("search", {"posts": [post(1, self.TEXT)]})
        row = self.ask("glass kettle broke").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://bsky.app/profile/brellin1.example.org/post/3k1", "Brellin (@brellin1.example.org)", "2026-03-04",
            "likes: 4, replies: 2. " + self.TEXT))
        self.assertEqual(self.sent("search"), [{"q": ["glass kettle broke"], "limit": ["100"], "sort": ["top"]}])

    def test_a_post_that_quotes_another_says_so(self):
        """Its words may only answer those of the other, which the search does not give; the page of the post does."""
        quoted = {"$type": "app.bsky.embed.record", "record": {"uri": "at://did:plc:y/app.bsky.feed.post/9"}}
        for embed, said in ((quoted, True), ({"$type": "app.bsky.embed.recordWithMedia", "record": quoted, "media": {}}, True),
                            ({"$type": "app.bsky.embed.images", "images": []}, False), (7, False),
                            ({"$type": "app.bsky.embed.record", "record": {"uri": "at://did:plc:y/app.bsky.feed.generator/tides"}}, False)):
            with self.subTest(embed=embed):
                self.use(self.source)
                self.answer("search", {"posts": [post(1, self.TEXT, record={"embed": embed})]})
                self.assertEqual(self.ask("glass kettle broke").items[0]["description"],
                                 "likes: 4, replies: 2%s. " % (", it quotes another post" if said else "") + self.TEXT)

    def test_the_language_of_the_query(self):
        self.answer("search", {"posts": []})
        self.ask(connect.Query("hervidor vidrio roto", "es-AR"))
        self.assertEqual(self.sent("search")[0]["lang"], ["es"])

    def test_who_asked_not_to_be_shown_without_an_account_is_left_out(self):
        for mark in ("!no-unauthenticated", "!hide", "bot", "spam", "porn", "sexual"):
            with self.subTest(mark=mark):
                marks = [{"src": "did:plc:abc", "val": mark}]
                self.assertEqual(self.found(post(1, self.TEXT, author={"labels": marks}), post(2, self.TEXT, labels=marks),
                                            post(3, self.TEXT)), ["3k3"])
        self.assertEqual(self.found(post(1, self.TEXT, author={"labels": "unreadable"}), post(2, self.TEXT, author={"labels": [7]}),
                                    post(3, 7)), [])

    def test_a_post_on_something_else_is_left_out(self):
        """The service also finds words in the page that a post links to."""
        self.assertEqual(self.found(post(1, "Look at this"), post(2, "A glass of water broke"), post(3, self.TEXT)), ["3k3"])

    def test_words_that_name_no_subject_neither_ask_nor_count(self):
        """"The best way to clean a house is a deadline" holds three words of a question on floors."""
        for query, sent, off, on in (
                ("best way to clean a wooden floor", "clean wooden floor", "The best way to clean your house is a deadline.", "I clean the wooden floor with tea."),
                ("mejor forma de quitar manchas de vino", "quitar manchas vino", "La mejor forma de quitar el miedo.", "Para quitar manchas de vino, sal.")):
            with self.subTest(query=query):
                self.assertEqual(self.found(post(1, off), post(2, on), query=query), ["3k2"])
                self.assertEqual({row["q"][0] for row in self.sent("search")}, {sent})
        self.ask("best tips")                                # a query of such words alone is asked as it is
        self.assertEqual(self.sent("search")[-1]["q"], ["best tips"])

    def test_what_people_tell_comes_before_what_shops_say(self):
        link = {"embed": {"$type": "app.bsky.embed.external", "external": {"uri": "https://shop.example.org/"}}}
        facet = {"facets": [{"features": [{"$type": "app.bsky.richtext.facet#link", "uri": "https://shop.example.org/"}]}]}
        silent = {"likeCount": 0, "replyCount": 0}
        shop, shop_with_likes = post(1, self.TEXT, record=link, **silent), post(2, self.TEXT, record=facet)
        self.assertEqual(self.found(shop, shop_with_likes, post(3, self.TEXT, **silent), post(4, self.TEXT)), ["3k4", "3k2", "3k3", "3k1"])

    def test_one_post_of_each_author(self):
        same = {"did": "did:plc:abc1"}
        self.assertEqual(self.found(post(1, self.TEXT), post(2, self.TEXT, author=same), post(3, self.TEXT)), ["3k1", "3k3"])

    def test_a_long_query_is_shortened(self):
        self.answer("search", {"posts": []})
        self.ask("glass kettle broke after a week of use")
        self.assertEqual([row["q"][0] for row in self.sent("search")], [
            "glass kettle broke after week", "glass kettle broke after", "glass kettle broke"])

    def test_only_an_address_of_a_post(self):
        """An account whose name leads nowhere is known by its number."""
        self.assertEqual(self.found(post(1, self.TEXT, uri="at://did:plc:abc1/app.bsky.feed.repost/3k1"), post(2, self.TEXT, uri=7),
                                    post(3, self.TEXT, author={"handle": "a/../b"})), [])
        self.use(self.source)
        self.answer("search", {"posts": [post(1, self.TEXT, author={"handle": "handle.invalid", "displayName": None})]})
        row = self.ask("glass kettle broke").items[0]
        self.assertEqual((row["url"], row["title"]), ("https://bsky.app/profile/did:plc:abc1/post/3k1", "(@handle.invalid)"))
