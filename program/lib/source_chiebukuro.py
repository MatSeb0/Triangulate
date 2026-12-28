"""Yahoo! Chiebukuro, where people in Japan ask and answer on any subject of life, through the page of results that it shows to anyone,
since it has no interface for programs. It asks for every word, anywhere in a question or in its answers, so a search that gives little is
made once more with fewer. Japanese joins its words: a query is compared by its pieces, the runs of one script, and a question stays when
what the list shows of it holds the first piece, which names the subject, and one more. The page is read by the part of its class names
that does not change with each version of the site."""

from __future__ import annotations

import html
import re

import connect

WORD_COUNTS = (4, 2)
# Results under which the words are cut and asked again.
ENOUGH = 3
MAX_ROW_CHARS = 20_000
PAGE = "https://detail.chiebukuro.yahoo.co.jp/qa/question_detail/"
ROW = '<li class="ListSearchResults_listSearchResults__listItem_'
NOTHING = 'class="ErrorTypes_errorTypes__searchZeroHits_'

_KANA = re.compile("[\u3041-\u30ff]")
_KANJI = re.compile("[\u3400-\u9fff]")
# Katakana, Chinese characters (a long run by pairs) and Latin letters; what is in hiragana joins words or ends them.
_PIECE = re.compile("[\u30a1-\u30fa\u30fc]{2,}|[\u3400-\u9fff\u3005]{1,3}(?![\u3400-\u9fff\u3005])|[\u3400-\u9fff\u3005]{2}|[a-z0-9]{2,}")
_LINK = re.compile(r'<a href="https://detail\.chiebukuro\.yahoo\.co\.jp/qa/question_detail/(q[0-9]{1,15})[?"][^>]*>(.*?)</a>', re.DOTALL)
_SUMMARY = re.compile(r"__summary_[^>]*>(.*?)</p>", re.DOTALL)
_DATE = re.compile(r"__informationDate_.*?>([0-9]{4})/([0-9]{1,2})/([0-9]{1,2}) ", re.DOTALL)
_ANSWERS = re.compile(r"__informationAnswers_.*?>([0-9][0-9,]*)</span>", re.DOTALL)
_TAG = re.compile(r"<[^>]*>")


def wants(query: str) -> bool:
    """Only Japanese; one with no sign but Chinese characters may be Chinese, when its language does not say otherwise."""
    language = getattr(query, "language", None)
    return bool(_KANA.search(query) or _KANJI.search(query) and (language is None or language.lower().startswith("ja")))


def search(ask, query: str, n: int):
    seen: set = set()
    for text in connect.shorter(" ".join(connect.subject(query)), WORD_COUNTS):
        asked = list(dict.fromkeys(_PIECE.findall(text.casefold()))) or text.casefold().split()
        found = []
        for title, passage, item in _rows(ask("search", {"p": text}, form="html")):
            shown = title + " " + passage
            if item["url"] not in seen and _held(asked[:1], shown) and _held(asked, shown) >= min(2, len(asked)):
                seen.add(item["url"])
                found.append((_held(asked, title), item))
        # First those whose title says more of the subject; the order of the service decides among equals.
        yield from (item for _named, item in sorted(found, key=lambda pair: -pair[0]))
        if len(seen) >= min(n, ENOUGH):
            break


def _held(asked: list, text: str) -> int:
    """How many pieces a text holds. A long one is often two words joined, which others write apart: its beginning and its end are enough."""
    text = text.casefold()
    return sum(piece in text or len(piece) > 4 and piece[:3] in text and piece[-3:] in text for piece in asked)


def _rows(page: str) -> list:
    """The questions of a page of results. One without a list that says that it found nothing has none; any other is of another form."""
    rows = page.split(ROW)[1:connect.MAX_ROWS + 1]
    if not rows and NOTHING in page:
        return []
    found = [row for row in (_row(part.partition("</li>")[0][:MAX_ROW_CHARS]) for part in rows) if row]
    if not found:
        raise ValueError("no list of questions")
    return found


def _row(part: str) -> tuple | None:
    link, summary, day, answers = (pattern.search(part) for pattern in (_LINK, _SUMMARY, _DATE, _ANSWERS))
    if link is None:
        return None
    title, passage = _text(link[2]), _text(summary[1]) if summary else ""
    return title, passage, connect.item(
        url=PAGE + link[1], title=title, day="%s-%02d-%02d" % (day[1], int(day[2]), int(day[3])) if day else None,
        description="question of a user in Japan, answers: %s. %s" % (answers[1] if answers else "not said", passage))


def _text(part: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", part)).split())
