"""The words that the public pages of some networks carry for programs, though a person sees them drawn by JavaScript: a post, or a video with
its description and, on TikTok, what is said in it. The page is asked for once, by its own address, and gives this to everybody, without
an account. What only an account sees (most comments and replies, what is private) is not in it and is not looked for.

`read` gives a ways.Found; a reason when the network says that the post is not there or is closed; None for any other page, and for one of
these whose data have changed of form: then it is judged as any page. With a key for the interface of YouTube its videos are read by ways.py,
and never here."""

from __future__ import annotations

import html.parser
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import captions
from ways import CLOSED, NOT_PUBLIC, Found, paragraphs

_ACCOUNT = ("LOGIN_REQUIRED", "AGE_VERIFICATION_REQUIRED", "AGE_CHECK_REQUIRED")      # with them YouTube asks for an account
_CODES = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_PLAYER = re.compile(r"ytInitialPlayerResponse\s*=\s*(?=\{)")
_TIKTOK_DATA = re.compile(r'<script[^>]*\bid="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>\s*(?=\{)')
_LINKED_DATA = re.compile(r"<script[^>]*application/ld\+json[^>]*>\s*(?=[\[{])")


def read(address: str, body: bytes, file) -> Found | str | None:
    """address: where the way to the page ended. file: a function that gives the text of a file that the page names, or None."""
    for form, reader in READERS:
        match = form.match(address)
        if match is not None:
            try:
                return reader(match, body.decode("utf-8", "replace"), file)
            except (AttributeError, LookupError, TypeError, ValueError):     # its data have another form now
                return None
    return None


# ---------------------------------------------------------------- videos


def _youtube(match: re.Match, text: str, file) -> Found | str | None:
    data = _json(_PLAYER, text)
    video, status = data.get("videoDetails"), (data.get("playabilityStatus") or {}).get("status")
    if status in _ACCOUNT:                                   # whatever else the page holds
        return CLOSED
    if not video:
        return NOT_PUBLIC if status not in (None, "OK") else None
    more = data["microformat"]["playerMicroformatRenderer"]
    said = ["Video of YouTube by " + video["author"], _long(video["lengthSeconds"]), _many(video.get("viewCount"), "views"),
            _many(more.get("likeCount"), "likes")]
    body = paragraphs(", ".join(filter(None, said))) + paragraphs(video["shortDescription"])
    for note in _comments(text):
        body += paragraphs(note)
    return Found("the title and the description of the video, and at most one comment; not what is said in it", body, video["title"],
                 more["publishDate"][:10])


def _comments(text: str) -> list[str]:
    """The comment that YouTube puts in the data of a page, if there is one."""
    try:
        rows = _json(_LINKED_DATA, text).get("comment") or []
        return ["Comment of %s, %s, %s: %s" % (row["author"]["name"], row["dateCreated"][:10], _many(row.get("upvoteCount"), "likes") or "no likes",
                                               row["text"]) for row in rows]
    except (AttributeError, LookupError, TypeError, ValueError):
        return []


def _tiktok(match: re.Match, text: str, file) -> Found | str | None:
    page = _json(_TIKTOK_DATA, text)["__DEFAULT_SCOPE__"]["webapp.video-detail"]
    if page.get("statusCode"):
        return NOT_PUBLIC
    video = page["itemInfo"]["itemStruct"]
    numbers, by = video.get("stats") or {}, video["author"]
    said = ["%s of TikTok" % ("Photos" if video.get("imagePost") else "Video"), _long(video.get("video", {}).get("duration")),
            _many(numbers.get("playCount"), "views"), _many(numbers.get("diggCount"), "likes"), _many(numbers.get("commentCount"), "comments"),
            "marked as an advertisement" if video.get("isAd") else None]
    body = paragraphs(", ".join(filter(None, said))) + paragraphs(video["desc"])
    # Its own words, as the network wrote them down; a translation by machine only when there is nothing else.
    tracks = sorted((one for one in video.get("video", {}).get("subtitleInfos") or [] if one.get("Format") == "webvtt"),
                    key=lambda one: one.get("Source") == "MT")
    found = captions.read(file(tracks[0]["Url"]) or "") if tracks else None
    if found is not None:
        body += "<h2>What is said in it, written down by the network's program%s</h2>%s" % (
            " and translated by a machine" if tracks[0].get("Source") == "MT" else "", "".join(map(paragraphs, found.lines())))
    return Found("the description of the video%s; not its comments" % (" and what is said in it" if found is not None else ", not what is said in it"),
                 body, "%s (@%s) on TikTok" % (by["nickname"], by["uniqueId"]), _day(int(video["createTime"])))


# ---------------------------------------------------------------- posts


def _threads(match: re.Match, text: str, file) -> Found | str:
    return _post(text, match.group(1), "the post alone, without its replies", _day_of(match.group(1)))


def _instagram(match: re.Match, text: str, file) -> Found | str:
    return _post(text, match.group(1), "the words of the post, without its images, its video or its comments", _day_of(match.group(1)))


def _facebook(match: re.Match, text: str, file) -> Found | str:
    return _post(text, None, "the post alone, without its comments; the page does not give its date", None)


def _post(text: str, code: str | None, note: str, day: str | None) -> Found | str:
    """A post by the tags of its page that say what it is to other sites. The page of a post that is not there has none, or those of the
    front page."""
    tags = _Tags()
    tags.feed(text)
    words, where = tags.found.get("og:description"), urlsplit(tags.found.get("og:url") or "").path
    if not words or (code not in where.split("/") if code else where in ("", "/")):
        return NOT_PUBLIC
    # Instagram and Facebook repeat the post after the name of who wrote it.
    title = re.split(r"(?<=on Instagram):\s| \| ", tags.found.get("og:title") or "")[0]
    return Found(note, paragraphs(words), title, day)


class _Tags(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: dict = {}

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = dict(attrs)
        name = values.get("property") or values.get("name")
        if tag == "meta" and name and values.get("content"):
            self.found.setdefault(name, values["content"])


# ---------------------------------------------------------------- helpers


def _json(mark: re.Pattern, text: str) -> dict:
    found = mark.search(text)
    if found is None:
        raise LookupError(mark.pattern)
    return json.JSONDecoder().raw_decode(text, found.end())[0]


def _long(seconds) -> str | None:
    return "%d:%02d long" % divmod(int(seconds), 60) if seconds else None


def _many(number, of: str) -> str | None:
    return "{:,} {}".format(int(number), of) if number not in (None, "") else None


def _day(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()


def _day_of(code: str) -> str | None:
    """The day when a post of Instagram or Threads was published: its code is a number that begins with the moment, in milliseconds."""
    number = 0
    for sign in code[:11]:
        number = number * 64 + _CODES.index(sign)
    day = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=(number >> 23) + 1_314_220_021_721)
    return day.date().isoformat() if 2011 <= day.year <= 2100 else None


READERS = (
    (re.compile(r"https?://(?:www\.|m\.)?youtube\.com/(?:watch\?|shorts/|live/|embed/)"), _youtube),
    (re.compile(r"https?://(?:www\.|m\.)?tiktok\.com/@[^/?#]*/(?:video|photo)/[0-9]+"), _tiktok),
    (re.compile(r"https?://(?:www\.)?threads\.(?:com|net)/(?:@[^/?#]+/post|t)/([A-Za-z0-9_-]{5,40})"), _threads),
    (re.compile(r"https?://(?:www\.)?threads\.(?:com|net)/()\?error=invalid_post"), lambda match, text, file: NOT_PUBLIC),
    (re.compile(r"https?://(?:www\.)?instagram\.com/(?:[^/?#]+/)?(?:p|reels?|tv)/([A-Za-z0-9_-]{5,40})"), _instagram),
    (re.compile(r"https?://(?:www\.|m\.|web\.)?facebook\.com/(?:permalink\.php|story\.php|watch|photo|share|reel|groups/[^/?#]+/(?:posts|permalink)"
                r"|[^/?#]+/(?:posts|videos|photos))(?:[/?]|\Z)"), _facebook),
)
