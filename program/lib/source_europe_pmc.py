"""Europe PMC, for its preprints alone (bioRxiv, medRxiv, Research Square, SSRN and others), which arXiv does not hold.
Its papers are those of PubMed, whose search orders them better."""

from __future__ import annotations

import html
import re

import connect
import connect_titles

_TAG = re.compile(r"</?[A-Za-z][^<>]{0,80}>")


def search(ask, query: str, n: int):
    def page(words: list):
        text = " AND ".join('TITLE_ABS:"%s"' % word for word in words) + " AND SRC:PPR"
        answer = ask("search", {"query": text, "format": "json", "resultType": "core", "pageSize": connect_titles.ROWS})
        return connect_titles.each(connect.rows(answer, "resultList", "result"), _read)

    return connect_titles.search(page, query)


def _read(row: dict) -> dict:
    number = row.get("id")
    return connect.item(url="https://europepmc.org/article/PPR/%s" % number if isinstance(number, str) else None,
                        doi=row.get("doi"), title=row.get("title"), day=row.get("firstPublicationDate"),
                        description="preprint", abstract=plain(row.get("abstractText")))


def plain(text: object) -> str | None:
    """An abstract without its marks: <h4>Results: </h4>."""
    return html.unescape(_TAG.sub(" ", text)) if isinstance(text, str) else None
