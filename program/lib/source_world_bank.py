"""World Bank: the World Development Indicators, about 1,500 yearly series by country. The interface has no search, so
the list of indicators is read once, in English and, when some word is not found there, in Spanish, and the words of
the query are looked for in the names. The address is the table of values: of the countries the query names, else the
latest of every country. The pages of the site refuse programs."""

from __future__ import annotations

import re
import unicodedata

import connect

TABLE = "https://api.worldbank.org/v2/country/%s/indicator/%s?format=json&per_page=%d%s"
PAGE_ROWS = 500
# The list has 3 pages today; the answer says how many, and no more than these are read.
MAX_PAGES = 8
MAX_TABLES = 4
MAX_COUNTRIES = 6
LANGUAGES = (("indicators", "countries"), ("indicators_es", "countries_es"))

# Words of a query that no name of an indicator is looked for by.
_VAGUE = frozenset((
    "per rate rates total annual yearly data statistic statistics number numbers percentage percent level levels trend trends "
    "indicator indicators figure figures latest country countries world bank "
    "tasa tasas anual anuales dato datos estadistica estadisticas numero porcentaje nivel niveles evolucion indicador "
    "indicadores cifra cifras pais paises mundial banco").split())
# Countries that people call by another name than the Bank does.
_SHORT = tuple((iso, re.compile(pattern)) for iso, pattern in (
    ("US", r"\bU\.?S\.?A?\b"), ("GB", r"\bU\.?K\b"), ("TR", r"\bTurkey\b"), ("RU", r"\bRussia\b"), ("CZ",
        r"\bCzech Republic\b"),
    ("KR", r"\bSouth Korea\b|\bCorea del Sur\b"), ("KP", r"\bNorth Korea\b|\bCorea del Norte\b"), ("VN",
        r"\bVietnam\b"), ("SK", r"\bSlovakia\b"), ("HK", r"\bHong Kong\b"), ("KG", r"\bKyrgyzstan\b"), ("LA", r"\bLaos\b"),
    ("SY", r"\bSyria\b")))
_LETTERS = re.compile(r"[^\W_]+")
_CODE = re.compile(r"^[A-Z0-9]+(?:\.[A-Z0-9]+)+\Z")
_ISO = re.compile(r"^[A-Z]{2}\Z")
# The lists of this process, by endpoint: they change a few times a year.
_lists: dict = {}


def search(ask, query: str, n: int):
    best: tuple = (0, [], [])
    for indicators, countries in LANGUAGES:
        places, text = _places(_list(ask, countries), query)
        wanted = {_stem(word) for word in connect.words(text)} - _VAGUE_STEMS
        if not wanted:
            return
        # Every word of a short query; of a longer one, two of each three.
        needed = max(min(2, len(wanted)), -(-2 * len(wanted) // 3))
        found = []
        for code, name, note in _list(ask, indicators):
            score = len(wanted & {_stem(word) for word in _LETTERS.findall(_fold(name))})
            if score >= needed:
                # The whole before its parts, such as men and women.
                found.append((-score, "total" not in _fold(name), len(name), code, name, note))
        found.sort(key=lambda row: row[:4])
        if found and -found[0][0] > best[0]:
            best = (-found[0][0], found, places)
        if best[0] == len(wanted):
            break
    _score, found, places = best
    where = ";".join(iso for iso, _name in places) or "all"
    label = ", ".join(name for _iso, name in places) or "every country, latest value"
    for _score, _part, _length, code, name, note in found[:min(n, MAX_TABLES)]:
        table = TABLE % ((where, code, 500, "") if places else (where, code, 300, "&mrnev=1"))
        yield connect.item(url=table, title="%s: %s (World Bank)" % (name, label), description=note)


def _list(ask, endpoint: str) -> list[tuple]:
    """The indicators, or the countries, as (code, name, note), from as many pages as the answer says there are."""
    if endpoint not in _lists:
        found, page, pages = [], 1, 1
        while page <= pages:
            answer = ask(endpoint, {"format": "json", "per_page": PAGE_ROWS, "page": page})
            for row in answer[1]:
                code = _code(row, endpoint)
                if code is not None and isinstance(row.get("name"), str) and row["name"].strip():
                    found.append((code, row["name"].strip(), row.get("sourceNote")))
            said = answer[0].get("pages")
            pages = min(said, MAX_PAGES) if type(said) is int else 1
            page += 1
        if not found:
            raise ValueError("empty list")
        _lists[endpoint] = found
    return _lists[endpoint]


def _code(row: object, endpoint: str) -> str | None:
    """The code of an indicator or of a country; None for a row of another shape and for a group of countries, which
    has no region of its own."""
    if not isinstance(row, dict):
        return None
    if endpoint.startswith("countries"):
        region = row.get("region")
        code, form = row.get("iso2Code"), _ISO
        if not isinstance(region, dict) or region.get("id") in (None, "NA"):
            return None
    else:
        code, form = row.get("id"), _CODE
    return code if isinstance(code, str) and form.match(code) else None


def _places(countries: list[tuple], query: str) -> tuple[list[tuple], str]:
    """The countries that the query names, and the query without them, folded."""
    names: dict = {}
    for iso, name, _note in countries:
        names.setdefault(_fold(re.split(r"[,(]", name)[0]).strip(), (iso, name))
    by_iso = {iso: name for iso, name, _note in countries}
    found = []
    for iso, short in _SHORT:
        if iso in by_iso and short.search(query):
            found.append((iso, by_iso[iso]))
            query = short.sub(" ", query)
    text = _fold(query)
    # The longest first: Guinea-Bissau is not Guinea.
    for name in sorted(names, key=len, reverse=True):
        pattern = r"(?<!\w)%s(?!\w)" % re.escape(name)
        if len(name) > 3 and re.search(pattern, text):
            text = re.sub(pattern, " ", text)
            if names[name] not in found:
                found.append(names[name])
    return found[:MAX_COUNTRIES], text


def _fold(text: str) -> str:
    """Small letters without accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


_VAGUE_STEMS = frozenset(_stem(word) for word in _VAGUE)
