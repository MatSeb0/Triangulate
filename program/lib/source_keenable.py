"""Keenable, a search engine of the whole web for programs, asked without an account, or with the key of one: it reaches forums and networks that WebSearch does not.
It takes the words as they are, in any language, with site: too. Of each page it gives an extract, made from what was asked, and the day when
it read the page. Its terms do not let its results be published again: what an answer quotes is the page, never the list."""

from __future__ import annotations

import connect

EXTRACT = 4_000
KEY = ("header", "X-API-Key")
KEY_ENV = "KEENABLE_API_KEY"


def search(ask, query: str, n: int):
    answer = ask("keyed" if ask.client.env.has_env(KEY_ENV) else "search", post={"query": query, "max_results": n, "snippet_max_length": EXTRACT}, named="X-Keenable-Title")
    for row in connect.rows(answer, "results"):
        yield connect.item(url=row.get("url"), title=row.get("title"), day=row.get("published_at"), description=row.get("snippet"),
                           extract=row.get("snippet"), seen=row.get("acquired_at"))
