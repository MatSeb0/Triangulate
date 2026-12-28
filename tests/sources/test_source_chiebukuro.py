"""Tests of program/lib/source_chiebukuro.py. Every question here is invented."""

from __future__ import annotations

import connect
import source_chiebukuro
from support.source_case import SourceCase

ADDRESS = "https://detail.chiebukuro.yahoo.co.jp/qa/question_detail/q"
NOTHING = ('<html><h1>「何か」の検索結果</h1><div class="ErrorTypes_errorTypes__searchZeroHits__Ab1"><h2><em>何か</em>に一致する'
           'Q&amp;Aは見つかりませんでした。</h2></div></html>').encode("utf-8")


def question(number: int, title: str, passage: str = "", *, day: str = "2026/3/4", answers: str = "2") -> str:
    return ('<li class="ListSearchResults_listSearchResults__listItem__Xy9"><h3 class="ListSearchResults_listSearchResults__heading__Q1">'
            '<a href="%s%d?__ysp=abc%%3D" data-cl-params="_cl_link:title;">%s</a></h3>'
            '<p class="ListSearchResults_listSearchResults__summary__Zz-0">%s</p><p><span class="ListSearchResults_listSearchResults__'
            'informationDate__J1"><svg><path d="M1 2z"></path></svg><span class="util-hiddenText">質問日時：</span><span>%s 7:05</span></span>'
            '<span class="ListSearchResults_listSearchResults__informationAnswers__K2"><svg></svg><span class="util-hiddenText">回答数：</span>'
            '<span>%s</span></span></p></li>' % (ADDRESS, number, title, passage, day, answers))


def page(*questions: str) -> bytes:
    return ('<html><h1>検索結果</h1><div id="sr"><ul>%s</ul></div></html>' % "".join(questions)).encode("utf-8")


class TestChiebukuro(SourceCase):
    ID = "chiebukuro"
    QUERY = "珊瑚 水槽 掃除"
    TITLE = "<em>珊瑚</em>の<em>水槽</em>の掃除は大変ですか？"

    def found(self, *questions: str, query: str = QUERY) -> list[str]:
        self.use(self.source)
        self.answer("search", page(*questions))
        return [row["url"] for row in self.ask(query).items]

    def test_a_question_is_told_with_its_words_its_day_and_its_answers(self):
        self.answer("search", page(question(11, self.TITLE, "水は &amp; 砂も\n毎週<em>替</em>えています。", answers="1,204")))
        row = self.ask(self.QUERY).items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            ADDRESS + "11", "珊瑚の水槽の掃除は大変ですか？", "2026-03-04",
            "question of a user in Japan, answers: 1,204. 水は & 砂も 毎週替えています。"))

    def test_the_day_is_that_of_the_question_and_not_one_in_its_title(self):
        self.answer("search", page(question(1, "2019/1/2 に買った珊瑚の水槽")))
        self.assertEqual(self.ask("珊瑚 水槽").items[0]["date"], "2026-03-04")

    def test_what_gives_little_is_asked_again_with_fewer_words(self):
        """The site asks for every word."""
        self.answer("search", NOTHING, page(question(1, self.TITLE)))
        self.assertEqual(len(self.ask("珊瑚 水槽 掃除 頻度 夏").items), 1)
        self.assertEqual(self.sent("search"), [{"p": ["珊瑚 水槽 掃除 頻度"]}, {"p": ["珊瑚 水槽"]}])
        self.assertEqual(self.env.slept, [5.0])

    def test_what_gives_enough_is_asked_once(self):
        self.assertEqual(len(self.found(*(question(number, self.TITLE) for number in range(1, 5)))), 4)
        self.assertEqual(len(self.t.requests), 1)

    def test_nothing_found_is_no_result(self):
        self.answer("search", NOTHING)
        answer = self.ask(self.QUERY)
        self.assertEqual((answer.outcome, answer.items), ("ok", []))

    def test_a_question_without_the_subject_is_dropped(self):
        other, alone = question(2, "猫の部屋の掃除の頻度は？ 水槽もあります。"), question(3, "珊瑚の色について")
        self.assertEqual(self.found(other, alone, question(1, self.TITLE)), [ADDRESS + "1"])

    def test_the_words_may_be_joined_in_the_query_and_apart_in_the_question(self):
        for query in ("サンゴライト 故障", "サンゴのライトの故障"):
            self.assertEqual(self.found(question(1, "サンゴ用のライトが故障しました"), question(2, "ライトが故障しました"), query=query),
                             [ADDRESS + "1"])

    def test_a_question_whose_title_says_more_comes_first(self):
        self.assertEqual(self.found(question(1, "珊瑚について", "水槽の掃除は？"), question(2, self.TITLE), question(3, "珊瑚の水槽", "掃除は？")),
                         [ADDRESS + number for number in "231"])

    def test_a_question_of_another_form_costs_only_itself(self):
        away = question(2, self.TITLE).replace("detail.chiebukuro.yahoo.co.jp", "ads.example.org")
        bare = '<li class="ListSearchResults_listSearchResults__listItem__Xy9"><a href="%s4?a=b">珊瑚の水槽の掃除</a></li>' % ADDRESS
        self.assertEqual(self.found(away, '<li class="ListSearchResults_listSearchResults__listItem__Xy9"></li>', bare, question(1, self.TITLE)),
                         [ADDRESS + "4", ADDRESS + "1"])

    def test_a_page_of_another_form_is_not_nothing_found(self):
        for body in ("<html><p>珊瑚</p></html>".encode("utf-8"), page(), page('<li class="ListSearchResults_listSearchResults__listItem__Xy9"></li>')):
            self.use(self.source)
            self.answer("search", body)
            answer = self.ask(self.QUERY)
            self.assertEqual((answer.outcome, answer.items), ("invalid-body", []))

    def test_only_japanese_is_for_it(self):
        wants = source_chiebukuro.wants
        self.assertEqual([wants(query) for query in ("coral reef", "산호 수조", "珊瑚 水槽", "サンゴ", connect.Query("珊瑚 水槽", "ja"),
                                                     connect.Query("珊瑚 水族箱", "zh"))], [False, False, True, True, True, False])
