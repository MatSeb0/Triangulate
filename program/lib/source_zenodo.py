"""Zenodo: the datasets that researchers deposit, best match first. Anybody may deposit there and nobody reviews it."""

from __future__ import annotations

import connect
import connect_titles


def search(ask, query: str, n: int):
    def page(words: list):
        answer = ask("records", {"q": " AND ".join('"%s"' % word for word in words), "type": "dataset",
                                 "size": connect_titles.ROWS, "sort": "bestmatch"})
        return connect_titles.each(connect.rows(answer, "hits", "hits"), _read)

    return connect_titles.search(page, query)


def _read(row: dict) -> dict | None:
    number, about = row.get("id"), row["metadata"]
    if type(number) is not int:
        return None
    access = about.get("access_right")
    return connect.item(url="https://zenodo.org/records/%d" % number, doi=row.get("doi"), title=about.get("title"),
                        day=about.get("publication_date"),
                        description="dataset" + (", access: " + access if isinstance(access, str) else ""))
