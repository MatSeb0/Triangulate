"""Small rules on a page that was read: its address, its date, its blocks, and whether the way to it went through a login."""

from __future__ import annotations

import re
from urllib.parse import SplitResult, parse_qsl, unquote, urlsplit
import scan
import textcache
import urls

PDF_NO_TOOL = "pdf-no-tool"
PAID_PART = "paid-part"
PDF_TOOL = "pdftotext"
OPENALEX_KEY_ENV = "OPENALEX_API_KEY"
# Network refusals that name a host the run may not reach.
EXCLUDED_OUTCOMES = frozenset(("excluded-host", "blocklisted-host", "private-address"))
# Live results for which a public archived copy is looked for: dead pages and three technical reasons.
ARCHIVE_REASONS = frozenset(("timeout", "js-rendered", "unavailable"))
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


# A part of an address, or of a host, that asks for consent to cookies and tracking.
_CONSENT_PART = re.compile(r"(?:[a-z0-9]+[-_.])*(?:consent|consentement|consentimiento|consentimento|consenso|zustimmung"
                           r"|einwilligung|cookie-?wall)(?:[-_.][a-z0-9]+)*\Z")
# Where people write; and a part of an address that names one document: a long number, or a title of three words.
_FORUM_PART = re.compile(r"(?:forums?|community|communities|boards?|threads?|topics?|discussions?|showthread|viewtopic)"
                         r"(?:[.][a-z]{2,5})?\Z")
_NUMBER = re.compile(r"[0-9]{5}")
_TITLE = re.compile(r"[^\W_]+(?:[-_][^\W_]+){2}")
# Sections that are lists of documents, and all those whose front page lists what they hold. That of another, as /vat, may be the text into
# which its pages were joined.
_LISTS = frozenset(("publications", "news", "blog", "articles", "stories", "press", "events", "jobs"))
_FRONTS = _LISTS | {"support", "help", "forum", "forums", "community", "communities", "discussions", "boards", "questions", "careers", "products"}
# What the title of a page says when the server cannot give the document now.
_SORRY = re.compile(r"\b(?:(?:temporarily|currently) (?:unavailable|not available|offline)|(?:server|service|site|website) (?:is )?unavailable"
                    r"|under maintenance|temporalmente no disponible|no disponible temporalmente|en mantenimiento|temporairement indisponible"
                    r"|vorübergehend nicht (?:verfügbar|erreichbar)|temporariamente indisponível)\b", re.IGNORECASE)


def _split(url: str) -> SplitResult:
    """An address in small letters and in parts; of a snapshot of the web archive, that of the page it copies."""
    copied = urls.archived_original(url)
    return urlsplit((copied[0] if copied is not None else url).lower())


def _names_a_login(asked: SplitResult, address: SplitResult) -> bool:
    """True when an address holds a part of a login or a subscription. What the address asked for already held is the
    document's own name, also after a change of scheme or host."""
    host, own_host = ((split.hostname or "").removeprefix("www.") for split in (address, asked))
    parts = [part.split(";")[0] for part in address.path.split("/") if part not in asked.path.split("/")]
    if host != own_host:
        parts += host.split(".")[:-1]
    return any(urls.LOGIN_PART.search("/" + part) for part in parts)


def _through_a_login(result) -> bool:
    """True when the way to the last page of a request went through an address of a login or a subscription."""
    asked = _split(result.url)
    return any(isinstance(hop, str) and hop not in (result.url, result.final_url) and _names_a_login(asked, _split(hop))
               for hop in result.hops or [])


def _is_a_login(address: SplitResult) -> bool:
    """True when the last part of an address, or a name of its host, is a login by itself."""
    parts = [part.split(";")[0] for part in address.path.split("/") if part]
    if len(parts) > 1 and _FRONT_PAGE.match(parts[-1]):
        parts.pop()
    host = address.hostname or ""
    return any(urls.LOGIN_NAME.match(name) for name in parts[-1:] + host.removesuffix(urls.site(host)).split("."))


def _keeps(address: SplitResult, page: SplitResult) -> bool:
    """True when an address carries that of another page, to go back to it."""
    wanted, site = (unquote(page.path).rstrip("/"), unquote(page.query)), urls.site(page.hostname or "")
    for _name, value in parse_qsl(address.query):
        value = unquote(value)
        try:
            back = urlsplit(value)
            if (back.path.rstrip("/"), back.query) == wanted and (urls.site(back.hostname) == site if back.hostname else value[:1] == "/"):
                return True
        except ValueError:                                   # it is no address
            continue
    return False


def _goes_back(result) -> bool:
    """True when the way ended at another address that keeps the one that was asked for, or one through which it went."""
    final = _split(result.final_url or result.url)
    before = [_split(hop) for hop in [result.url, *(result.hops or [])] if isinstance(hop, str) and hop != result.final_url]
    return any(page.path.rstrip("/") != final.path.rstrip("/") and _keeps(final, page) for page in before)


def _ends_at_a_login(result) -> bool:
    """True when an address ended at a login, whatever that page says. A word that other addresses hold too, as /account or /docs/sso,
    counts only beside the address to go back to; and so does any, when the address asked for is itself named as a login."""
    asked, final = _split(result.url), _split(result.final_url or result.url)
    if _is_a_login(asked):
        return _is_a_login(final) and _goes_back(result)
    return _is_a_login(final) or _names_a_login(asked, final) and _goes_back(result)


def _ends_at_a_consent(result) -> bool:
    """True when the way ended at a page that asks for consent and keeps the address that was asked for, to go back to it."""
    asked, final = _split(result.url), _split(result.final_url or result.url)
    names, own = ([*split.path.split("/"), *(split.hostname or "").split(".")[:-2]] for split in (final, asked))
    return _goes_back(result) and any(map(_CONSENT_PART.match, names)) and not any(map(_CONSENT_PART.match, own))


def _is_the_front(url: object) -> bool:
    """True for the front page of a whole site, not of a section."""
    parts = [part for part in _split(url).path.split("/") if part] if isinstance(url, str) else ["?"]
    return all(_LANG_PART.match(part) or _FRONT_PAGE.match(part) for part in parts)


def _sent_home(asked: object, final: object) -> bool:
    """True when a deep address of a site ended at the front page of the same site, or of the section that held it, or a bare number at a list:
    the document is gone. Of a snapshot of the web archive, the pages it copies are compared."""
    if not isinstance(asked, str) or not isinstance(final, str) or asked == final:
        return False
    found = []
    for url in (asked, final):
        split = _split(url)
        parts = [part for part in split.path.split("/") if part]
        if parts and _LANG_PART.match(parts[0]):
            parts = parts[1:]
        found.append(((split.hostname or "").removeprefix("www."), parts, split.query))
    (host_name, parts, query), (last_host, last_parts, last_query) = found
    if last_query or not parts or _FRONT_PAGE.match(parts[-1]):
        return False
    if last_parts and _FRONT_PAGE.match(last_parts[-1]):
        last_parts = last_parts[:-1]
    if host_name == last_host and not last_parts:
        # One plain word (/about) may be a part of a front page; a longer path, or a slug, is a document.
        return len(parts) > 1 or re.search(r"[0-9]|[-_]", parts[0]) is not None
    if host_name == last_host and parts[-2:-1] == ["node"] and parts[-1].isdecimal() and len(last_parts) == 1 and last_parts[0] in _LISTS:
        return True                                          # Drupal's own address of a document, which leads to its name while it exists
    if last_parts and set(re.split(r"[-_]", parts[-1])) & set(last_parts):
        return False                                         # /customer-service-and-support is now /support
    if host_name == last_host and len(last_parts) < len(parts) and parts[:len(last_parts)] == last_parts and last_parts[-1] in _FRONTS and (
            _NUMBER.search(parts[-1]) or _TITLE.search(parts[-1])):
        return True                                          # and not /terms/20230315, which is now /terms
    # A thread, sent to the front page of another part of the site.
    return (urls.site(host_name) == urls.site(last_host) and _FRONTS.issuperset(last_parts)
            and any(map(_FORUM_PART.match, parts + host_name.split(".")[:-2]))
            and any(_NUMBER.search(part) or _TITLE.search(part) for part in [*parts, query]))


def _sent_to_a_notice(asked: str, final: str, title: object) -> bool:
    """True when a deep address ended at the front page of another host of the same site, whose title says that it is not available now. One
    that moved to another host ends at a page with a title of its own."""
    hosts = [(_split(url).hostname or "").removeprefix("www.") for url in (asked, final)]
    return (hosts[0] != hosts[1] and urls.site(hosts[0]) == urls.site(hosts[1]) and _is_the_front(final) and not _is_the_front(asked)
            and _SORRY.search(str(title or "")) is not None)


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
