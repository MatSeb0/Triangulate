"""Tests of program/lib/source_qiita.py. Every article here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def article(number: int, title: str, words: str = "It works.", *, likes: int = 2, tags: tuple = ("Brellin",), **changes) -> dict:
    return dict({"title": title, "body": words, "url": "https://qiita.com/brellin/items/%d" % number, "created_at": "2026-03-04T10:00:00+09:00",
                 "likes_count": likes, "stocks_count": 3, "tags": [{"name": name, "versions": []} for name in tags]}, **changes)


class TestQiita(SourceCase):
    ID = "qiita"

    def found(self, *rows: dict, query: str = "Raspberry 温度センサー") -> list[str]:
        self.use(self.source)
        self.answer("items", list(rows))
        return [row["url"].rsplit("/", 1)[1] for row in self.ask(query).items]

    def test_an_article_is_told_with_its_readers_and_its_words(self):
        words = ("# 温度\n![a](https://img.example.org/a.png) See [the guide](https://a.example.org/b)."
                 "\n```python\nprint(1)\n```\nhttps://a.example.org/c Done.")
        self.answer("items", [article(1, "Raspberry Piで温度センサーを使う", words)])
        row = self.ask("Raspberry 温度センサー").items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://qiita.com/brellin/items/1", "Raspberry Piで温度センサーを使う", "2026-03-04",
            "article of a programmer, likes: 2, saved by: 3. # 温度 See the guide. Done."))

    def test_the_words_are_asked_for_in_the_title_and_then_fewer(self):
        self.answer("items", [])
        self.ask("how to read Raspberry Pi 温度センサー 精度")
        self.assertEqual([row["query"][0] for row in self.sent("items")], [
            "title:read title:Raspberry title:Pi title:温度センサー", "title:read title:Raspberry title:Pi", "title:read title:Raspberry"])
        self.assertEqual(self.sent("items")[0]["per_page"], ["10"])

    def test_the_nearest_comes_first_and_then_the_one_that_more_readers_kept(self):
        self.assertEqual(self.found(article(1, "Raspberry の温度"), article(2, "Raspberry 温度センサー"), article(4, "Raspberry"),
                                    article(3, "Raspberry", likes=9, tags=("温度センサー",))), ["3", "2"])

    def test_an_article_given_twice_stays_once(self):
        self.assertEqual(self.found(article(1, "Raspberry 温度センサー"), article(1, "Raspberry 温度センサー")), ["1"])

    def test_a_row_of_another_form_costs_only_itself(self):
        title = "Raspberry 温度センサー"
        odd = [dict(article(2, title), **{name: None}) for name in ("title", "body", "url", "tags", "likes_count", "stocks_count")]
        self.assertEqual(self.found(*odd, {}, dict(article(2, title), tags=[{}]), article(1, title)), ["1"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("items", {"message": "x", "type": "y"})
        self.assertEqual(self.ask("Raspberry").outcome, "invalid-body")
