"""Tests of program/lib/source_keenable.py. Every page here is invented."""

from __future__ import annotations

import json

import net
from support.source_case import SourceCase


def row(number: int, **more) -> dict:
    return dict({"id": "s.%d" % number, "title": "Kettle %d" % number, "url": "https://forum.example.org/t/%d" % number,
                 "snippet": "Mine broke in a week.\n\nSo did the second.", "published_at": "2025-03-04T18:38:22Z",
                 "acquired_at": "2026-02-03T05:41:47Z"}, **more)


class TestKeenable(SourceCase):
    ID = "keenable"

    def test_a_page_comes_with_its_extract_and_its_two_days(self):
        self.answer("search", {"results": [row(1)]})
        item, = self.ask("glass kettle broke site:forum.example.org").items
        self.assertEqual((item["url"], item["title"], item["date"], item["seen"]), (
            "https://forum.example.org/t/1", "Kettle 1", "2025-03-04", "2026-02-03"))
        self.assertEqual(item["description"], "Mine broke in a week. So did the second.")
        self.assertEqual(item["extract"], "Mine broke in a week.\nSo did the second.")

    def test_the_words_go_whole_in_one_post_with_the_name_of_the_program(self):
        self.answer("search", {"results": []})
        self.assertEqual((self.ask("ガラス ケトル site:forum.example.org", n=7).outcome, len(self.t.requests)), ("ok", 1))
        sent = self.t.requests[0]
        self.assertEqual(json.loads(sent["body"]), {"query": "ガラス ケトル site:forum.example.org", "max_results": 7, "snippet_max_length": 4000})
        headers = dict(sent["headers"])
        self.assertEqual((headers["X-Keenable-Title"], headers["Content-Type"], headers["Content-Length"]),
                         ("Research-Tool", "application/json", str(len(sent["body"]))))

    def test_with_a_key_it_asks_where_the_key_serves(self):
        self.env.environ["KEENABLE_API_KEY"] = "keen_invented_key"
        self.answer("keyed", {"results": [row(1)]})
        self.assertEqual(len(self.ask("kettle").items), 1)
        self.assertEqual((self.t.requests[0]["target"], dict(self.t.requests[0]["headers"])["X-API-Key"]), ("/v1/search", "keen_invented_key"))

    def test_a_page_that_nobody_may_open_is_dropped(self):
        self.answer("search", {"results": [row(1, url="https://archive.today/x"), row(2, url="http://192.168.0.1/"), row(3, url=None), row(4, snippet=7)]})
        item, = self.ask("kettle").items
        self.assertEqual((item["url"], item["extract"]), ("https://forum.example.org/t/4", None))

    def test_another_form_and_a_refusal(self):
        self.answer("search", {"error": "x"})
        self.assertEqual(self.ask("kettle").outcome, "invalid-body")
        self.use(self.source)
        self.answer("search", {}, status=403)
        self.assertEqual((self.ask("kettle").outcome, self.ask("kettle").outcome, len(self.t.requests)), ("refused", "over-budget", 1))

    def test_a_post_is_never_redirected(self):
        self.answer("search", {}, status=307, headers=(("Location", "https://other.example.org/"),))
        self.assertEqual((self.ask("kettle").outcome, len(self.t.requests)), ("down", 1))

    def test_what_may_not_be_posted(self):
        given = dict(purpose="search", api="keenable", accept="application/json", max_bytes=100)
        for more in (dict(named=("X-A\r\nX-B", "x")), dict(key=net.KeyRef("HOME", "a.example.org", "header", "X-Key"))):
            with self.subTest(more=more), self.assertRaises(ValueError):
                self.client.post("https://a.example.org/", {}, **given, **more)
        with self.assertRaises(ValueError):
            self.client.post("https://a.example.org/", {"q": "x" * net.MAX_POST_BYTES}, **given)
        self.assertEqual(self.client.post("https://archive.today/", {}, **given).outcome, "excluded-host")
        self.assertEqual(self.t.requests, [])
