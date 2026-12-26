"""Adapters for the scholarly and archive services that scripts call: one function per endpoint.

Every function checks its arguments, takes its budget, sends one request through the network client
under the service's registry name, and turns the answer into plain items of one shape. None decides
policy: waiting, retrying and cutting a service short are the caller's choices. Hosts and paths come
only from the reach registry; nothing read from an answer becomes a host, a path or a query of a later
request unless it passes the checks that any other value passes.
"""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urljoin

import datafiles
import net
import urls

# The registry entries this module serves, and the functions of each.
REGISTRY = "reach-registry"

# The fields of a work item, in order; a value the service did not give is null, a list is empty.
WORK_FIELDS = ("locator_kind", "locator", "openalex_id", "doi", "arxiv_id", "url", "year", "type", "title",
               "retracted", "updates", "references", "cited_by_count")

# Where the OpenAlex key goes: a query parameter of this name. The client adds it only on the first hop,
# only over https, and only to the registry host; it never appears in a result or a log.
OPENALEX_KEY_PLACEMENT = "query"
OPENALEX_KEY_NAME = "api_key"

# Fixed bounds on what an answer may hand back; anything past them is dropped.
MAX_DEPTH = 64
MAX_ITEMS = 1000
MAX_REFERENCES = 2000
MAX_TITLE_CHARS = 2000
MAX_ID_FIELD_CHARS = 4000
MAX_DOI_CHARS = 300
MAX_YEAR = 9999
MAX_COUNT = 10 ** 9
# Bounds on what a caller may ask.
MAX_QUERY_CHARS = 1000
MAX_PER_PAGE = 200

_JSON = "application/json"
_PAGE = "text/html,*/*;q=0.8"
_SCHEME = "https://"
_OPENALEX_PREFIX = "https://openalex.org/"

_CODE = re.compile(r"^[a-z][a-z0-9-]{0,39}\Z")
_KIND = re.compile(r"^[a-z][a-z0-9_-]{0,59}\Z")
_PATH = re.compile(r"^/[A-Za-z0-9._~/-]{0,200}\Z")
_OPENALEX_ID = re.compile(r"^W[0-9]{1,15}\Z")
_DOI_FORM = re.compile(r"^10\.[0-9]{4,9}/\S+\Z")
_STAMP14 = re.compile(r"^[0-9]{14}\Z")
_DAY = re.compile(r"^([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Strings are removed before brackets are counted; the two branches start with different characters, and a string that
# is never closed goes up to the end, so the pattern runs in linear time.
_STRINGS = re.compile(r'"(?:[^"\\]|\\.)*(?:"|\\?\Z)', re.DOTALL)
_BRACKETS = re.compile(r"[\[\]{}]")


# ---------------------------------------------------------------- results and budgets


@dataclass
class ApiResult:
    """The answer of one call: an outcome of OUTCOMES, plain items, a wait time."""

    outcome: str
    items: list
    retry_after_s: int | None


class Budget:
    """The calls one service may still take in a run, and the minimum interval between two of them."""

    def __init__(self, api: str, *, max_calls: int, min_interval_s: float | None, used: int = 0) -> None:
        if not isinstance(api, str) or _CODE.match(api) is None:
            raise ValueError("api must be a registry code")
        for name, value in (("max_calls", max_calls), ("used", used)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(name + " must be a non-negative integer")
        if min_interval_s is None:
            min_interval_s = 0.0
        if (isinstance(min_interval_s, bool) or not isinstance(min_interval_s, (int, float))
                or not 0 <= min_interval_s < float("inf")):
            raise ValueError("min_interval_s must be a non-negative number")
        self.api = api
        self.max_calls = max_calls
        self.min_interval_s = float(min_interval_s)
        self.used = used
        self._last: float | None = None

    def take(self, env) -> bool:
        """One call: waits for the interval since the last call through env.sleep, then counts it.
        False, without waiting, when the budget is spent."""
        if self.used >= self.max_calls:
            return False
        if self._last is not None and self.min_interval_s > 0:
            wait = self._last + self.min_interval_s - env.monotonic()
            if wait > 0:
                env.sleep(wait)
        self._last = env.monotonic()
        self.used += 1
        return True

    def close(self) -> None:
        """No more calls in this run: the service refused."""
        self.max_calls = min(self.max_calls, self.used)

    def spent(self) -> bool:
        return self.used >= self.max_calls


def _result(outcome: str, items: list | None = None, retry_after_s: int | None = None) -> ApiResult:
    return ApiResult(outcome=outcome, items=list(items or []), retry_after_s=retry_after_s)


# ---------------------------------------------------------------- registry


def _entry(c: net.Client, api: str, function: str) -> tuple[str, str, dict]:
    """The host, the path and the entry that the registry gives a function; a malformed entry is a
    data error of the program."""
    registry = datafiles.load(REGISTRY, home=c.env.home)
    entries = registry.get("entries") if isinstance(registry, dict) else None
    found = None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("id") == api:
            found = entry
            break
    if found is None or found.get("route") != "api" or found.get("status") != "active":
        raise datafiles.DataError("no active registry entry for a service")
    hosts = found.get("hosts")
    endpoints = found.get("endpoints")
    if not isinstance(hosts, list) or not hosts or not isinstance(endpoints, dict):
        raise datafiles.DataError("registry entry without hosts or endpoints")
    host = hosts[0]
    path = endpoints.get(function)
    if not isinstance(host, str) or urls.host(_SCHEME + host + "/") != host:
        raise datafiles.DataError("registry host is not a plain host name")
    if not isinstance(path, str) or _PATH.match(path) is None:
        raise datafiles.DataError("registry endpoint is not a plain path")
    return host, path, found


# ---------------------------------------------------------------- argument checks


def _check_call(c: object, b: object, api: str) -> None:
    if not isinstance(c, net.Client):
        raise TypeError("c must be a net.Client")
    if not isinstance(b, Budget):
        raise TypeError("b must be a Budget")
    if b.api != api:
        raise ValueError("the budget belongs to another service")


def _check_flag(value: object, name: str) -> None:
    if not isinstance(value, bool):
        raise TypeError(name + " must be a boolean")


def _check_per_page(per_page: object) -> int:
    if isinstance(per_page, bool) or not isinstance(per_page, int):
        raise TypeError("per_page must be an integer")
    if not 1 <= per_page <= MAX_PER_PAGE:
        raise ValueError("per_page out of range")
    return per_page


def _check_query(query: object) -> str:
    if not isinstance(query, str):
        raise TypeError("query must be a string")
    if not query.strip() or len(query) > MAX_QUERY_CHARS or _CONTROL.search(query):
        raise ValueError("query must be one line of text within the length cap")
    try:
        query.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("query is not valid text") from None
    return query


def _check_text_arg(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(name + " must be a string")
    return value


def _clean_doi(value: str) -> str | None:
    """The lower-case DOI of a value in any DOI form, within the stored length; else None."""
    found = urls.doi(value)
    if found is None or len(found) > MAX_DOI_CHARS or _DOI_FORM.match(found) is None:
        return None
    # A DOI goes into a path: a dot segment would move the request to another path of the host.
    if any(segment in (".", "..") for segment in found.split("/")):
        return None
    return found


def _path_doi(found: str) -> str:
    """A DOI written into a path: every character but the slash is escaped when it is not plain."""
    return quote(found, safe="/")


# ---------------------------------------------------------------- one request


def _send(c: net.Client, b: Budget, api: str, function: str, url: str, *, accept: str = _JSON,
          key: net.KeyRef | None = None) -> net.Result | None:
    """Take the budget, then send. None when the budget is spent (nothing is sent)."""
    if not b.take(c.env):
        return None
    return c.get(url, purpose=function.replace("_", "-"), api=api, accept=accept, key=key)


def _failure(result: net.Result) -> ApiResult | None:
    """The outcome of an answer that carries no usable body; None for a 2xx answer within the cap."""
    outcome = result.outcome
    if outcome == "ok":
        return None
    if outcome == "http-error":
        status = result.status
        if status in (404, 410):
            return _result("not-found")
        if status == 429:
            return _result("rate-limited", retry_after_s=result.retry_after_s)
        if isinstance(status, int) and status >= 500:
            return _result("down", retry_after_s=result.retry_after_s)
        if isinstance(status, int) and 300 <= status < 400:
            return _result("invalid-body")
        return _result("refused")
    if outcome in ("dns", "connect", "tls", "timeout", "reset", "redirect-limit"):
        return _result("down")
    if outcome == "too-large":
        return _result("invalid-body")
    # excluded or blocklisted host, private address, screen, scheme, unusable URL
    return _result("refused")


# ---------------------------------------------------------------- body parsing


class _Invalid(Exception):
    """A body that is not one JSON value within the caps."""


def _reject_constant(token: str) -> object:
    raise _Invalid(token)


def _no_duplicates(pairs: list) -> dict:
    value: dict = {}
    for name, item in pairs:
        if name in value:
            raise _Invalid("duplicate key")
        value[name] = item
    return value


def _too_deep(text: str) -> bool:
    depth = 0
    for match in _BRACKETS.finditer(_STRINGS.sub("", text)):
        if match.group() in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        else:
            depth -= 1
    return False


def _parse(body: object) -> object:
    """One JSON value from a body: UTF-8, nesting within MAX_DEPTH, no NaN or Infinity, no repeated key.
    Raises _Invalid otherwise."""
    if not isinstance(body, bytes) or not body:
        raise _Invalid("empty")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise _Invalid("not utf-8") from None
    if text.startswith("﻿"):
        text = text[1:]
    if _too_deep(text):
        raise _Invalid("too deep")
    try:
        return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_no_duplicates)
    except (ValueError, RecursionError):
        raise _Invalid("not json") from None


# ---------------------------------------------------------------- field readers (wrong types give None)


def _text(value: object, cap: int) -> str | None:
    if not isinstance(value, str) or not value or len(value) > cap:
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # an unpaired surrogate cannot be written to a file
        return None
    return value


def _number(value: object, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


def _kind(value: object) -> str | None:
    text = _text(value, 60)
    if text is None or _KIND.match(text) is None:
        return None
    return text


def _doi_field(value: object) -> str | None:
    text = _text(value, MAX_ID_FIELD_CHARS)
    return _clean_doi(text) if text is not None else None


def _url_field(value: object) -> str | None:
    text = _text(value, urls.MAX_URL_CHARS)
    return urls.canonical(text) if text is not None else None


def _openalex_id(value: object) -> str | None:
    text = _text(value, 64)
    if text is None:
        return None
    if text.startswith(_OPENALEX_PREFIX):
        text = text[len(_OPENALEX_PREFIX):]
    return text if _OPENALEX_ID.match(text) else None


# ---------------------------------------------------------------- work items


def _work(**fields: object) -> dict:
    """A work item with every field; the locator is derived from the DOI, else the arXiv ID, else the URL."""
    item: dict = {name: None for name in WORK_FIELDS}
    item["updates"] = []
    item["references"] = []
    item.update(fields)
    if item["arxiv_id"] is None and item["url"] is not None:
        item["arxiv_id"] = urls.arxiv_id(item["url"])
    found = None
    if item["doi"] is not None:
        found = urls.locator(item["doi"])
    if found is None and item["arxiv_id"] is not None:
        found = urls.locator("arXiv:" + item["arxiv_id"])
    if found is None and item["url"] is not None:
        found = urls.locator(item["url"])
    if found is not None and len(found[1]) <= urls.MAX_URL_CHARS:
        item["locator_kind"], item["locator"] = found
        if found[0] == "arxiv" and item["arxiv_id"] is None:
            item["arxiv_id"] = found[1]
    return item


def _unique(items: list) -> list:
    """Items in order, each work once (by locator, else by OpenAlex ID)."""
    seen: set = set()
    kept = []
    for item in items:
        if item["locator"] is not None:
            key = (item["locator_kind"], item["locator"])
        else:
            key = ("openalex", item["openalex_id"])
        if key in seen:
            continue
        seen.add(key)
        kept.append(item)
    return kept


def _openalex_work(raw: object) -> dict | None:
    """A work item from an OpenAlex work object; None when it has no OpenAlex ID."""
    if not isinstance(raw, dict):
        return None
    work_id = _openalex_id(raw.get("id"))
    if work_id is None:
        return None
    doi = _doi_field(raw.get("doi"))
    ids = raw.get("ids")
    if doi is None and isinstance(ids, dict):
        doi = _doi_field(ids.get("doi"))
    location = raw.get("primary_location")
    url = _url_field(location.get("landing_page_url")) if isinstance(location, dict) else None
    title = _text(raw.get("title"), MAX_TITLE_CHARS)
    if title is None:
        title = _text(raw.get("display_name"), MAX_TITLE_CHARS)
    retracted = raw.get("is_retracted")
    references = []
    referenced = raw.get("referenced_works")
    if isinstance(referenced, list):
        seen: set = set()
        for value in referenced:
            found = _openalex_id(value)
            if found is not None and found not in seen:
                seen.add(found)
                references.append({"locator_kind": "openalex", "locator": found})
                if len(references) >= MAX_REFERENCES:
                    break
    return _work(openalex_id=work_id, doi=doi, url=url, year=_number(raw.get("publication_year"), 1, MAX_YEAR),
                 type=_kind(raw.get("type")), title=title,
                 retracted=retracted if isinstance(retracted, bool) else None, references=references,
                 cited_by_count=_number(raw.get("cited_by_count"), 0, MAX_COUNT))


# ---------------------------------------------------------------- OpenAlex


def _openalex_key(entry: dict, key: bool) -> net.KeyRef | None:
    env_name = entry.get("key_env")
    if not key or not isinstance(env_name, str):
        return None
    return net.KeyRef(env_name=env_name, host=entry["hosts"][0], placement=OPENALEX_KEY_PLACEMENT,
                      name=OPENALEX_KEY_NAME)


def _openalex_list(result: net.Result) -> ApiResult:
    try:
        body = _parse(result.body)
    except _Invalid:
        return _result("invalid-body")
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        return _result("invalid-body")
    items = []
    for raw in body["results"][:MAX_ITEMS]:
        item = _openalex_work(raw)
        if item is not None:
            items.append(item)
    return _result("ok", _unique(items))


def openalex_search(c: net.Client, b: Budget, query: str, *, per_page: int, key: bool) -> ApiResult:
    """Works that match a search text, best first."""
    _check_call(c, b, "openalex")
    query = _check_query(query)
    per_page = _check_per_page(per_page)
    _check_flag(key, "key")
    host, path, entry = _entry(c, "openalex", "openalex_search")
    url = _SCHEME + host + path + "?search=" + quote(query, safe="") + "&per-page=" + str(per_page)
    result = _send(c, b, "openalex", "openalex_search", url, key=_openalex_key(entry, key))
    if result is None:
        return _result("over-budget")
    return _failure(result) or _openalex_list(result)


# ---------------------------------------------------------------- doi.org


def doi_target(c: net.Client, b: Budget, doi: str) -> ApiResult:
    """The landing URL that doi.org names for a DOI: its redirect target, read without following it, so
    the resolver alone is asked here and the page is fetched later under the page rules."""
    _check_call(c, b, "doi-org")
    _check_text_arg(doi, "doi")
    found = _clean_doi(doi)
    if found is None:
        return _result("not-found")
    host, path, _ = _entry(c, "doi-org", "doi_target")
    url = _SCHEME + host + path + _path_doi(found)
    # The client's own policy is set aside for this one request, so that its log hook and its host
    # intervals still apply; the redirect doi.org answers with is then reported, not followed.
    original = c.policy
    c.policy = dataclasses.replace(original, max_redirects=0)
    try:
        result = _send(c, b, "doi-org", "doi_target", url, accept=_PAGE)
    finally:
        c.policy = original
    if result is None:
        return _result("over-budget")
    location = result.headers.get("location")
    if result.outcome != "redirect-limit" or result.status not in net.REDIRECT_STATUSES or location is None:
        if result.outcome == "ok":
            return _result("invalid-body")
        return _failure(result) or _result("invalid-body")
    try:
        joined = urljoin(result.url, location.strip(" \t"))
    except ValueError:
        return _result("invalid-body")
    target = _url_field(joined)
    if target is None:
        return _result("invalid-body")
    return _result("ok", [{"url": target}])


# ---------------------------------------------------------------- Wayback


def _wayback_date(date: object) -> str:
    """YYYY, YYYY-MM or YYYY-MM-DD as the digits of a Wayback timestamp prefix."""
    if not isinstance(date, str):
        raise TypeError("date must be a string")
    match = _DAY.match(date)
    if match is None:
        raise ValueError("date must be YYYY, YYYY-MM or YYYY-MM-DD")
    year, month, day = match.groups()
    try:
        datetime.strptime("-".join((year, month or "01", day or "01")), "%Y-%m-%d")
    except ValueError:
        raise ValueError("date is not a calendar date") from None
    return year + (month or "") + (day or "")


def _capture_stamp(value: object) -> str | None:
    text = _text(value, 14)
    if text is None or _STAMP14.match(text) is None:
        return None
    try:
        moment = datetime.strptime(text, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _archived_url(value: object, hosts: list) -> str | None:
    """An archived copy's URL, only on a host of the archive's registry entry and under its copy path,
    always over https."""
    found = _url_field(value)
    if found is None:
        return None
    name = urls.host(found)
    if name not in hosts:
        return None
    rest = found.split("://", 1)[1]
    if not rest[len(name):].startswith("/web/"):
        return None
    return urls.canonical(_SCHEME + rest)


def wayback_closest(c: net.Client, b: Budget, url: str, *, date: str) -> ApiResult:
    """The archived copy of a URL captured closest to a date. No usable copy gives not-found; absence
    from the archive is not evidence that the page never existed."""
    _check_call(c, b, "wayback")
    _check_text_arg(url, "url")
    stamp = _wayback_date(date)
    target = urls.canonical(url)
    if target is None:
        return _result("not-found")
    name = urls.host(target)
    if name is None or urls.in_list(name, c.policy.excluded) or urls.in_list(name, c.policy.blocklisted):
        # A host that may not be reached is not reached through its archive either.
        return _result("refused")
    host, path, entry = _entry(c, "wayback", "wayback_closest")
    request = (_SCHEME + host + path + "?url=" + quote(target, safe="") + "&timestamp=" + stamp)
    result = _send(c, b, "wayback", "wayback_closest", request)
    if result is None:
        return _result("over-budget")
    failure = _failure(result)
    if failure is not None:
        return failure
    try:
        body = _parse(result.body)
    except _Invalid:
        return _result("invalid-body")
    if not isinstance(body, dict):
        return _result("invalid-body")
    snapshots = body.get("archived_snapshots")
    closest = snapshots.get("closest") if isinstance(snapshots, dict) else None
    if not isinstance(closest, dict) or closest.get("available") is not True:
        return _result("not-found")
    status = closest.get("status")
    if status is not None and status != "200":
        return _result("not-found")
    archived = _archived_url(closest.get("url"), [h for h in entry["hosts"] if isinstance(h, str)])
    if archived is None:
        return _result("invalid-body")
    return _result("ok", [{"archived_url": archived, "captured": _capture_stamp(closest.get("timestamp"))}])
