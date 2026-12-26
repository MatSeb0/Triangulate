"""GitHub: public repositories, and the issues with the words in their title, those most reacted to first. The search
asks for every word of the query, so a long query is cut to its first words, from four to two, until enough
repositories are found."""

from __future__ import annotations

import connect

KEY = ("header", "Authorization", "Bearer ")
# 30 searches a minute with a token, 10 without one.
KEYED_INTERVAL_S = 2.1

REPOSITORY_WORDS = (4, 3, 2)
ISSUE_WORDS = (3,)


def search(ask, query: str, n: int):
    issues = n // 3
    seen: set = set()
    for text in connect.shorter(query, REPOSITORY_WORDS):
        for row in connect.rows(ask("repositories", {"q": text, "per_page": n}), "items"):
            url = row.get("html_url")
            if len(seen) < n - issues and isinstance(url, str) and url not in seen:
                seen.add(url)
                yield connect.item(url=url, title=_title(row), day=row.get("pushed_at"),
                                   description=_facts(row))
        if len(seen) >= n - issues:
            break
    if issues:
        for text in connect.shorter(query, ISSUE_WORDS):
            answer = ask("issues", {"q": text + " in:title is:issue", "sort": "reactions", "per_page": issues})
            for row in connect.rows(answer, "items"):
                yield connect.item(url=row.get("html_url"), title=row.get("title"), day=row.get("created_at"),
                                   description="issue, %s, comments: %s" % (row.get("state"), row.get("comments")))


def _title(row: dict) -> str:
    """The title of the repository's page: its name and what it says it is."""
    return ": ".join(text for text in (row.get("full_name"), row.get("description")) if isinstance(text, str) and text)


def _facts(row: dict) -> str:
    facts = ["repository", row.get("language"), "stars: %s" % row.get("stargazers_count")]
    if row.get("archived") is True:
        facts.append("archived")
    return ", ".join(text for text in facts if isinstance(text, str))
