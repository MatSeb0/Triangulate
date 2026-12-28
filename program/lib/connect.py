"""The common form of a source: an official public interface that is asked a query and whose answers are leads, that is,
addresses to open and check like any page. A list of results proves nothing.

A source is three things, and none of them touches shared code:
- its module, program/lib/source_<name>.py, with search(ask, query, n), which yields item(...) values, best first;
- its entry in program/data/reach-registry.json: status active, adapter "source_<name>", layer, hosts (the interface first,
  then the hosts of the pages it lists), endpoints, budget (max_calls in one run, min_interval_s between calls), rate_limit
  and terms_note, which says what the terms allow and what attribution they ask for. To switch a source off, change its
  status to to-be-tested;
- its tests, tests/sources/test_source_<name>.py.

A module may also set LAYERS (the layers it serves, when they are more than the one of its entry), wants(query) (False
for a query that is not for it, which is then neither asked nor logged), KEY (how a key travels: placement, name and
prefix; the entry's key_env names the variable, which codes.SECRETS lists) and KEYED_INTERVAL_S (the interval when that
key is set). ask.language is the language of the query, or None.

What a service answers is data: it is read within limits of size and depth, a value of the wrong type is dropped, and
no answer, and no error of a module, stops a run.
"""

from __future__ import annotations

import dataclasses
import importlib
import re
import unicodedata
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote

import apis
import datafiles
import fetch_page
import net
import urls

PREFIX = "source_"
MAX_LEADS = 3
MAX_BYTES = 2_000_000
MAX_ROWS = 200
MAX_TITLE_CHARS = 300
MAX_DESCRIPTION_CHARS = 300
MAX_ABSTRACT_CHARS = 20_000
MAX_EXTRACT_CHARS = 12_000
PASSAGE_CHARS = 240
NAME = "Research-Tool"                     # what the program calls itself, as in its user agent
MAX_XML_DEPTH = 64

_ADAPTER = re.compile(r"^source_[a-z][a-z0-9_]{0,39}\Z")
_WORD = re.compile(r"[^\W_](?:[\w.+#-]*[\w+#])?")
# Scripts written without spaces between words: Thai, Lao, Burmese, Khmer, kana and Chinese characters.
_UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
# What Korean writes joined to a name in Latin letters or to a figure.
_PARTICLE = re.compile("(?<=[a-z0-9+#])[\uac00-\ud7a3]+")
# How a page for people starts, where an interface answers data.
_PAGE = re.compile(rb"(?:\xef\xbb\xbf)?\s*<(?:!doctype\s+html|html)\b", re.IGNORECASE)
_SPACE = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")
_DAY = re.compile(r"^([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?(?![0-9])")
_FORMS = {"json": "application/json", "xml": "application/xml, text/xml, application/atom+xml", "text": "text/plain",
          "html": "text/html"}
# Last labels of names that mean something only inside a network.
_LOCAL_NAMES = frozenset(("local", "localhost", "localdomain", "lan", "internal", "intranet", "home", "corp", "arpa"))
_SMALL_WORDS = frozenset((
    "a an and are as at by does for from how in into is it its not of on or that the their these this to vs was what "
    "when where which who why with without "
    "al como con cual cuando de del desde donde el en entre es esta este la las lo los más no o para por qué que se "
    "sin sobre su sus un una y").split())
# Words that say what is wanted of a subject and do not name it. Beside a service that asks for every word they take the place of those
# that do, and what holds only them is about anything.
_GENERAL_WORDS = frozenset((
    "advice any anyone best better can cheap cheapest easy experience experiences good great help how i my new opinion opinions people "
    "quick quickly really recommend recommendation recommendations recommended review reviews tip tips top trick tricks user users way ways "
    "worth you your "
    "alguien barata baratas barato baratos buen buena buenas bueno buenos consejo consejos cuál cuáles cuánto cómo experiencia experiencias "
    "fácil forma formas gente hay manera maneras mejor mejores mi opinion opiniones opinión recomendación recomendaciones recomendar reseña "
    "reseñas rápido truco trucos usuario usuarios vale").split())


class Query(str):
    """A query with the language the plan wrote it in, or None. It is passed as any text; a module that serves
    several languages reads ask.language."""

    language: str | None

    def __new__(cls, text: str, language: object = None) -> "Query":
        query = super().__new__(cls, text)
        query.language = language if isinstance(language, str) else None
        return query


class OutOfTime(Exception):
    """The time left in this call no longer covers one more request."""


class Stop(Exception):
    """A request that gave nothing to read; result is what the caller of the source gets."""

    def __init__(self, result: apis.ApiResult) -> None:
        super().__init__(result.outcome)
        self.result = result


@dataclass(frozen=True)
class Source:
    """One connected source: its registry ID and entry, its module and the layers it serves."""

    id: str
    entry: dict
    module: object
    layers: tuple


# ---------------------------------------------------------------- which source is asked what


def has_module(entry: object) -> bool:
    """True for the registry entry of a source with a module, on or off."""
    return (isinstance(entry, dict) and isinstance(entry.get("adapter"), str)
            and _ADAPTER.match(entry["adapter"]) is not None)


def is_source(entry: object) -> bool:
    """True for the registry entry of a connected source: one with a module, and on."""
    return has_module(entry) and entry.get("status") == "active"


def sources(registry: dict) -> list[Source]:
    """The connected sources, in the order of the registry. One whose module cannot be loaded is left out: the run goes
    on without it, and the tests of the form fail."""
    found = []
    for entry in registry.get("entries") or []:
        if not is_source(entry):
            continue
        try:
            module = importlib.import_module(entry["adapter"])
        except Exception:
            continue
        found.append(Source(entry["id"], entry, module, tuple(getattr(module, "LAYERS", (entry["layer"],)))))
    return found


def _wants(source: Source, query: object) -> bool:
    """False for a query that is not text, or that the module says is not for it."""
    if not isinstance(query, str):
        return False
    try:
        return bool(getattr(source.module, "wants", lambda _query: True)(query))
    except Exception:
        return False


def budget(env, source: Source, used: int) -> apis.Budget:
    """The calls the source may still take in this run, and the interval between two of them."""
    limits = source.entry["budget"]
    interval = limits["min_interval_s"]
    key_env = source.entry.get("key_env")
    if key_env and env.has_env(key_env):
        interval = getattr(source.module, "KEYED_INTERVAL_S", interval)
    return apis.Budget(source.id, max_calls=limits["max_calls"], min_interval_s=interval, used=used)


# ---------------------------------------------------------------- what a source module uses


def words(query: str) -> list[str]:
    """The words of a query that say something, in order: no small word, bare number, operator or qualifier sign."""
    found = [word for word in _WORD.findall(query) if word.casefold() not in _SMALL_WORDS and not word.isdigit()]
    return list(dict.fromkeys(found))


def subject(query: str) -> list[str]:
    """The words of a query that name its subject, or all of them when none does."""
    found = words(query)
    return [word for word in found if word.casefold() not in _GENERAL_WORDS] or found


def shorter(query: str, counts: tuple) -> list[str]:
    """The query cut to its first words, once per count, without repeats: for a service that asks for every word."""
    found = words(query)
    return [text for text in dict.fromkeys(" ".join(found[:count]) for count in counts) if text]


def plain(text: str) -> str:
    """A text without the accents of its Latin letters; other scripts stay, where such a sign makes another letter."""
    return "".join(unicodedata.normalize("NFD", sign)[0] if "\u00c0" <= sign < "\u0250" or "\u1e00" <= sign < "\u1f00" else sign for sign in text)


def shared(asked: list, text: object) -> int:
    """How many of the words asked, in small letters, a text holds: a long word counts by its first letters, for its other
    forms, at the start of a word; one of three letters or fewer only as a whole word. In a script without spaces a word
    may stand anywhere. The accents of Latin letters do not count: people leave them out."""
    asked, text = list(map(plain, asked)), plain(text.casefold()) if isinstance(text, str) else ""
    whole = set(words(_PARTICLE.sub(" ", text)))
    return sum(word in whole if len(word) < 4 and word.isascii()
               else word[:6] in text if _UNSPACED.search(word)
               else re.search(r"(?<![^\W_])" + re.escape(word[:6]), text) is not None for word in asked)


def passage(text: object, asked: list) -> str:
    """The part of a long text that holds most of the first three words asked, which name the subject, and, among equals, of all: what is
    shown of it."""
    text = " ".join(text[:MAX_ABSTRACT_CHARS].split()) if isinstance(text, str) else ""
    step = PASSAGE_CHARS // 4
    parts = [text[:PASSAGE_CHARS]] + [text[at:at + PASSAGE_CHARS].partition(" ")[2] for at in range(step, len(text) - 2 * step, step)]
    return max(parts, key=lambda part: (shared(asked[:3], part), shared(asked, part)))


def rows(answer: object, *path: str) -> list[dict]:
    """The list of objects at a path of an answer; an answer without that list is of another shape."""
    for name in path:
        answer = answer[name]
    if not isinstance(answer, list):
        raise TypeError("not a list")
    return [row for row in answer[:MAX_ROWS] if isinstance(row, dict)]


def item(*, url: object = None, doi: object = None, title: object = None, day: object = None,
         description: object = None, abstract: object = None, extract: object = None, seen: object = None) -> dict:
    """One result as the service gives it; what is not text of the right form is dropped later. Of an abstract only the end is kept.
    extract is for a search engine: the text of the page that it gives, which web.py keeps for a page that refuses programs; seen, the day when it read
    that page."""
    return {"url": url, "doi": doi, "title": title, "date": day, "description": description, "abstract": abstract, "extract": extract,
            "seen": seen}


class _Ask:
    """Sends the requests of one search: ask(endpoint, params, form=, tail=, post=) gives the parsed answer or raises Stop."""

    def __init__(self, client: net.Client, calls: apis.Budget, source: Source, gate) -> None:
        self.client = client
        self.calls = calls
        self.source = source
        self.gate = gate
        self.answered: net.Result | None = None              # the last answer, as it came
        # The language of the query, None when it was not said.
        self.language: str | None = None

    def __call__(self, endpoint: str, params: dict | None = None, *, form: str = "json", tail: str = "", post: dict | None = None,
                 named: str | None = None, most: int = MAX_BYTES) -> object:
        """params go in the query, escaped (a list repeats its name); tail is one more part of the path, escaped too; post is sent as JSON;
        named is the header in which the service wants the name of the program; most, the bytes of the answer, for a service that gives no less."""
        host, path, entry = apis._entry(self.client, self.source.id, endpoint)
        pairs = []
        for name, value in (params or {}).items():
            pairs += [quote(str(name), safe="") + "=" + quote(str(one), safe="")
                      for one in (value if isinstance(value, (list, tuple)) else (value,))]
        url = "https://" + host + path + quote(tail, safe="") + ("?" + "&".join(pairs) if pairs else "")
        if self.gate is not None:
            self.gate(self.calls.min_interval_s)
        if not self.calls.take(self.client.env):
            raise Stop(apis._result("over-budget"))
        given = dict(purpose=endpoint.replace("_", "-"), api=self.source.id, accept=_FORMS[form], max_bytes=most, key=self._key(host))
        if post is None:
            result = self.client.get(url, **given)
        else:
            result = self.client.post(url, post, **dict(given, accept="application/json, text/event-stream"),
                                      named=(named, NAME) if named else None)
        self.answered = result
        if urls.host(result.final_url) not in self.source.entry["hosts"]:
            # It led to a host that the entry does not name, as a page that blocks programs is: a refusal, whatever that
            # page answered.
            self.calls.close()
            raise Stop(apis._result("refused"))
        if result.outcome == "http-error" and (result.status in (451, 999) or result.status not in (404, 410) and
                                               fetch_page.challenge(403, result.headers, result.body)):
            # A refusal under another number, or a check for people with any status.
            self.calls.close()
            raise Stop(apis._result("refused"))
        failure = _spent(result, self.client.env) or apis._failure(result)
        if failure is not None:
            if failure.outcome == "refused" and (result.outcome != "http-error" or result.status in (401, 402, 403)):
                # The service does not serve this program, or led to an address that is not followed, as one of plain
                # http: it is not asked again in the run.
                self.calls.close()
            raise Stop(failure)
        if form == "html" and not fetch_page.challenge(result.status, result.headers, result.body):
            # The page of results that a forum shows to anyone. Its module raises when it finds no list that it knows: that is not "no results".
            return net.decode(result)
        body = _event(result.body) if "text/event-stream" in result.headers.get("content-type", "").lower() else result.body
        try:
            if form != "html" and _PAGE.match(body) is None:
                return _parse(body, form)
        except Stop:
            if "html" not in result.headers.get("content-type", "").lower():
                raise
        # A page where the interface answers data is a check for people, or the end of the service: a refusal.
        self.calls.close()
        raise Stop(apis._result("refused"))

    def _key(self, host: str) -> net.KeyRef | None:
        name = self.source.entry.get("key_env")
        place = getattr(self.source.module, "KEY", None)
        if not name or place is None or not self.client.env.has_env(name):
            return None
        return net.KeyRef(name, host, *place)


def _spent(result: net.Result, env) -> apis.ApiResult | None:
    """A refusal that is a rate limit: some services answer 403 and say in the headers that no call is left."""
    if result.outcome != "http-error" or result.status not in (403, 429):
        return None
    wait = result.retry_after_s
    if result.headers.get("x-ratelimit-remaining") == "0":
        reset = result.headers.get("x-ratelimit-reset", "")
        if wait is None and re.match(r"^[0-9]{1,11}\Z", reset):
            wait = max(0, int(reset) - int(env.now().timestamp()))
    elif wait is None and result.status == 403:
        return None
    return apis._result("rate-limited", retry_after_s=wait)


def _event(body: bytes) -> bytes:
    """The data of the last event of a stream, which is the answer: the ones before it only say that the work goes on."""
    events = [b"\n".join(line[5:].strip() for line in event.splitlines() if line.startswith(b"data:")) for event in re.split(rb"\r?\n\r?\n", body)]
    return next((event for event in reversed(events) if event), b"")


def _parse(body: bytes, form: str) -> object:
    try:
        if form == "json":
            return apis._parse(body)
        return _xml(body) if form == "xml" else body.decode("utf-8")
    except (apis._Invalid, ElementTree.ParseError, LookupError, ValueError):
        raise Stop(apis._result("invalid-body")) from None


def _xml(body: bytes) -> ElementTree.Element:
    """The root of an XML answer in UTF-8. One that declares a document type is refused, since entities grow there."""
    text = body.decode("utf-8")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("document type")
    parser = ElementTree.XMLPullParser(("start", "end"))
    depth, root = 0, None
    for at in range(0, len(text), 65536):
        parser.feed(text[at:at + 65536])
        for event, element in parser.read_events():
            root = element if root is None else root
            depth += 1 if event == "start" else -1
            if depth > MAX_XML_DEPTH:
                raise ValueError("too deep")
    parser.close()
    if root is None:
        raise ValueError("empty")
    return root


# ---------------------------------------------------------------- one search


def _line(value: object, cap: int) -> str | None:
    """A text of an answer as one line within a length, without signs that nobody sees or that turn its direction."""
    if not isinstance(value, str):
        return None
    text = "".join(sign for sign in value[:cap * 4] if unicodedata.category(sign) != "Cf")
    text = _SPACE.sub(" ", text).strip()[:cap].rstrip()
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return text or None


def _lines(value: object) -> str | None:
    """An extract as clean lines, within a length."""
    if not isinstance(value, str):
        return None
    kept = filter(None, (_line(line, MAX_EXTRACT_CHARS) for line in value[:MAX_EXTRACT_CHARS].splitlines()))
    return "\n".join(kept) or None


def _day(value: object) -> str | None:
    """The day, month or year that a date of an answer starts with."""
    match = _DAY.match(value) if isinstance(value, str) else None
    if match is None:
        return None
    year, month, day = match.groups()
    try:
        date(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return None
    return match.group(0)


def _open_web(url: str, policy: net.Policy) -> bool:
    """True when an address, and the page of which it is an archived copy, are on hosts that a researcher may open."""
    original = urls.archived_original(url)
    for address in (url, original[0]) if original else (url,):
        host = urls.host(address)
        if (host is None or urls.is_ip_literal(host) or "." not in host or host.rsplit(".", 1)[-1] in _LOCAL_NAMES
                or urls.in_list(host, policy.excluded) or urls.in_list(host, policy.blocklisted)):
            return False
    return True


def _clean(raw: dict, policy: net.Policy) -> dict | None:
    """The result with a canonical address, its title, date and description within limits; None without an address that
    a researcher may open."""
    url = apis._url_field(raw.get("url"))
    if url is not None and not _open_web(url, policy):
        return None
    doi = apis._doi_field(raw.get("doi"))
    found = urls.locator(doi) if doi is not None else urls.locator(url) if url is not None else None
    if found is None:
        return None
    day = _day(raw.get("date"))
    return {"locator_kind": found[0], "locator": found[1], "doi": doi, "url": url,
            "title": _line(raw.get("title"), MAX_TITLE_CHARS), "year": int(day[:4]) if day else None, "date": day,
            "description": _line(raw.get("description"), MAX_DESCRIPTION_CHARS),
            "summary": apis.ending(_line(raw.get("abstract"), MAX_ABSTRACT_CHARS)), "extract": _lines(raw.get("extract")),
            "seen": _day(raw.get("seen"))}


def search(client: net.Client, calls: apis.Budget, source: Source, query: str, *, n: int, gate=None) -> apis.ApiResult:
    """At most n results of one source for one query, best first. What came before a refusal, a failure or an error of
    the module is kept, together with the outcome that ended the search. gate(interval) runs before each request and may
    raise Stop, or OutOfTime, which passes through when there is nothing to keep."""
    language = getattr(query, "language", None)
    query = apis._check_query(query)
    found: dict = {}
    ended = apis._result("ok")
    ask = _Ask(client, calls, source, gate)
    ask.language = language
    try:
        for raw in source.module.search(ask, query, n):
            result = _clean(raw, client.policy)
            if result is not None:
                found.setdefault((result["locator_kind"], result["locator"]), result)
            if len(found) >= n:
                break
    except Stop as stop:
        ended = stop.result
    except datafiles.DataError:
        raise
    except OutOfTime:
        if not found:
            raise
        ended = apis._result("busy")
    except Exception:
        # A module that met an answer of another shape, or that has a fault: the other sources go on.
        ended = apis._result("invalid-body")
    return dataclasses.replace(ended, items=list(found.values()))
