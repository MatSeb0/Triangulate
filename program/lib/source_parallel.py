"""Parallel, a search engine of the whole web for programs, asked without an account through the address that it opens for them (MCP). Only its
search is used. Its other tool, which opens pages, says that it gives pages that stand behind a CAPTCHA: this program never calls it."""

from __future__ import annotations

import json

import connect

TOOL = "web_search"


def search(ask, query: str, n: int):
    answer = ask("search", post={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": TOOL, "arguments": {"objective": query, "search_queries": [query]}}})
    said = connect.rows(answer, "result", "content")
    for row in connect.rows(json.loads(said[0]["text"]), "results")[:n]:
        excerpts = row.get("excerpts") if isinstance(row.get("excerpts"), list) else []
        text = "\n[...]\n".join(part for part in excerpts if isinstance(part, str))       # from different places of the page
        yield connect.item(url=row.get("url"), title=row.get("title"), day=row.get("publish_date"), description=text, extract=text)
