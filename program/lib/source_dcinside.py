"""DCInside, the largest forums of Korea, one for each subject, through the page of results that it shows to anyone, since it has no
interface for programs. It is asked for the nearest to the words and not for the newest, which are any post with one of them. Even so the
list holds posts with only some of the words, and stories and lists where they come by chance: a post stays when what is shown of it holds
every word that was sent, and its title at least one. Korean joins words to others and to particles, so a word counts anywhere in the text."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

import connect

WORD_COUNTS = (3, 2)
# Results under which the words are cut and asked again.
ENOUGH = 3
MAX_ROW_CHARS = 20_000
LIST = 'class="sch_result_list"'
NOTHING = 'class="notfound_box"'

_HANGUL = re.compile("[\uac00-\ud7a3]")
_LINK = re.compile(r'<a href="(https://gall\.dcinside\.com/(?:[a-z]+/)?board/view/\?id=\w+)&(?:amp;)?no=([0-9]+)"[^>]*>(.*?)</a>', re.DOTALL)
_PASSAGE = re.compile(r'<p class="link_dsc_txt">(.*?)</p>', re.DOTALL)
_FORUM = re.compile(r'class="sub_txt">(.*?)</a>', re.DOTALL)
_DATE = re.compile(r'class="date_time">([0-9]{4})\.([0-9]{2})\.([0-9]{2})')
_TAG = re.compile(r"<[^>]*>")


def wants(query: str) -> bool:
    return _HANGUL.search(query) is not None


def search(ask, query: str, n: int):
    seen: set = set()
    for text in connect.shorter(" ".join(connect.subject(query)), WORD_COUNTS):
        asked = text.casefold().split()
        found = []
        for title, passage, item in _rows(ask("search", tail=_escaped(text), form="html")):
            named = _held(asked, title)
            if named and _held(asked, title + " " + passage) == len(asked) and item["url"] not in seen:
                seen.add(item["url"])
                # First those whose title holds the first words together, then more of them; the order of the service decides among equals.
                found.append((("".join(asked[:2]) in title.casefold().replace(" ", ""), named), item))
        yield from (item for _rank, item in sorted(found, key=lambda pair: pair[0], reverse=True))
        if len(seen) >= min(n, ENOUGH):
            break


def _escaped(text: str) -> str:
    """The words as the site writes them in its paths: escaped, with a point in the place of each percent sign."""
    return quote(text, safe="").replace(".", "%2E").replace("%", ".")


def _held(asked: list, text: str) -> int:
    return sum(word in text.casefold() if _HANGUL.search(word) else connect.shared([word], text) for word in asked)


def _rows(page: str) -> list:
    """The posts of a page of results. One without a list that says that it found nothing has none; any other is of another form."""
    _before, listed, rest = page.partition(LIST)
    if not listed and NOTHING in page:
        return []
    parts = rest.partition("</ul>")[0].split("<li>")[1:connect.MAX_ROWS + 1]
    found = [row for row in (_row(part[:MAX_ROW_CHARS]) for part in parts) if row]
    if not found:
        raise ValueError("no list of posts")
    return found


def _row(part: str) -> tuple | None:
    link, words, forum, day = (pattern.search(part) for pattern in (_LINK, _PASSAGE, _FORUM, _DATE))
    if link is None:
        return None
    title, passage = _text(link[3]), _text(words[1]) if words else ""
    return title, passage, connect.item(
        url="%s&no=%s" % (link[1], link[2]), title=title, day="-".join(day.groups()) if day else None,
        description="post of a user in the forum %s. %s" % (_text(forum[1]) if forum else "not said", passage))


def _text(part: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", part)).split())
