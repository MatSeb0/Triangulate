"""Our World in Data: charts of long series by country, gathered from the bodies that measure them, through the search that its site opens for
programs. A result is the page of a chart, which says who measured it and how; the same address with .csv holds its figures, and the
description gives it for the command "table"."""

from __future__ import annotations

import connect

WORD_COUNTS = (5, 3, 2)
SITE = "https://ourworldindata.org/"


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.subject(query)]
    seen: set = set()
    for text in connect.shorter(" ".join(connect.subject(query)), WORD_COUNTS):
        for row in connect.rows(ask("search", {"q": text, "type": "charts", "hitsPerPage": 20}), "results"):
            found = _chart(row, asked)
            if found is not None and found["url"] not in seen:
                seen.add(found["url"])
                yield found
        if len(seen) >= n // 2:
            break


def _chart(row: dict, asked: list) -> dict | None:
    """The item of a chart; None when its words do not hold one of those asked or, with the names of its countries, two."""
    url, title = row.get("url"), row.get("title")
    if not isinstance(url, str) or not url.startswith(SITE + "grapher/") or not isinstance(title, str):
        return None
    about = " ".join(text for text in (title, row.get("containerTitle"), row.get("subtitle")) if isinstance(text, str))
    places = " ".join(name for name in row.get("availableEntities") or () if isinstance(name, str))
    if not connect.shared(asked, about) or connect.shared(asked, about + " " + places) < min(2, len(asked)):
        return None
    page, mark, view = url.partition("?")
    return connect.item(url=url, title=title, day=row.get("updatedAt"), description="chart, its table: %s.csv%s%s . Source: %s. %s" % (
        page, mark, view, row.get("source"), row.get("subtitle") or ""))
