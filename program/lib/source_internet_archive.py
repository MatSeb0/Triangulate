"""Internet Archive: the books, reports and papers it keeps, by the words of their title, all of them: the lists of
subjects are often filled with loose words. Only texts that open without borrowing: a loan asks for an account. The
captures of web pages are another service (wayback)."""

from __future__ import annotations

import re

import connect

PAGE = "https://archive.org/details/"
WORDS = (5, 4, 3)
FIELDS = ("identifier", "title", "date", "creator")

_LETTERS = re.compile(r"[^\W_]+")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\Z")


def search(ask, query: str, n: int):
    seen: set = set()
    # In small letters a word is never an operator.
    for text in connect.shorter(" ".join(_LETTERS.findall(query.lower())), WORDS):
        if len(text.split()) < 2:
            return
        every = " AND ".join(text.split())
        asked = "title:(%s) AND mediatype:texts AND NOT access-restricted-item:true" % every
        answer = ask("search", {"q": asked, "fl[]": FIELDS, "rows": n, "output": "json"})
        for row in connect.rows(answer, "response", "docs"):
            name = row.get("identifier")
            if isinstance(name, str) and _ID.match(name) and name not in seen:
                seen.add(name)
                creator = _first(row.get("creator"))
                yield connect.item(url=PAGE + name, title=_first(row.get("title")), day=_day(row.get("date")),
                                   description="text, " + creator if creator else "text")
        if len(seen) >= n // 2:
            return


def _day(value: object) -> str | None:
    """The service writes a date that is only a year as the first of January of that year."""
    day = _first(value)
    return day[:4] if day is not None and day[4:10] == "-01-01" else day


def _first(value: object) -> str | None:
    """A field is a text, or a list of texts when it has several."""
    value = value[0] if isinstance(value, list) and value else value
    return value if isinstance(value, str) else None
