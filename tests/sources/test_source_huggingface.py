"""Tests of program/lib/source_huggingface.py. Every repository here is invented."""

from __future__ import annotations

import connect
from support.source_case import SourceCase


def repository(name: str, **changes) -> dict:
    return dict({"id": name, "downloads": 5000, "likes": 0, "private": False, "gated": False,
                 "lastModified": "2026-10-15T16:09:56.000Z", "tags": ["language:en", "license:cc-by-4.0"]}, **changes)


class TestHuggingFace(SourceCase):
    ID = "hugging-face"

    def ask(self, query, *, n=connect.MAX_LEADS):
        """With the number of results that the program asks for."""
        return super().ask(query, n=n)

    def test_a_dataset(self):
        self.answer("datasets", [repository("brellin/coral-reef-sounds"), repository("dornes/reef", gated="auto", tags=None)])
        items = self.ask("coral reef").items
        self.assertEqual((items[0]["url"], items[0]["date"], items[0]["description"]), (
            "https://huggingface.co/datasets/brellin/coral-reef-sounds", "2026-10-15",
            "dataset of a user, downloads: 5000, likes: 0, licence: cc-by-4.0"))
        self.assertTrue(items[1]["description"].endswith("licence: not stated, asks for a login"))
        self.assertEqual(self.sent("datasets"), [{"search": ["coral reef"], "sort": ["downloads"], "limit": ["20"]}])
        self.assertEqual(self.sent("models"), [])

    def test_what_nobody_uses_and_copies_are_left_out(self):
        self.answer("datasets", [
            repository("a/tide", downloads=999, likes=4), repository("b/tide", downloads=3, likes=5), repository("c/Tide"),
            repository("d/one"), repository("d/two"), repository("d/three"), repository("e/p", private=True),
            repository("../x"), repository("f/g/h"), repository("i/j", downloads=True), repository("k/l", id=None)])
        self.assertEqual([row["title"] for row in self.ask("tide gauge").items], ["b/tide", "d/one", "d/two"])

    def test_neighbouring_words_and_models(self):
        """The service looks for the text inside a name, so a whole question finds nothing."""
        self.answer("datasets", [])
        self.answer("models", [repository("a/m%d" % k, id="o%d/m%d" % (k, k), createdAt="2025-01-02", lastModified=None)
                               for k in range(9)])
        items = self.ask("speech recognition model for Swahili dataset", n=8).items
        self.assertEqual([row["search"][0] for row in self.sent("datasets")], ["speech recognition", "recognition swahili"])
        self.assertEqual(len(self.sent("models")), 1)
        self.assertEqual((len(items), items[0]["url"], items[0]["date"]), (4, "https://huggingface.co/o0/m0", "2025-01-02"))
