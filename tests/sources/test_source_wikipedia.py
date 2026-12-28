"""Tests of program/lib/source_wikipedia.py. Every article here is invented."""

from __future__ import annotations

import connect
import source_wikipedia
from support.source_case import SourceCase


def article(key: str, excerpt: str = "", about: str | None = "tower in Brellin") -> dict:
    return {"id": 7, "key": key, "title": key.replace("_", " "), "excerpt": excerpt, "description": about}


class TestWikipedia(SourceCase):
    ID = "wikipedia"
    TEXT = 'A <span class="searchmatch">lighthouse</span> &amp; its <span class="searchmatch">keeper</span>'

    def found(self, *rows: object, query: str = "lighthouse keeper", language: str | None = None) -> list[str]:
        self.use(self.source)
        self.answer("en", {"pages": list(rows)})
        return [row["url"] for row in self.ask(connect.Query(query, language)).items]

    def test_an_article_is_told_with_its_passage(self):
        self.answer("en", {"pages": [article("Brellin_Rock/Light", self.TEXT)]})
        row = self.ask("lighthouse keeper").items[0]
        self.assertEqual((row["url"], row["title"], row["description"]), (
            "https://en.wikipedia.org/wiki/Brellin_Rock/Light", "Brellin Rock/Light",
            "article of Wikipedia (en): tower in Brellin. A lighthouse & its keeper"))
        self.assertEqual(self.sent("en"), [{"q": ["lighthouse keeper"], "limit": ["20"]}])

    def test_the_language_of_the_query_chooses_the_encyclopedia(self):
        for language, code in (("ja", "ja"), ("pt-BR", "pt"), ("nb", "no"), (None, "en")):
            self.use(self.source)
            self.answer(code, {"pages": [article("灯台", "灯台 歴史")]})
            self.assertEqual([row["url"] for row in self.ask(connect.Query("灯台 歴史", language)).items],
                             ["https://%s.wikipedia.org/wiki/%%E7%%81%%AF%%E5%%8F%%B0" % code])

    def test_a_language_without_an_endpoint_is_not_asked(self):
        self.assertFalse(source_wikipedia.wants(connect.Query("lighthouse", "qq")))
        self.assertTrue(source_wikipedia.wants(connect.Query("lighthouse", "es")))
        self.assertTrue(source_wikipedia.wants("lighthouse"))
        self.assertEqual(set(self.source.entry["endpoints"]), source_wikipedia.LANGUAGES)

    def test_an_article_that_only_names_one_of_the_words_is_dropped(self):
        self.assertEqual(self.found(article("Keeper_of_bees"), article("Other", "A lighthouse"), article("Other_2", self.TEXT)),
                         ["https://en.wikipedia.org/wiki/Other_2"])

    def test_the_article_of_one_of_the_words_stays(self):
        self.assertEqual(self.found(article("Lighthouse")), ["https://en.wikipedia.org/wiki/Lighthouse"])

    def test_a_long_query_is_cut(self):
        self.answer("en", {"pages": []})
        self.ask("best lighthouse keeper wages of the northern coast in winter")
        self.assertEqual([row["q"][0] for row in self.sent("en")], [
            "lighthouse keeper wages northern coast", "lighthouse keeper wages", "lighthouse keeper"])

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [dict(article("Lighthouse"), key=7), dict(article("Lighthouse"), title=None), 7, {}, dict(article("Keeper"), excerpt=7)]
        self.assertEqual(self.found(*odd, article("Lighthouse")), [
            "https://en.wikipedia.org/wiki/Keeper", "https://en.wikipedia.org/wiki/Lighthouse"])

    def test_words_without_their_accents_find_it_all_the_same(self):
        import connect
        self.assertEqual([connect.shared(["cancer", "prostata"], text) for text in ("Cáncer de próstata", "CÁNCER", "Kanker")], [2, 1, 0])
        self.assertEqual(connect.shared(["は"], "ば"), 0)      # another letter

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("en", {"items": []})
        self.assertEqual(self.ask("lighthouse keeper").outcome, "invalid-body")
