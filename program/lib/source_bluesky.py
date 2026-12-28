"""Bluesky: public posts, each one what one person tells. The search asks for every word, in the post or in what it links to, so
a post stays only when its own text holds the words. Shops and automated accounts post a lot: accounts marked as bots are left
out, one author gives one post, and those that somebody answered or liked, or that link to no page, come first. A person who
asked not to be shown to readers without an account is left out: this program is such a reader."""

from __future__ import annotations

import re

import connect

WORD_COUNTS = (5, 4, 3)
MIN_WORDS = 3
# Marks on a post or its author that leave it out. The first is the wish of the author.
LEFT_OUT = frozenset(("!no-unauthenticated", "!hide", "bot", "spam", "porn", "sexual"))
PAGE = "https://bsky.app/profile/%s/post/%s"
_URI = re.compile(r"at://(did:[a-z]+:[A-Za-z0-9._:%-]+)/app\.bsky\.feed\.post/([A-Za-z0-9._~:-]+)\Z")
_LINK = re.compile(r"app\.bsky\.(?:embed\.external|richtext\.facet#link)\b")
_QUOTED = re.compile(r"'uri': 'at://[^'/]+/app\.bsky\.feed\.post/")
_HANDLE = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z", re.IGNORECASE)


def search(ask, query: str, n: int):
    subject = connect.subject(query)
    asked = [word.casefold() for word in subject]
    language = {"lang": ask.language.split("-")[0]} if ask.language else {}
    seen: set = set()
    for text in connect.shorter(" ".join(subject), WORD_COUNTS):
        answer = ask("search", {"q": text, "limit": 100, "sort": "top", **language})
        posts = [post for post in connect.rows(answer, "posts") if _is_for_all(post) and
                 connect.shared(asked, post["record"]["text"]) >= min(MIN_WORDS, len(asked))]
        # The order of the service stays among equals.
        for post in sorted(posts, key=lambda post: (connect.shared(asked, post["record"]["text"]), _told(post)), reverse=True):
            author, found = post["author"].get("did"), _item(post)
            if found is not None and author not in seen:
                seen.add(author)
                yield found
        if len(seen) >= n:
            break


def _is_for_all(post: dict) -> bool:
    """False too for a post whose marks cannot be read."""
    try:
        marks = {mark["val"] for of in (post, post["author"]) for mark in of.get("labels") or []}
        return LEFT_OUT.isdisjoint(marks) and isinstance(post["record"]["text"], str)
    except (AttributeError, KeyError, TypeError):
        return False


def _told(post: dict) -> int:
    """Signs that a post is what a person tells, not an advertisement."""
    linked = _LINK.search(repr((post["record"].get("embed"), post["record"].get("facets"))))
    return bool(_count(post, "likeCount") or _count(post, "replyCount")) + (linked is None)


def _count(post: dict, name: str) -> int:
    return post[name] if type(post.get(name)) is int else 0


def _item(post: dict) -> dict | None:
    author, record = post["author"], post["record"]
    uri, handle = _URI.match(str(post.get("uri"))), str(author.get("handle"))
    if uri is None or _HANDLE.match(handle) is None:
        return None
    # An account whose name no longer leads to it is shown by the service as handle.invalid.
    who = uri.group(1) if handle == "handle.invalid" else handle
    quotes = ", it quotes another post" if _QUOTED.search(repr(record.get("embed"))) else ""
    return connect.item(url=PAGE % (who, uri.group(2)), title=("%s (@%s)" % (author.get("displayName") or "", handle)).strip(),
                        day=record.get("createdAt"), description="likes: %d, replies: %d%s. %s" % (
                            _count(post, "likeCount"), _count(post, "replyCount"), quotes, record["text"]))
