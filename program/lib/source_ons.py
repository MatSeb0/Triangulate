"""The Office for National Statistics of the United Kingdom, through the search of its site: datasets, bulletins and series. The search gives
pages with any of the words, so one stays when it holds most of them. Many series ended years ago and are still listed: the date is that of
the last release. The figures of a series have an address of their own, for the command "table", which its description gives. A bulletin has
a page for each edition: only the newest is given."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import connect

SITE = "https://www.ons.gov.uk"
TABLE = SITE + "/generator?format=csv&uri="
KINDS = {"dataset_landing_page": "dataset", "timeseries": "series", "bulletin": "bulletin"}      # each asked apart: one would fill the list
MAX_WORDS = 6
_PLACE = re.compile(r"\b(?:UK|U\.K\.|United Kingdom|Great Britain|British|Britain|ONS|Office for National Statistics)(?!\w)", re.IGNORECASE)


def search(ask, query: str, n: int):
    asked = connect.subject(_PLACE.sub(" ", query))[:MAX_WORDS]
    if not asked:
        return
    found: dict = {}
    for row in (row for kind in KINDS for row in connect.rows(ask("search", {"q": " ".join(asked), "content_type": kind, "limit": 50}), "items")):
        page = _page(row, [word.casefold() for word in asked])
        if page is not None:
            key, item = page
            if key not in found or item["date"] > found[key]["date"]:
                found[key] = item                      # in the place of the first edition, which the service put there
    # First those whose title holds more of the words, and among equals one of each kind in turn, in the order of the service.
    turns: dict = {}
    for (kind, _name), item in found.items():
        turns.setdefault(kind, []).append(item)
    ranked = [(-connect.shared([word.casefold() for word in asked], item["title"]), at, item) for listed in turns.values() for at, item in enumerate(listed)]
    yield from (item for _held, _at, item in sorted(ranked, key=lambda one: one[:2]))


def _page(row: dict, asked: list) -> tuple | None:
    """What one page is, for all its editions, and its item; None for one that is not on the subject or has another form."""
    try:
        kind, title, uri, summary = KINDS[row["type"]], row["title"], row["uri"], row.get("summary") or ""
        keywords = " ".join(row.get("keywords") or [])
        # Two of each three words, and one of them in the title.
        if (not uri.startswith("/") or not connect.shared(asked, title)
                or connect.shared(asked, " ".join((title, summary, keywords))) < -(-2 * len(asked) // 3)):
            return None
        # The day in London: midnight there is 23:00 of the day before in summer.
        day = (datetime.fromisoformat(row["release_date"]) + timedelta(hours=1)).date().isoformat()
        edition = row.get("edition")
        return (kind, title if kind == "bulletin" else uri), connect.item(
            url=SITE + uri, title=title + (", " + edition if edition else ""), day=day,
            description="%s of the ONS, last release %s%s. %s" % (
                kind, day, ", its table: %s%s " % (TABLE, uri) if kind == "series" else "", summary))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
