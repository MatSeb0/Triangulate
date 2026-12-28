"""YouTube, by its Data API with a key: videos that people and companies publish, what each one says it is about, and how many saw it, liked it
and wrote under it. Of the 100 searches that the key has in a day a query takes one; a second request, of another and larger count, asks for
the facts of all the videos found, since the list of a search holds neither their length nor their numbers, and cuts their descriptions.
YouTube also gives videos that only resemble the query, so one stays when its title, description or tags hold words of the subject, and
those whose title holds more of them go first. What is said in a video is in no answer. ways.py reads one video and its comments with what
is here."""

from __future__ import annotations

import re
from datetime import timedelta

import apis
import connect

KEY = ("header", "X-Goog-Api-Key")
KEY_ENV = "YOUTUBE_API_KEY"
PAGE = "https://www.youtube.com/watch?v="
PARTS = "snippet,contentDetails,statistics,paidProductPlacementDetails"
FOUND = 25
_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
_LONG = re.compile(r"P(?:([0-9]+)D)?(?:T(?:([0-9]+)H)?(?:([0-9]+)M)?(?:([0-9]+)S)?)?\Z")


def search(ask, query: str, n: int):
    if not ask.client.env.has_env(KEY_ENV):
        raise connect.Stop(apis._result("closed"))
    asked = [word.casefold() for word in connect.subject(query)]
    if not asked:
        return
    sent = {"part": "snippet", "type": "video", "q": query, "maxResults": FOUND}
    language = _language(ask.language)
    if language:
        sent["relevanceLanguage"] = language
    ids = list(dict.fromkeys(filter(None, map(_id, connect.rows(ask("search", sent), "items")))))
    if not ids:
        return
    videos = {row.get("id"): row for row in connect.rows(ask("videos", {"part": PARTS, "id": ",".join(ids)}), "items")}
    found = filter(None, (_video(one, videos.get(one), asked) for one in ids))
    yield from sorted(found, key=lambda item: -connect.shared(asked, item["title"]))       # among equals, the order of YouTube


def _id(row: dict) -> str | None:
    named = row.get("id")
    one = named.get("videoId") if isinstance(named, dict) else None
    return one if isinstance(one, str) and _ID.match(one) else None


def _language(asked: str | None) -> str | None:
    """The language as YouTube names it: two letters, but for Chinese, whose two scripts it tells apart."""
    parts = (asked or "").casefold().replace("_", "-").split("-")
    if parts[0] == "zh":
        return "zh-Hant" if {"hant", "tw", "hk"} & set(parts) else "zh-Hans"
    return parts[0] if re.match(r"[a-z]{2}\Z", parts[0]) else None


def _video(one: str, row: dict | None, asked: list) -> dict | None:
    """The item of a video; None for one that is not on the subject, that asks for an account, or whose facts did not come or have another form."""
    try:
        about = row["snippet"]
        held = " ".join([about["title"], about["description"], *(about.get("tags") or [])])
        if connect.shared(asked, held) < min(2, len(asked)) or for_accounts(row):
            return None
        return connect.item(url=PAGE + one, title=about["title"], day=about.get("publishedAt"),
                            description="%s. %s" % (facts(row), connect.passage(about["description"], asked)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def for_accounts(row: dict) -> bool:
    """True for a video that YouTube shows only to people with an account that says their age."""
    return (row["contentDetails"].get("contentRating") or {}).get("ytRating") == "ytAgeRestricted"


def facts(row: dict) -> str:
    """Whose a video is, its length and its numbers. YouTube leaves out a number that the author hides, and counts 0 comments when they
    are closed."""
    about, numbers = row["snippet"], row.get("statistics") or {}
    said = ["video of YouTube by " + about["channelTitle"], _long(row["contentDetails"].get("duration")),
            {"live": "live now", "upcoming": "not broadcast yet"}.get(about.get("liveBroadcastContent"))]
    said += ["{:,} {}".format(int(numbers[name]), of) for name, of in (("viewCount", "views"), ("likeCount", "likes"))
             if numbers.get(name) is not None]
    comments = int(numbers.get("commentCount") or 0)
    said.append("{:,} comments".format(comments) if comments else "no comments, or closed")
    if (row.get("paidProductPlacementDetails") or {}).get("hasPaidProductPlacement") is True:
        said.append("its author says that it holds paid promotion")
    return ", ".join(filter(None, said))


def _long(duration: object) -> str | None:
    match = _LONG.match(duration) if isinstance(duration, str) else None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups()) if match else (0, 0, 0, 0)
    whole = timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
    return "%s long" % whole if whole else None
