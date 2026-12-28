"""Wikipedia, in the language of the query, through the search that Wikimedia serves for every language at one host. Each language is one
endpoint of the entry, by its code. It serves to find names, the words of another language and the sources that an article cites: the article
is not the source of a fact. The search asks for every word, anywhere in an article, so a long query is cut, and an article stays when what is
shown of it holds two of the words, or when it is the article of one of them."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

import connect

LANGUAGES = frozenset((
    "ar bg bn ca cs da de el en es et eu fa fi fr gl he hi hr hu hy id it ja ka kk ko lt lv ms nl no pl pt ro ru sk sl sr sv sw ta te th tl "
    "tr uk ur vi zh").split())
# Codes of a language that the encyclopedia writes in another way.
_OTHER = {"nb": "no", "nn": "no", "fil": "tl", "iw": "he", "in": "id", "cmn": "zh"}
WORD_COUNTS = (5, 3, 2)
PAGE = "https://%s.wikipedia.org/wiki/%s"
_TAG = re.compile(r"<[^>]*>")


def wants(query: str) -> bool:
    return _code(getattr(query, "language", None)) in LANGUAGES


def search(ask, query: str, n: int):
    code = _code(ask.language)
    asked = [word.casefold() for word in connect.subject(query)]
    seen: set = set()
    for text in connect.shorter(" ".join(connect.subject(query)), WORD_COUNTS):
        for row in connect.rows(ask(code, {"q": text, "limit": 20}), "pages"):
            found = _article(code, row, asked)
            if found is not None and found["url"] not in seen:
                seen.add(found["url"])
                yield found
        if len(seen) >= n // 2:
            break


def _code(language: str | None) -> str:
    """The code of the encyclopedia for a language such as "es" or "pt-BR"; English when it was not said."""
    code = re.split(r"[-_]", language or "en")[0].casefold()
    return _OTHER.get(code, code)


def _article(code: str, row: dict, asked: list) -> dict | None:
    key, title = row.get("key"), row.get("title")
    if not isinstance(key, str) or not isinstance(title, str) or not key:
        return None
    about, passage = (_plain(row.get(name)) for name in ("description", "excerpt"))
    called = [word.casefold() for word in connect.words(title)]
    if connect.shared(asked, " ".join((title, about, passage))) < 2 and (not called or connect.shared(called, " ".join(asked)) < len(called)):
        return None
    return connect.item(url=PAGE % (code, quote(key, safe="/")), title=title, description="article of Wikipedia (%s)%s. %s" % (
        code, about and ": " + about, passage))


def _plain(text: object) -> str:
    return html.unescape(_TAG.sub("", text)) if isinstance(text, str) else ""
