"""Tests of program/lib/source_tavily.py. Every page here is invented, and so is the key."""

from __future__ import annotations

import json

from support.source_case import SourceCase

TOKEN = "invented-" + "token-" + "0123456789"
WHOLE = "Kettles at home.\nMine broke in a week.\n\nSo did the second."


def row(number: int, **more) -> dict:
    return dict({"url": "https://forum.example.org/t/%d" % number, "title": "Kettle %d" % number, "score": 0.6,
                 "content": "Mine broke in a week. [...] So did the second.", "raw_content": WHOLE,
                 "published_date": "Tue, 04 Mar 2025 17:00:00 GMT"}, **more)


class TestTavily(SourceCase):
    ID = "tavily"

    def use(self, source, **changes) -> None:
        super().use(source, **changes)
        self.env.set_env("TAVILY_API_KEY", TOKEN)

    def one(self, **more) -> dict:
        self.use(self.source)
        self.answer("search", {"results": [row(1, **more)]})
        return self.ask("glass kettle broke").items[0]

    def body(self, query: str) -> dict:
        self.use(self.source)
        self.answer("search", {"results": []})
        self.assertEqual((self.ask(query, n=7).outcome, len(self.t.requests)), ("ok", 1))
        return json.loads(self.t.requests[0]["body"])

    def test_a_page_is_shown_by_its_pieces_and_its_extract_is_the_text(self):
        item = self.one()
        self.assertEqual((item["url"], item["title"], item["date"], item["seen"]), ("https://forum.example.org/t/1", "Kettle 1", "2025-03-04", None))
        self.assertEqual(item["description"], "Mine broke in a week. [...] So did the second.")
        self.assertEqual(item["extract"], "Kettles at home.\nMine broke in a week.\nSo did the second.")

    def test_a_piece_from_further_on_is_kept_and_parted(self):
        item = self.one(content="Mine broke\nin a week. [...] The third lasted. [...] And the fourth.")
        self.assertEqual(item["extract"], "The third lasted.\n[...]\nAnd the fourth.\n[...]\nKettles at home.\nMine broke in a week.\nSo did the second.")

    def test_a_page_without_one_of_the_two_texts(self):
        self.assertEqual(self.one(raw_content=None)["extract"], "Mine broke in a week.\n[...]\nSo did the second.")
        self.assertEqual(self.one(content=None)["description"], "Kettles at home. Mine broke in a week. So did the second.")
        item = self.one(content=7, raw_content=["x"])
        self.assertEqual((item["description"], item["extract"]), (None, None))

    def test_the_basic_search_is_asked_with_the_key_and_no_answer(self):
        self.assertEqual(self.body("ガラス ケトル 割れた"), {
            "query": "ガラス ケトル 割れた", "max_results": 7, "search_depth": "basic", "chunks_per_source": 3, "include_raw_content": "text",
            "include_published_date": True})
        self.assertEqual(dict(self.t.requests[0]["headers"])["Authorization"], "Bearer " + TOKEN)

    def test_the_sites_go_in_their_fields(self):
        for query, words, sites in (
                ("glass kettle site:forum.example.org", "glass kettle", {"include_domains": ["forum.example.org"]}),
                ("site:https://Forum.example.org/tea/ glass kettle", "glass kettle", {"include_domains": ["forum.example.org/tea"]}),
                ("glass kettle (site:.gov OR site:example.org) -site:b.example.org", "glass kettle",
                 {"include_domains": ["*.gov", "example.org"], "exclude_domains": ["b.example.org"]}),
                ("steel OR glass kettle, on-site: help", "steel OR glass kettle, on-site: help", {})):
            with self.subTest(query=query):
                sent = self.body(query)
                self.assertEqual((sent["query"], {name: sent[name] for name in sent if name.endswith("_domains")}), (words, sites))

    def test_a_query_without_words_is_not_for_it(self):
        wants = self.source.module.wants
        self.assertEqual([wants(query) for query in ("site:example.org", "what is it", "kettle site:example.org")], [False, False, True])

    def test_without_the_key_nothing_is_sent(self):
        self.env.set_env("TAVILY_API_KEY", None)
        self.assertEqual((self.ask("glass kettle").outcome, self.t.requests), ("refused", []))

    def test_a_day_of_another_form_is_dropped(self):
        for day in (None, 7, "", "soon", "Tue, 45 Mar 2025 17:00:00 GMT"):
            with self.subTest(day=day):
                self.assertIsNone(self.one(published_date=day)["date"])

    def test_a_row_of_another_form_costs_only_itself(self):
        self.answer("search", {"results": [None, "x", row(1, url="https://archive.today/x"), row(2, url="http://192.168.0.1/"), row(3, url=None), row(4)]})
        self.assertEqual([item["url"] for item in self.ask("kettle").items], ["https://forum.example.org/t/4"])

    def test_another_form_and_a_plan_that_is_spent(self):
        for answer in ({"detail": "x"}, {"results": {}}, []):
            self.use(self.source)
            self.answer("search", answer)
            self.assertEqual(self.ask("kettle").outcome, "invalid-body")
        self.use(self.source)
        self.answer("search", {"detail": {"error": "limit"}}, status=432)
        self.assertEqual((self.ask("kettle").outcome, self.ask("kettle").outcome, len(self.t.requests)), ("refused", "over-budget", 1))
