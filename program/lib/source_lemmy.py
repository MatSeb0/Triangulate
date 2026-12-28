"""Lemmy, forums of the same kind as Reddit, through the search of its largest site, which also holds the comments that people
write on the others: comments, which hold what people tell, and after them the discussions, that come in the same answer. Each
search is one request, since the site asks for a minute between two. It asks for every word, anywhere in the text and inside
other words too, and gives first what got most votes: a long comment on something else holds any three words, so one stays only
when a passage of it holds them together, and that passage is what is shown."""

from __future__ import annotations

from urllib.parse import urlsplit

import connect

WORDS = 3
# Comments that make a discussion worth opening.
MIN_COMMENTS = 5
PAGE = "https://lemmy.world/%s/%d"
# Sites that closed: what was written there is read in the copy of this one. Any other is read where it was written, once, as any page.
CLOSED = ("lemm.ee", "kbin.social")


def search(ask, query: str, n: int):
    subject = connect.subject(query)
    if not subject:
        return
    answer = ask("search", {"q": " ".join(subject[:WORDS]), "type_": "All", "sort": "TopAll", "limit": 50})
    asked = [word.casefold() for word in subject]
    for kind, words, called in (("comment", "content", "comment of a user"), ("post", "body", "discussion")):
        found = filter(None, (_found(kind, words, called, row, asked) for row in connect.rows(answer, kind + "s")))
        # First those of a discussion whose title is on the subject; the votes, the order of the service, decide among equals.
        yield from (item for _shared, item in sorted(found, key=lambda pair: -pair[0]))


def _found(kind: str, words: str, called: str, row: dict, asked: list) -> tuple | None:
    """How many of the words sent the title of the discussion has, and the item; None for a row that is not on the subject, was written by
    a program or has another form."""
    sent = asked[:WORDS]
    try:
        thing, name, counts = row[kind], row["post"]["name"], row["counts"]
        passage = connect.passage(thing.get(words), asked)
        if (connect.shared(sent, name + " " + passage) < len(sent) or row["creator"].get("bot_account")
                or kind == "post" and counts["comments"] < MIN_COMMENTS):
            return None
        return connect.shared(sent, name), connect.item(url=_address(kind, thing), title=name, day=thing.get("published"), description=(
            "%s in %s, votes: %s. %s" % (called, row["community"].get("name"), counts.get("score"), passage)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _address(kind: str, thing: dict) -> str:
    return PAGE % (kind, thing["id"]) if urlsplit(thing["ap_id"]).hostname in CLOSED else thing["ap_id"]
