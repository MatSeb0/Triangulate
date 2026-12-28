"""arXiv: preprints of physics, mathematics, computing, statistics, quantitative biology and economics, by relevance. The
DOI of the published version, when the preprint names it, goes beside the address: the lead stays on arXiv,
which anybody can read."""

from __future__ import annotations

import connect
import connect_titles

_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"


def search(ask, query: str, n: int):
    def page(words: list):
        text = " AND ".join("all:" + word if word.isalnum() else 'all:"%s"' % word for word in words)
        feed = ask("query", {"search_query": text, "max_results": connect_titles.ROWS, "sortBy": "relevance"}, form="xml")
        return connect_titles.each(feed.findall(_ATOM + "entry"), _read)

    return connect_titles.search(page, query)


def _read(entry) -> dict | None:
    address = entry.findtext(_ATOM + "id") or ""
    if "/abs/" not in address:      # an error comes as an entry too
        return None
    category = entry.find(_ARXIV + "primary_category")
    facts = ("preprint", category.get("term") if category is not None else None, entry.findtext(_ARXIV + "journal_ref"))
    return connect.item(url=address.replace("http://", "https://", 1), doi=entry.findtext(_ARXIV + "doi"),
                        title=entry.findtext(_ATOM + "title"), day=entry.findtext(_ATOM + "published"),
                        description=", ".join(fact for fact in facts if fact), abstract=entry.findtext(_ATOM + "summary"))
