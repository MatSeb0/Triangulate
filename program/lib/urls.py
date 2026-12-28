"""URL and locator handling without network: canonical form, document keys, work keys, host tests.

Every function takes text that may come from the web and never raises on its content: an invalid
value gives None (or False, or an empty list).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Iterable
from urllib.parse import quote, unquote, urlsplit

# A URL longer than this, before or after canonicalisation, is invalid.
MAX_URL_CHARS = 2000

DEFAULT_PORTS = {"http": 80, "https": 443}

# Query parameters that only track a visit; they are removed from the canonical form.
TRACKING_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})
TRACKING_PREFIX = "utm_"

# A part of an address, after its bar, that names a login, a subscription or a payment. A word that is common in the
# address of an article counts only when it is the whole part.
LOGIN_PART = re.compile(
    r"/(?:(?:[a-z0-9]+[-_.])*(?:log[-_]?in|log[-_]?on|sign[-_]?in|sign[-_]?up|sso|oauth2?|paywall)(?:[-_.][a-z0-9]+)*"
    r"|(?:auth|authorize|authenticate|authn|adfs|einloggen|entrar|identity|idp|saml2?|cas|passport|accounts?|my-?account|register|registration|members?"
    r"|subscribe|subscribers?|subscriptions?|suscri[a-z]*|ingresar|acceso|iniciar-sesion|assine|connexion|abonnement|abo"
    r"|anmeld[a-z]*|registrieren|denglu)(?:[.][a-z]{2,5})?)(?=/|\Z)")
# A part that says a login and nothing else: /login, and neither /login-security-guide nor /account.
LOGIN_NAME = re.compile(r"(?:(?:wp-)?(?:log|sign)[-_]?(?:in|on)|iniciar-sesion|denglu)(?:[.][a-z]{2,5})?\Z")

# Second-level labels that, under a two-letter top level, belong to the registrable part of a host.
# The second line holds the ones countries keep for public bodies besides gov.
SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "ac", "edu",
                          "gob", "gouv", "go", "gc", "gub", "gv", "govt", "jus", "leg", "mil"})

DOI_HOSTS = frozenset({"doi.org", "dx.doi.org", "www.doi.org"})
ARXIV_HOSTS = frozenset({"arxiv.org", "www.arxiv.org", "export.arxiv.org"})

_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
# Characters that may stand unescaped in a path or query; everything else is percent-encoded.
_ALLOWED = _UNRESERVED | frozenset(":/?#[]@!$&'()*+,;=%")
_HEX = frozenset("0123456789ABCDEFabcdef")

_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]{0,15}):")
_HOST_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_\-]{0,61}[a-z0-9_])?\Z")
_PORT = re.compile(r"[0-9]{1,5}\Z")

# DOI: prefix 10.<registrant>[.<sub>] and a suffix of visible characters.
_DOI = re.compile(r"(10\.[0-9]{4,9}(?:\.[0-9]{1,9}){0,4}/[^\s\x00-\x1f\x7f]{1,1000})\Z")
_DOI_PREFIX = re.compile(r"doi\s{0,3}:\s{0,3}", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(r"arxiv\s{0,3}:\s{0,3}", re.IGNORECASE)
_ARXIV_NEW = re.compile(r"([0-9]{2})([0-9]{2})\.([0-9]{4,5})(?:[vV]([1-9][0-9]{0,3}))?\Z")
_ARXIV_OLD = re.compile(r"([a-z]{1,16}(?:-[a-z]{1,16})?)(?:\.[A-Za-z]{2})?/([0-9]{7})(?:[vV]([1-9][0-9]{0,3}))?\Z")

# Patterns that find locators inside free text (find_locators).
_FIND_URL = re.compile(r"https?://[^\s<>\"'`]{1,2000}", re.IGNORECASE)
_FIND_DOI = re.compile(r"(?<![0-9A-Za-z/._-])(?:doi\s{0,3}:\s{0,3})?(10\.[0-9]{4,9}(?:\.[0-9]{1,9}){0,4}/[^\s<>\"'`]{1,1000})",
                       re.IGNORECASE)
_FIND_ARXIV = re.compile(r"arxiv\s{0,3}:\s{0,3}([0-9]{4}\.[0-9]{4,5}(?:v[1-9][0-9]{0,3})?|[a-z]{1,16}(?:-[a-z]{1,16})?"
                         r"(?:\.[A-Za-z]{2})?/[0-9]{7}(?:v[1-9][0-9]{0,3})?)(?![0-9A-Za-z])", re.IGNORECASE)
_TRAIL = ".,;:!?"


def _clean_input(value: object) -> str | None:
    """The value as a string without surrounding blanks, or None when it is not usable text."""
    if not isinstance(value, str):
        return None
    text = value.strip(" \t\r\n\f\v")
    if not text or len(text) > MAX_URL_CHARS:
        return None
    for char in text:
        if ord(char) < 0x21 or ord(char) == 0x7F or char.isspace():
            return None
    return text


def _ipv4_whatwg(host_name: str) -> str | None:
    """A host whose last label is numeric is an IPv4 address in browser rules: dotted, hex, octal or short forms.

    Returns the dotted form, or None when the numeric host is not a valid address.
    """
    parts = host_name.split(".")
    if parts and parts[-1] == "":
        parts = parts[:-1]
    if not parts or len(parts) > 4:
        return None
    numbers = []
    for part in parts:
        if part == "":
            return None
        try:
            if part[:2] in ("0x", "0X"):
                number = int(part[2:], 16) if part[2:] else 0
            elif len(part) > 1 and part[0] == "0":
                number = int(part[1:], 8)
            else:
                if not part.isdigit() or not part.isascii():
                    return None
                number = int(part, 10)
        except ValueError:
            return None
        numbers.append(number)
    for number in numbers[:-1]:
        if number > 255:
            return None
    if numbers[-1] >= 256 ** (5 - len(numbers)):
        return None
    total = numbers[-1]
    for index, number in enumerate(numbers[:-1]):
        total += number * 256 ** (3 - index)
    return str(ipaddress.IPv4Address(total))


def _numeric_last_label(host_name: str) -> bool:
    labels = host_name.rstrip(".").split(".")
    last = labels[-1] if labels else ""
    if not last:
        return False
    if last[:2] in ("0x", "0X"):
        return all(c in _HEX for c in last[2:])
    return last.isascii() and last.isdigit()


# Characters that the two IDNA standards map to different domains (sharp s, final sigma, the zero-width
# joiners): a host holding one is invalid rather than mapped to a domain a browser would not reach.
_IDNA_DEVIATIONS = frozenset("ßς‌‍")


def _idna(name: str) -> str | None:
    if _IDNA_DEVIATIONS.intersection(name):
        return None
    try:
        return name.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return None


def _canonical_host(raw: str) -> str | None:
    """Lower-case, IDNA-encoded host without a trailing dot; IP literals in their normal form."""
    if not raw:
        return None
    if raw.startswith("["):
        if not raw.endswith("]"):
            return None
        try:
            address = ipaddress.IPv6Address(raw[1:-1])
        except ValueError:
            return None
        if address.scope_id:
            return None
        return "[" + address.compressed + "]"
    if "%" in raw:
        return None
    name = raw
    if not name.isascii():
        name = _idna(name)
        if name is None:
            return None
    name = name.lower()
    if name.endswith("."):
        name = name[:-1]
    if not name or len(name) > 253:
        return None
    if _numeric_last_label(name):
        return _ipv4_whatwg(name)
    for label in name.split("."):
        if not _HOST_LABEL.match(label):
            return None
    return name


def _normalise_escapes(part: str) -> str:
    """Upper-case percent-escapes, decode unreserved characters, percent-encode characters a URL may not hold."""
    out = []
    index = 0
    length = len(part)
    while index < length:
        char = part[index]
        if char == "%" and index + 2 < length and part[index + 1] in _HEX and part[index + 2] in _HEX:
            decoded = chr(int(part[index + 1:index + 3], 16))
            if decoded in _UNRESERVED:
                out.append(decoded)
            else:
                out.append("%" + part[index + 1:index + 3].upper())
            index += 3
            continue
        if char in _ALLOWED:
            out.append(char)
        else:
            out.append("".join("%%%02X" % byte for byte in char.encode("utf-8", "surrogatepass")))
        index += 1
    return "".join(out)


def _remove_dot_segments(path: str) -> str:
    """Remove "." and ".." path segments the way the URI standard (RFC 3986) resolves them."""
    output: list[str] = []
    segments = path.split("/")
    # path starts with "/", so segments[0] == ""
    for index, segment in enumerate(segments[1:], start=1):
        last = index == len(segments) - 1
        if segment == ".":
            if last:
                output.append("")
            continue
        if segment == "..":
            if output:
                output.pop()
            if last:
                output.append("")
            continue
        output.append(segment)
    return "/" + "/".join(output)


def _strip_tracking(query: str) -> str:
    items = query.split("&")
    kept = []
    removed = False
    for item in items:
        name = unquote(item.split("=", 1)[0]).lower()
        if name.startswith(TRACKING_PREFIX) or name in TRACKING_PARAMS:
            removed = True
            continue
        kept.append(item)
    if not removed:
        return query
    # Separators left empty by a removed parameter go with it.
    return "&".join(item for item in kept if item)


def canonical(url: str) -> str | None:
    """The canonical form of an http or https URL, or None when the URL is invalid.

    Scheme and host lower-case; host IDNA-encoded without a trailing dot; no user information; default
    port dropped; empty path becomes "/"; dot segments removed; percent-escapes upper-cased and
    unreserved characters decoded; fragment dropped; tracking parameters removed from the query, the
    rest kept in order; the letter case of path and query and any trailing slash are kept.
    """
    text = _clean_input(url)
    if text is None or "\\" in text:
        return None
    match = _SCHEME.match(text)
    if not match:
        return None
    scheme = match.group(1).lower()
    if scheme not in DEFAULT_PORTS:
        return None
    rest = text[match.end():]
    if not rest.startswith("//"):
        return None
    rest = rest[2:]
    cut = len(rest)
    for mark in "/?#":
        position = rest.find(mark)
        if position != -1 and position < cut:
            cut = position
    authority, remainder = rest[:cut], rest[cut:]
    if "@" in authority:
        return None
    port_text = ""
    if authority.startswith("["):
        close = authority.find("]")
        if close == -1:
            return None
        host_part, after = authority[:close + 1], authority[close + 1:]
        if after:
            if not after.startswith(":"):
                return None
            port_text = after[1:]
    else:
        host_part = authority
        if ":" in authority:
            host_part, port_text = authority.rsplit(":", 1)
    host_name = _canonical_host(host_part)
    if host_name is None:
        return None
    port = None
    if port_text:
        if not _PORT.match(port_text):
            return None
        port = int(port_text)
        if port < 1 or port > 65535:
            return None
        if port == DEFAULT_PORTS[scheme]:
            port = None
    fragment_at = remainder.find("#")
    if fragment_at != -1:
        remainder = remainder[:fragment_at]
    query = None
    query_at = remainder.find("?")
    if query_at != -1:
        path, query = remainder[:query_at], remainder[query_at + 1:]
    else:
        path = remainder
    path = _normalise_escapes(path) if path else "/"
    if not path.startswith("/"):
        path = "/" + path
    path = _remove_dot_segments(path)
    result = scheme + "://" + host_name + ("" if port is None else ":" + str(port)) + path
    if query:
        query = _strip_tracking(_normalise_escapes(query))
        if query:
            result += "?" + query
    if len(result) > MAX_URL_CHARS:
        return None
    return result


def host(url: str) -> str | None:
    """The host of a URL in canonical form (an IPv6 literal without brackets), or None."""
    value = canonical(url)
    if value is None:
        return None
    rest = value.split("://", 1)[1]
    if rest.startswith("["):
        return rest[1:rest.index("]")]
    end = len(rest)
    for mark in ":/":
        position = rest.find(mark)
        if position != -1 and position < end:
            end = position
    return rest[:end]


def _plain_host(host_name: object) -> str | None:
    """A host name as given by a caller, made comparable: lower-case, no brackets, no trailing dot, IDNA."""
    if not isinstance(host_name, str):
        return None
    name = host_name.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    try:
        return str(ipaddress.ip_address(name))
    except ValueError:
        pass
    if name.startswith("*."):
        name = name[2:]
    name = name.strip(".")
    if not name or len(name) > 253:
        return None
    if not name.isascii():
        name = _idna(name)
        if name is None:
            return None
    name = name.lower()
    if _numeric_last_label(name):
        return _ipv4_whatwg(name)
    for label in name.split("."):
        if not _HOST_LABEL.match(label):
            return None
    return name


def site(host_name: str) -> str:
    """Grouping key for a host: its last two labels, or three when the second-level label is a common
    registry label under a two-letter top level. An IP literal is its own site."""
    name = _plain_host(host_name)
    if name is None:
        return host_name.strip().lower() if isinstance(host_name, str) else ""
    if is_ip_literal(name):
        return name
    labels = name.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL:
        # www before a bare suffix (www.gob.mx) is the national portal, the same site without it.
        return ".".join(labels[-2:] if labels[:-2] == ["www"] else labels[-3:])
    return ".".join(labels[-2:])


# Names that are excluded as labels: a listed one matches a host that holds it as any label, not only as the
# last. So the gateways of an anonymity network (<address>.onion.<gateway domain>) match like its own addresses,
# and a pirate site, or a front that anybody may run to show a network without its login, does under whatever ending.
LABEL_NAMES = frozenset({"onion", "sci-hub", "libgen", "annas-archive", "z-lib", "z-library", "1lib", "nitter", "redlib", "libreddit", "teddit",
                         "proxitok", "invidious"})


def in_list(host_name: str, hosts: Iterable[str]) -> bool:
    """True when the host equals a listed host or is a subdomain of one on a label boundary.

    A listed name of LABEL_NAMES also matches a host that holds it as any label. An IP literal matches only
    an equal listed address.
    """
    name = _plain_host(host_name)
    if name is None:
        return False
    name_is_ip = is_ip_literal(name)
    try:
        entries = list(hosts)
    except TypeError:
        return False
    for entry in entries:
        listed = _plain_host(entry)
        if listed is None:
            continue
        if name == listed:
            return True
        if name_is_ip or is_ip_literal(listed):
            continue
        if name.endswith("." + listed):
            return True
        if listed in LABEL_NAMES and listed in name.split("."):
            return True
    return False


def _ip(value: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not isinstance(value, str):
        return None
    text = value
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text or len(text) > 64 or "%" in text or any(char.isspace() for char in text):
        return None
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


# Special-purpose blocks refused whatever the interpreter's address tables say, because those tables
# differ between Python versions for them: IPv4 protocol assignments (some anycast addresses in it count
# as global only in newer versions); the IPv6 protocol-assignment block (Teredo, benchmarking, ORCHID and
# anycast services), 6to4, the documentation block added in 2024, segment-routing identifiers and the
# local-use translation prefix.
_REFUSED_V4 = (ipaddress.IPv4Network("192.0.0.0/24"),)
_REFUSED_V6 = (ipaddress.IPv6Network("2001::/23"), ipaddress.IPv6Network("2002::/16"),
               ipaddress.IPv6Network("3fff::/20"), ipaddress.IPv6Network("5f00::/16"),
               ipaddress.IPv6Network("64:ff9b:1::/48"))


def _v4_global(address: ipaddress.IPv4Address) -> bool:
    if any(address in network for network in _REFUSED_V4):
        return False
    return bool(address.is_global and not (address.is_private or address.is_loopback or address.is_link_local
                                           or address.is_multicast or address.is_reserved
                                           or address.is_unspecified))


def is_global_ip(ip: str) -> bool:
    """True only for an address that is publicly routable.

    Loopback, private, link-local, shared, reserved, multicast, unspecified and documentation addresses
    are not global, nor are the special-purpose blocks above; an IPv4-mapped or well-known-prefix NAT64
    address is judged by the embedded IPv4 address; IPv4-compatible, 6to4 and Teredo addresses are
    refused; anything that does not parse is not global. The answer is the same on every supported
    Python version.
    """
    address = _ip(ip)
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return _v4_global(address)
    if address.ipv4_mapped is not None:
        return _v4_global(address.ipv4_mapped)
    packed = address.packed
    # IPv4-compatible (deprecated): ::a.b.c.d
    if packed[:12] == bytes(12):
        return False
    if any(address in network for network in _REFUSED_V6):
        return False
    if packed[:12] == bytes.fromhex("0064ff9b0000000000000000"):
        return _v4_global(ipaddress.IPv4Address(packed[12:]))
    return bool(address.is_global and not (address.is_private or address.is_loopback or address.is_link_local
                                           or address.is_multicast or address.is_reserved
                                           or address.is_unspecified or address.is_site_local))


def is_ip_literal(host_name: str) -> bool:
    """True when the host is an IP address: IPv6 (with or without brackets), dotted IPv4, or a numeric
    host that a browser reads as IPv4 (hex, octal, short forms)."""
    if _ip(host_name) is not None:
        return True
    if not isinstance(host_name, str):
        return False
    name = host_name.strip().lower()
    if not name or not name.isascii():
        return False
    return _numeric_last_label(name)


def _doi_from(text: str) -> str | None:
    match = _DOI.match(text)
    if not match:
        return None
    return match.group(1).lower()


def doi(text: str) -> str | None:
    """The lower-case DOI of a bare DOI, a "doi:" form or a doi.org (dx.doi.org) URL; else None."""
    if not isinstance(text, str):
        return None
    prefix = _DOI_PREFIX.match(text.strip(" \t\r\n\f\v"))
    if prefix:
        rest = _clean_input(text.strip(" \t\r\n\f\v")[prefix.end():])
        return _doi_from(rest) if rest is not None else None
    value = _clean_input(text)
    if value is None:
        return None
    rest = _url_path(value, DOI_HOSTS)
    if rest is not None:
        try:
            rest = unquote(rest, errors="strict")
        except UnicodeDecodeError:
            return None
        if rest[:4].lower() == "doi:":
            # doi.org also resolves a path that repeats the prefix: https://doi.org/doi:10.x/y
            rest = rest[4:]
        return _doi_from(rest)
    return _doi_from(value)


def _url_path(value: str, hosts: frozenset) -> str | None:
    """For a URL on one of hosts, with or without a scheme, its path without the leading slash, query and
    fragment, read from the canonical form (so port, letter case and dot segments do not matter); else None."""
    lowered = value.lower()
    if lowered.startswith(("http://", "https://")):
        found = canonical(value)
    elif lowered.split("/", 1)[0] in hosts and "/" in value:
        found = canonical("https://" + value)
    else:
        return None
    if found is None:
        return None
    name, _, path = found.split("://", 1)[1].partition("/")
    if name not in hosts:
        return None
    return path.split("?", 1)[0]


def _arxiv_from(text: str) -> str | None:
    match = _ARXIV_NEW.match(text)
    if match:
        year, month, number, version = match.groups()
        month_number = int(month)
        if month_number < 1 or month_number > 12 or int(year) < 7:
            return None
        stamp = int(year + month)
        if (stamp <= 1412) != (len(number) == 4):
            return None
        return year + month + "." + number + ("v" + version if version else "")
    match = _ARXIV_OLD.match(text)
    if match:
        archive, number, version = match.groups()
        month_number = int(number[2:4])
        if month_number < 1 or month_number > 12:
            return None
        return archive + "/" + number + ("v" + version if version else "")
    return None


def arxiv_id(text: str) -> str | None:
    """The arXiv ID of a bare ID, an "arXiv:" form or an arxiv.org abs, pdf or html URL; a version
    suffix is kept when given; else None."""
    if not isinstance(text, str):
        return None
    prefix = _ARXIV_PREFIX.match(text.strip(" \t\r\n\f\v"))
    if prefix:
        rest = _clean_input(text.strip(" \t\r\n\f\v")[prefix.end():])
        return _arxiv_from(rest) if rest is not None else None
    value = _clean_input(text)
    if value is None:
        return None
    path = _url_path(value, ARXIV_HOSTS)
    if path is not None:
        kind, _, rest = path.partition("/")
        kind = kind.lower()
        if kind not in ("abs", "pdf", "html"):
            return None
        if rest.endswith("/"):
            rest = rest[:-1]
        if kind == "pdf" and rest.lower().endswith(".pdf"):
            rest = rest[:-4]
        return _arxiv_from(rest)
    return _arxiv_from(value)


def _without_version(identifier: str) -> str:
    position = identifier.rfind("v")
    if position > 0 and identifier[position + 1:].isdigit() and identifier[position - 1].isdigit():
        return identifier[:position]
    return identifier


_ARXIV_DOI_PREFIX = "10.48550/arxiv."


def _arxiv_of_doi(found: str) -> str | None:
    """The arXiv ID behind the DOI that arXiv registers for a preprint, so that both name one document."""
    if found.startswith(_ARXIV_DOI_PREFIX):
        return _arxiv_from(found[len(_ARXIV_DOI_PREFIX):])
    return None


def locator(value: str) -> tuple[str, str] | None:
    """The key of a work: ("doi", DOI), ("arxiv", ID without version) or ("url", canonical URL); None if invalid.
    The DOI that arXiv registers for a preprint gives the arXiv key."""
    found = doi(value)
    if found is not None:
        identifier = _arxiv_of_doi(found)
        if identifier is not None:
            return ("arxiv", _without_version(identifier))
        return ("doi", found)
    found = arxiv_id(value)
    if found is not None:
        return ("arxiv", _without_version(found))
    found = canonical(value)
    if found is not None:
        return ("url", found)
    return None


# The addresses of one video of YouTube: they name the same document, whatever the moment or the list they add.
VIDEO_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                         "www.youtube-nocookie.com", "youtube-nocookie.com"})
VIDEO_PAGE = "https://www.youtube.com/watch?v="
_VIDEO_PATH = re.compile(r"/(?:embed|shorts|live|v)/([A-Za-z0-9_-]{11})/?\Z")
_VIDEO_SHORT = re.compile(r"/([A-Za-z0-9_-]{11})/?\Z")
_VIDEO_QUERY = re.compile(r"(?:\A|&)v=([A-Za-z0-9_-]{11})(?=&|\Z)")


def _video(value: object) -> str | None:
    """The page of a YouTube video from any of its public addresses, or None."""
    found = canonical(value) if isinstance(value, str) else None
    if found is None:
        return None
    parts = urlsplit(found)
    match = None
    if parts.hostname in ("youtu.be", "www.youtu.be"):
        match = _VIDEO_SHORT.match(parts.path)
    elif parts.hostname in VIDEO_HOSTS:
        match = _VIDEO_QUERY.search(parts.query) if parts.path == "/watch" else _VIDEO_PATH.match(parts.path)
    return VIDEO_PAGE + match.group(1) if match else None


def doc_url(value: str) -> str | None:
    """The key of a document: a DOI in any form gives https://doi.org/<lower-case DOI>; an arXiv ID or URL
    gives https://arxiv.org/abs/<id> with a given version kept; the page of a YouTube video, whatever address
    names it; anything else its canonical URL. The DOI that arXiv registers for a preprint gives the arXiv
    document URL."""
    found = doi(value)
    if found is not None:
        identifier = _arxiv_of_doi(found)
        if identifier is not None:
            return "https://arxiv.org/abs/" + identifier
        return "https://doi.org/" + quote(found, safe="/:;()[]@!$&'*+,=-._~")
    found = arxiv_id(value)
    if found is not None:
        return "https://arxiv.org/abs/" + found
    return _video(value) or canonical(value)


# Hosts of the public web archive whose snapshot URLs name the archived page: /web/<stamp>[modifier]/<URL>.
ARCHIVE_HOSTS = frozenset({"web.archive.org", "wayback.archive.org"})
_SNAPSHOT_PATH = re.compile(r"web/([0-9]{1,14})(?:[a-z]{2}_)?/(.+)\Z", re.DOTALL)
# The archive also serves its latest copy of a page at /web/<URL>, without a stamp; the page then starts with
# its scheme or with a host name (a listing such as /web/*/<URL> or /web/2026*/<URL> is no copy).
_LATEST_PATH = re.compile(r"web/(.+)\Z", re.DOTALL)
_HOST_START = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::[0-9]+)?(?:/|\Z)")
# A snapshot whose archived page is itself a snapshot is unwrapped this many times at most: each one is at
# least as long as the archive's own address, so a URL of ordinary length never nests deeper.
ARCHIVE_NESTING = 64


def archived_original(url: str) -> tuple[str, str] | None:
    """For a snapshot URL of the public web archive, (the canonical URL of the archived page, the capture
    stamp as written, 1 to 14 digits, or "" when the URL asks for the latest copy without a stamp); for any
    other value, None.

    The archived page may be written with or without its scheme, with the scheme's double slash collapsed to
    one, or percent-encoded once; a snapshot of a snapshot names the innermost page; a page without a
    canonical form gives None.
    """
    found = _archived_once(url)
    if found is None:
        return None
    for _ in range(ARCHIVE_NESTING):
        inner = _archived_once(found[0])
        if inner is None:
            break
        found = (inner[0], inner[1] or found[1])
    return found


def _archived_once(url: object) -> tuple[str, str] | None:
    value = canonical(url)
    if value is None:
        return None
    name, _, path = value.split("://", 1)[1].partition("/")
    if name not in ARCHIVE_HOSTS:
        return None
    match = _SNAPSHOT_PATH.match(path)
    if match is not None:
        stamp, inner = match.groups()
    else:
        match = _LATEST_PATH.match(path)
        if match is None:
            return None
        stamp, inner = "", match.group(1)
        if not (inner.lower().startswith(("http:/", "https:/", "http%3a", "https%3a")) or _HOST_START.match(inner)):
            return None
    lowered = inner.lower()
    if lowered.startswith(("http%3a", "https%3a")):
        inner = unquote(inner)
        lowered = inner.lower()
    if lowered.startswith(("http://", "https://")):
        pass
    elif lowered.startswith(("http:/", "https:/")):
        scheme, _, rest = inner.partition(":/")
        inner = scheme + "://" + rest
    else:
        inner = "http://" + inner
    original = canonical(inner)
    if original is None:
        return None
    return original, stamp


def _trim(candidate: str) -> str:
    """Drop trailing sentence punctuation and closing brackets that the candidate does not open."""
    while candidate:
        last = candidate[-1]
        if last in _TRAIL:
            candidate = candidate[:-1]
            continue
        if last == ")" and candidate.count("(") < candidate.count(")"):
            candidate = candidate[:-1]
            continue
        if last == "]" and candidate.count("[") < candidate.count("]"):
            candidate = candidate[:-1]
            continue
        if last == ">":
            candidate = candidate[:-1]
            continue
        break
    return candidate


def find_locators(text: str, *, cap: int) -> list[tuple[str, str, int]]:
    """Locators found in free text, in order of first appearance, each once: (kind, value, line number).

    kind is "doi" (lower-case DOI), "arxiv" (ID, a given version kept) or "url" (canonical URL); a doi.org
    or arxiv.org URL counts as its DOI or arXiv ID. At most cap results.
    """
    if not isinstance(text, str) or not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
        return []
    found: list[tuple[str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    for number, line in enumerate(text.split("\n"), start=1):
        hits: list[tuple[int, str, str]] = []
        taken: list[tuple[int, int]] = []
        for match in _FIND_URL.finditer(line):
            candidate = _trim(match.group(0))
            taken.append((match.start(), match.start() + len(match.group(0))))
            kind_value = None
            value = doi(candidate)
            if value is not None:
                kind_value = ("doi", value)
            else:
                value = arxiv_id(candidate)
                if value is not None:
                    kind_value = ("arxiv", value)
                else:
                    value = canonical(candidate)
                    if value is not None:
                        kind_value = ("url", value)
            if kind_value is not None:
                hits.append((match.start(), kind_value[0], kind_value[1]))
        for match in _FIND_DOI.finditer(line):
            if any(start <= match.start() < end for start, end in taken):
                continue
            value = _doi_from(_trim(match.group(1)))
            if value is not None:
                hits.append((match.start(), "doi", value))
                taken.append((match.start(), match.end()))
        for match in _FIND_ARXIV.finditer(line):
            if any(start <= match.start() < end for start, end in taken):
                continue
            value = _arxiv_from(match.group(1))
            if value is not None:
                hits.append((match.start(), "arxiv", value))
        for _, kind, value in sorted(hits):
            key = (kind, value)
            if key in seen:
                continue
            seen.add(key)
            found.append((kind, value, number))
            if len(found) >= cap:
                return found
    return found
