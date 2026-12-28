"""Tests of program/lib/source_parallel.py. Every page here is invented."""

from __future__ import annotations

import json

from support.source_case import SourceCase


def answer(*rows: dict) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps({"search_id": "s", "results": list(rows)})}]}}


ROW = {"url": "https://forum.example.org/t/1", "title": "Kettles", "publish_date": "2025-03-04", "excerpts": ["Mine broke.", 7, "So did hers."]}


class TestParallel(SourceCase):
    ID = "parallel"

    def test_a_page_comes_with_its_extract(self):
        self.answer("search", answer(ROW, dict(ROW, url="https://forum.example.org/t/2", excerpts=None, publish_date=None)))
        first, second = self.ask("glass kettle broke").items
        self.assertEqual((first["url"], first["date"], first["description"], first["extract"], first["seen"]), (
            "https://forum.example.org/t/1", "2025-03-04", "Mine broke. [...] So did hers.", "Mine broke.\n[...]\nSo did hers.", None))
        self.assertEqual((second["date"], second["extract"]), (None, None))

    def test_an_answer_that_comes_as_a_stream_of_events(self):
        body = 'event: message\ndata: {"method": "progress"}\n\nevent: message\ndata: %s\n\n' % json.dumps(answer(ROW))
        self.answer("search", body.encode("utf-8"), headers=(("Content-Type", "text/event-stream"),))
        self.assertEqual(len(self.ask("kettle").items), 1)

    def test_only_its_search_is_called(self):
        """Its reader of pages gives those behind a CAPTCHA."""
        self.answer("search", answer())
        self.ask("glass kettle broke")
        sent, = (json.loads(r["body"]) for r in self.t.requests)
        self.assertEqual((sent["method"], sent["params"]), ("tools/call", {
            "name": "web_search", "arguments": {"objective": "glass kettle broke", "search_queries": ["glass kettle broke"]}}))

    def test_an_error_of_the_service_is_not_an_empty_list(self):
        for value in ({"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}, {"result": {"content": []}}, {"result": {"content": [{"text": "Too many"}]}}):
            self.use(self.source)
            self.answer("search", value)
            self.assertEqual(self.ask("kettle").outcome, "invalid-body")
