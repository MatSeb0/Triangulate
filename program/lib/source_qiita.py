"""Qiita, articles that programmers in Japan write for others: how they did something and what went wrong. The service looks for every word
in the whole text, where a long article holds any of them, and gives the last first: so the words are asked for in the title, and of what
comes, first what more readers kept. It sends each article whole and twice, so few are asked for in one request."""

from __future__ import annotations

import re

import connect

WORD_COUNTS = (4, 3, 2)
MIN_WORDS = 2
ROWS = 10
# Pictures, pieces of code and addresses: what is shown is what the author says. Of a link its words stay.
_NOT_WORDS = re.compile(r"!\[[^\]]{0,200}\]\([^)]{0,400}\)|```.*?```|\[([^\]]{0,200})\]\([^)]{0,400}\)|https?://[!-~]+", re.DOTALL)


def search(ask, query: str, n: int):
    subject = connect.subject(query)
    asked = [word.casefold() for word in subject]
    seen: set = set()
    for text in connect.shorter(" ".join(subject), WORD_COUNTS):
        answer = ask("items", {"query": " ".join("title:" + word for word in text.split()), "per_page": ROWS})
        found = filter(None, (_article(row, asked) for row in connect.rows(answer)))
        for *_order, item in sorted(found, key=lambda one: one[:2], reverse=True):
            if item["url"] not in seen:
                seen.add(item["url"])
                yield item
        if len(seen) >= n:
            break


def _article(row: dict, asked: list) -> tuple | None:
    """How many of the words asked the title and the tags hold, how many readers kept the article, and the item."""
    try:
        title, tags, kept = row["title"], ", ".join(tag["name"] for tag in row["tags"]), row["likes_count"] + row["stocks_count"]
        shared = connect.shared(asked, title + " " + tags)
        if shared < min(MIN_WORDS, len(asked)) or not isinstance(row["url"], str):
            return None
        words = _NOT_WORDS.sub(lambda found: found[1] or " ", row["body"][:connect.MAX_ABSTRACT_CHARS])
        return shared, kept, connect.item(url=row["url"], title=title, day=row.get("created_at"), description=(
            "article of a programmer, likes: %d, saved by: %d. %s" % (
                row["likes_count"], row["stocks_count"], connect.passage(words, asked))))
    except (KeyError, TypeError):
        return None
