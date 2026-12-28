"""Every network request of the scripts: GET over http and https, each hop checked before it is sent.

This is the only module that opens a connection. Each hop is put in canonical form, tested against the
host lists and the screen of the policy, resolved once, and sent only when every resolved address is publicly
routable; the connection goes to a checked address, with the host name used only for TLS and the Host
header. Redirects are followed here, never by a library.

The robots file of a site is not requested: it asks and does not block. The page is asked for once and
what it answers decides; a refusal is never retried under another name.
"""

from __future__ import annotations

import codecs
import email.utils
import http.client
import io
import json
import ipaddress
import math
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass
from datetime import timezone
from typing import Callable, Protocol
from urllib.parse import quote, unquote, unquote_plus, urljoin, urlsplit

import codes
import urls

# Failure kinds a transport reports; each is also an outcome of a request.
TRANSPORT_KINDS = ("dns", "connect", "tls", "timeout", "reset")

SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}

# At most this many redirects are followed, whatever a policy asks for.
MAX_REDIRECTS = 5
REDIRECT_STATUSES = frozenset((301, 302, 303, 307, 308))

# A generic name, which says that a program reads.
USER_AGENT_FORM = "Research-Tool/%s (automated reader)"
# The one private address that may be asked: the local search service on this computer. It comes only
# from this setting, is off without it, and only Client.local_search and local_alive read it.
LOCAL_ENV = "TRIANGULATE_SEARXNG_URL"
LOCAL_HOST = "127.0.0.1"
LOCAL_PATH = "/search"
LOCAL_HEALTH = "/healthz"
KEY_PLACEMENTS = ("query", "header")
KEY_PREFIXES = ("", "Bearer ", "Token ")

MAX_POST_BYTES = 20_000
# Caps on what a server may send back.
MAX_ADDRESSES = 64
MAX_HEADERS = 100
MAX_HEADER_CHARS = 8192
MAX_RETRY_AFTER_S = 86400
META_SNIFF_BYTES = 4096
# Codecs that browsers never use for a page, whatever it declares: escape and encoding schemes that would
# turn plain bytes into other characters. A page that names one is read as UTF-8.
_NOT_PAGE_CODECS = frozenset(("utf-7", "unicode-escape", "raw-unicode-escape", "punycode", "idna", "undefined",
                              "charmap"))

_CODE = re.compile(r"^[a-z][a-z0-9-]{0,39}\Z")
_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}\Z")
_OUT_VALUE = re.compile(r"^[\x20-\x7e]{1,2048}\Z")
_SECRET_VALUE = re.compile(r"^[\x21-\x7e]{8,1024}\Z")
_LOCAL = re.compile(r"^http://127\.0\.0\.1:([0-9]{4,5})\Z")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]{0,31}):")
_TARGET = re.compile(r"^/[\x21-\x7e]{0,8191}\Z")
_CHARSET = re.compile(r"^[A-Za-z0-9._:-]{1,40}\Z")
_META_CHARSET = re.compile(rb"<meta[^>]{0,500}?charset\s{0,5}=\s{0,5}[\"']?([A-Za-z0-9._:-]{1,40})", re.IGNORECASE)


class TransportError(Exception):
    """A request that got no HTTP answer; kind is one of TRANSPORT_KINDS."""

    def __init__(self, kind: str) -> None:
        if kind not in TRANSPORT_KINDS:
            raise ValueError("unknown transport failure kind")
        super().__init__(kind)
        self.kind = kind


@dataclass
class RawResponse:
    """What a transport returns: the status, the headers as sent, the body cut at the cap."""

    status: int
    headers: list
    body: bytes
    truncated: bool


class Transport(Protocol):
    """Name resolution and one GET exchange with one address. Nothing else."""

    def resolve(self, host: str) -> list[str]:
        ...

    def send(self, *, scheme: str, host: str, ip: str, port: int, target: str,
             headers: list[tuple[str, str]], timeout: float, max_bytes: int) -> RawResponse:
        ...


# The installed transport; None: the socket transport.
_TRANSPORT: Transport | None = None


def install_transport(t: Transport) -> None:
    """Use another transport for every later request of this process."""
    if not callable(getattr(t, "resolve", None)) or not callable(getattr(t, "send", None)):
        raise TypeError("a transport needs resolve and send")
    global _TRANSPORT
    _TRANSPORT = t


def reset_transport() -> None:
    """Go back to the socket transport."""
    global _TRANSPORT
    _TRANSPORT = None


def _transport() -> Transport:
    return _TRANSPORT if _TRANSPORT is not None else SocketTransport()


# ---------------------------------------------------------------- policy


@dataclass(frozen=True)
class KeyRef:
    """An API key: the variable that holds it, the only host it goes to, and where it is placed."""

    env_name: str
    host: str
    placement: str
    name: str
    # What stands before the key in a header, for example "Bearer ".
    prefix: str = ""


@dataclass
class Policy:
    """The rules every request of a command follows."""

    user_agent: str
    timeout_s: float
    max_bytes: int
    max_redirects: int
    throttle_s: float
    excluded: frozenset
    blocklisted: frozenset
    screen: Callable[[str], bool] | None


# ---------------------------------------------------------------- results


@dataclass
class Result:
    """The answer to one request, after its redirects; never raised, always returned."""

    outcome: str
    status: int | None
    url: str
    final_url: str
    hops: list
    headers: dict
    body: bytes
    truncated: bool
    elapsed_ms: int
    retry_after_s: int | None


def local_port(env) -> int | None:
    """The port of the local search service; None when it is not set or is anything but this computer."""
    match = _LOCAL.match(env.setting(LOCAL_ENV) or "")
    port = int(match.group(1)) if match else 0
    return port if 1024 <= port <= 65535 else None


def _plain_scheme(url: str) -> str | None:
    match = _SCHEME.match(url)
    return match.group(1).lower() if match else None


def _check_url(url: object) -> tuple[str | None, str | None]:
    """(canonical URL, None) or (None, outcome) for a URL that cannot be requested."""
    if not isinstance(url, str):
        return None, "invalid-url"
    if "\r" in url or "\n" in url or "\x00" in url:
        # A line break anywhere in a URL is refused, even where canonical form would trim it.
        return None, "invalid-url"
    scheme = _plain_scheme(url.strip(" \t"))
    if scheme is not None and scheme not in SCHEMES:
        return None, "scheme"
    value = urls.canonical(url)
    if value is None:
        return None, "invalid-url"
    return value, None


def _parts(url: str) -> tuple[str, str, int, str]:
    """(scheme, host without brackets, port, request target) of a canonical URL."""
    split = urlsplit(url)
    scheme = split.scheme
    host_name = urls.host(url) or ""
    port = split.port or DEFAULT_PORTS[scheme]
    target = split.path or "/"
    if split.query:
        target += "?" + split.query
    return scheme, host_name, port, target


def _carries(url: str, secrets: list[str]) -> bool:
    """True when a URL holds one of the values sent with this request, in any escaping."""
    if not secrets:
        return False
    forms = (url, unquote(url), unquote_plus(url))
    return any(secret in form for secret in secrets for form in forms)


def _clean_headers(raw: object, secrets: list[str]) -> tuple[dict[str, str], bool]:
    """Response headers as a dict with lower-case names, and whether a Location was dropped because it
    echoed a secret. A header whose name or value holds a line break or a NUL, a value over the cap, a
    value that echoes a secret, and headers past the cap are dropped; repeated names are joined with a
    comma."""
    out: dict[str, str] = {}
    echoed_location = False
    if not isinstance(raw, (list, tuple)):
        return out, echoed_location
    for item in raw[:MAX_HEADERS]:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        name, value = item
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        if _TOKEN.match(name) is None or len(value) > MAX_HEADER_CHARS:
            continue
        if "\r" in value or "\n" in value or "\x00" in value:
            continue
        key = name.lower()
        if _carries(value, secrets):
            echoed_location = echoed_location or key == "location"
            continue
        out[key] = out[key] + ", " + value.strip() if key in out else value.strip()
    return out, echoed_location


def _retry_after(value: str | None, env) -> int | None:
    """Seconds to wait from a Retry-After value (seconds or an HTTP date), capped; None when absent or
    unreadable."""
    if value is None:
        return None
    text = value.strip()
    if text.isascii() and text.isdigit() and len(text) <= 12:
        return min(int(text), MAX_RETRY_AFTER_S)
    if len(text) > 64:
        return None
    try:
        when = email.utils.parsedate_to_datetime(text)
    except Exception:  # unreadable dates raise different errors on different versions
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    seconds = (when - env.now()).total_seconds()
    return max(0, min(int(math.ceil(seconds)), MAX_RETRY_AFTER_S))


def _inflate(body: bytes, encoding: str, cap: int) -> tuple[bytes, bool] | None:
    """Body without its gzip or deflate coding, cut at the cap so a small compressed body cannot grow
    past it; None for a coding this module does not read."""
    coding = encoding.strip().lower()
    if coding in ("gzip", "x-gzip"):
        attempts = (zlib.MAX_WBITS | 16,)
    elif coding == "deflate":
        attempts = (zlib.MAX_WBITS, -zlib.MAX_WBITS)
    else:
        return None
    for wbits in attempts:
        engine = zlib.decompressobj(wbits)
        try:
            data = engine.decompress(body, cap + 1)
        except zlib.error:
            continue
        if len(data) > cap or engine.unconsumed_tail:
            return data[:cap], True
        return data, False
    return b"", False


def _plain_literal(ip: str) -> str | None:
    """The address in its standard written form, or None when the text is not a bare address."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    text = str(address)
    return None if "%" in text else text


def _host_header(host_name: str, port: int, scheme: str) -> str:
    shown = "[" + host_name + "]" if ":" in host_name else host_name
    return shown if port == DEFAULT_PORTS[scheme] else shown + ":" + str(port)


# ---------------------------------------------------------------- the client


class Client:
    """Sends GET requests under one policy; keeps the time of the last request to each host."""

    def __init__(self, env, policy: Policy, log: Callable[[dict], None] | None = None) -> None:
        if not isinstance(policy, Policy):
            raise TypeError("policy must be a Policy")
        if log is not None and not callable(log):
            raise TypeError("log must be callable")
        self.env = env
        self.policy = policy
        self._log = log
        self._last: dict[str, float] = {}

    # ------------------------------------------------------------ public

    def get(self, url: str, *, purpose: str, api: str | None = None, accept: str | None = None,
            max_bytes: int | None = None, key: KeyRef | None = None,
            deadline: float | None = None) -> Result:
        """GET a URL and follow its redirects. Never raises for a network condition or for the URL's
        content; raises ValueError or TypeError only for arguments a caller got wrong."""
        if not isinstance(purpose, str) or _CODE.match(purpose) is None:
            raise ValueError("purpose must be a code")
        if api is not None and (not isinstance(api, str) or _CODE.match(api) is None):
            raise ValueError("api must be a code or None")
        if accept is not None and (not isinstance(accept, str) or _OUT_VALUE.match(accept) is None):
            raise ValueError("accept must be a plain header value")
        if max_bytes is None:
            max_bytes = self.policy.max_bytes
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
            raise ValueError("max_bytes must be a positive integer")
        if key is not None:
            if not isinstance(key, KeyRef):
                raise TypeError("key must be a KeyRef")
            if (key.placement not in KEY_PLACEMENTS or not isinstance(key.name, str)
                    or _TOKEN.match(key.name) is None or key.env_name not in codes.SECRETS
                    or not isinstance(key.host, str) or key.prefix not in KEY_PREFIXES):
                raise ValueError("malformed key reference")
        if deadline is not None and (isinstance(deadline, bool) or not isinstance(deadline, (int, float))):
            raise TypeError("deadline must be a number")
        return self._request(url, purpose=purpose, api=api, accept=accept or "*/*", cap=max_bytes, key=key,
                             deadline=deadline)

    def post(self, url: str, data: dict, *, purpose: str, api: str, accept: str, max_bytes: int, key: KeyRef | None = None,
             named: tuple[str, str] | None = None) -> Result:
        """POST an object as JSON to a service of the registry, for one that takes its queries in no other way. The rules are those of
        get(), and a redirect is never followed: what was asked is not handed to another address. named is one more header, for a service
        that asks the program to say its name in it."""
        if _CODE.match(purpose) is None or _CODE.match(api) is None or _OUT_VALUE.match(accept) is None:
            raise ValueError("malformed request")
        if key is not None and (key.placement != "header" or key.env_name not in codes.SECRETS or key.prefix not in KEY_PREFIXES):
            raise ValueError("malformed key reference")
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(body) > MAX_POST_BYTES:
            raise ValueError("a body too long")
        extra = [("Content-Type", "application/json"), ("Content-Length", str(len(body))), *([named] if named else [])]
        return self._request(url, purpose=purpose, api=api, accept=accept, cap=max_bytes, key=key, deadline=None, sent=(body, extra))

    def local_search(self, params: dict[str, str], *, api: str, max_bytes: int) -> Result:
        """GET /search of the local search service, with these parameters. The caller gives no address: a
        page or an agent cannot choose one, and get() refuses this one like any private address. The screen
        reads the query, which the service passes on. A redirect is never followed."""
        if _CODE.match(api) is None:
            raise ValueError("api must be a code")
        started = self.env.monotonic()
        trace = _Trace(self, "local-search", api, started)
        port = local_port(self.env)
        if port is None:
            trace.log(0, None, "", None, "private-address", 0, started)
            return trace.result("private-address")
        target = LOCAL_PATH + "?" + "&".join(quote(name, safe="") + "=" + quote(value, safe="")
                                             for name, value in params.items())
        if _TARGET.match(target) is None:
            raise ValueError("an unsafe request target")
        url = "http://%s:%d%s" % (LOCAL_HOST, port, target)
        refusal, raw = self._refusal(url, LOCAL_HOST), None
        if refusal is not None:
            trace.log(0, None, "", None, refusal, 0, started)
            return trace.result(refusal)
        trace.url = url
        trace.hops.append(url)
        headers, _query = self._headers("http", LOCAL_HOST, port, 0, "application/json", None, [])
        try:
            raw = _transport().send(scheme="http", host=LOCAL_HOST, ip=LOCAL_HOST, port=port, target=target,
                                    headers=headers, timeout=float(self.policy.timeout_s), max_bytes=max_bytes)
        except TransportError as failure:
            refusal = failure.kind
        except OSError:
            refusal = "reset"
        else:
            refusal, raw = _checked_raw(raw, max_bytes)
        if refusal is not None:
            trace.log(0, LOCAL_HOST, url, None, refusal, 0, started)
            return trace.result(refusal)
        trace.status = raw.status
        trace.keep(_clean_headers(raw.headers, [])[0], raw.body, raw.truncated)
        if 200 <= raw.status < 300:
            outcome = "too-large" if raw.truncated else "ok"
        else:
            outcome = "redirect-limit" if raw.status in REDIRECT_STATUSES else "http-error"
        trace.log(0, LOCAL_HOST, url, raw.status, outcome, len(raw.body), started)
        return trace.result(outcome)

    def local_alive(self) -> bool:
        """True when the local search service answers. It carries no query and leaves no line in the log."""
        port = local_port(self.env)
        if port is None:
            return False
        headers, _query = self._headers("http", LOCAL_HOST, port, 0, "*/*", None, [])
        try:
            raw = _transport().send(scheme="http", host=LOCAL_HOST, ip=LOCAL_HOST, port=port, target=LOCAL_HEALTH,
                                    headers=headers, timeout=2.0, max_bytes=100)
        except (TransportError, OSError):
            return False
        return raw.status == 200

    # ------------------------------------------------------------ one request and its hops

    def _request(self, url: object, *, purpose: str, api: str | None, accept: str, cap: int,
                 key: KeyRef | None, deadline: float | None, sent: tuple[bytes, list] | None = None) -> Result:
        started = self.env.monotonic()
        trace = _Trace(self, purpose, api, started)
        current, refusal = _check_url(url)
        if refusal is not None:
            trace.log(0, None, "", None, refusal, 0, started)
            return trace.result(refusal, "")
        trace.url = current
        limit = 0 if sent else max(0, min(int(self.policy.max_redirects), MAX_REDIRECTS))
        secrets: list[str] = []
        hop = 0
        while True:
            hop_started = self.env.monotonic()
            scheme, host_name, port, target = _parts(current)
            refusal = self._refusal(current, host_name)
            if refusal == "screen":
                trace.log(hop, None, "", None, refusal, 0, hop_started)
                return trace.result(refusal)
            trace.hops.append(current)
            if refusal is None:
                refusal, raw = self._exchange(current, scheme, host_name, port, target, hop, accept, cap, key,
                                              deadline, secrets, sent)
            if refusal is not None:
                trace.log(hop, host_name, current, None, refusal, 0, hop_started)
                return trace.result(refusal)
            headers, echoed = _clean_headers(raw.headers, secrets)
            trace.status = raw.status
            location = headers.get("location")
            if echoed and raw.status in REDIRECT_STATUSES:
                # A redirect that echoes a key would hand it to the next host.
                trace.log(hop, host_name, current, raw.status, "screen", len(raw.body), hop_started)
                return trace.result("screen")
            if raw.status in REDIRECT_STATUSES and location is not None:
                if hop >= limit:
                    trace.keep(headers, raw.body, raw.truncated)
                    trace.log(hop, host_name, current, raw.status, "redirect-limit", len(raw.body), hop_started)
                    return trace.result("redirect-limit")
                trace.log(hop, host_name, current, raw.status, "redirect", len(raw.body), hop_started)
                following, refusal = self._next_hop(current, location, secrets)
                if refusal is not None:
                    # The refused target is not recorded: it may be malformed, or carry what it must not.
                    trace.log(hop + 1, None, "", None, refusal, 0, self.env.monotonic())
                    return trace.result(refusal)
                current = following
                hop += 1
                continue
            body, truncated = raw.body, raw.truncated
            coding = headers.get("content-encoding")
            if coding is not None and coding.strip().lower() not in ("", "identity"):
                inflated = _inflate(body, coding, cap)
                if inflated is not None:
                    body, cut = inflated
                    truncated = truncated or cut
                    headers.pop("content-encoding", None)
                    headers.pop("content-length", None)
            if 200 <= raw.status < 300:
                outcome = "too-large" if truncated else "ok"
            else:
                outcome = "http-error"
            trace.keep(headers, body, truncated)
            trace.retry_after = _retry_after(headers.get("retry-after"), self.env)
            trace.log(hop, host_name, current, raw.status, outcome, len(body), hop_started)
            return trace.result(outcome)

    def _refusal(self, url: str, host_name: str) -> str | None:
        """The host-list and screen test of one hop."""
        if urls.in_list(host_name, self.policy.excluded):
            return "excluded-host"
        if urls.in_list(host_name, self.policy.blocklisted):
            return "blocklisted-host"
        check = self.policy.screen
        if check is not None:
            try:
                allowed = check(url) is True
            except Exception:  # a screen that cannot decide refuses
                allowed = False
            if not allowed:
                return "screen"
        return None

    def _next_hop(self, current: str, location: str, secrets: list[str]) -> tuple[str | None, str | None]:
        """The canonical URL a redirect points to, or the outcome that stops the request."""
        if len(location) > urls.MAX_URL_CHARS:
            return None, "invalid-url"
        try:
            joined = urljoin(current, location.strip(" \t"))
        except ValueError:
            return None, "invalid-url"
        following, refusal = _check_url(joined)
        if refusal is not None:
            return None, refusal
        if current.startswith("https:") and following.startswith("http:"):
            # Plain http is never sent after https: the same address is asked for over https, unless it is the one that sent here.
            following, refusal = _check_url("https:" + following[5:])
            if refusal is not None or following == current:
                return None, "scheme"
        if _carries(following, secrets):
            # A redirect that echoes a key would hand it to the next host.
            return None, "screen"
        return following, None

    def _wait_turn(self, host_name: str, deadline: float | None) -> bool:
        """Keep the minimum interval between two requests to one host; False when the deadline would
        pass while waiting."""
        interval = float(self.policy.throttle_s)
        now = self.env.monotonic()
        last = self._last.get(host_name)
        if last is not None and interval > 0:
            wait = last + interval - now
            if wait > 0:
                if deadline is not None and now + wait >= deadline:
                    return False
                self.env.sleep(wait)
        self._last[host_name] = self.env.monotonic()
        return True

    def _headers(self, scheme: str, host_name: str, port: int, hop: int, accept: str, key: KeyRef | None,
                 secrets: list[str]) -> tuple[list[tuple[str, str]], str]:
        """Request headers of one hop, and the query text of a key placed in the query."""
        headers = [("Host", _host_header(host_name, port, scheme)), ("User-Agent", self.policy.user_agent), ("Accept", accept),
                   ("Accept-Encoding", "identity"), ("Connection", "close")]
        query = ""
        if key is not None and hop == 0 and scheme == "https" and host_name == key.host.lower():
            value = self.env.secret(key.env_name)
            if isinstance(value, str) and _SECRET_VALUE.match(value) is not None:
                secrets.append(value)
                if key.placement == "header":
                    headers.append((key.name, key.prefix + value))
                else:
                    query = quote(key.name, safe="") + "=" + quote(value, safe="")
        for name, value in headers:
            if _TOKEN.match(name) is None or _OUT_VALUE.match(value) is None:
                raise ValueError("an unsafe request header")
        return headers, query

    def _exchange(self, url: str, scheme: str, host_name: str, port: int, target: str, hop: int, accept: str,
                  cap: int, key: KeyRef | None, deadline: float | None,
                  secrets: list[str], sent: tuple[bytes, list] | None = None) -> tuple[str | None, RawResponse | None]:
        """Resolve, check every address, keep the host interval and send to a checked address."""
        transport = _transport()
        if urls.is_ip_literal(host_name):
            addresses = [host_name]
        else:
            try:
                answer = transport.resolve(host_name)
            except TransportError as failure:
                return failure.kind, None
            except (OSError, UnicodeError, ValueError):
                return "dns", None
            if not isinstance(answer, (list, tuple)) or not answer or len(answer) > MAX_ADDRESSES:
                return "dns", None
            if not all(isinstance(ip, str) for ip in answer):
                return "private-address", None
            addresses = list(dict.fromkeys(answer))
        if not all(urls.is_global_ip(ip) for ip in addresses):
            return "private-address", None
        # The connection goes to the checked address written as a plain literal, so that nothing below
        # can read it as a name and resolve it again; an answer in any other form is refused.
        literals = [_plain_literal(ip) for ip in addresses]
        if any(literal is None for literal in literals):
            return "private-address", None
        addresses = list(dict.fromkeys(literals))
        if deadline is not None and deadline - self.env.monotonic() <= 0:
            return "timeout", None
        if not self._wait_turn(host_name, deadline):
            return "timeout", None
        headers, query = self._headers(scheme, host_name, port, hop, accept, key, secrets)
        posted = {}
        if sent is not None:
            posted = {"body": sent[0]}
            headers += sent[1]
            if any(_TOKEN.match(name) is None or _OUT_VALUE.match(value) is None for name, value in sent[1]):
                raise ValueError("an unsafe request header")
        if query:
            target = target + ("&" if "?" in target else "?") + query
        if _TARGET.match(target) is None:
            raise ValueError("an unsafe request target")
        failure = "connect"
        for index, ip in enumerate(addresses):
            timeout = float(self.policy.timeout_s)
            if deadline is not None:
                left = deadline - self.env.monotonic()
                if left <= 0:
                    return "timeout", None
                timeout = min(timeout, left)
            try:
                raw = transport.send(scheme=scheme, host=host_name, ip=ip, port=port, target=target,
                                     headers=list(headers), timeout=timeout, max_bytes=cap, **posted)
            except TransportError as error:
                failure = error.kind
                if error.kind == "connect" and index + 1 < len(addresses):
                    continue
                return failure, None
            except OSError:
                return "reset", None
            return _checked_raw(raw, cap)
        return failure, None


def _checked_raw(raw: object, cap: int) -> tuple[str | None, RawResponse | None]:
    """A transport answer in the shape this module expects, cut at the cap; anything else is a reset."""
    if not isinstance(raw, RawResponse):
        return "reset", None
    status = raw.status
    if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 999:
        return "reset", None
    body = raw.body if isinstance(raw.body, bytes) else b""
    truncated = raw.truncated is True
    if len(body) > cap:
        body, truncated = body[:cap], True
    headers = raw.headers if isinstance(raw.headers, (list, tuple)) else []
    return None, RawResponse(status, list(headers), body, truncated)


class _Trace:
    """What one request has met so far, and its log lines."""

    def __init__(self, client: Client, purpose: str, api: str | None, started: float) -> None:
        self.client = client
        self.purpose = purpose
        self.api = api
        self.started = started
        self.url = ""
        self.hops: list[str] = []
        self.status: int | None = None
        self.headers: dict[str, str] = {}
        self.body = b""
        self.truncated = False
        self.retry_after: int | None = None

    def keep(self, headers: dict, body: bytes, truncated: bool) -> None:
        self.headers, self.body, self.truncated = headers, body, truncated

    def log(self, hop: int, host_name: str | None, url: str, status: int | None, outcome: str, size: int,
            hop_started: float) -> None:
        sink = self.client._log
        if sink is None:
            return
        env = self.client.env
        line = {"ts": env.stamp(), "purpose": self.purpose, "api": self.api,
                "host": host_name if host_name else None, "url": url, "status": status, "outcome": outcome,
                "bytes": size, "ms": max(0, int((env.monotonic() - hop_started) * 1000)), "hop": hop}
        sink(line)

    def result(self, outcome: str, url: str | None = None) -> Result:
        env = self.client.env
        final = self.hops[-1] if self.hops else self.url
        return Result(outcome=outcome, status=self.status, url=self.url if url is None else url, final_url=final,
                      hops=list(self.hops), headers=dict(self.headers), body=self.body, truncated=self.truncated,
                      elapsed_ms=max(0, int((env.monotonic() - self.started) * 1000)),
                      retry_after_s=self.retry_after)


# ---------------------------------------------------------------- decoding


def _bom(body: bytes) -> tuple[str | None, int]:
    if body.startswith(b"\xef\xbb\xbf"):
        return "utf-8", 3
    if body.startswith(b"\xff\xfe"):
        return "utf-16-le", 2
    if body.startswith(b"\xfe\xff"):
        return "utf-16-be", 2
    return None, 0


def _header_charset(content_type: object) -> str | None:
    if not isinstance(content_type, str):
        return None
    for piece in content_type.split(";")[1:]:
        name, _sep, value = piece.partition("=")
        if name.strip().lower() == "charset":
            return value.strip().strip("\"'") or None
    return None


def _meta_charset(body: bytes) -> str | None:
    match = _META_CHARSET.search(body[:META_SNIFF_BYTES])
    return match.group(1).decode("ascii") if match else None


def _text_codec(name: str | None) -> str | None:
    """A codec name that decodes bytes to text, or None; plain ASCII and Latin-1 read as Windows-1252,
    as browsers do."""
    if not isinstance(name, str) or _CHARSET.match(name) is None:
        return None
    try:
        info = codecs.lookup(name)
    except LookupError:
        return None
    if not getattr(info, "_is_text_encoding", True) or info.name in _NOT_PAGE_CODECS:
        return None
    if info.name in ("ascii", "latin-1", "iso8859-1"):
        return "cp1252"
    return info.name


def decode(result: Result) -> str:
    """The body as text: charset from a byte-order mark, the Content-Type header or a meta tag, else
    UTF-8; undecodable bytes are replaced. Never raises."""
    body = getattr(result, "body", b"")
    if not isinstance(body, (bytes, bytearray)):
        return ""
    body = bytes(body)
    headers = getattr(result, "headers", {})
    content_type = headers.get("content-type") if isinstance(headers, dict) else None
    try:
        name, skip = _bom(body)
        codec = name or _text_codec(_header_charset(content_type)) or _text_codec(_meta_charset(body)) or "utf-8"
        return body[skip:].decode(codec, "replace")
    except Exception:  # a codec that fails on hostile bytes falls back to UTF-8
        return body.decode("utf-8", "replace")


# ---------------------------------------------------------------- the socket transport


class SocketTransport:
    """The production transport: one resolution, then a socket to the given address, TLS verified
    against the host name, one GET, or one POST, written by http.client, the body read up to the cap. No proxy, no
    cookie, no credentials file, no redirect, no retry but of a name that was not resolved in time."""

    def resolve(self, host: str) -> list[str]:
        for last in (False, True):           # with some fifty sources at once the resolver may give no answer in time: nothing was sent yet
            try:
                infos = socket.getaddrinfo(host, None, 0, socket.SOCK_STREAM)
                break
            except (OSError, UnicodeError, ValueError) as error:
                if last or getattr(error, "errno", None) != socket.EAI_AGAIN:
                    raise TransportError("dns") from None
        found: list[str] = []
        for info in infos:
            address = info[4][0] if len(info) > 4 and info[4] else None
            if isinstance(address, str) and address not in found:
                found.append(address)
        if not found:
            raise TransportError("dns")
        return found

    def send(self, *, scheme: str, host: str, ip: str, port: int, target: str,
             headers: list[tuple[str, str]], timeout: float, max_bytes: int, body: bytes | None = None) -> RawResponse:
        ends = time.monotonic() + timeout
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        connection = None
        try:
            sock.settimeout(timeout)
            try:
                sock.connect((ip, port))
            except socket.timeout:
                raise TransportError("timeout") from None
            except OSError:
                raise TransportError("connect") from None
            if scheme == "https":
                context = ssl.create_default_context()
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                try:
                    sock.settimeout(max(0.001, ends - time.monotonic()))
                    sock = context.wrap_socket(sock, server_hostname=host)
                except socket.timeout:
                    raise TransportError("timeout") from None
                except (ssl.SSLError, ssl.CertificateError):
                    raise TransportError("tls") from None
                except OSError:
                    raise TransportError("reset") from None
            connection = http.client.HTTPConnection(host, port, timeout=timeout)
            # Every read and write, from the status line to the last body byte, must end before the time
            # limit, so a server that answers one byte at a time cannot hold the request.
            connection.sock = _TimedSocket(sock, ends)
            try:
                connection.putrequest("GET" if body is None else "POST", target, skip_host=True, skip_accept_encoding=True)
                for name, value in headers:
                    connection.putheader(name, value)
                connection.endheaders(body)
                response = connection.getresponse()
                chunks: list[bytes] = []
                total = 0
                truncated = False
                reader = getattr(response, "read1", response.read)
                while True:
                    if ends - time.monotonic() <= 0:
                        raise TransportError("timeout")
                    piece = reader(min(65536, max_bytes + 1 - total))
                    if not piece:
                        break
                    chunks.append(piece)
                    total += len(piece)
                    if total > max_bytes:
                        truncated = True
                        break
                return RawResponse(response.status, list(response.getheaders()), b"".join(chunks)[:max_bytes], truncated)
            except socket.timeout:
                raise TransportError("timeout") from None
            except (http.client.HTTPException, OSError, ValueError):
                raise TransportError("reset") from None
        finally:
            if connection is not None:
                connection.close()
            try:
                sock.close()
            except OSError:
                pass


class _TimedReader(io.RawIOBase):
    """Reads a socket; each read may wait only for the time left before a fixed end."""

    def __init__(self, sock, ends: float) -> None:
        super().__init__()
        self._sock = sock
        self._ends = ends

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        left = self._ends - time.monotonic()
        if left <= 0:
            raise socket.timeout("time limit reached")
        self._sock.settimeout(left)
        return self._sock.recv_into(buffer)


class _TimedSocket:
    """The socket as http.client sees it: writes and reads end before a fixed time. Closing it does
    nothing; the transport closes the real socket itself once the body is read."""

    def __init__(self, sock, ends: float) -> None:
        self._sock = sock
        self._ends = ends

    def sendall(self, data: bytes) -> None:
        left = self._ends - time.monotonic()
        if left <= 0:
            raise socket.timeout("time limit reached")
        self._sock.settimeout(left)
        self._sock.sendall(data)

    def makefile(self, mode: str = "rb", *args, **kwargs):
        if mode != "rb":
            raise ValueError("only binary reading is supported")
        return io.BufferedReader(_TimedReader(self._sock, self._ends))

    def close(self) -> None:
        return None
