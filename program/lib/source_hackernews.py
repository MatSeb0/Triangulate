"""Hacker News, through the search that Algolia runs for it: stories whose title holds the words of the query, each one
as the page it links to and, when it was discussed, its discussion. The discussions are posts of users; the page a story
links to is whatever its own site is."""

from __future__ import annotations

import connect

WORD_COUNTS = (4, 3, 2)
MIN_POINTS = 3
# Comments that make a discussion worth opening.
MIN_COMMENTS = 5
PAGE = "https://news.ycombinator.com/item?id="


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.words(query)]
    need = min(2, len(asked))
    seen: set = set()
    for text in connect.shorter(query, WORD_COUNTS):
        answer = ask("search", {"query": text, "tags": "story", "restrictSearchableAttributes": "title",
                                "numericFilters": "points>=%d" % MIN_POINTS, "hitsPerPage": 20})
        for row in connect.rows(answer, "hits"):
            for found in _story(row) if connect.shared(asked, row.get("title")) >= need else ():
                if found["url"] not in seen:
                    seen.add(found["url"])
                    yield found
        if len(seen) >= n:
            break


def _story(row: dict) -> list:
    facts = "points: %s, comments: %s" % (row.get("points"), row.get("num_comments"))
    found = []
    if isinstance(row.get("url"), str) and row["url"]:
        found.append(connect.item(url=row["url"], title=row.get("title"), description="linked from Hacker News, " + facts))
    talked = row.get("num_comments")
    if _is_id(row.get("objectID")) and (type(talked) is int and talked >= MIN_COMMENTS or not found):
        found.append(connect.item(url=PAGE + row["objectID"], title=row.get("title"), day=row.get("created_at"),
                                  description="discussion among users, " + facts))
    return found


def _is_id(value: object) -> bool:
    return isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 12
