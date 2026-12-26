"""Small rules on a page that was read: its address, its date, its blocks, and whether the way to it went through a login."""

from __future__ import annotations

import re
from urllib.parse import urlsplit
import scan
import textcache
import urls

PDF_NO_TOOL = "pdf-no-tool"
PAID_PART = "paid-part"
PDF_TOOL = "pdftotext"
OPENALEX_KEY_ENV = "OPENALEX_API_KEY"
# Network refusals that name a host the run may not reach.
EXCLUDED_OUTCOMES = frozenset(("excluded-host", "blocklisted-host", "private-address"))
# Live results for which a public archived copy is looked for: dead pages and two technical reasons.
ARCHIVE_REASONS = frozenset(("timeout", "js-rendered"))
MAX_FIELD_CHARS = 500

DATE_METHODS = frozenset(("meta", "json-ld", "time-element", "visible-text", "http-header", "unknown"))
# A date read from an HTTP header or a crawl is never a publication date.
NOT_PUBLISHED_METHODS = frozenset(("http-header", "clock", "archive"))
_URL = re.compile(r"^https?://\S+\Z")


def _doc(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    found = urls.doc_url(value)
    if found is None or _URL.match(found) is None:
        return None
    return found


class _Work:
    def _scan(self, blocks: list, hidden: str) -> tuple[list, list]:
        """The cached blocks without invisible characters, and the scan hits as {pattern_class, line}: a
        line of the cached text, or 0 for hidden text."""
        cap = int(self.params.get("textcache.max_line_chars"))
        clean: list = []
        hits: list[dict] = []
        invisible: dict = {}
        line = 0
        for block in blocks:
            text, removed = scan.strip_invisible(block.text)
            own = textcache.Block(block.kind, block.level, text)
            rendered = textcache.render([own], max_line_chars=cap)
            if own.kind != "heading" and rendered and textcache.heading_level(rendered[0]):
                # Removing invisible characters must not turn page text into a heading line of the cache.
                own = textcache.Block(own.kind, own.level, " ".join(rendered).lstrip("# "))
                rendered = textcache.render([own], max_line_chars=cap)
            if removed:
                # One item per document, at its first line, with the number of page blocks that held them: a
                # page about emoji or a script with joiners holds them on many lines, and one item per line
                # would hide the other hits of the report.
                if not invisible:
                    invisible.update(pattern_class=scan.INVISIBLE_UNICODE, line=line + 1 if rendered else 0,
                                     count=0)
                    hits.append(invisible)
                invisible["count"] += 1
            for offset, text_line in enumerate(rendered, 1):
                for finding in scan.scan(text_line, self.patterns, notices=True):
                    hits.append({"pattern_class": finding.pattern_class, "line": line + offset})
            line += len(rendered)
            clean.append(own)
        if hidden:
            for finding in scan.scan(hidden, self.patterns, notices=True):
                hits.append({"pattern_class": finding.pattern_class, "line": 0})
        unique: dict = {}
        for hit in hits:
            unique.setdefault((hit["pattern_class"], hit["line"]), hit)
        return clean, list(unique.values())


# The last part of an address that names a front page, and a language as a part of an address.
_FRONT_PAGE = re.compile(r"(?:index|default|home|main|inicio|accueil|startseite)(?:\.[a-z]{2,5})?\Z")
_LANG_PART = re.compile(r"[a-z]{2}(?:[-_][a-z]{2})?\Z")


def _through_a_login(result) -> bool:
    """True when the way to the last page of a request went through an address of a login or a subscription. What the
    address asked for already held is the document's own name, also after a change of scheme or host."""
    asked = urlsplit(result.url.lower())
    own = set(asked.path.split("/")) | {asked.hostname, (asked.hostname or "").removeprefix("www.")}
    for hop in result.hops or []:
        if not isinstance(hop, str) or hop in (result.url, result.final_url):
            continue
        split = urlsplit(hop.lower())
        parts = [part for part in split.path.split("/") if part not in own]
        host = split.hostname or ""
        if host.removeprefix("www.") not in own:
            parts += host.split(".")[:-1]
        if any(urls.LOGIN_PART.search("/" + part) for part in parts):
            return True
    return False


def _sent_home(asked: object, final: object) -> bool:
    """True when a deep address of a site ended at the front page of the same site: the document is gone. Of a
    snapshot of the web archive, the pages it copies are compared."""
    if not isinstance(asked, str) or not isinstance(final, str) or asked == final:
        return False
    found = []
    for url in (asked, final):
        copied = urls.archived_original(url)
        split = urlsplit(copied[0] if copied is not None else url)
        parts = [part.lower() for part in split.path.split("/") if part]
        if parts and _LANG_PART.match(parts[0]):
            parts = parts[1:]
        found.append(((split.hostname or "").removeprefix("www."), parts, split.query))
    (host_name, parts, _query), (last_host, last_parts, last_query) = found
    if host_name != last_host or last_parts or last_query or not parts or _FRONT_PAGE.match(parts[-1]):
        return False
    # One plain word (/about) may be a part of a front page; a longer path, or a slug, is a document.
    return len(parts) > 1 or re.search(r"[0-9]|[-_]", parts[0]) is not None


def _clean(value: object) -> str | None:
    """A short plain-text field of a page: sanitized, on one line, within the field bound; None when empty."""
    if not isinstance(value, str):
        return None
    try:
        text = scan.sanitize(value[:MAX_FIELD_CHARS * 4], max_chars=MAX_FIELD_CHARS)
    except (TypeError, ValueError):
        return None
    text = " ".join(text.split())
    return text or None


def _page_blocks(page) -> list:
    """The page's blocks as textcache blocks; anything else in the list is left out."""
    blocks = getattr(page, "blocks", None)
    found = []
    for block in blocks if isinstance(blocks, list) else []:
        text = getattr(block, "text", None)
        kind = getattr(block, "kind", None)
        level = getattr(block, "level", 0)
        if not isinstance(text, str):
            continue
        if kind not in textcache.KINDS:
            kind = "text"
        if isinstance(level, bool) or not isinstance(level, int):
            level = 0
        found.append(textcache.Block(kind, level, text))
    return found


def _usable_blocks(blocks: list) -> bool:
    return any(block.text.strip() for block in blocks)


def _date(value: object, *, published: bool) -> dict:
    """A typed date of the page as {value, method}; an HTTP or crawl date never stands as published."""
    if not isinstance(value, dict):
        return {"value": None, "method": "unknown"}
    method = value.get("method")
    text = value.get("value")
    if method not in DATE_METHODS or (published and method in NOT_PUBLISHED_METHODS):
        return {"value": None, "method": "unknown"}
    if not isinstance(text, str) or not text or len(text) > 40 or method == "unknown":
        return {"value": None, "method": "unknown"}
    return {"value": text, "method": method}
