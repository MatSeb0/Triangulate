"""The laws of Japan in force, through the search of e-Gov, the site of its government. The search of texts asks for every word, anywhere in
a law, and lists by number and not by relevance, so many laws are asked for at once and put in order here; a second search, by the title,
brings the law that is called as the first word. The address is the text of the law as the interface gives it: the page for people is empty
without a browser."""

from __future__ import annotations

import html
import re

import connect

WORD_COUNTS = (3, 2)
# Laws under which the words are cut and asked again.
ENOUGH = 3
# Of the hits of a search, 500 in each: with common words there are more, and the last are not seen.
PAGES = 3
# Laws that only are called as one of the words: the first of them, no more.
MAX_NAMED = 3
PAGE = "https://laws.e-gov.go.jp/api/2/law_file/html/"
KINDS = {"Constitution": "constitution", "Act": "act", "CabinetOrder": "cabinet order", "ImperialOrder": "imperial order",
         "MinisterialOrdinance": "ministerial ordinance", "Rule": "rule"}
_JAPANESE = re.compile("[\u3040-\u30ff\u3400-\u9fff]")
_ID = re.compile(r"^[0-9A-Z]{10,20}\Z")
_NONE = re.compile(rb'"code"\s*:\s*"404')
_NEXT = re.compile(rb'"next_offset"\s*:\s*[1-9]')
_TAG = re.compile(r"<[^>]*>")


def wants(query: str) -> bool:
    return _JAPANESE.search(query) is not None


def search(ask, query: str, n: int):
    asked = connect.words(query)[:WORD_COUNTS[0]]
    if not asked:
        return
    found: dict = {}
    ended = None
    try:
        for text in connect.shorter(query, WORD_COUNTS):
            asks = {"keyword": text, "limit": 500, "sentences_limit": 3, "sentence_text_size": 200}
            for start in range(PAGES):                       # by number: the acts come first, and the ministerial ordinances last
                for row in _rows(ask, "keyword", "items", dict(asks, offset=500 * start) if start else asks):
                    _add(found, row, asked)
                if not _more(ask.answered.body):
                    break
            if len(found) >= ENOUGH:
                break
        for row in _rows(ask, "laws", "laws", {"law_title": asked[0], "limit": 20}):
            _add(found, row, asked)
    except connect.Stop as stop:
        ended = stop
    ranked = sorted(found.values(), key=lambda pair: pair[0])
    need = min(2, len(asked))
    yield from (item for rank, item in ranked if -rank[0] >= need)
    yield from [item for rank, item in ranked if -rank[0] < need][:MAX_NAMED]
    if ended is not None:
        raise ended


def _more(body: bytes) -> bool:
    return _NEXT.search(body) is not None


def _rows(ask, endpoint: str, name: str, params: dict) -> list:
    """The laws of an answer. When it finds none the service answers 404 with a code of its own."""
    try:
        return connect.rows(ask(endpoint, params), name)
    except connect.Stop as stop:
        if stop.result.outcome == "not-found" and _NONE.search(ask.answered.body):
            return []
        raise


def _add(found: dict, row: dict, asked: list) -> None:
    """Keeps a law whose title and best passage hold two of the words, or that is called as one of them; first those that hold more."""
    try:
        law, version = row["law_info"], row["revision_info"]
        code, title = law["law_id"], version["law_title"]
        if code in found or _ID.match(code) is None or version["repeal_status"] != "None":
            return
        words = [word.casefold() for word in asked]
        passages = [_TAG.sub("", html.unescape(part["text"])) for part in row.get("sentences") or []]
        best = max(passages, key=lambda text: connect.shared(words, text), default="")
        named, held = connect.shared(words, "%s %s" % (title, version.get("abbrev"))), connect.shared(words, title + " " + best)
        if held < min(2, len(words)) and not named:
            return
        rank = (-held, -named, law["law_type"] != "Act", len(title))
        found[code] = rank, connect.item(url=PAGE + code, title=title, day=version.get("amendment_enforcement_date"), description=(
            "%s of Japan, %s, text in force since the date. %s" % (KINDS.get(law["law_type"], "norm"), law["law_num"], best)))
    except (AttributeError, KeyError, TypeError):
        return
