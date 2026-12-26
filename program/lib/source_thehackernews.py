"""The Hacker News (thehackernews.com, security news; not Hacker News): the search of its whole archive, which its site
offers as a feed. It gives the newest articles that hold any word of the query, so only those whose title or first lines
hold two of them stay, those with most words first."""

from __future__ import annotations

import connect

WORD_COUNTS = (4, 2)
SITE = "thehackernews.com/"
SUMMARY_CHARS = 400
# How the words of security start; the site has nothing on other subjects.
SUBJECT = ("0-day", "attack", "backdoor", "botnet", "breach", "cve", "cyber", "ddos", "encrypt", "exploit", "hack",
           "infostealer", "leak", "malware", "passkey", "password", "phish", "ransomware", "rootkit", "security", "spyware",
           "trojan", "vulnerab", "zero-day")


def wants(query: str) -> bool:
    return any(word.casefold().startswith(SUBJECT) for word in connect.words(query))


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.words(query)]
    found: dict = {}
    for text in connect.shorter(query, WORD_COUNTS):
        feed = ask("search", {"q": text, "alt": "json", "max-results": 50})["feed"]
        for row in connect.rows(feed, "entry") if "entry" in feed else ():
            title, summary, url = _text(row, "title"), _text(row, "summary")[:SUMMARY_CHARS], _address(row)
            shared = connect.shared(asked, title + " " + summary)
            if url is not None and shared >= min(2, len(asked)):
                found.setdefault(url, (connect.shared(asked, title), shared, connect.item(
                    url=url, title=title, day=_text(row, "published"), description="security news")))
        if len(found) >= n:
            break
    for _title, _all, item in sorted(found.values(), key=lambda one: (-one[0], -one[1])):
        yield item


def _text(row: dict, name: str) -> str:
    value = row.get(name)
    text = value.get("$t") if isinstance(value, dict) else None
    return text if isinstance(text, str) else ""


def _address(row: dict) -> str | None:
    """The page of an article; the feed writes its address with http."""
    for link in connect.rows(row, "link") if isinstance(row.get("link"), list) else ():
        url = link.get("href")
        if link.get("rel") == "alternate" and isinstance(url, str) and url.split("://", 1)[-1].startswith(SITE):
            return "https://" + url.split("://", 1)[-1]
    return None
