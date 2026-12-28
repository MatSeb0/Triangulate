"""Tests of program/lib/source_lemmy.py. Every comment here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase


def comment(number: int, words: str, *, on: str = "What broke at home?", site: str = "forum.example.org", bot: bool = False) -> dict:
    return {"comment": {"id": number, "content": words, "published": "2026-03-04T10:00:00.123456Z",
                        "ap_id": "https://%s/comment/7%d" % (site, number)},
            "post": {"id": 90, "name": on}, "community": {"name": "kitchens"}, "creator": {"name": "brellin", "bot_account": bot},
            "counts": {"score": 12}}


def discussion(number: int, name: str, words: str | None = None, *, comments: int = 9) -> dict:
    return {"post": {"id": number, "name": name, "body": words, "published": "2026-02-03T10:00:00Z",
                     "ap_id": "https://forum.example.org/post/%d" % number},
            "community": {"name": "kitchens"}, "creator": {"name": "brellin", "bot_account": False},
            "counts": {"score": 3, "comments": comments}}


class TestLemmy(SourceCase):
    ID = "lemmy"
    TEXT = "My glass kettle broke in a week."

    def found(self, *comments: dict, posts: tuple = (), query: str = "glass kettle broke") -> list[str]:
        self.use(self.source)
        self.answer("search", {"comments": list(comments), "posts": list(posts)})
        return [row["url"] for row in self.ask(query).items]

    def test_a_comment_is_told_with_its_discussion_and_its_words(self):
        self.answer("search", {"comments": [comment(1, self.TEXT)], "posts": []})
        row = self.ask("glass kettle broke").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://forum.example.org/comment/71", "What broke at home?", "2026-03-04",
            "comment of a user in kitchens, votes: 12. " + self.TEXT))

    def test_a_search_is_one_request_of_three_words(self):
        """The site asks for a minute between two."""
        self.answer("search", {"comments": [], "posts": []})
        self.assertEqual(self.ask("which glass kettle broke after a week").items, [])
        self.assertEqual(self.sent("search"), [{"q": ["glass kettle broke"], "type_": ["All"], "sort": ["TopAll"], "limit": ["50"]}])
        self.ask("steel kettle")
        self.assertEqual(self.env.slept, [60.0])

    def test_the_words_are_sent_with_their_own_letters_and_the_subject_first(self):
        """The service compares letters: "Fußboden" is not found as "fussboden"."""
        self.answer("search", {"comments": [comment(1, "Der Fußboden ist kalt.")], "posts": []})
        self.assertEqual(len(self.ask("Fußboden kalt").items), 1)
        self.ask("best way to clean a wooden floor")
        self.assertEqual([row["q"][0] for row in self.sent("search")], ["Fußboden kalt", "clean wooden floor"])

    def test_the_words_that_were_not_sent_drop_no_comment(self):
        told = self.TEXT + " Something else." * 30 + " Then my glass lid, the stove, the tea and the week went by."
        for query in ("glass kettle broke", "glass kettle broke stove tea week lid"):
            self.assertEqual(self.found(comment(1, told), query=query), ["https://forum.example.org/comment/71"])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [dict(comment(2, self.TEXT), **{name: value}) for name in ("counts", "creator", "post", "comment", "community") for value in (None, 7)]
        away = comment(3, self.TEXT)
        away["comment"]["ap_id"] = "https://["
        self.assertEqual(self.found(*odd, away, comment(1, self.TEXT), posts=(dict(discussion(5, "My glass kettle broke"), counts={}),
                                                                              discussion(6, "My glass kettle broke"))),
                         ["https://forum.example.org/comment/71", "https://forum.example.org/post/6"])

    def test_a_query_without_words_asks_nothing(self):
        self.assertEqual((self.ask("what is it").items, self.t.requests), ([], []))

    def test_the_words_must_stand_together(self):
        """The service finds them anywhere in a comment, and inside other words."""
        far = "A glass of water. " + "Something else. " * 30 + "The kettle. " + "Something else. " * 30 + "It broke."
        inside = "My eyeglasses and the teakettle broke."
        self.assertEqual(self.found(comment(1, far), comment(2, inside), comment(3, self.TEXT)), ["https://forum.example.org/comment/73"])

    def test_the_passage_with_the_words_is_what_is_shown(self):
        self.answer("search", {"comments": [comment(1, "Something else. " * 60 + self.TEXT + " Another matter." * 60)], "posts": []})
        shown = self.ask("glass kettle broke").items[0]["description"]
        self.assertIn(self.TEXT, shown)
        self.assertLess(len(shown), connect.MAX_DESCRIPTION_CHARS)

    def test_a_discussion_on_the_subject_comes_first(self):
        self.assertEqual(self.found(comment(1, self.TEXT), comment(2, self.TEXT, on="Which glass kettle?"), comment(3, self.TEXT)), [
            "https://forum.example.org/comment/7%d" % number for number in (2, 1, 3)])

    def test_the_discussions_come_after_the_comments(self):
        posts = (discussion(5, "My glass kettle broke"), discussion(6, "Glass kettle", "It broke."), discussion(7, "Glass kettle"),
                 discussion(8, "My glass kettle broke", comments=1))
        self.assertEqual(self.found(comment(1, self.TEXT), posts=posts), [
            "https://forum.example.org/comment/71", "https://forum.example.org/post/5", "https://forum.example.org/post/6"])

    def test_what_was_written_on_a_site_that_closed_is_read_in_the_copy_of_this_one(self):
        for site in ("lemm.ee", "kbin.social"):
            self.assertEqual(self.found(comment(1, self.TEXT, site=site)), ["https://lemmy.world/comment/1"])

    def test_what_a_program_writes_is_left_out(self):
        self.assertEqual(self.found(comment(1, self.TEXT, bot=True)), [])
