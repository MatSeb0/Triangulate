"""Quote matching and text similarity: normalization, quote states, candidate windows, shingles and cuts.

Every function here takes text that may come from the web, an agent or a caller file; none raises on it.
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass

# The quote states this module decides. The states set by callers (relocated, reader-only,
# no-raw-text) are not decided here.
EXACT = "exact"
NORMALIZED = "normalized"
REPAIRED = "repaired"
NOT_FOUND = "not-found"

# Structural limits that keep matching fast on hostile input. They bound work, not judgment.
FUZZY_MAX_WORDS = 400      # a longer quote is not located by fuzzy matching
ANCHOR_MAX_HITS = 2000     # a word found more often is too common to anchor a quote
ANCHOR_MAX_TERMS = 48      # quote words used as anchors, longest first
FUZZY_REGIONS = 4          # candidate regions aligned word by word per searched range
NEEDLE_MAX_CHARS = 20000   # part of a needle used to rank windows
NEEDLE_MAX_TERMS = 64      # terms of a needle used to rank windows
TERM_MAX_HITS = 5000       # a needle term found more often carries no weight
WINDOW_SEEDS = 300         # lines tried as window centres
_CHUNK = 4096              # characters checked at once for the fast normalization path
_DASHES = "‐‑‒–—―−⁃⸺⸻﹘﹣－"

# Quote marks fold to one double and one single mark, dashes to a hyphen-minus; invisible characters are removed.
_MAP = {ord(c): '"' for c in "\u201c\u201d\u201e\u201f\u00ab\u00bb\u300c\u300d\u300e\u300f\u301d\u301e\u301f\uff02"}
_MAP.update({ord(c): "'" for c in "\u2018\u2019\u201a\u201b\u2039\u203a`\u00b4\uff07"})
_MAP.update({ord(c): "-" for c in _DASHES})
_MAP.update({c: None for c in (0xad, 0x61c, 0x180e, *range(0x200b, 0x2010), *range(0x202a, 0x202f), *range(0x2060, 0x2065),
                               *range(0x2066, 0x2070), 0xfeff)})

# Stretches of raw text that normalization may change; everything between them maps one to one.
#   hy:   a hyphen or dash that ends a line inside a word, with the line break (removed)
#   mark: a time of a transcript on a line of its own, with the line breaks around it (one space)
#   ws:   whitespace other than one plain space (becomes one space)
#   sup:  the caret between a figure and its exponent or note number (removed: a superscript digit folds to a plain one)
#   dash: a typographic dash (becomes a hyphen-minus)
#   run:  non-ASCII characters and the backtick (compatibility forms, quote marks, invisible characters)
_SPECIAL = re.compile(
    "(?P<hy>(?<=[^\\W\\d_])[\\-‐-―−⁃⸺⸻﹘﹣－][^\\S\\n]*\\n\\s*(?=[^\\W\\d_]))"
    "|(?P<mark>(?:(?<![^\\n])|\\s{1,9})\\[\\d{2,3}:[0-5]\\d:[0-5]\\d\\](?:\\s{1,9}|\\Z))"
    "|(?P<ws>\\s{2,}|[^\\S ])"
    "|(?P<sup>(?<=[0-9.,:])\\^(?=[-+0-9\u2212\u2013]))"
    "|(?P<dash>[‐-―−⁃⸺⸻﹘﹣－])"
    "|(?P<run>[^\\x00-\\x5f\\x61-\\x7f\\s‐-―−⁃⸺⸻﹘﹣－]+)"
)
# The second reading, applied to the page and the quote alike: a dash between two letters is removed,
# with a line break after it, so a real hyphen ("well-known") and a word broken by the layout ("infor-"
# + "mation") both compare; a dash that ends a line after any other visible character is kept and the
# line break removed ("10-" + "20"). The other alternatives are those of the first reading.
_SPECIAL_JOIN = re.compile(
    "(?P<hy>(?<=[^\\W\\d_])[\\-" + _DASHES + "](?:[^\\S\\n]*\\n\\s*)?(?=[^\\W\\d_]))"
    "|(?P<br>(?<=\\S)[\\-" + _DASHES + "][^\\S\\n]*\\n\\s*(?=\\S))|" + _SPECIAL.pattern.split("|", 1)[1]
)

# Words: letters, digits and combining marks. Scripts written without spaces between words give one
# token per character.
_TOKEN = re.compile(
    "(?=[\\wัิ-ฺ็-๎ັິ-ຼ່-ໍါ-ှ឴-៓゙゚])"
    "[฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿\U00020000-\U0003134f]"
    "|(?:(?![฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿"
    "\U00020000-\U0003134f])"
    "[\\ẁ-ͯ҃-҉֑-ׇֽֿׁׂׅׄؐ-ؚ"
    "ً-ٰٟۖ-ۜ۟-۪ۤۧۨ-ܑۭܰ-݊ަ-ް"
    "ऀ-ॣ०-෿༹༘༙༵༷༾༿ཱ-྄྆྇"
    "ྍ-ྼ፝-፟᪰-᫿᷀-᷿⃐-⃿︠-︯])+"
)
_NOSPACE = re.compile(
    "[฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿\U00020000-\U0003134f]"
)
# Korean writes its particles joined to the word before them, and most of its nouns have two syllables.
_HANGUL = re.compile("[\uac00-\ud7a3]")
_LINE = re.compile("[^\\n]+")

_HASH_PRIME = 0x100000001B3
_MASK64 = (1 << 64) - 1


@dataclass(frozen=True)
class Match:
    """Where a quote stands in a text: its state, its span in the raw text, and the match score."""

    state: str
    start: int
    end: int
    score: float


_NONE = Match(NOT_FOUND, 0, 0, 0.0)


# ---------------------------------------------------------------- the times of a transcript

# The program alone writes these marks, one line each, before the words said from that time on.
_TIME_MARK = re.compile(r"\[(\d{2,3}):([0-5]\d):([0-5]\d)\]")


def time_mark(second: int) -> str:
    return "[%02d:%02d:%02d]" % (second // 3600, second // 60 % 60, second % 60)


def without_marks(text: str) -> str:
    """The text with a space in the place of every time mark."""
    return _TIME_MARK.sub(" ", text)


def unspaced(char: str) -> bool:
    """True for a character of a script written without spaces between words, and for its punctuation."""
    return bool(char) and (_NOSPACE.match(char) is not None or "\u3000" <= char <= "\u303f"
                           or "\uff00" <= char <= "\uff65")


# ---------------------------------------------------------------- normalization

class _Norm:
    """Normalized text with a compact map from normalized positions back to raw offsets."""

    __slots__ = ("text", "_starts", "_segs", "_folded")

    def __init__(self, text: str, starts: list[int], segs: list[tuple[int, int, int, int, bool]]) -> None:
        self.text = text
        self._starts = starts
        self._segs = segs          # (normalized start, normalized length, raw start, raw length, one-to-one)
        self._folded: str | None = None

    def _seg(self, i: int) -> tuple[int, int, int, int, bool]:
        return self._segs[bisect.bisect_right(self._starts, i) - 1]

    def raw_start(self, i: int) -> int:
        """Raw offset of the character that produced normalized character i."""
        ns, _nl, rs, _rl, ident = self._seg(i)
        return rs + (i - ns) if ident else rs

    def raw_end(self, e: int) -> int:
        """Raw offset just after the character that produced normalized character e - 1."""
        ns, _nl, rs, rl, ident = self._seg(e - 1)
        return rs + (e - 1 - ns) + 1 if ident else rs + rl

    def folded(self) -> str:
        if self._folded is None:
            self._folded = _fold(self.text)
        return self._folded

    def offsets(self) -> list[int]:
        out: list[int] = []
        for _ns, nl, rs, _rl, ident in self._segs:
            if ident:
                out.extend(range(rs, rs + nl))
            else:
                out.extend([rs] * nl)
        return out


def _normalize(text: str, join: bool = False) -> _Norm:
    parts: list[str] = []
    starts: list[int] = []
    segs: list[tuple[int, int, int, int, bool]] = []
    size = 0

    def ident(a: int, b: int) -> None:
        nonlocal size
        if b <= a:
            return
        parts.append(text[a:b])
        if segs:
            ns, nl, rs, rl, one = segs[-1]
            if one and ns + nl == size and rs + rl == a:
                segs[-1] = (ns, nl + b - a, rs, rl + b - a, True)
                size += b - a
                return
        starts.append(size)
        segs.append((size, b - a, a, b - a, True))
        size += b - a

    def block(s: str, a: int, b: int) -> None:
        nonlocal size
        if not s:
            return
        parts.append(s)
        starts.append(size)
        segs.append((size, len(s), a, b - a, False))
        size += len(s)

    cache: dict[str, str] = {}
    last = 0
    for m in (_SPECIAL_JOIN if join else _SPECIAL).finditer(text):
        a, b = m.span()
        kind = m.lastgroup
        if kind == "run":
            # A combining mark is normalized together with the base character before it.
            if a > last and _attached(text[a]) and not text[a - 1].isspace():
                a -= 1
            ident(last, a)
            _run(text, a, b, ident, block, cache)
        else:
            ident(last, a)
            if kind == "ws" or kind == "mark" and not (
                    a and b < len(text) and unspaced(text[a - 1]) and unspaced(text[b])):
                block(" ", a, b)
            elif kind in ("dash", "br"):
                block("-", a, b)
            # kind "hy": the hyphen (and a line break after it) is removed; kind "sup": the caret is
        last = b
    ident(last, len(text))
    return _Norm("".join(parts), starts, segs)


def _run(text: str, a: int, b: int, ident, block, cache: dict[str, str]) -> None:
    pos = a
    while pos < b:
        end = min(b, pos + _CHUNK)
        while end < b and _attached(text[end]):
            end += 1
        chunk = text[pos:end]
        if chunk.translate(_MAP) == chunk and unicodedata.is_normalized("NFKC", chunk):
            ident(pos, end)
        else:
            i = pos
            while i < end:
                j = i + 1
                while j < end and _attached(text[j]):
                    j += 1
                cluster = text[i:j]
                mapped = cache.get(cluster)
                if mapped is None:
                    mapped = _norm_cluster(cluster)
                    if len(cache) < 65536:
                        cache[cluster] = mapped
                if mapped == cluster:
                    ident(i, j)
                else:
                    block(mapped, i, j)
                i = j
        pos = end


def _attached(c: str) -> bool:
    """True for a character that compatibility normalization may compose with the one before it: a mark
    (combining or spacing, as in two-part vowels of Indic scripts) or a Hangul vowel or final jamo."""
    return unicodedata.category(c)[0] == "M" or "ᅠ" <= c <= "ᇿ" or "ힰ" <= c <= "퟿"


def _norm_cluster(cluster: str) -> str:
    s = unicodedata.normalize("NFKC", cluster.translate(_MAP)).translate(_MAP)
    if any(c.isspace() for c in s):
        s = "".join(" " if c.isspace() else c for c in s)
    return s


def _fold(s: str) -> str:
    """Lower case, one character for one character, so offsets stay valid."""
    folded = s.replace("İ", "i").lower()
    if len(folded) != len(s):
        folded = "".join(c.lower() if len(c.lower()) == 1 else c for c in s)
    return folded


def _needle(quote: str, join: bool = False) -> str:
    """The normalized quote without outer spaces and quote marks."""
    return _normalize(quote, join).text.strip(" \"'")


def normalize(text: str) -> tuple[str, list[int]]:
    """Normalized text (compatibility forms, whitespace, quote marks, dashes, line-end hyphenation,
    invisible formatting) and, for each of its characters, the raw offset it came from."""
    if not isinstance(text, str) or not text:
        return "", []
    norm = _normalize(text)
    return norm.text, norm.offsets()


# ---------------------------------------------------------------- words

def _tokens(s: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for m in _TOKEN.finditer(s):
        word = m.group()
        a, b = m.span()
        if out and word.isdigit():
            prev, pa, pb = out[-1]
            # Digits joined by one decimal or group separator stay one number.
            if pb + 1 == a and s[pb] in ".," and prev[-1:].isdigit() and prev.replace(".", "").replace(",", "").isdigit():
                out[-1] = (prev + s[pb] + word, pa, b)
                continue
        out.append((word, a, b))
    return out


def words(text: str) -> list[str]:
    """The words of the normalized, lower-cased text; scripts without spaces give one word per character."""
    if not isinstance(text, str) or not text:
        return []
    return [w for w, _a, _b in _tokens(_fold(_normalize(text).text))]


def _wordchar(c: str) -> bool:
    return c == "_" or unicodedata.category(c)[0] in "LMN"


def _joined(a: str, b: str) -> bool:
    """True when a cut between characters a and b would split a word."""
    if unicodedata.category(b)[0] == "M":
        return True
    if not (_wordchar(a) and _wordchar(b)):
        return False
    return not (_NOSPACE.match(a) or _NOSPACE.match(b))


def _boundary_before(text: str, lo: int, c: int) -> int:
    """The last position p in (lo, c] where a cut splits no word; without one, c moved off combining marks."""
    if c >= len(text) or not _joined(text[c - 1], text[c]):
        return c
    p = c - 1
    while p > lo:
        if not _joined(text[p - 1], text[p]):
            return p
        p -= 1
    p = c
    while p > lo + 1 and unicodedata.category(text[p])[0] == "M":
        p -= 1
    return p


# ---------------------------------------------------------------- find

def _threshold(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return 1.0
    return float(value)


def _occurrences(hay: str, term: str, bound: bool, cap: int, first: bool = False) -> list[int] | None:
    """Start offsets of term in hay, on word boundaries when bound; Hangul after it counts as one, since it may be a particle.
    A term is too common with more than cap hits, or more than 2 * cap + 1000 substring hits examined: then None, or with
    first its first hits."""
    hits: list[int] = []
    n = len(term)
    size = len(hay)
    scan_cap = 2 * cap + 1000
    scanned = 0
    p = hay.find(term)
    while p != -1:
        scanned += 1
        if scanned > scan_cap:
            return hits if first else None
        if not bound or ((p == 0 or not _wordchar(hay[p - 1])) and (
                p + n >= size or not _wordchar(hay[p + n]) or _HANGUL.match(hay[p + n]))):
            if len(hits) >= cap:
                return hits if first else None
            hits.append(p)
        p = hay.find(term, p + 1)
    return hits


# Words whose loss turns a quote around, in the languages the word lists cover and the commonest others.
_NEGATIONS = frozenset(("not", "no", "never", "without", "cannot", "nor", "neither", "sin", "nunca", "ni", "tampoco",
                        "nicht", "kein", "keine", "ohne", "ne", "pas", "sans", "jamais", "n\u00e3o", "nem", "sem",
                        "non", "senza", "niet", "nie", "inte", "ikke", "\u043d\u0435", "\u043d\u0435\u0442", "\u4e0d", "\u6ca1", "\u672a"))


# The number of a note, in brackets or raised: no figure of what the sentence says.
_NOTE = re.compile("\\[\\d{1,3}\\]|\\^\\d+|[\u00b9\u00b2\u00b3\u2070-\u2079]+")


_SPACED = re.compile(r"(?<![\d.,])\d{1,3}(?:[ ']\d{3})+(?!\d)")         # 1 250 000
_FIGURE = re.compile(r"\d+(?:[.,]\d+)*")
_GROUPS = re.compile(r"[.,](?=\d{3}(?!\d))")


def _figures(plain: str) -> list[str]:
    """The figures of a text, one by one: 2.6 is not 26. A mark before exactly three digits is taken for one that parts thousands."""
    whole = _SPACED.sub(lambda m: re.sub("[ ']", "", m.group(0)), plain)
    return [_GROUPS.sub("", figure).replace(",", ".") for figure in _FIGURE.findall(whole)]


def other_sense(quote: str, passage: str) -> bool:
    """True when a quote and the passage that takes its place differ in a figure, its sign or how many negations they hold. How the
    figures are written (26,4 % or 26.4%) and the numbers of notes do not count."""
    def signs(text: str) -> tuple[list[str], int, int]:
        plain = _fold(_normalize(_NOTE.sub(" ", text)).text)
        return (_figures(plain), len(_MINUS.findall(plain)),
                sum(word in _NEGATIONS for word, _a, _b in _tokens(plain)) + len(re.findall(r"n't\b", plain)))

    return signs(quote) != signs(passage)


# Marks that end a sentence whatever follows: a line of the page (one block), the stops of other scripts, and the Greek
# question mark. A line break after a dash is a word broken by the layout.
_FULL_STOP = re.compile("(?<![\\-\u2010])\\n|[\u3002\uff61\uff01\uff1f\u0964\u0965\u061f\u06d4"
                        "\u0589\u1362\u1367\u1368\u104a\u104b\u17d4\u17d5\u0f0d\u0f0e\u1803\u1809\u037e]"
                        "|\uff0e(?!\\d)|(?<=[\u0370-\u03ff]);"
                        "|(?<=[\u0e00-\u0eff])\\s(?=[\u0e00-\u0eff])")
# A stop that may end one, with closing marks and note numbers after it, and the word that follows.
_STOP = re.compile("[.!?\u2026]{1,9}[\"'\u201d\u2019\u00bb)\\]}]{0,4}"
                   "(?:\\[[^\\]\\s]{1,12}\\]|[\u00b9\u00b2\u00b3\u2070-\u2079]){0,9}"
                   "(?P<gap>\\s{0,99})[^\\w\\s]{0,4}(?P<next>\\w{1,40})")
# Abbreviations with a name or a number after them. A dotted one before a capital ("the U.S. The board") counts as an
# end: the passage then stays as short as it was.
_BEFORE_WORD = re.compile(r"(?<![^\W_])(?:vs|cf|e\.g|i\.e|p\.[ ]?ej|z\.[ ]?B|Dr|Mr|Mrs|Ms|Prof|Sra|approx|ca)\.\Z")
_BEFORE_NUMBER = re.compile(r"(?<![^\W_])(?:No|Nr|N\u00fam|Art|Sec|Fig|Figs|Vol|Eq|p|pp)\.\Z")


def _sentence_ends(raw: str, start: int, end: int) -> bool:
    """True when a sentence ends inside raw[start:end). In doubt it does."""
    if _FULL_STOP.search(raw, start, end):
        return True
    for m in _STOP.finditer(raw, start, end):
        word = m.group("next")
        before = raw[max(0, m.start() - 12):m.start() + 1]
        if not m.group("gap"):
            if word[0].isupper() and len(before) > 2 and before[-3:-1].isalpha() and before[-3:-1].islower():
                return True     # "budget.The board": the space was lost
        elif not (word.islower() and word[0].isalpha() or _BEFORE_WORD.search(before)
                  or word[0].isdigit() and _BEFORE_NUMBER.search(before)):
            return True
    return False


def _with_figures(qwords: list, rt: list, blocks: list, i: int, j: int, norm: _Norm, raw: str) -> tuple[int, int]:
    """The passage of the blocks i to j, made longer up to every other matching block of the same sentence that holds a
    figure or a negation of the quote which the passage lacks. The page's words between them come along: they
    can be a condition. Another sentence speaks of something else, so none is entered. Where the quote then still has
    words before or after it, the passage takes as many of the page's: without them the difference would not be seen."""
    held = {word for word, _a, _b in rt[blocks[i].b:blocks[j].b + blocks[j].size]}
    start, end = rt[blocks[i].b][1], rt[blocks[j].b + blocks[j].size - 1][2]
    first, last = start, end
    left, right = blocks[i], blocks[j]
    for block in blocks[:i][::-1] + blocks[j + 1:]:
        if not any(word not in held and (word in _NEGATIONS or any(c.isdigit() for c in word))
                   for word in qwords[block.a:block.a + block.size]):
            continue
        a, b = rt[block.b][1], rt[block.b + block.size - 1][2]
        if a < start and not _sentence_ends(raw, norm.raw_start(a), norm.raw_start(start)):
            first, left = min((first, left), (a, block), key=lambda pair: pair[0])
        elif b > end and not _sentence_ends(raw, norm.raw_end(end), norm.raw_end(b)):
            last, right = max((last, right), (b, block), key=lambda pair: pair[0])
    at = left.b
    for _ in range(min(left.a, at)):
        if _sentence_ends(raw, norm.raw_start(rt[at - 1][1]), norm.raw_end(rt[at][2])):
            break
        at -= 1
        first = rt[at][1]
    at = right.b + right.size - 1
    for _ in range(min(len(qwords) - right.a - right.size, len(rt) - 1 - at)):
        if _sentence_ends(raw, norm.raw_start(rt[at][1]), norm.raw_end(rt[at + 1][2])):
            break
        at += 1
        last = rt[at][2]
    return first, last


def _fuzzy(needle: str, norm: _Norm, raw: str) -> tuple[float, int, int] | None:
    """Locate the passage that best aligns word by word with the needle: (score, start, end) in normalized
    offsets. The score is 2M / (Q + S): M aligned words, Q words of the quote, S words of the passage."""
    fq = _fold(needle)
    qt = _tokens(fq)
    if not qt or len(qt) > FUZZY_MAX_WORDS:
        return None
    ft = norm.folded()
    if not ft:
        return None
    length = len(fq)
    bucket = max(16, length // 4)
    anchors: dict[str, tuple[list[int], bool]] = {}
    for index, (word, a, b) in enumerate(qt):
        if _NOSPACE.match(word):
            if index + 1 < len(qt) and qt[index + 1][1] == b and _NOSPACE.match(qt[index + 1][0]):
                anchors.setdefault(fq[a:qt[index + 1][2]], ([], False))[0].append(a)
        elif len(word) >= 2:
            anchors.setdefault(word, ([], True))[0].append(a)
    picked = sorted(anchors, key=lambda t: (-len(t), anchors[t][0][0], t))[:ANCHOR_MAX_TERMS]
    votes: dict[int, float] = {}
    # Rare words anchor the quote; when every word is too common, the first hits of each are used.
    for first in (False, True):
        for term in picked:
            qpos, bound = anchors[term]
            hits = _occurrences(ft, term, bound, ANCHOR_MAX_HITS, first)
            if not hits:
                continue
            weight = 1.0 / len(hits)
            for p in hits:
                for q in qpos:
                    key = (p - q) // bucket
                    votes[key] = votes.get(key, 0.0) + weight
        if votes:
            break
    if not votes:
        return None
    ranked = sorted(votes, key=lambda k: (-(votes[k] + votes.get(k + 1, 0.0)), k))
    chosen: list[int] = []
    for key in ranked:
        if len(chosen) >= FUZZY_REGIONS:
            break
        if any(abs(key - other) <= 1 for other in chosen):
            continue
        chosen.append(key)
    qwords = [w for w, _a, _b in qt]
    best: tuple[float, int, int] | None = None
    for key in chosen:
        ra = max(0, key * bucket - length // 2 - 8)
        rb = min(len(ft), key * bucket + 2 * bucket + length + length // 2 + 8)
        rt = [(w, a + ra, b + ra) for w, a, b in _tokens(ft[ra:rb])]
        if not rt:
            continue
        matcher = difflib.SequenceMatcher(None, qwords, [w for w, _a, _b in rt], autojunk=False)
        blocks = [blk for blk in matcher.get_matching_blocks() if blk.size]
        for i in range(len(blocks)):
            aligned = 0
            first = blocks[i].b
            for j in range(i, len(blocks)):
                aligned += blocks[j].size
                last = blocks[j].b + blocks[j].size - 1
                score = 2.0 * aligned / (len(qwords) + last - first + 1)
                if best is None or score > best[0]:
                    best = (score, rt[first][1], rt[last][2])
                    chain = (rt, blocks, i, j)
    if best is None:
        return None
    return (best[0], *_with_figures(qwords, *chain, norm, raw))


# "in 2021.3 The next": a year, its full stop and the number of a note.
_YEAR_END = re.compile(r"(?<![0-9.,])(?:1[0-9]|20)[0-9]{2}\Z")
_NOTE_NUMBER = re.compile(r"\.[0-9]{1,3}(?=\s+[^\W\d_a-z]|\s*\Z)")


# "1 250" and "1'250": thousands set apart by a space that does not break or by an apostrophe (a plain space may as well
# stand between two figures).
_APART = "[\\u00a0\\u2009\\u202f'\\u2019]"
_THOUSANDS_BEFORE = re.compile(r"(?<![0-9.,])[0-9]{1,3}(?:%s[0-9]{3})*%s\Z" % (_APART, _APART))
_GROUP = re.compile(r"[0-9]{3}(?![0-9])")
_GROUP_AFTER = re.compile(r"%s[0-9]{3}(?![0-9])" % _APART)
_GROUP_END = re.compile(r"(?<![0-9])[0-9]{1,3}\Z")


# The minus sign of a figure: not the dash of a range, nor the one inside a word.
_MINUS = re.compile("(?<![^\\s(\\[$\u20ac\u00a3\u00a5])[-\u2212](?=[0-9])")


def _minus_before(text: str, start: int) -> bool:
    return start > 0 and _MINUS.match(text, start - 1) is not None


def _cuts(text: str, start: int, end: int) -> bool:
    """True when the span of the page starts or ends inside a figure ("5%" of "35%" or of "3.5%"). The number of a note
    is no part of the figure before it, as a superscript or after the full stop of a year. A stop or comma that ends or
    begins the span may be the decimal sign of the figure. A figure without its minus sign is cut too."""
    if _minus_before(text, start):
        return True
    before, head = text[max(0, start - 2):start], text[start]
    if head.isdecimal() and before and (before[-1].isdecimal() or (before[-1] in ".," and before[:-1].isdecimal())):
        return True
    if head in ".," and before[-1:].isdecimal() and text[start + 1:start + 2].isdecimal() and start + 1 < end:
        return True
    if _GROUP.match(text, start) and _THOUSANDS_BEFORE.search(text[max(0, start - 20):start]):
        return True
    if _GROUP_AFTER.match(text, end) and _GROUP_END.search(text[max(0, end - 4):end]):
        return True
    if end - start > 1 and text[end - 1] in ".," and text[end - 2].isdecimal() and text[end:end + 1].isdecimal():
        end -= 1
    after, tail = text[end:end + 2], text[end - 1]
    if not tail.isdecimal() or not after:
        return False
    if after[0].isdecimal():
        return True
    return (after[0] in ".," and after[1:].isdecimal()
            and not (_YEAR_END.search(text[max(0, end - 5):end]) and _NOTE_NUMBER.match(text, end)))


def _whole(text: str, needle: str, start: int, end: int) -> int:
    """Where the needle first stands without cutting a figure, or -1."""
    at = text.find(needle, start, end)
    while at >= 0 and _cuts(text, at, at + len(needle)):
        at = text.find(needle, at + 1, end)
    return at


# A figure with another one raised beside it, as a page's text gives them, and the ways in which a quote may write the second.
_RAISED = re.compile("[0-9]\\^[-+0-9\u2212\u2013]")
_WRITES_RAISED = re.compile("[\\^\u00b9\u00b2\u00b3\u2070-\u2079]")


def _whole_norm(norm: _Norm, needle: str, page: str, quote: str) -> int:
    """_whole in a normalized page, judged on the page itself: normalized, a superscript is a plain digit. "19^99" is not the
    1999 of a quote that writes nothing raised."""
    plain = _WRITES_RAISED.search(quote) is None

    def wrong(at: int) -> bool:
        a, b = norm.raw_start(at), norm.raw_end(at + len(needle))
        return _cuts(page, a, b) or plain and _RAISED.search(page, a, b) is not None

    at = norm.text.find(needle)
    while at >= 0 and wrong(at):
        at = norm.text.find(needle, at + 1)
    return at


# What stands beside a figure and belongs to it.
_UNIT_BEFORE = re.compile("(?<![0-9])(?<![0-9][ \u00a0\u202f])[$\u20ac\u00a3\u00a5][ \u00a0\u202f]?\\Z")
_UNIT_AFTER = re.compile("[ \u00a0\u2009\u202f]?(?:[%\u2030\u00b0]|[$\u20ac\u00a3\u00a5](?![ \u00a0\u202f]?[0-9]))")


def _with_signs(needle: str, text: str, start: int, end: int) -> tuple[int, int]:
    """The passage with the signs around its words: those of the quote's own ends that the page has there too ("C++", "(a)"),
    and the unit and the minus sign of a figure."""
    def beside(signs: str, at: int, step: int) -> int:
        for sign in signs.replace(" ", ""):
            place = at + step if text[at:at + 1] in (" ", "\u00a0", "\u202f") else at
            if not 0 <= place < len(text) or _norm_cluster(text[place]) != sign:
                break
            at = place + step
        return at

    head, tail = re.match(r"[^\w]*", needle).group(), re.search(r"[^\w]*\Z", needle).group()
    start, end = beside(head[::-1], start - 1, -1) + 1 if start else 0, beside(tail.rstrip(" .,;:"), end, 1)
    start -= _minus_before(text, start)
    if text[start].isdecimal() or _MINUS.match(text, start):
        unit = _UNIT_BEFORE.search(text[max(0, start - 4):start])
        start -= len(unit.group()) if unit else 0
    unit = _UNIT_AFTER.match(text, end) if text[end - 1].isdecimal() else None
    return start, unit.end() if unit else end


# A year with the number of a note joined to it, as the text of a PDF gives them: "203049" is 2030 and note 49.
_YEAR_AND_NOTE = re.compile(r"(?<![0-9.,])((?:19|20)[0-9]{2})[1-9][0-9]?(?![0-9]|[.,][0-9])")


def note_joined(quote: str, passage: str) -> bool:
    """True when a quote and its passage differ in nothing but such numbers of notes. The page's words would then put a false
    figure into the quote; whether they are a year and a note, or a number, only a person can tell."""
    plain = _fold(_needle(passage))
    parted = _YEAR_AND_NOTE.sub(r"\1", plain)
    return parted != plain and parted.rstrip(" .,;:") == _fold(_needle(quote)).rstrip(" .,;:")


def _bare(text: str) -> str:
    return text.replace("-", "").replace(" ", "")


def find(quote: str, text: str, *, repair_ratio: float) -> Match:
    """The state and raw span of a quote in a text.

    exact: the quote stands in the text character for character (a line break of the text may stand
    for one space of the quote, since a cached line is one block). normalized: it stands there after
    normalization; a second reading removes a dash between two letters (and a line break after it) from
    the quote and the page alike, so a real hyphen that ends a line matches as well as a word broken by
    the layout. repaired: fuzzy matching located a passage scoring at least repair_ratio; the span is
    the page's own passage, which replaces the quote. not-found: none of these; start and end are 0 and
    the score is the best fuzzy score seen.
    """
    if not isinstance(quote, str) or not isinstance(text, str) or not text:
        return _NONE
    q = quote.strip()
    if not q:
        return _NONE
    threshold = _threshold(repair_ratio)

    joined = text.replace("\n", " ")
    flat = q.replace("\n", " ")
    i = _whole(joined, flat, 0, len(text))
    if i >= 0:
        return Match(EXACT, i, i + len(flat), 1.0)

    needle = _needle(q)
    if not needle:
        return _NONE
    joined_needle = _needle(q, join=True)
    norm = _normalize(text)
    i = _whole_norm(norm, needle, text, q)
    if i >= 0:
        return Match(NORMALIZED, norm.raw_start(i), norm.raw_end(i + len(needle)), 1.0)
    # A dash at a line end is either a word broken by the layout or a real hyphen: both readings count.
    # A converted page keeps the hyphen of a broken word inside the line: this reading needs no line end.
    # It differs from the first in dashes and spaces alone: a page without the quote but for them is not read again.
    if joined_needle and _bare(joined_needle) in _bare(norm.text):
        other = _normalize(text, join=True)
        i = _whole_norm(other, joined_needle, text, q)
        if i >= 0:
            return Match(NORMALIZED, other.raw_start(i), other.raw_end(i + len(joined_needle)), 1.0)

    got = _fuzzy(needle, norm, text)
    if got is None:
        return _NONE
    score, ns, ne = got
    if score >= threshold:
        return Match(REPAIRED, *_with_signs(needle, text, norm.raw_start(ns), norm.raw_end(ne)), score)
    return Match(NOT_FOUND, 0, 0, score)


# ---------------------------------------------------------------- windows

def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _segments(text: str, max_chars: int) -> list[tuple[int, int]]:
    """Non-empty lines as (start, end); a line longer than max_chars is split at word boundaries."""
    out: list[tuple[int, int]] = []
    piece = max(1, max_chars // 4)
    for m in _LINE.finditer(text):
        a, b = m.span()
        if b - a <= max_chars:
            out.append((a, b))
            continue
        while a < b:
            e = min(b, a + piece)
            if e < b:
                e = _boundary_before(text, a, e)
            out.append((a, e))
            a = e
    return out


def _needle_terms(needle: str) -> list[tuple[str, float, bool]]:
    """Terms of a needle with their weight factor: numbers, then named entities, then key terms."""
    plain = _normalize(needle).text
    folded = _fold(plain)
    toks = _tokens(folded)
    found: dict[str, tuple[int, int, float, bool]] = {}
    for index, (word, a, b) in enumerate(toks):
        if _NOSPACE.match(word):
            if not (index + 1 < len(toks) and toks[index + 1][1] == b and _NOSPACE.match(toks[index + 1][0])):
                continue
            term, entry = folded[a:toks[index + 1][2]], (2, a, 1.0, False)
        elif any(c.isdigit() for c in word):
            term, entry = word, (0, a, 2.0, True)
        elif len(word) >= 2 and plain[a].isupper():
            term, entry = word, (1, a, 1.5, True)
        elif len(word) >= 4 or len(word) >= 2 and _HANGUL.match(word):
            term, entry = word, (2, a, 1.0, True)
        else:
            continue
        if term not in found:
            found[term] = entry
    ordered = sorted(found.items(), key=lambda item: (item[1][0], item[1][1]))[:NEEDLE_MAX_TERMS]
    return [(term, entry[2], entry[3]) for term, entry in ordered]


def windows(needle: str, text: str, *, count: int, max_chars: int) -> list[tuple[int, int, float]]:
    """Up to count non-overlapping windows of whole lines, each at most max_chars long, that best match
    the needle by shared numbers, named entities and key terms; best first, as (start, end, score).

    The score is the weighted share of the needle's terms found in the page that the window holds;
    rarer terms weigh more. When fewer windows match, the earliest free stretches of the text fill
    the list, so a page always yields count windows when it is long enough.
    """
    if not isinstance(needle, str) or not isinstance(text, str) or not text:
        return []
    if not _is_int(count) or not _is_int(max_chars) or count <= 0 or max_chars <= 0:
        return []
    segs = _segments(text, max_chars)
    if not segs:
        return []
    starts = [s for s, _e in segs]
    ends = [e for _s, e in segs]
    norm = _normalize(text)
    hay = norm.folded()
    weights: list[float] = []
    seg_terms: dict[int, set[int]] = {}
    for index, (term, factor, bound) in enumerate(_needle_terms(needle[:NEEDLE_MAX_CHARS])):
        hit_segs: set[int] = set()
        for p in _occurrences(hay, term, bound, TERM_MAX_HITS) or ():
            raw = norm.raw_start(p)
            k = bisect.bisect_right(starts, raw) - 1
            if k >= 0 and raw < ends[k]:
                hit_segs.add(k)
        weights.append(factor * math.log(1.0 + len(segs) / len(hit_segs)) if hit_segs else 0.0)
        for k in hit_segs:
            seg_terms.setdefault(k, set()).add(index)
    total = sum(weights)
    hit_list = sorted(seg_terms)

    def score_of(left: int, right: int) -> float:
        if total <= 0:
            return 0.0
        present: set[int] = set()
        for k in hit_list[bisect.bisect_left(hit_list, left):bisect.bisect_right(hit_list, right)]:
            present |= seg_terms[k]
        return round(sum(weights[t] for t in present) / total, 6)

    seeds = sorted(hit_list, key=lambda k: (-sum(weights[t] for t in seg_terms[k]), k))[:WINDOW_SEEDS]
    candidates: list[tuple[float, int, int]] = []
    for i in seeds:
        mid = (starts[i] + ends[i]) // 2
        left = min(bisect.bisect_left(starts, mid - max_chars // 2), i)
        right = bisect.bisect_right(ends, starts[left] + max_chars) - 1
        if right < i:
            left = bisect.bisect_left(starts, ends[i] - max_chars)
            right = i
        left = min(left, bisect.bisect_left(starts, ends[right] - max_chars))
        candidates.append((score_of(left, right), left, right))
    candidates.sort(key=lambda c: (-c[0], c[1]))

    used: list[tuple[int, int]] = []
    chosen: list[tuple[int, int, float]] = []
    for score, left, right in candidates:
        if len(chosen) >= count:
            break
        if any(left <= ur and ul <= right for ul, ur in used):
            continue
        used.append((left, right))
        chosen.append((starts[left], ends[right], score))

    i = 0
    while len(chosen) < count and i < len(segs):
        inside = [ur for ul, ur in used if ul <= i <= ur]
        if inside:
            i = inside[0] + 1
            continue
        right = i
        while (right + 1 < len(segs) and ends[right + 1] - starts[i] <= max_chars
               and not any(ul <= right + 1 <= ur for ul, ur in used)):
            right += 1
        used.append((i, right))
        chosen.append((starts[i], ends[right], score_of(i, right)))
        i = right + 1
    chosen.sort(key=lambda w: (-w[2], w[0]))
    return chosen


# ---------------------------------------------------------------- shingles

def shingles(text: str, k: int) -> frozenset[int]:
    """Hashes of the runs of k consecutive words (one run of all words when there are fewer than k).
    The hash is stable across processes."""
    if not isinstance(text, str):
        return frozenset()
    ws = words(text)
    if not ws:
        return frozenset()
    k = k if _is_int(k) and k > 0 else 1
    k = min(k, len(ws))
    memo: dict[str, int] = {}
    hashes = []
    for w in ws:
        h = memo.get(w)
        if h is None:
            digest = hashlib.blake2b(w.encode("utf-8", "surrogatepass"), digest_size=8).digest()
            h = memo[w] = int.from_bytes(digest, "big")
        hashes.append(h)
    top = pow(_HASH_PRIME, k - 1, 1 << 64)
    h = 0
    for j in range(k):
        h = (h * _HASH_PRIME + hashes[j]) & _MASK64
    out = {h}
    for i in range(k, len(hashes)):
        h = ((h - hashes[i - k] * top) * _HASH_PRIME + hashes[i]) & _MASK64
        out.add(h)
    return frozenset(out)
