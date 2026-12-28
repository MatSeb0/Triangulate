"""Mastodon, public posts by hashtag, as its largest server knows them: posts of people of many servers, each one what one person tells.
Without an account its search of words answers an empty list, so the subject is turned into a few likely tags, the first words joined and
then alone, and of the last posts of each one those stay that hold other words of the query. A person who did not agree to be found by a
search, or who writes that robots are not welcome, is left out, and so are programs, groups, and links that nobody answered; one author
gives one post. The page of a post is
drawn by a script, so the address given is that of the post in the interface, which holds its text and the address of the page."""

from __future__ import annotations

import html
import re

import connect

MIN_WORDS = 3
PAGE = "https://mastodon.social/api/v1/statuses/"
_NO_ROBOTS = re.compile(r"\bno-?(?:bots?|robots?|index|archive|search)\b", re.IGNORECASE)


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.subject(query)]
    seen: set = set()
    for tag, held in _tags(asked):
        rest = [word for word in asked if word not in held]
        found = []
        for post in connect.rows(ask("tag", {"limit": 40}, tail=tag)):
            try:
                text = _text(post["content"])
                shared = connect.shared(rest, text)
                if _is_for_all(post) and _told(post) and len(held) + shared >= min(MIN_WORDS, len(asked)):
                    found.append((shared, _told(post), post["account"]["acct"], _item(post, text, rest + held)))
            except (AttributeError, KeyError, TypeError):
                continue
        # The order of the service, the last first, stays among equals.
        for _shared, _signs, author, item in sorted(found, key=lambda one: one[:2], reverse=True):
            if author not in seen:
                seen.add(author)
                yield item
        if len(seen) >= n:
            break


def _tags(asked: list) -> list:
    """Each tag to ask for, with the words of the query that it holds."""
    tags = {}
    for held in (asked[:2], asked[:1], asked[1:2]):
        tag = re.sub(r"\W", "", "".join(held))
        if tag and not tag.isdigit():
            tags.setdefault(tag, held)
    return list(tags.items())


def _text(content: str) -> str:
    """The words of a post, without the marks of its page."""
    marked = re.sub(r"</p>|<br", r" \g<0>", content[:connect.MAX_ABSTRACT_CHARS])
    return " ".join(html.unescape(re.sub(r"<[^<>]*>", "", marked)).split())


def _is_for_all(post: dict) -> bool:
    account = post["account"]
    return (account["bot"] is False and account.get("group") is not True and account["indexable"] is True
            and account.get("discoverable") is not False and account.get("noindex") is not True and not _NO_ROBOTS.search(str(account.get("note")))
            and post.get("reblog") is None and post.get("sensitive") is False and post.get("visibility") == "public")


def _told(post: dict) -> int:
    """Signs that a post is what a person tells, not a link to something."""
    return bool(post.get("replies_count") or post.get("favourites_count")) + (post.get("card") is None)


def _item(post: dict, text: str, asked: list) -> dict | None:
    if re.match(r"[0-9]{1,20}\Z", post["id"]) is None:
        raise TypeError("not an id")
    account = post["account"]
    return connect.item(url=PAGE + post["id"], title="%s (@%s)" % (account.get("display_name") or "", account["acct"]), day=post.get("created_at"),
                        description="post of a user, likes: %s, replies: %s. %s" % (
                            post.get("favourites_count"), post.get("replies_count"), connect.passage(text, asked)))
