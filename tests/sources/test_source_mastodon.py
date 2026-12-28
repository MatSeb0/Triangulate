"""Tests of program/lib/source_mastodon.py. Every post and account here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def post(number: int, words: str, *, who: str = "brellin", account: dict | None = None, **changes) -> dict:
    return dict({"id": str(number), "content": words, "created_at": "2026-03-04T10:00:00.000Z", "reblog": None, "sensitive": False,
                 "visibility": "public", "card": None, "favourites_count": 2, "replies_count": 1,
                 "url": "https://social.example.org/@%s/9%d" % (who, number),
                 "account": dict({"acct": who + "@social.example.org", "display_name": "Brellin", "bot": False, "indexable": True,
                                  "discoverable": True, "group": False, "note": "<p>I like kettles</p>"}, **(account or {}))}, **changes)


class TestMastodon(SourceCase):
    ID = "mastodon"
    TEXT = "Our #HeatPump makes a loud noise at night."
    PAGE = "https://mastodon.social/api/v1/statuses/"

    def found(self, *posts: dict, query: str = "heat pump noise") -> list[str]:
        self.use(self.source)
        self.answer("tag", list(posts), [])
        return [row["url"].removeprefix(self.PAGE) for row in self.ask(query).items]

    def tags(self) -> list[str]:
        return [row["target"].split("?")[0].rsplit("/", 1)[1] for row in self.t.requests]

    def test_a_post_is_told_with_its_author_and_its_words(self):
        self.answer("tag", [post(1, '<p>Our <a href="https://social.example.org/tags/%s">#<span>HeatPump</span></a> is</p><p>loud &amp; its noise<br>stays</p>'
                                 % ("x" * 200))], [])
        row = self.ask("heat pump noise").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            self.PAGE + "1", "Brellin (@brellin@social.example.org)", "2026-03-04",
            "post of a user, likes: 2, replies: 1. Our #HeatPump is loud & its noise stays"))

    def test_the_tags_are_the_first_words_joined_and_then_alone(self):
        self.answer("tag", [])
        self.assertEqual(self.ask("best heat-pump noise at night").items, [])
        self.assertEqual(self.tags(), ["heatpumpnoise", "heatpump", "noise"])
        self.assertEqual(self.sent("tag"), [{"limit": ["40"]}] * 3)

    def test_enough_posts_end_the_search(self):
        self.answer("tag", [post(1, self.TEXT), post(2, self.TEXT, who="tovik")])
        self.assertEqual(len(self.ask("heat pump noise", n=2).items), 2)
        self.assertEqual(self.tags(), ["heatpump"])

    def test_a_query_without_words_asks_nothing(self):
        self.assertEqual((self.ask("what is it").items, self.t.requests), ([], []))

    def test_a_post_holds_other_words_than_the_tag(self):
        self.assertEqual(self.found(post(1, "A new #HeatPump came today."), post(2, self.TEXT)), ["2"])

    def test_who_did_not_agree_is_left_out(self):
        for wish in ({"indexable": False}, {"indexable": None}, {"discoverable": False}, {"noindex": True}, {"bot": True}, {"group": True},
                     {"note": "<p>#NoBots please</p>"}, {"note": "no-index"}):
            with self.subTest(wish=wish):
                self.assertEqual(self.found(post(1, self.TEXT, account=wish), post(2, self.TEXT, who="tovik")), ["2"])
        self.assertEqual(self.found(post(1, self.TEXT, account={"discoverable": None})), ["1"])

    def test_what_is_not_a_post_of_its_own_for_all_is_left_out(self):
        for change in ({"reblog": {"id": "7"}}, {"sensitive": True}, {"visibility": "unlisted"},
                       {"card": {"url": "https://shop.example.org/"}, "favourites_count": 0, "replies_count": 0}):
            with self.subTest(change=change):
                self.assertEqual(self.found(post(1, self.TEXT, **change)), [])

    def test_one_author_gives_one_post_and_the_nearest_comes_first(self):
        self.assertEqual(self.found(post(1, self.TEXT), post(2, self.TEXT), post(3, self.TEXT + " The neighbours complain.", who="tovik"),
                                    query="heat pump noise neighbours"), ["3", "1"])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [dict(post(2, self.TEXT), **{name: value}) for name in ("id", "content", "account") for value in (None, 7, "../x")]
        self.assertEqual(self.found(*odd, {}, post(1, self.TEXT)), ["1"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("tag", {"error": "This method requires an authenticated user"})
        self.assertEqual(self.ask("heat pump noise").outcome, "invalid-body")
