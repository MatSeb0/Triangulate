"""Tests of program/lib/source_dcinside.py. Every post here is invented."""

from __future__ import annotations

from urllib.parse import unquote

import source_dcinside
from support.source_case import SourceCase

ADDRESS = "https://gall.dcinside.com/mgallery/board/view/?id=coralreef&no="
NOTHING = '<html><div class="notfound_box"><p>[<em>산호</em>]에 대한 검색 결과가 없습니다.</p></div></html>'.encode("utf-8")


def post(number: int, title: str, passage: str = "", *, amp: str = "&") -> str:
    return ('<li>\n<a href="%s" target="_blank" class="tit_txt">%s</a>\n<p class="link_dsc_txt">%s</p>\n<p class="link_dsc_txt dsc_sub">'
            '<a href="https://gall.dcinside.com/mgallery/board/lists?id=coralreef" target="_blank" class="sub_txt">산호, 수조</a>'
            '<span class="date_time">2026.03.04 07:05</span></p>\n</li>' % ((ADDRESS + str(number)).replace("&", amp), title, passage))


def page(*posts: str) -> bytes:
    return ('<html><ul class="menu"><li>메뉴</li></ul><ul class="sch_result_list">%s</ul><ul><li>산호 수조</li></ul></html>'
            % "".join(posts)).encode("utf-8")


class TestDcinside(SourceCase):
    ID = "dcinside"
    QUERY = "산호 수조 청소"
    TITLE = "<b>산호</b><b>수조</b> 청소하는 사람?"

    def found(self, *posts: str, query: str = QUERY) -> list[str]:
        self.use(self.source)
        self.answer("search", page(*posts))
        return [row["url"] for row in self.ask(query).items]

    def asked(self) -> list[str]:
        """The words of each request, read as the site does."""
        path = self.source.entry["endpoints"]["search"]
        return [unquote(request["target"].removeprefix(path).replace(".", "%")) for request in self.t.requests]

    def test_a_post_is_told_with_its_words_its_day_and_its_forum(self):
        self.answer("search", page(post(11, self.TITLE, "매주 &#39;물&#39;도\n갈아요.", amp="&amp;")))
        row = self.ask(self.QUERY).items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            ADDRESS + "11", "산호수조 청소하는 사람?", "2026-03-04", "post of a user in the forum 산호, 수조. 매주 '물'도 갈아요."))

    def test_the_words_are_written_in_the_path_as_the_site_does(self):
        self.answer("search", NOTHING)
        self.ask("산호 LED3.0+")
        self.assertEqual(self.t.requests[0]["target"], "/post/sort/accuracy/q/.EC.82.B0.ED.98.B8.20LED3.2E0.2B")

    def test_what_gives_little_is_asked_again_with_fewer_words(self):
        self.answer("search", NOTHING, page(post(1, self.TITLE)))
        self.assertEqual(len(self.ask("산호 수조 청소 주기 여름").items), 1)
        self.assertEqual((self.asked(), self.env.slept), (["산호 수조 청소", "산호 수조"], [5.0]))

    def test_what_gives_enough_is_asked_once(self):
        self.assertEqual(len(self.found(*(post(number, self.TITLE) for number in range(1, 5)))), 4)
        self.assertEqual(len(self.t.requests), 1)

    def test_nothing_found_is_no_result(self):
        self.answer("search", NOTHING)
        answer = self.ask(self.QUERY)
        self.assertEqual((answer.outcome, answer.items), ("ok", []))

    def test_a_post_with_only_some_words_or_none_in_its_title_is_dropped(self):
        some, story = post(2, "산호 이야기", "청소는 없다"), post(3, "겨울 저녁(1)", "산호 옆의 수조를 청소하며 노래했다.")
        self.assertEqual(self.found(some, story, post(1, "수조 질문", "산호 있는데 청소는 언제 해요?")), [ADDRESS + "1"])

    def test_a_word_in_latin_letters_counts_only_whole(self):
        self.assertEqual(self.found(post(1, "산호 LED 추천"), post(2, "산호 sledge 추천"), query="산호 LED"), [ADDRESS + "1"])

    def test_first_the_title_with_the_words_together_and_then_with_more_of_them(self):
        posts = post(1, "수조", "산호 청소"), post(2, "산호 청소", "수조"), post(3, "산호 수조", "청소")
        self.assertEqual(self.found(*posts), [ADDRESS + number for number in "321"])

    def test_a_post_of_another_form_costs_only_itself(self):
        away = post(2, self.TITLE).replace("gall.dcinside.com", "ads.example.org")
        bare = '<li><a href="%s4" class="tit_txt">산호수조 청소</a></li>' % ADDRESS
        self.assertEqual(self.found(away, "<li></li>", bare, post(1, self.TITLE)), [ADDRESS + "4", ADDRESS + "1"])

    def test_a_page_of_another_form_is_not_nothing_found(self):
        for body in ("<html><p>산호</p></html>".encode("utf-8"), page(), page("<li></li>")):
            self.use(self.source)
            self.answer("search", body)
            answer = self.ask(self.QUERY)
            self.assertEqual((answer.outcome, answer.items), ("invalid-body", []))

    def test_only_korean_is_for_it(self):
        self.assertEqual([source_dcinside.wants(query) for query in ("coral reef", "珊瑚 水槽", "산호 LED")], [False, False, True])
