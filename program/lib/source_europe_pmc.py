"""Europe PMC, for its preprints alone (bioRxiv, medRxiv, Research Square, SSRN and others), which arXiv does not hold.
Its papers are those of PubMed, whose search orders them better."""

from __future__ import annotations

import connect
import connect_titles


def search(ask, query: str, n: int):
    def page(words: list):
        text = " AND ".join('TITLE_ABS:"%s"' % word for word in words) + " AND SRC:PPR"
        answer = ask("search", {"query": text, "format": "json", "resultType": "lite", "pageSize": connect_titles.ROWS})
        return connect_titles.each(connect.rows(answer, "resultList", "result"), _read)

    return connect_titles.search(page, query)


def _read(row: dict) -> dict:
    number = row.get("id")
    return connect.item(url="https://europepmc.org/article/PPR/%s" % number if isinstance(number, str) else None,
                        doi=row.get("doi"), title=row.get("title"), day=row.get("firstPublicationDate"),
                        description="preprint")
