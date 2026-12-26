"""What the academic sources share: a wide service answers a query outside its field too, with works that only
have one common word with it, and lists the versions of a work one by one. Only results whose title has two words of the
query are kept, once per title. A good work under other words is lost here; the web search and OpenAlex remain for it."""

from __future__ import annotations

import html
import re
import unicodedata

import connect

# Every word is asked for: the query is cut to its first words, once per count, until enough results are kept.
WORDS = (6, 4, 3)
ENOUGH = 3
# Results asked for in one request, more than are kept.
ROWS = 20
SHARED_WORDS = 2

_TAG = re.compile(r"</?[A-Za-z][^<>]{0,80}>")


def plain(title: object) -> str | None:
    """The title without the marks of a page (<i>, &amp;, also written twice)."""
    if not isinstance(title, str):
        return None
    return _TAG.sub("", html.unescape(html.unescape(title[:4000])))


def each(rows, read):
    """What read makes of each row; a row of another shape is skipped, and the others stay."""
    for row in rows:
        try:
            found = read(row)
        except (TypeError, ValueError, LookupError, AttributeError):
            continue
        if found is not None:
            yield found


def _letters(text: str) -> str:
    """The text in small letters without accents."""
    signs = unicodedata.normalize("NFKD", text.casefold())
    return unicodedata.normalize("NFC", "".join(sign for sign in signs if not unicodedata.combining(sign)))


def _single(word: str) -> str:
    """A word without the s of a plural: a title may name one of them."""
    return word[:-1] if len(word) > 4 and word.endswith("s") else word


def shares(query: str, title: object) -> bool:
    """True when the title has two of the words of the query, or its only one."""
    asked = list(dict.fromkeys(_single(_letters(word)) for word in connect.words(query)))
    return (isinstance(title, str) and bool(asked)
            and connect.shared(asked, _letters(title)) >= min(SHARED_WORDS, len(asked)))


def search(page, query: str):
    """The results on the subject of the query; page(words) asks the service for them and gives its items."""
    seen: set = set()
    for text in connect.shorter(query, WORDS):
        for found in page(text.split()):
            title = plain(found["title"])
            if shares(query, title) and title.casefold() not in seen:
                seen.add(title.casefold())
                yield dict(found, title=title)
        if len(seen) >= ENOUGH:
            return
