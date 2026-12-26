"""Program-level facts of a claim or sentence: numbers, units, dates, quantifiers, negations, entities.

Text comes from the web, from agents or from the writer: every function returns a result and never
raises on its content. Nothing here guesses: an ambiguous date gives its year only, an unparsable
figure is split into its digit groups so that each must still be accounted for.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from fractions import Fraction

# A bare four-digit figure in this range, with no unit, sign, scale or currency, is read as a year.
YEAR_LOW = 1800
YEAR_HIGH = 2100

# A digit run longer than this is not read as a number.
MAX_DIGITS = 60

_DIGITS = frozenset("0123456789")
_SPACES = frozenset("    ")
_SPACE_GROUPS = frozenset("    ")
_APOSTROPHES = frozenset("'’")
_MINUS = frozenset("-−")
_DASHES = ("-", "–", "—", "−")
# Words that join the two ends of a range ("10 to 20%", "del 10 al 20 %"); list words such as "and" do not.
_RANGE_WORDS = frozenset({"to", "a", "al", "à", "bis"})


@dataclass(frozen=True)
class Num:
    """A figure found in text. value is the figure as written times its scale word and sign (a percentage
    keeps its written figure: "33%" is 33); step is the size of one unit in the last written place, so
    rounding can be judged ("33.3%" has step 1/10, "1.2 million" step 100000)."""

    value: Fraction
    unit: str | None
    kind: str
    start: int
    end: int
    raw: str
    step: Fraction = Fraction(1)


# ---------------------------------------------------------------------------------------------------
# Fixed word tables. They hold symbols and closed-class words of several languages, never topic words.

_PERCENT_SIGNS = {"%": "%", "％": "%", "‰": "‰"}
_PERCENT_WORDS = {
    "percentage points": "pp", "percentage point": "pp", "puntos porcentuales": "pp", "punto porcentual": "pp",
    "points de pourcentage": "pp", "prozentpunkte": "pp", "pontos percentuais": "pp", "p.p.": "pp", "pp": "pp",
    "percent": "%", "per cent": "%", "pct": "%", "por ciento": "%", "pour cent": "%", "prozent": "%",
    "por cento": "%", "per cento": "%",
}
_SCALE_WORDS = {
    "thousand": 10 ** 3, "million": 10 ** 6, "millions": 10 ** 6, "billion": 10 ** 9, "billions": 10 ** 9,
    "trillion": 10 ** 12, "trillions": 10 ** 12, "bn": 10 ** 9, "mn": 10 ** 6, "mln": 10 ** 6,
    "mil millones": 10 ** 9, "mil": 10 ** 3, "millón": 10 ** 6, "millon": 10 ** 6, "millones": 10 ** 6,
    "billón": 10 ** 12, "billones": 10 ** 12, "mille": 10 ** 3, "milliard": 10 ** 9, "milliards": 10 ** 9,
    "tausend": 10 ** 3, "millionen": 10 ** 6, "milliarde": 10 ** 9, "milliarden": 10 ** 9, "mrd": 10 ** 9,
    "mio": 10 ** 6, "milhão": 10 ** 6, "milhões": 10 ** 6, "bilhão": 10 ** 9, "bilhões": 10 ** 9,
    "milioni": 10 ** 6, "miliardi": 10 ** 9,
}
# Scale letters attached to a figure ("5k"); m and b only count after a currency ("$5m").
_SCALE_ATTACHED = {"k": 10 ** 3, "K": 10 ** 3}
_SCALE_MONEY = {"m": 10 ** 6, "M": 10 ** 6, "b": 10 ** 9, "B": 10 ** 9, "bn": 10 ** 9, "k": 10 ** 3, "K": 10 ** 3}

_CURRENCY_SYMBOLS = {
    "US$": "USD", "A$": "AUD", "C$": "CAD", "R$": "BRL", "AR$": "ARS", "NZ$": "NZD", "HK$": "HKD", "$": "$",
    "€": "EUR", "£": "GBP", "¥": "¥", "₹": "INR", "₩": "KRW", "₽": "RUB",
    "₺": "TRY", "₱": "PHP", "₪": "ILS", "₦": "NGN", "₴": "UAH", "฿": "THB",
    "₫": "VND",
}
_CURRENCY_CODES = frozenset({
    "USD", "EUR", "GBP", "JPY", "CNY", "CHF", "CAD", "AUD", "NZD", "ARS", "BRL", "MXN", "CLP", "COP", "PEN",
    "UYU", "INR", "KRW", "RUB", "TRY", "ZAR", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "ILS", "SGD", "HKD",
    "TWD", "THB", "IDR", "MYR", "PHP", "VND", "NGN", "EGP", "SAR", "AED",
})
_CURRENCY_WORDS = {"dollars": "$", "dollar": "$", "dólares": "$", "dólar": "$", "euros": "EUR",
                   "euro": "EUR", "yen": "JPY"}

# Unit symbols, matched with their letter case; value is the unit's normal spelling.
_UNITS = {name: name for name in (
    "km", "m", "cm", "mm", "\u00b5m", "nm", "mi", "ft", "kg", "g", "mg", "\u00b5g", "t", "lb", "oz", "l", "ml", "h", "min", "s", "ms",
    "\u00b0C", "\u00b0F", "\u00b0", "W", "kW", "MW", "GW", "TW", "Wh", "kWh", "MWh", "GWh", "TWh", "V", "kV", "mA", "Hz", "kHz", "MHz",
    "GHz", "KB", "kB", "MB", "GB", "TB", "PB", "Mbps", "Gbps", "km\u00b2", "m\u00b2", "ha", "m\u00b3", "mph", "km/h", "ppm", "ppb",
    "dB", "kcal", "kJ", "MJ", "kPa", "psi", "x", "\u00d7")}
_UNITS.update({"L": "l", "mL": "ml", "hr": "h", "hrs": "h", "lbs": "lb", "km2": "km²", "m2": "m²",
               "m3": "m³", "kph": "km/h", "×": "x"})
_ORDINALS = ("st", "nd", "rd", "th", "º", "ª")

_MONTH_NAMES = {
    1: ("january", "jan", "enero", "ene", "janvier", "januar", "janeiro", "gennaio"),
    2: ("february", "feb", "febrero", "février", "februar", "fevereiro", "febbraio"),
    3: ("march", "mar", "marzo", "mars", "märz", "março"),
    4: ("april", "apr", "abril", "abr", "avril", "aprile"),
    5: ("may", "mayo", "mai", "maio", "maggio"),
    6: ("june", "jun", "junio", "juin", "juni", "junho", "giugno"),
    7: ("july", "jul", "julio", "juillet", "juli", "julho", "luglio"),
    8: ("august", "aug", "agosto", "ago", "août"),
    9: ("september", "sep", "sept", "septiembre", "setiembre", "septembre", "setembro", "settembre"),
    10: ("october", "oct", "octubre", "octobre", "oktober", "outubro", "ottobre"),
    11: ("november", "nov", "noviembre", "novembre", "novembro"),
    12: ("december", "dec", "diciembre", "dic", "décembre", "dezember", "dezembro", "dicembre"),
}
_MONTHS = {name: number for number, names in _MONTH_NAMES.items() for name in names}
_MONTH_ALT = "|".join(re.escape(name) for name in sorted(_MONTHS, key=lambda n: (-len(n), n)))

# Closed-class words that start sentences; a capitalised one is not a name.
_FUNCTION_WORDS = frozenset({
    "the", "a", "an", "this", "that", "these", "those", "in", "on", "at", "by", "for", "from", "of", "to",
    "with", "as", "after", "before", "since", "during", "according", "it", "its", "we", "our", "they",
    "their", "he", "she", "his", "her", "there", "but", "and", "or", "if", "when", "while", "however",
    "el", "la", "los", "las", "un", "una", "unos", "unas", "en", "de", "del", "con", "por", "para",
    "según", "desde", "este", "esta", "estos", "estas", "pero", "y", "le", "les", "une", "des", "du",
    "dans", "selon", "der", "die", "das", "ein", "eine", "im", "o", "os", "as", "um", "uma", "no", "na",
    "il", "lo", "gli", "i",
})
# Titles written before a name and closed by a period; the period ends no sentence, and the title is no name.
_TITLES = frozenset({
    "mr", "mrs", "ms", "mx", "dr", "prof", "sr", "jr", "st", "mt", "gen", "gov", "sen", "rep", "pres", "rev",
    "sra", "srta", "dra", "lic", "ing", "arq", "mme", "mlle", "hr", "fr", "frau", "dott", "sig",
})

# ---------------------------------------------------------------------------------------------------
# Date patterns (fixed; no nested unbounded repetition).

# A time of a transcript, alone on its line, is a mark of the program and no figure of the text.
_TIME_LINE = re.compile(r"^\[\d{2,3}:\d\d:\d\d\]$", re.MULTILINE)
_ISO_DATE = re.compile(
    r"(?<![0-9A-Za-z])([0-9]{4})([-/.])([0-9]{1,2})\2([0-9]{1,2})"
    r"(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,9})?)?(?:Z|[+-][0-9]{2}:?[0-9]{2})?)?(?![0-9])")
_DMY_TEXT = re.compile(
    r"(?<![0-9])([0-9]{1,2})(?:st|nd|rd|th|º|er)?\.?[  ]{1,3}(?:de[  ]{1,3}|of[  ]{1,3})?(" + _MONTH_ALT
    + r")\.?,?[  ]{1,3}(?:de[  ]{1,3}|del[  ]{1,3})?([0-9]{4})(?![0-9])", re.IGNORECASE)
_MDY_TEXT = re.compile(
    r"(?<!\w)(" + _MONTH_ALT + r")\.?[  ]{1,3}([0-9]{1,2})(?:st|nd|rd|th)?,?[  ]{1,3}([0-9]{4})(?![0-9])",
    re.IGNORECASE)
_MY_TEXT = re.compile(
    r"(?<!\w)(" + _MONTH_ALT + r")\.?,?[  ]{1,3}(?:de[  ]{1,3}|del[  ]{1,3}|of[  ]{1,3})?"
    r"([0-9]{4})(?![0-9])", re.IGNORECASE)
_YMD_TEXT = re.compile(
    r"(?<![0-9])([0-9]{4}),?[  ]{1,3}(" + _MONTH_ALT + r")\.?[  ]{1,3}([0-9]{1,2})(?:st|nd|rd|th)?"
    r"(?![0-9]|[.,][0-9])", re.IGNORECASE)
# A day and a month without a year: no date can be given, but the day is no figure. The month must be
# capitalised or joined by "de" or "of", so that "the 5 may differ" keeps its figure.
_MD_TEXT = re.compile(
    r"(?<!\w)(" + _MONTH_ALT + r")\.?[  ]{1,3}([0-9]{1,2})(?:st|nd|rd|th)?(?![0-9]|[.,][0-9]|\w)", re.IGNORECASE)
# Words before a month that make the figure after it a figure of its own ("in March 12 people left").
_MONTH_ALONE_AFTER = frozenset({"in", "during", "last", "next", "early", "late", "mid", "en", "durante"})
_DM_TEXT = re.compile(
    r"(?<![0-9.,])([0-9]{1,2})(?:st|nd|rd|th|º|er)?\.?[  ]{1,3}(de[  ]{1,3}|of[  ]{1,3})?(" + _MONTH_ALT
    + r")(?!\w)", re.IGNORECASE)
_NUMERIC_DATE = re.compile(r"(?<![0-9.,/-])([0-9]{1,2})([./-])([0-9]{1,2})\2([0-9]{4})(?![0-9])")
# A version identifier ("Unicode 18.0.0", "version 2.1"): one entity, not a run of figures.
_VERSION_CORE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}")
_VERSION_WORDS = frozenset({"version", "versions", "versión", "versiones", "versão", "versione", "release",
                            "edition", "ver", "rev", "revision", "build", "v"})
_YEAR_SHORT_RANGE = re.compile(r"(?<![0-9.,])([0-9]{4})[-–/]([0-9]{2})(?![0-9])")


# ---------------------------------------------------------------------------------------------------
# Numbers


def _group_set(group: str) -> frozenset:
    if group in _SPACE_GROUPS:
        return _SPACE_GROUPS
    if group in _APOSTROPHES:
        return _APOSTROPHES
    return frozenset(group)


def _parse_core(raw: str, decimal: str, groups: frozenset) -> tuple[Fraction, int] | None:
    """(unsigned value, number of decimals) of digits with group separators and one decimal mark."""
    if not raw or len(raw) > MAX_DIGITS * 2:
        return None
    if raw.count(decimal) > 1:
        return None
    int_part, has_decimal, frac_part = raw.partition(decimal)
    if has_decimal and not frac_part:
        return None
    if frac_part and not all(char in _DIGITS for char in frac_part):
        return None
    if not int_part and not frac_part:
        return None
    digits = ""
    if int_part:
        pieces = [""]
        for char in int_part:
            if char in groups:
                pieces.append("")
            elif char in _DIGITS:
                pieces[-1] += char
            else:
                return None
        if len(pieces) > 1:
            if not 1 <= len(pieces[0]) <= 3 or any(len(piece) != 3 for piece in pieces[1:]):
                return None
        elif not pieces[0]:
            return None
        digits = "".join(pieces)
    if len(digits) + len(frac_part) > MAX_DIGITS:
        return None
    value = Fraction(int((digits or "0") + frac_part), 10 ** len(frac_part))
    return value, len(frac_part)


def _valid_convention(decimal: object, group: object) -> bool:
    return (isinstance(decimal, str) and isinstance(group, str) and len(decimal) == 1 and len(group) == 1
            and decimal != group and decimal not in _DIGITS and group not in _DIGITS
            and not (decimal in _SPACE_GROUPS and group in _SPACE_GROUPS))


def _index(options, fold: bool) -> tuple:
    """A word table grouped by first character (folded when fold is set), longest option first."""
    table: dict = {}
    for option in sorted(options, key=len, reverse=True):
        table.setdefault(option[0], []).append(option)
    return fold, {first: tuple(found) for first, found in table.items()}


_IX_PERCENT_SIGNS = _index(_PERCENT_SIGNS, False)
_IX_PERCENT_WORDS = _index(_PERCENT_WORDS, True)
_IX_SCALE_WORDS = _index(_SCALE_WORDS, True)
_IX_SCALE_ATTACHED = _index(_SCALE_ATTACHED, False)
_IX_SCALE_MONEY = _index(_SCALE_MONEY, False)
_IX_CURRENCY_CODES = _index(_CURRENCY_CODES, False)
_IX_CURRENCY_SYMBOLS = _index(_CURRENCY_SYMBOLS, False)
_IX_CURRENCY_WORDS = _index(_CURRENCY_WORDS, True)
_IX_UNITS = _index(_UNITS, False)
_IX_ORDINALS = _index(_ORDINALS, True)
_IX_DECADE = _index(("s",), False)
_SYMBOLS_LONGEST_FIRST = tuple(sorted(_CURRENCY_SYMBOLS, key=len, reverse=True))


def _match_option(text: str, position: int, index: tuple, *, boundary: bool = True):
    """The longest option of an index that starts at position, followed by a non-word character when
    boundary is set."""
    if position >= len(text):
        return None
    fold, table = index
    first = text[position]
    for option in table.get(first.casefold() if fold else first, ()):
        size = len(option)
        piece = text[position:position + size]
        if len(piece) != size:
            continue
        if (piece.casefold() if fold else piece) != option:
            continue
        if boundary and position + size < len(text):
            after = text[position + size]
            if after.isalnum() or after == "_":
                continue
        return option
    return None


def _skip_space(text: str, position: int) -> int:
    if position < len(text) and text[position] in _SPACES:
        return position + 1
    return position


def _is_range_dash(text: str, dash_at: int) -> bool:
    """A dash right before a figure is a range dash when a figure or a percent sign stands before it."""
    position = dash_at - 1
    while position >= 0 and text[position] in _SPACES:
        position -= 1
    return position >= 0 and (text[position] in _DIGITS or text[position] in "%％")


def _currency_before(text: str, end: int) -> tuple[int, str] | None:
    """A currency symbol or code that ends at end (one space allowed before the figure)."""
    for stop in (end, end - 1 if end > 0 and text[end - 1] in _SPACES else -1):
        if stop <= 0:
            continue
        for symbol in _SYMBOLS_LONGEST_FIRST:
            begin = stop - len(symbol)
            if begin >= 0 and text[begin:stop] == symbol:
                if begin > 0 and text[begin - 1].isalpha() and len(symbol) > 1:
                    continue
                return begin, _CURRENCY_SYMBOLS[symbol]
        begin = stop - 3
        if begin >= 0 and text[begin:stop] in _CURRENCY_CODES and (begin == 0 or not text[begin - 1].isalnum()):
            return begin, text[begin:stop]
    return None


def _code_before(text: str, end: int) -> bool:
    """True when a whole three-letter currency code ends right at end."""
    begin = end - 3
    return begin >= 0 and text[begin:end] in _CURRENCY_CODES and (begin == 0 or not text[begin - 1].isalnum())


def _date_forms(text: str) -> tuple[list[tuple[str, int, int]], bytearray]:
    """Dates written with a month, a day or a compound form; the bare years are found by the number scan.

    A form that matches but is no real date (31 February) yields nothing and keeps shorter forms from
    reading a part of it as a date.
    """
    spans: list[tuple[str, int, int]] = []
    occupied = bytearray(len(text))     # characters already part of an earlier, stronger form

    def add(iso: str | None, start: int, end: int) -> None:
        if occupied.find(1, start, end) != -1:
            return
        occupied[start:end] = b"\x01" * (end - start)
        if iso is not None:
            spans.append((iso, start, end))

    for match in _ISO_DATE.finditer(text):
        year, _, month, day = match.groups()
        add(_iso(int(year), int(month), int(day)), match.start(), match.end())
    for match in _DMY_TEXT.finditer(text):
        day, month, year = match.groups()
        add(_iso(int(year), _MONTHS[month.casefold()], int(day)), match.start(), match.end())
    for match in _MDY_TEXT.finditer(text):
        month, day, year = match.groups()
        add(_iso(int(year), _MONTHS[month.casefold()], int(day)), match.start(), match.end())
    for match in _YMD_TEXT.finditer(text):
        year, month, day = match.groups()
        add(_iso(int(year), _MONTHS[month.casefold()], int(day)), match.start(), match.end())
    for match in _MY_TEXT.finditer(text):
        month, year = match.groups()
        add(_iso(int(year), _MONTHS[month.casefold()], None), match.start(), match.end())
    for match in _NUMERIC_DATE.finditer(text):
        first, _, second, year = match.groups()
        a, b, y = int(first), int(second), int(year)
        if a > 12 and b > 12:
            continue
        if a > 12:
            iso = _iso(y, b, a)
        elif b > 12:
            iso = _iso(y, a, b)
        elif a == b:
            iso = _iso(y, a, a)
        else:
            iso = _iso(y, None, None)
        add(iso, match.start(), match.end())
    for match in _YEAR_SHORT_RANGE.finditer(text):
        year = int(match.group(1))
        if YEAR_LOW <= year <= YEAR_HIGH:
            add(_iso(year, None, None), match.start(), match.end())
    # Day and month without a year: no date ("--MM-DD", left out by dates()), so that the day is masked as
    # part of a date; partial_dates gives it to the checks that compare a day with the cited texts.
    for match in _MD_TEXT.finditer(text):
        month, day = match.groups()
        if month[0].isupper() and 1 <= int(day) <= 31 and not _figure_after_month(text, match):
            add("--%02d-%02d" % (_MONTHS[month.casefold()], int(day)), match.start(), match.end())
    for match in _DM_TEXT.finditer(text):
        day, joint, month = match.groups()
        if (month[0].isupper() or joint) and 1 <= int(day) <= 31:
            add("--%02d-%02d" % (_MONTHS[month.casefold()], int(day)), match.start(), match.end())
    spans.sort(key=lambda item: item[1])
    return spans, occupied


def _figure_after_month(text: str, match: "re.Match") -> bool:
    """True when the figure after a month name is no day of it: a word such as "in" stands before the month
    ("in March 12 people left"), or a percent, currency, scale or unit belongs to the figure."""
    words = text[max(0, match.start() - 20):match.start()].split()
    if words and words[-1].casefold() in _MONTH_ALONE_AFTER:
        return True
    probe = _token(text, match.start(2), match.end(2), Fraction(0), 0)
    return bool(probe["percent"] or probe["currency"] or probe["scale"] != 1 or probe["unit"])


def _version_name_before(text: str, index: int) -> bool:
    """True when the figure at index follows, after one space, a version word or a capitalised name that is
    no function word, month, title or currency code."""
    stop = index - 1
    if stop < 1 or text[stop] not in _SPACES:
        return False
    begin = stop
    while begin > 0 and stop - begin < 40 and text[begin - 1].isalpha():
        begin -= 1
    word = text[begin:stop]
    if not word or (begin > 0 and (text[begin - 1].isalnum() or text[begin - 1] == "_")):
        return False
    folded = word.casefold()
    if folded in _VERSION_WORDS:
        return True
    return (word[0].isupper() and folded not in _FUNCTION_WORDS and folded not in _MONTHS
            and folded not in _TITLES and word not in _CURRENCY_CODES)


def _is_version(text: str, index: int, end: int, decimal: str, groups: frozenset) -> bool:
    """A figure written as a version identifier: two to four dot-separated digit groups after a version word
    or a name; with one dot only when the convention reads the dot as a decimal point (or cannot read the
    figure) and no percent, currency, scale or unit follows."""
    core = text[index:end]
    if not _VERSION_CORE.fullmatch(core) or not _version_name_before(text, index):
        return False
    if core.count(".") >= 2:
        return _parse_core(core, decimal, groups) is None
    if decimal != "." and _parse_core(core, decimal, groups) is not None:
        return False
    probe = _token(text, index, end, Fraction(0), 0)
    return not (probe["percent"] or probe["currency"] or probe["scale"] != 1 or probe["unit"])


def _iso(year: int, month: int | None, day: int | None) -> str | None:
    if not 1000 <= year <= 2999:
        return None
    if month is None:
        return "%04d" % year
    if not 1 <= month <= 12:
        return None
    if day is None:
        return "%04d-%02d" % (year, month)
    try:
        datetime.date(year, month, day)
    except ValueError:
        return None
    return "%04d-%02d-%02d" % (year, month, day)


def _scan(text: str, decimal: str, group: str) -> list[dict]:
    """Every figure of the text with its sign, currency, scale, percent and unit; dates excluded."""
    groups = _group_set(group)
    separators = groups | {decimal}
    in_date = bytearray(len(text))
    for _, start, stop in _date_forms(text)[0]:
        in_date[start:stop] = b"\x01" * (stop - start)
    for match in _TIME_LINE.finditer(text):
        in_date[match.start():match.end()] = b"\x01" * (match.end() - match.start())
    tokens: list[dict] = []
    length = len(text)
    index = 0
    while index < length:
        char = text[index]
        starts = char in _DIGITS or (char == decimal and index + 1 < length and text[index + 1] in _DIGITS
                                     and (index == 0 or text[index - 1] not in _DIGITS))
        if not starts:
            index += 1
            continue
        end = index
        while end < length:
            here = text[end]
            if here in _DIGITS:
                end += 1
            elif here in separators and end + 1 < length and text[end + 1] in _DIGITS:
                end += 1
            else:
                break
        previous = text[index - 1] if index > 0 else ""
        glued = previous.isalpha() or previous == "_" or (
            previous in _MINUS and index >= 2 and (text[index - 2].isalpha() or text[index - 2] == "_"))
        if glued and _code_before(text, index):
            glued = False       # "USD4.50": a currency code written against its figure
        if glued or in_date[index] or end - index > MAX_DIGITS or _is_version(text, index, end, decimal, groups):
            index = end
            continue
        core = text[index:end]
        parsed = _parse_core(core, decimal, groups)
        if parsed is None:
            # Separators that do not fit the convention: every digit group is a figure of its own.
            position = index
            for piece in re.split(r"[^0-9]", core):
                if piece:
                    at = text.index(piece, position)
                    tokens.append(_token(text, at, at + len(piece), Fraction(int(piece)), 0))
                    position = at + len(piece)
        else:
            tokens.append(_token(text, index, end, parsed[0], parsed[1]))
        index = end
    _join_ranges(text, tokens)
    for token in tokens:
        _classify(token)
    return tokens


def _token(text: str, start: int, end: int, value: Fraction, decimals: int) -> dict:
    token = {"start": start, "end": end, "core_start": start, "core_end": end, "base": value,
             "decimals": decimals, "sign": 1, "currency": None, "scale": 1, "percent": None, "unit": None,
             "decade": False, "ordinal": False, "digits_only": text[start:end].isdigit()}
    # sign and currency before the figure
    begin = start
    if begin > 0 and text[begin - 1] in ("+",) + tuple(_MINUS) and not _is_range_dash(text, begin - 1):
        before = text[begin - 2] if begin >= 2 else ""
        if not (before.isalnum() or before == "_"):
            token["sign"] = 1 if text[begin - 1] == "+" else -1
            begin -= 1
    found = _currency_before(text, begin)
    if found is not None:
        token["currency"] = found[1]
        begin = found[0]
        if token["sign"] == 1 and begin > 0 and text[begin - 1] in _MINUS and not _is_range_dash(text, begin - 1):
            before = text[begin - 2] if begin >= 2 else ""
            if not (before.isalnum() or before == "_"):
                token["sign"] = -1
                begin -= 1
    token["start"] = begin
    # what follows the figure
    position = end
    attached = position
    spaced = _skip_space(text, position)
    for at in (attached, spaced):
        sign = _match_option(text, at, _IX_PERCENT_SIGNS, boundary=False)
        if sign:
            token["percent"] = _PERCENT_SIGNS[sign]
            token["end"] = at + len(sign)
            return token
    for at in (attached, spaced):
        word = _match_option(text, at, _IX_PERCENT_WORDS)
        if word:
            token["percent"] = _PERCENT_WORDS[word]
            token["end"] = at + len(word)
            return token
    scale_end = None
    for at in (attached, spaced):
        word = _match_option(text, at, _IX_SCALE_WORDS)
        if word:
            token["scale"] = _SCALE_WORDS[word]
            scale_end = at + len(word)
            break
    if scale_end is None:
        table = _SCALE_MONEY if token["currency"] else _SCALE_ATTACHED
        word = _match_option(text, attached, _IX_SCALE_MONEY if token["currency"] else _IX_SCALE_ATTACHED)
        if word:
            token["scale"] = table[word]
            scale_end = attached + len(word)
    if scale_end is not None:
        token["end"] = position = scale_end
        attached, spaced = position, _skip_space(text, position)
        for at in (attached, spaced):
            sign = _match_option(text, at, _IX_PERCENT_SIGNS, boundary=False)
            if sign:
                token["percent"] = _PERCENT_SIGNS[sign]
                token["end"] = at + len(sign)
                return token
    if token["currency"] is None:
        places = [attached, spaced]
        if scale_end is not None and text[spaced:spaced + 3].casefold() == "de ":
            places.append(spaced + 3)       # "5 millones de euros"
        for at in places:
            code = _match_option(text, at, _IX_CURRENCY_CODES)
            symbol = _match_option(text, at, _IX_CURRENCY_SYMBOLS, boundary=False)
            word = _match_option(text, at, _IX_CURRENCY_WORDS)
            if code:
                token["currency"], token["end"] = code, at + len(code)
            elif symbol:
                token["currency"], token["end"] = _CURRENCY_SYMBOLS[symbol], at + len(symbol)
            elif word:
                token["currency"], token["end"] = _CURRENCY_WORDS[word], at + len(word)
            if token["currency"]:
                return token
    if scale_end is None:
        if (token["digits_only"] and end - start == 4 and text[end - 1] == "0"
                and _match_option(text, attached, _IX_DECADE)):
            token["decade"] = True
            token["end"] = attached + 1
            return token
        for at in (attached, spaced):
            unit = _match_option(text, at, _IX_UNITS)
            if unit:
                token["unit"] = _UNITS[unit]
                token["end"] = at + len(unit)
                return token
        ordinal = _match_option(text, attached, _IX_ORDINALS)
        if ordinal:
            token["ordinal"] = True
            token["end"] = attached + len(ordinal)
    return token


def _join_ranges(text: str, tokens: list[dict]) -> None:
    """In "10-20%", "$5 to 7 million" and the like, both ends share the percent, currency, scale and unit."""
    for first, second in zip(tokens, tokens[1:]):
        between = text[first["end"]:second["start"]]
        if len(between) > 6:
            continue
        joint = between.strip("    ")
        if not (joint in _DASHES or joint.casefold() in _RANGE_WORDS):
            continue
        if first["percent"] is None and first["unit"] is None and first["currency"] is None:
            if second["percent"] or second["unit"] or second["currency"] or second["scale"] != 1:
                first["percent"] = second["percent"]
                first["unit"] = second["unit"]
                first["currency"] = second["currency"]
                if first["scale"] == 1:
                    first["scale"] = second["scale"]
                first["inherited"] = True
        elif second["currency"] is None and first["currency"] is not None and second["percent"] is None:
            second["currency"] = first["currency"]
            second["inherited"] = True
            if first["scale"] == 1 and second["scale"] != 1:
                first["scale"] = second["scale"]


def _classify(token: dict) -> None:
    if token["percent"]:
        token["kind"], token["unit_out"] = "percent", token["percent"]
    elif token["currency"]:
        token["kind"], token["unit_out"] = "money", token["currency"]
    elif token["decade"] or (
            token["digits_only"] and token["core_end"] - token["core_start"] == 4 and token["sign"] == 1
            and token["scale"] == 1 and token["unit"] is None and not token["ordinal"]
            and not token.get("inherited") and YEAR_LOW <= token["base"] <= YEAR_HIGH):
        token["kind"], token["unit_out"] = "year", None
    else:
        token["kind"], token["unit_out"] = "number", token["unit"]


def _to_num(text: str, token: dict) -> Num:
    scale = Fraction(token["scale"])
    value = token["base"] * scale * token["sign"]
    step = scale / (10 ** token["decimals"])
    return Num(value=value, unit=token["unit_out"], kind=token["kind"], start=token["start"], end=token["end"],
               raw=text[token["start"]:token["end"]], step=step)


def numbers(text: str, *, decimal: str = ".", group: str = ",") -> list[Num]:
    """Every figure in the text, in order, read with the given separators.

    Kinds: percent (a percent sign or word; "pp" for percentage points), money (a currency symbol, code
    or word), year (a bare four-digit figure in the year range, no unit, sign or scale), number. Figures
    inside dates (the day of "September 16" too), inside words ("COVID-19") and version identifiers after
    a version word or a name ("Unicode 18.0.0") are not figures. A figure whose separators do not fit the
    convention is split into its digit groups.
    """
    if not isinstance(text, str) or not _valid_convention(decimal, group):
        return []
    return [_to_num(text, token) for token in _scan(text, decimal, group)]


def dates(text: str) -> list[tuple[str, int, int]]:
    """Dates with their spans: "YYYY-MM-DD", "YYYY-MM" or "YYYY". A numeric date whose day and month
    cannot be told apart gives its year only; a bare year is read by the number rules."""
    if not isinstance(text, str):
        return []
    spans, occupied = _date_forms(text)
    found = [span for span in spans if span[0] and not span[0].startswith("--")]
    for token in _scan(text, ".", ","):
        if token["kind"] == "year" and not token["decade"] and not occupied[token["core_start"]]:
            found.append(("%04d" % int(token["base"]), token["start"], token["end"]))
    found.sort(key=lambda item: (item[1], item[2]))
    return found


def partial_dates(text: str) -> list[tuple[str, int, int]]:
    """A day of a month written without a year ("September 16", "16 de septiembre"), as ("MM-DD", start,
    end): no date of its own (dates() leaves it out and numbers() reads no figure in it), but a day that a
    check can compare with the days of the cited texts."""
    if not isinstance(text, str):
        return []
    return [(iso[2:], start, end) for iso, start, end in _date_forms(text)[0] if iso.startswith("--")]
