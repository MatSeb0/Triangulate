"""Tests of program/lib/source_mediacloud.py. Every story, newspaper and key here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase

TOKEN = "invented-" + "token-" + "0123456789"
UNITED_STATES, SPAIN, ARGENTINA, JAPAN = "34412234", "34412356", "34412043", "34412056"


def story(number: int, title: object, *, site: object = None, **more) -> dict:
    site = site or "paper%d.example.org" % number
    return dict({"id": "a%d" % number, "title": title, "url": "https://%s/news/%d" % (site, number), "media_name": site, "media_url": site,
                 "publish_date": "2026-01-1%d" % number, "indexed_date": "2026-01-14 09:18:12.353173+00:00", "language": "en"}, **more)


class TestMediaCloud(SourceCase):
    ID = "mediacloud"

    def use(self, source, **changes) -> None:
        super().use(source, **changes)
        self.env.set_env("MEDIACLOUD_API_KEY", TOKEN)

    def found(self, *stories, query: str = "kelp harvest record", n: int = 8) -> list[str]:
        self.use(self.source)
        self.answer("stories", {"stories": list(stories), "pagination_token": None})
        return [item["url"].rsplit("/", 1)[1] for item in self.ask(query, n=n).items]

    def asked(self, query: str, language: str | None = None) -> list[dict]:
        """What is sent for a query that finds nothing."""
        self.use(self.source)
        self.answer("stories", {"stories": []})
        self.assertEqual(self.ask(connect.Query(query, language)).outcome, "ok")
        return [{name: values[0] for name, values in sent.items()} for sent in self.sent("stories")]

    def test_a_story_is_told_with_its_newspaper(self):
        self.answer("stories", {"stories": [story(1, "Kelp harvest breaks a record")]})
        item, = self.ask("kelp harvest record").items
        self.assertEqual((item["url"], item["title"], item["date"], item["description"], item["extract"]), (
            "https://paper1.example.org/news/1", "Kelp harvest breaks a record", "2026-01-11",
            "news story of paper1.example.org, language: en. Its text is not given here", None))

    def test_what_is_sent(self):
        first, second = self.asked("the best kelp harvest record of 12 boats", "en-GB")
        self.assertEqual(first, {
            "q": 'article_title:("kelp" OR "harvest") AND "kelp" AND "harvest" AND "record" AND language:en', "start": "2024-01-01",
            "end": "2026-01-15", "cs": "34412234,34412476,34412118,34412282", "page_size": "200"})
        self.assertEqual(second["q"], 'article_title:("kelp" OR "harvest") AND "kelp" AND "harvest" AND language:en')
        self.assertEqual(dict(self.t.requests[0]["headers"])["Authorization"], "Token " + TOKEN)
        self.assertEqual(self.env.slept, [self.source.entry["budget"]["min_interval_s"]])

    def test_the_press_of_the_country_that_is_named_comes_first(self):
        first, second = self.asked("Argentina cosecha de algas", "es")
        self.assertEqual((first["cs"], first["q"]), (ARGENTINA, 'article_title:("cosecha" OR "algas") AND "cosecha" AND "algas"'))
        self.assertEqual(second["cs"].split(",")[0], SPAIN)
        self.assertIn('"Argentina" AND "cosecha" AND "algas" AND language:es', second["q"])

    def test_a_country_is_known_without_its_accents_and_the_words_keep_theirs(self):
        first = self.asked("inflación España", "es")[0]
        self.assertEqual((first["cs"], first["q"]), (SPAIN, 'article_title:("inflación") AND "inflación"'))

    def test_a_country_of_another_language_or_alone_is_a_word_like_any_other(self):
        self.assertEqual([sent["cs"].split(",")[0] for sent in self.asked("Argentina kelp harvest", "en")], [UNITED_STATES] * 2)
        self.assertEqual([sent["q"] for sent in self.asked("Argentina", "es")], ['article_title:("Argentina") AND "Argentina" AND language:es'])

    def test_a_language_that_is_not_said_or_not_known(self):
        for language in (None, "xx"):
            sent = self.asked("kelp harvest", language)
            self.assertEqual([(one["cs"], "language:" in one["q"]) for one in sent], [("34412234,34412476,34412356,34412427", False)])
        self.assertEqual(self.asked("昆布 収穫", "ja")[0]["cs"], JAPAN)

    def test_the_years_of_the_query_are_the_dates(self):
        for query, start, end in (("kelp harvest 2019", "2019-01-01", "2019-12-31"), ("kelp harvest 2024-2026", "2024-01-01", "2026-01-15"),
                                  ("kelp harvest 2050", "2024-01-01", "2026-01-15"), ("kelp harvest 120199", "2024-01-01", "2026-01-15")):
            with self.subTest(query=query):
                sent = self.asked(query, "en")[0]
                self.assertEqual((sent["start"], sent["end"]), (start, end))

    def test_three_stories_make_a_second_request_needless(self):
        titles = ("Kelp harvest one", "Kelp harvest two", "Kelp harvest three")
        self.assertEqual(self.found(*(story(at, title) for at, title in enumerate(titles, 1))), ["1", "2", "3"])
        self.assertEqual(len(self.t.requests), 1)

    def test_the_titles_with_more_of_the_words_come_first(self):
        stories = (story(1, "Kelp at sea"), story(2, "Record kelp harvest"), story(3, "A harvest of kelp"), story(4, "Chess"))
        self.assertEqual(self.found(*stories), ["2", "3", "1"])

    def test_one_story_of_each_site_and_of_each_text(self):
        same = "Record kelp harvest surprises the whole northern coast this year"
        self.assertEqual(self.found(story(1, same), story(2, same + " | Paper Two"), story(3, "Kelp prices fall", site="paper1.example.org")), ["1"])
        stories = (story(1, "北海道の昆布収穫量が過去最高に／24年の海で"), story(2, "北海道の昆布収穫量が過去最高に ２４年の海で｜架空新聞"), story(3, "昆布の収穫が始まる"))
        self.assertEqual(self.found(*stories, query="昆布 収穫"), ["1", "3"])

    def test_a_row_of_another_form_costs_only_itself(self):
        self.assertEqual(self.found(None, story(1, None), story(2, 7), story(3, "Kelp harvest", media_name=None), story(4, "Kelp harvest", url=None),
                                    story(5, "Kelp record", publish_date=None)), ["5"])

    def test_another_form_and_a_refusal(self):
        for answer in ({"status": "error"}, {"stories": {}}, []):
            self.use(self.source)
            self.answer("stories", answer)
            self.assertEqual(self.ask("kelp harvest").outcome, "invalid-body")
        self.use(self.source)
        self.answer("stories", {"detail": "no"}, status=403)
        self.assertEqual((self.ask("kelp harvest").outcome, self.ask("kelp harvest").outcome, len(self.t.requests)), ("refused", "over-budget", 1))

    def test_without_words_or_without_the_key_nothing_is_sent(self):
        self.assertFalse(self.source.module.wants("what is it 2025"))
        self.env.set_env("MEDIACLOUD_API_KEY", None)
        self.assertEqual((self.ask("kelp harvest").outcome, self.t.requests), ("refused", []))
