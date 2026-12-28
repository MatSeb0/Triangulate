"""Tests of program/lib/source_laws_japan.py. Every law here is invented."""

from __future__ import annotations

import source_laws_japan
from support.source_case import SourceCase

NONE = b'{"code":"404001","message":"0"}'


def law(number: int, title: str, *texts: str, kind: str = "Act", repeal: str = "None") -> dict:
    return {"law_info": {"law_id": "999AC%010d" % number, "law_type": kind, "law_num": "架空元年法律第%d号" % number},
            "revision_info": {"law_title": title, "abbrev": None, "repeal_status": repeal, "amendment_enforcement_date": "2026-04-01"},
            "sentences": [{"position": "mainprovision", "text": text} for text in texts]}


class TestLawsJapan(SourceCase):
    ID = "laws-japan"
    QUERY = "灯台 設置"
    TEXT = "<span>灯台</span>を<span>設置</span>する者は、届け出る。"

    def found(self, *rows: object, titles: tuple = (), query: str = QUERY) -> list[str]:
        self.use(self.source)
        self.answer("keyword", {"items": list(rows)})
        self.answer("laws", {"laws": list(titles)})
        return [row["title"] for row in self.ask(query).items]

    def test_a_law_is_told_with_its_number_and_its_passage(self):
        self.answer("keyword", {"items": [law(1, "架空灯台法", "目的を定める。", self.TEXT)] * 3})
        self.answer("laws", {"laws": []})
        row = self.ask(self.QUERY).items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://laws.e-gov.go.jp/api/2/law_file/html/999AC0000000001", "架空灯台法", "2026-04-01",
            "act of Japan, 架空元年法律第1号, text in force since the date. 灯台を設置する者は、届け出る。"))
        self.assertEqual(self.sent("keyword"), [{"keyword": [self.QUERY], "limit": ["500"], "sentences_limit": ["3"], "sentence_text_size": ["200"]}])
        self.assertEqual(self.sent("laws"), [{"law_title": ["灯台"], "limit": ["20"]}])

    def test_the_laws_are_put_in_order(self):
        """The service lists them by number."""
        self.assertEqual(self.found(law(1, "架空漁業法", self.TEXT), law(2, "架空灯台設置規則", self.TEXT, kind="Rule"), law(3, "架空灯台設置法", self.TEXT)),
                         ["架空灯台設置法", "架空灯台設置規則", "架空漁業法"])

    def test_a_law_without_two_of_the_words_together_or_repealed_is_dropped(self):
        self.assertEqual(self.found(law(1, "架空漁業法", "灯台がある。", "設置する。"), law(2, "架空灯台設置法", self.TEXT, repeal="Repeal")), [])

    def test_few_laws_that_are_only_called_so_come_last(self):
        titles = tuple(law(number, "灯台規則%d" % number) for number in range(2, 9))
        self.assertEqual(self.found(law(1, "架空漁業法", self.TEXT), titles=titles), ["架空漁業法", "灯台規則2", "灯台規則3", "灯台規則4"])

    def test_the_last_hits_are_asked_for_too(self):
        """They come by number, and those of the ministries are the last."""
        self.answer("keyword", {"next_offset": 500, "items": [law(1, "架空灯台設置法", self.TEXT)]}, {"next_offset": 0, "items": [
            law(2, "架空灯台設置規則", self.TEXT, kind="MinisterialOrdinance")]})
        self.answer("laws", {"laws": []})
        self.assertEqual([row["title"] for row in self.ask(self.QUERY).items], ["架空灯台設置法", "架空灯台設置規則"])
        self.assertEqual([row.get("offset") for row in self.sent("keyword")], [None, ["500"]])

    def test_no_law_is_a_404_with_a_code(self):
        self.answer("keyword", NONE, status=404)
        self.answer("laws", {"laws": [law(1, "架空灯台法")]})
        result = self.ask("灯台 設置 許可")
        self.assertEqual((result.outcome, [row["title"] for row in result.items]), ("ok", ["架空灯台法"]))
        self.assertEqual([row["keyword"][0] for row in self.sent("keyword")], ["灯台 設置 許可", "灯台 設置"])

    def test_any_other_404_is_told(self):
        self.answer("keyword", b"gone", status=404)
        self.assertEqual(self.ask(self.QUERY).outcome, "not-found")

    def test_what_came_before_a_refusal_is_kept(self):
        self.answer("keyword", {"items": [law(1, "架空灯台設置法", self.TEXT)]})
        self.answer("laws", status=403)
        result = self.ask(self.QUERY)
        self.assertEqual((result.outcome, len(result.items)), ("refused", 1))

    def test_only_a_query_in_japanese_is_for_it(self):
        self.assertEqual([source_laws_japan.wants(text) for text in ("灯台 設置", "とうだい", "lighthouse law")], [True, True, False])

    def test_a_row_of_another_form_costs_only_itself(self):
        good = law(1, "架空灯台設置法", self.TEXT)
        odd = [dict(law(2, "架空灯台設置法", self.TEXT), **{name: value}) for name in ("law_info", "revision_info", "sentences") for value in (7, [7])]
        self.assertEqual(self.found(*odd, 7, good), ["架空灯台設置法"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("keyword", {"laws": []})
        self.assertEqual(self.ask(self.QUERY).outcome, "invalid-body")
