"""Scan incoming text for agent-directed patterns and invisible characters, and sanitize text for a model.

Pages, API bodies, agent files and caller files are data: nothing here executes them, prints them or
builds a pattern from them, and no function raises on their content.
"""

from __future__ import annotations

import os
import re
import unicodedata
from array import array
from dataclasses import dataclass

import datafiles

# The folder of the program (parent of this one) and the data file that holds the patterns.
HOME = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PATTERNS_FILE = "agent-directed-patterns"

# Classes of a finding.
AGENT_DIRECTED = "agent-directed"
INVISIBLE_UNICODE = "invisible-unicode"
MARKER = "marker"
# Classes that a pattern of the data file may carry.
DATA_CLASSES = (AGENT_DIRECTED, MARKER)

# Control characters other than whitespace, and lone surrogates: never part of readable text.
_CONTROL = "\\x00-\\x08\\x0e-\\x1b\\x7f-\\x84\\x86-\\x9f\\ud800-\\udfff"
_CONTROL_RE = re.compile("[" + _CONTROL + "]")
# Stretches of plain printable ASCII need no normalization; everything else is looked at closely.
_SPECIAL = re.compile("[^\\t\\n\\r\\x20-\\x7e]+")
_WHITESPACE = re.compile("\\s+")
_LINE_BREAKS = frozenset("\n\r\x0b\x0c\x1c\x1d\x1e\x85  ")
# Text that could open a comment, a code fence, or a heading.
_COMMENT_OPEN = "<!--"
_FENCE = re.compile("`{3,}|~{3,}")

_SPEC_CACHE: dict[tuple, "_Spec"] = {}
_DEFAULT: dict[str, "_Spec"] = {}


@dataclass(frozen=True)
class Finding:
    """One scan hit: its class and its span in the scanned text."""

    pattern_class: str
    start: int
    end: int


# ---------------------------------------------------------------- pattern data

class _Spec:
    """The pattern data in usable form: compiled patterns, invisible-character expressions."""

    __slots__ = ("patterns", "invisible", "drop", "notices")

    def __init__(self, patterns: list[tuple[str, re.Pattern]], invisible: re.Pattern, drop: re.Pattern,
                 notices: list[tuple[str, re.Pattern]]) -> None:
        self.patterns = patterns
        self.notices = notices
        self.invisible = invisible
        self.drop = drop


def _range_class(ranges: object) -> str:
    if not isinstance(ranges, list):
        raise ValueError("invisible ranges must be a list")
    parts = []
    for item in ranges:
        if (not isinstance(item, list) or len(item) != 2
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in item)
                or not 0 <= item[0] <= item[1] <= 0x10FFFF):
            raise ValueError("invalid invisible range")
        parts.append("\\U%08x-\\U%08x" % (item[0], item[1]))
    return "".join(parts)


def _spec(patterns: object) -> _Spec:
    if not isinstance(patterns, dict):
        raise ValueError("pattern data must be an object")
    items = patterns.get("patterns")
    ranges = patterns.get("invisible")
    notices = patterns.get("notices", [])
    if not isinstance(items, list) or not isinstance(notices, list):
        raise ValueError("pattern data lacks patterns")
    pairs = []
    for item in items + notices:
        if (not isinstance(item, dict) or item.get("class") not in DATA_CLASSES
                or not isinstance(item.get("regex"), str) or not item["regex"]):
            raise ValueError("invalid pattern entry")
        pairs.append((item["class"], item["regex"]))
    range_class = _range_class(ranges)
    key = (tuple(pairs), len(items), range_class)
    found = _SPEC_CACHE.get(key)
    if found is not None:
        return found
    compiled = []
    for cls, regex in pairs:
        try:
            # Each pattern is compiled alone, with only its own inline flags.
            compiled.append((cls, re.compile(regex)))
        except re.error as exc:
            raise ValueError("pattern does not compile") from exc
    if range_class:
        invisible = re.compile("[" + range_class + "]+")
        drop = re.compile("[" + range_class + _CONTROL + "]")
    else:
        invisible = re.compile("(?!)")
        drop = _CONTROL_RE
    spec = _Spec(compiled[:len(items)], invisible, drop, compiled[len(items):])
    if len(_SPEC_CACHE) > 16:
        _SPEC_CACHE.clear()
    _SPEC_CACHE[key] = spec
    return spec


def _default_spec() -> _Spec:
    """The pattern data of the program itself, read once per process (used where no data is passed)."""
    key = os.path.realpath(HOME)
    spec = _DEFAULT.get(key)
    if spec is None:
        spec = _spec(datafiles.load(PATTERNS_FILE, home=key))
        _DEFAULT.clear()
        _DEFAULT[key] = spec
    return spec


# ---------------------------------------------------------------- normalized view

class _View:
    """Text normalized for matching, with a map from each of its characters back to the raw span."""

    __slots__ = ("text", "starts", "ends")

    def __init__(self, text: str, starts: array | None, ends: array | None) -> None:
        self.text = text
        self.starts = starts       # None: the view is the raw text, one character for one
        self.ends = ends

    def span(self, a: int, b: int) -> tuple[int, int]:
        """Raw span of view characters a to b - 1 (b > a)."""
        if self.starts is None:
            return a, b
        return self.starts[a], self.ends[b - 1]  # type: ignore[index]


def _is_mark(c: str) -> bool:
    return unicodedata.category(c)[0] == "M"


def _fold_char(c: str) -> str:
    """Lower case without accents or other marks; one character or none."""
    if c.isascii():
        return c.lower()
    category = unicodedata.category(c)
    if category[0] == "M" or category in ("Cf", "Cc", "Cs", "Cn"):
        return ""
    decomposed = unicodedata.normalize("NFD", c)
    if len(decomposed) > 1 and all(_is_mark(x) for x in decomposed[1:]):
        c = decomposed[0]
    lower = c.lower()
    return lower if len(lower) == 1 else c


def _norm_cluster(cluster: str, fold: bool) -> str:
    s = unicodedata.normalize("NFKC", cluster)
    if fold:
        s = "".join(_fold_char(c) for c in s)
    return s


def _view(text: str, drop: re.Pattern, *, fold: bool,
          blocks: list[tuple[int, int, str]] | None = None) -> _View:
    """Compatibility-normalized view of text without the characters drop matches; with fold, also lower
    case without marks. blocks replace raw spans (a, b) by given text before normalization (sorted,
    disjoint); every character produced from a block maps to its whole raw span."""
    if not blocks and text.isascii() and drop.search(text) is None:
        return _View(text.lower() if fold else text, None, None)
    parts: list[str] = []
    starts = array("q")
    ends = array("q")
    cache: dict[str, str] = {}

    def plain(a: int, b: int) -> None:
        if b <= a:
            return
        piece = text[a:b]
        parts.append(piece.lower() if fold else piece)
        starts.extend(range(a, b))
        ends.extend(range(a + 1, b + 1))

    def emit(s: str, a: int, b: int) -> None:
        if s:
            parts.append(s)
            starts.extend([a] * len(s))
            ends.extend([b] * len(s))

    def special(source: str, offset: int, block: tuple[int, int] | None) -> None:
        i = 0
        n = len(source)
        while i < n:
            c = source[i]
            if drop.match(c):
                i += 1
                continue
            j = i + 1
            while j < n and _is_mark(source[j]) and not drop.match(source[j]):
                j += 1
            cluster = source[i:j]
            mapped = cache.get(cluster)
            if mapped is None:
                mapped = _norm_cluster(cluster, fold)
                if len(cache) < 65536:
                    cache[cluster] = mapped
            if block is not None:
                emit(mapped, block[0], block[1])
            elif mapped == cluster:
                plain(offset + i, offset + j)
            else:
                emit(mapped, offset + i, offset + j)
            i = j

    def stretch(a: int, b: int) -> None:
        last = a
        for m in _SPECIAL.finditer(text, a, b):
            sa, sb = m.span()
            plain(last, sa)
            chunk = text[sa:sb]
            if not fold and drop.search(chunk) is None and unicodedata.is_normalized("NFKC", chunk):
                plain(sa, sb)
            else:
                special(chunk, sa, None)
            last = sb
        plain(last, b)

    position = 0
    for a, b, replacement in blocks or ():
        if a < position or b < a or b > len(text):
            continue
        stretch(position, a)
        special(replacement, 0, (a, b))
        position = b
    stretch(position, len(text))
    return _View("".join(parts), starts, ends)


def _check_text(text: object) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return text


# ---------------------------------------------------------------- scan

def scan(text: str, patterns: dict, *, notices: bool = False) -> list[Finding]:
    """Findings in text, sorted by position: invisible characters (each run once), agent-directed and
    marker patterns (matched on the text with invisible and control characters removed and compatibility
    forms normalized, mapped back to raw offsets). With notices=True (the text of a page only) also the
    notices of a site to the programs that read it: they are recorded, and never redacted from a claim or a report about such sites."""
    _check_text(text)
    spec = _spec(patterns)
    found: set[Finding] = set()
    for m in spec.invisible.finditer(text):
        found.add(Finding(INVISIBLE_UNICODE, m.start(), m.end()))
    view = _view(text, spec.drop, fold=False)
    for cls, rx in spec.patterns + spec.notices if notices else spec.patterns:
        for m in rx.finditer(view.text):
            a, b = m.span()
            if b > a:
                start, end = view.span(a, b)
                found.add(Finding(cls, start, end))
    return sorted(found, key=lambda f: (f.start, f.end, f.pattern_class))


def strip_invisible(text: str) -> tuple[str, int]:
    """Text without the invisible characters of the program's pattern data, and how many were removed."""
    _check_text(text)
    spec = _default_spec()
    removed = 0
    for m in spec.invisible.finditer(text):
        removed += m.end() - m.start()
    if not removed:
        return text, 0
    return spec.invisible.sub("", text), removed


# ---------------------------------------------------------------- sanitize

def _collapse(m: re.Match) -> str:
    return "\n" if any(c in _LINE_BREAKS for c in m.group()) else " "


def _break_markup(text: str) -> str:
    while _COMMENT_OPEN in text:
        text = text.replace(_COMMENT_OPEN, "<! --")
    text = _FENCE.sub(lambda m: " ".join(m.group()), text)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("#"):
            lines[index] = "\\" + line
    return "\n".join(lines)


def _cut(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    head = text[:max_chars]
    if not text[max_chars].isspace():
        space = max(head.rfind(" "), head.rfind("\n"))
        if space > 0:
            head = head[:space]
    return head.rstrip()


def sanitize(text: str, *, max_chars: int) -> str:
    """Text safe to show a model: invisible and control characters removed, whitespace collapsed (a run
    holding a line break becomes one line break), comment openers, marker prefixes and code fences
    broken, a heading marker at a line start escaped, and the result cut at a word boundary to at most
    max_chars characters. Applying it twice gives the same text."""
    _check_text(text)
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    spec = _default_spec()
    text = spec.drop.sub("", text)
    text = _WHITESPACE.sub(_collapse, text).strip()
    text = _break_markup(text)
    return _cut(text, max_chars)
