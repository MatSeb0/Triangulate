"""Tavily, a search engine of the whole web for programs, asked with the key of an account; without the key nothing is sent. Only its basic
search is used, one credit each: never the answer that it writes, nor its tools that open, crawl or research. Of each page it gives up to three
pieces chosen for the words, which are what is shown, and its text from the beginning, some 10,000 characters: together they are the extract,
since a piece may come from further on. "site:" goes in the fields that the service has for it, which take several sites and sites to leave out."""

from __future__ import annotations

import re
from email.utils import parsedate_to_datetime

import apis
import connect

KEY = ("header", "Authorization", "Bearer ")
KEY_ENV = "TAVILY_API_KEY"
OPTIONS = {"search_depth": "basic", "chunks_per_source": 3, "include_raw_content": "text", "include_published_date": True}
SPENT = (432, 433)                         # no credit is left in the month: it is not asked again in the run
APART = "\n[...]\n"
_SITE = re.compile(r"(?:\bOR\s+)?(?<![\w-])(-?)site:(?:https?://)?([^\s()\"',]+)", re.IGNORECASE)
_EMPTY = re.compile(r"\(\s*\)")


def wants(query: str) -> bool:
    return bool(connect.words(_parted(query)[0]))


def search(ask, query: str, n: int):
    if not ask.client.env.has_env(KEY_ENV):
        raise connect.Stop(apis._result("refused"))
    words, sites = _parted(query)
    try:
        answer = ask("search", post={"query": words, "max_results": n, **OPTIONS, **sites})
    except connect.Stop:
        if ask.answered is not None and ask.answered.status in SPENT:
            ask.calls.close()
        raise
    for row in connect.rows(answer, "results"):
        pieces = [part.strip() for part in _text(row.get("content")).split("[...]") if part.strip()]
        whole = _text(row.get("raw_content"))
        flat = " ".join(whole.split())
        yield connect.item(url=row.get("url"), title=row.get("title"), day=_day(row.get("published_date")), description=APART.join(pieces) or whole,
                           extract=APART.join([part for part in pieces if " ".join(part.split()) not in flat] + [whole] * bool(flat)))


def _parted(query: str) -> tuple[str, dict]:
    """The words without their "site:", and the sites in the fields of the service, where "site:.gov" is "*.gov"."""
    sites: dict = {}
    for less, site in _SITE.findall(query):
        site = site.rstrip("/.").lower()
        sites.setdefault("exclude_domains" if less else "include_domains", []).append("*" + site if site.startswith(".") else site)
    return " ".join(_EMPTY.sub(" ", _SITE.sub(" ", query)).split()), sites


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _day(value: object) -> str | None:
    """The day of "Tue, 11 Mar 2025 17:00:00 GMT", by which the service says when a page was published or last changed."""
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (AttributeError, IndexError, TypeError, ValueError):
        return None
