"""Tests of program/lib/source_youtube.py. Every video, channel and number here is invented."""

from __future__ import annotations

import connect
import source_youtube
from support.source_case import SourceCase

KEY = "invented-key-of-a-test"
TEXT = "Two years with a glass kettle: the lid broke.\nhttps://kettles.example.org/test"


def number(count: int) -> str:
    return "kettle%05d" % count


def named(*counts: int) -> dict:
    """The answer of a search: only its numbers are used."""
    return {"items": [{"id": {"kind": "youtube#video", "videoId": number(count)}, "snippet": {"title": "cut"}} for count in counts]}


def video(count: int, title: str = "My glass kettle broke", description: str = TEXT, *, rating: dict | None = None, paid: bool = False,
          tags: tuple = (), **numbers) -> dict:
    return {"id": number(count), "snippet": {"title": title, "description": description, "channelTitle": "The Kettle Bench", "channelId": "UC-bench",
                                             "publishedAt": "2026-03-04T10:00:00Z", "liveBroadcastContent": "none", "tags": list(tags)},
            "contentDetails": {"duration": "PT1H4M6S", "contentRating": rating or {}}, "paidProductPlacementDetails": {"hasPaidProductPlacement": paid},
            "statistics": dict({"viewCount": "1128835", "likeCount": "13355", "commentCount": "2041"}, **numbers)}


class TestYouTube(SourceCase):
    ID = "youtube"

    def setUp(self) -> None:
        super().setUp()
        self.env.set_env(source_youtube.KEY_ENV, KEY)

    def found(self, *videos: dict, query: str = "glass kettle broke") -> list[str]:
        """The last figure of each video found."""
        self.use(self.source)
        self.answer("search", named(*range(1, len(videos) + 1)))
        self.answer("videos", {"items": list(videos)})
        return [row["url"][-1] for row in self.ask(query).items]

    def test_a_video_is_told_with_its_facts_and_its_words(self):
        self.answer("search", named(1))
        self.answer("videos", {"items": [video(1)]})
        row = self.ask("glass kettle broke").items[0]
        self.assertEqual((row["url"], row["title"], row["date"]), ("https://www.youtube.com/watch?v=kettle00001", "My glass kettle broke", "2026-03-04"))
        self.assertEqual(row["description"], "video of YouTube by The Kettle Bench, 1:04:06 long, 1,128,835 views, 13,355 likes, 2,041 comments. "
                         "Two years with a glass kettle: the lid broke. https://kettles.example.org/test")

    def test_what_is_sent(self):
        """One request of the hundred of a day, and one for the facts of all the videos; the key goes in a header."""
        self.answer("search", named(1, 2, 1))
        self.answer("videos", {"items": [video(1), video(2)]})
        self.ask(connect.Query("glass kettle broke", "pt-BR"))
        self.assertEqual(self.sent("search"), [{"part": ["snippet"], "type": ["video"], "q": ["glass kettle broke"], "maxResults": ["25"],
                                                "relevanceLanguage": ["pt"]}])
        self.assertEqual(self.sent("videos"), [{"part": [source_youtube.PARTS], "id": ["kettle00001,kettle00002"]}])
        for request in self.t.requests:
            self.assertEqual(self.t.header(request, "X-Goog-Api-Key"), KEY)
            self.assertNotIn(KEY, request["target"])
        self.assertNotIn(KEY, str(self.log))

    def test_without_the_key_nothing_is_asked(self):
        self.env.set_env(source_youtube.KEY_ENV, None)
        answer = self.ask("glass kettle broke")
        self.assertEqual((answer.outcome, answer.items, self.t.requests), ("closed", [], []))

    def test_a_run_takes_eight_searches(self):
        self.answer("search", named(1))
        self.answer("videos", {"items": [video(1)]})
        outcomes = [self.ask("glass kettle broke").outcome for _ in range(9)]
        self.assertEqual((outcomes, len(self.sent("search"))), (["ok"] * 8 + ["over-budget"], 8))

    def test_the_language_as_youtube_names_it(self):
        for asked, wanted in (("es", "es"), ("zh", "zh-Hans"), ("zh-TW", "zh-Hant"), ("zh_Hant", "zh-Hant"), ("fil", None), ("", None), (None, None)):
            self.assertEqual(source_youtube._language(asked), wanted, asked)

    def test_a_video_on_something_else_is_dropped(self):
        self.assertEqual(self.found(video(1, "Ten pots of the world", "A tour."), video(2), video(3, "It broke", "", tags=("Glass kettle",))), ["2", "3"])
        self.assertEqual(self.found(video(1, "Le verre", "Rien."), video(2, "Kettles", ""), query="kettle"), ["2"])

    def test_the_words_in_the_title_go_first(self):
        self.assertEqual(self.found(video(1, "Kitchen tour"), video(2, "A glass kettle"), video(3), video(4)), ["3", "4", "2", "1"])

    def test_a_video_for_accounts_is_dropped(self):
        """Its page would be closed."""
        self.assertEqual(self.found(video(1, rating={"ytRating": "ytAgeRestricted"}), video(2)), ["2"])

    def test_the_facts_that_a_video_does_not_have(self):
        bare = video(1, commentCount="0")
        del bare["statistics"]["likeCount"]
        bare["contentDetails"] = {"duration": "P0D"}
        bare["snippet"]["liveBroadcastContent"] = "live"
        self.assertEqual(source_youtube.facts(bare), "video of YouTube by The Kettle Bench, live now, 1,128,835 views, no comments, or closed")
        self.assertTrue(source_youtube.facts(video(1, paid=True)).endswith("2,041 comments, its author says that it holds paid promotion"))
        self.assertEqual([source_youtube._long(one) for one in ("PT58S", "P1DT2H", "PT", None, "x")],
                         ["0:00:58 long", "1 day, 2:00:00 long", None, None, None])

    def test_a_row_of_another_form_costs_only_itself(self):
        changes = ({"snippet": None}, {"snippet": {"title": 5}}, {"contentDetails": None}, {"statistics": {"viewCount": "many"}}, {"id": None})
        odd = [dict(video(count), **change) for count, change in enumerate(changes, 1)]
        self.assertEqual(self.found(*odd, video(6)), ["6"])
        self.use(self.source)
        self.answer("search", {"items": [{"id": "x"}, {"id": {"videoId": "too short"}}, {"id": {"channelId": "UC"}}, *named(1)["items"]]})
        self.answer("videos", {"items": [video(1)]})
        self.assertEqual((len(self.ask("glass kettle broke").items), self.sent("videos")[0]["id"]), (1, ["kettle00001"]))

    def test_an_answer_of_another_form_is_not_no_results(self):
        for first, second in (({"error": 1}, None), ([], None), (named(1), {"items": "x"}), (named(1), {})):
            self.use(self.source)
            self.answer("search", first)
            self.answer("videos", second)
            self.assertEqual(self.ask("glass kettle broke").outcome, "invalid-body")

    def test_no_videos(self):
        self.answer("search", {"items": []})
        answer = self.ask("glass kettle broke")
        self.assertEqual((answer.outcome, answer.items, len(self.t.requests)), ("ok", [], 1))
        self.assertEqual((self.ask("what is it").items, len(self.t.requests)), ([], 1))

    def test_the_end_of_the_searches_of_the_day_closes_it(self):
        self.answer("search", {"error": {"code": 403, "errors": [{"reason": "quotaExceeded"}]}}, status=403)
        self.assertEqual([self.ask("glass kettle broke").outcome for _ in range(2)], ["refused", "over-budget"])
        self.assertEqual(len(self.t.requests), 1)
