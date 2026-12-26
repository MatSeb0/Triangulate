"""Cached text: blocks, one line per block, the page table, line and offset conversions and windows.

A cache file is plain UTF-8 text. Line n is block n, so the pair (doc_id, n) is a stable block ID. A
heading line starts with '#' repeated by its level and one space; no other prefix is ever added, so a
reader never copies a marker into a quote. No line is longer than the cap the caller passes, because a
reader that truncates long lines would hide text. Offsets count code points, as quote matching does.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Block kinds. An unknown kind renders as text.
KINDS = ("heading", "text", "item", "cell", "code")

# Structural limits: the smallest line cap render accepts, and the deepest heading mark.
MIN_LINE_CHARS = 16
MAX_HEADING_LEVEL = 6

# A heading line as render writes it: one to six marks, one space, then visible text.
HEADING = re.compile(r"(#{1,6}) (?=\S)")

# Control characters become spaces and lone surrogates the replacement character, so every line is
# printable text that encodes as UTF-8 and holds no line break of any kind.
_CLEAN = {code: " " for code in list(range(0x00, 0x20)) + list(range(0x7F, 0xA0))}
_CLEAN.update({code: "�" for code in range(0xD800, 0xE000)})

# Where a long block is preferably split: after the end of a sentence.
_SENTENCE_END = ".!?…。！？"
_CLOSERS = "\"')]}»”’"
# Sentence ends of scripts written without spaces; a split there adds a line break of its own.
_NOSPACE_END = "。！？；"
_ZWJ = "‍"


@dataclass(frozen=True)
class Block:
    """One unit of text: kind is heading, text, item, cell or code; level is the heading level or the
    nesting depth; text is the content without any marker."""

    kind: str
    level: int
    text: str


# ---------------------------------------------------------------- cleaning and splitting

def _clean(text: object) -> str:
    """Inner line breaks, tabs, control characters and runs of whitespace become single spaces."""
    if not isinstance(text, str):
        return ""
    return " ".join(text.translate(_CLEAN).split())


def _joins_previous(c: str) -> bool:
    # A character that belongs to the one before it: combining marks, joiners, variation selectors,
    # emoji modifiers and tag characters. A line never starts with one.
    o = ord(c)
    return (unicodedata.category(c).startswith("M") or c == _ZWJ or 0xFE00 <= o <= 0xFE0F
            or 0xE0100 <= o <= 0xE01EF or 0x1F3FB <= o <= 0x1F3FF or 0xE0020 <= o <= 0xE007F)


def _heading_at(text: str, q: int) -> bool:
    """True when a line starting at q would read as a heading line."""
    k = 0
    n = len(text)
    while q + k < n and k <= MAX_HEADING_LEVEL and text[q + k] == "#":
        k += 1
    return 1 <= k <= MAX_HEADING_LEVEL and q + k + 1 < n and text[q + k] == " " and not text[q + k + 1].isspace()


def _sentence_end(text: str, i: int, p: int) -> bool:
    c = text[p - 1]
    if c in _CLOSERS and p - 2 >= i:
        c = text[p - 2]
    return c in _SENTENCE_END


def _clean_cut(text: str, q: int) -> bool:
    return not _joins_previous(text[q]) and text[q - 1] != _ZWJ and not _heading_at(text, q)


def _cut_point(text: str, i: int, cap: int) -> int:
    """Where the line that starts at i ends: a space (consumed by the line break) or, when the first
    cap + 1 characters hold no space, a position between two characters."""
    limit = i + cap
    last = text.rfind(" ", i + 1, limit + 1)
    if last != -1:
        p = last
        while p != -1 and p - i >= cap // 2:
            if _sentence_end(text, i, p) and not _heading_at(text, p + 1):
                return p
            p = text.rfind(" ", i + 1, p)
        p = last
        while p != -1:
            if not _heading_at(text, p + 1):
                return p
            p = text.rfind(" ", i + 1, p)
        return last
    for q in range(limit, i + cap // 2, -1):
        if text[q - 1] in _NOSPACE_END and _clean_cut(text, q):
            return q
    for q in range(limit, i, -1):
        if _clean_cut(text, q):
            return q
    return limit


def _split(text: str, first_cap: int, cap: int) -> list:
    """Pieces of a cleaned text, each within its cap. A split at a space drops that space, so the line
    break stands for it; joining the pieces with spaces (or nothing, at a split without a space) gives
    the text back."""
    pieces = []
    i = 0
    n = len(text)
    room = first_cap
    while n - i > room:
        p = _cut_point(text, i, room)
        pieces.append(text[i:p])
        i = p + 1 if text[p] == " " else p
        room = cap
    if i < n:
        pieces.append(text[i:])
    return pieces


def _check_cap(name: str, value: object, low: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise ValueError(name + " must be an integer of at least " + str(low))
    return value


def _block_lines(block: Block, cap: int) -> list:
    text = _clean(block.text)
    if not text:
        return []
    if block.kind == "heading":
        level = block.level if isinstance(block.level, int) and not isinstance(block.level, bool) else 1
        level = min(max(level, 1), MAX_HEADING_LEVEL)
        prefix = "#" * level + " "
        pieces = _split(text, cap - len(prefix), cap)
        pieces[0] = prefix + pieces[0]
        return pieces
    if HEADING.match(text):
        # Only a heading block may render as a heading line: other text loses its leading marks.
        text = text.lstrip("# ")
        if not text:
            return []
    return _split(text, cap, cap)


def render(blocks: list[Block], *, max_line_chars: int) -> list[str]:
    """One line per block; a block longer than the cap is split at sentence or word boundaries. The
    lines of a block depend only on that block, so a block renders the same alone and among others.
    Blocks whose text is empty after cleaning give no line."""
    cap = _check_cap("max_line_chars", max_line_chars, MIN_LINE_CHARS)
    lines = []
    for block in blocks:
        if not isinstance(block, Block):
            raise TypeError("render takes Block values")
        lines.extend(_block_lines(block, cap))
    return lines


def heading_level(line: str) -> int:
    """The level of a heading line, 0 for any other line."""
    if not isinstance(line, str):
        return 0
    match = HEADING.match(line)
    return len(match.group(1)) if match else 0


# ---------------------------------------------------------------- caller files to blocks

_ATX = re.compile(r"(#{1,6})(?:[ \t]+|\Z)")
_BULLET = re.compile("([-*+•])[ \t]+")
_ORDERED = re.compile(r"[0-9]{1,9}[.)][ \t]+")


def _indent(line: str) -> int:
    width = 0
    for c in line:
        if c == " ":
            width += 1
        elif c == "\t":
            width += 4 - width % 4
        else:
            break
    return width


def _heading_text(rest: str) -> str:
    # A closing sequence of marks after a space is not part of the heading.
    body = rest.rstrip()
    trimmed = body.rstrip("#")
    if trimmed != body and (not trimmed or trimmed[-1] in " \t"):
        body = trimmed
    return body.strip()


def _fence(stripped: str) -> tuple | None:
    for mark in ("`", "~"):
        if stripped.startswith(mark * 3):
            return (mark, len(stripped) - len(stripped.lstrip(mark)))
    return None


def _is_break(stripped: str) -> bool:
    compact = stripped.replace(" ", "").replace("\t", "")
    return len(compact) >= 3 and len(set(compact)) == 1 and compact[0] in "-*_"


def _is_table_separator(stripped: str) -> bool:
    return set(stripped) <= set("|-: \t") and "-" in stripped


# Words after a hanging hyphen: "short- and long-term" is no broken word.
_AFTER_HANGING = frozenset(("and", "or", "to", "y", "e", "o", "u", "und", "oder", "bis", "et", "ou"))


def join_lines(lines: list) -> str:
    """The lines of one paragraph as one text. The halves of a word broken at a line end stand together with the
    hyphen, which may be a real one: quote matching reads it both ways."""
    joined = ""
    for raw in lines:
        line = raw.strip()
        broken = (len(joined) > 1 and joined[-1] == "-" and joined[-2].isalpha() and line[:1].islower()
                  and line.split()[0] not in _AFTER_HANGING)
        joined += line if broken or not joined else " " + line
    return joined


def blocks_from_text(text: str) -> list[Block]:
    """Blocks of a plain-text or Markdown file: headings (marks and closing marks removed), paragraphs
    (lines joined), list items (bullet marks removed, numbers kept), table rows (cells joined by ' | ',
    separator rows dropped) and code lines. Never raises; anything but text gives no block."""
    if not isinstance(text, str):
        return []
    blocks = []
    para: list = []
    item: list = []
    item_level = 1
    fence = None

    def flush() -> None:
        nonlocal para, item
        if para:
            joined = _clean(join_lines(para))
            if joined:
                blocks.append(Block("text", 0, joined))
            para = []
        if item:
            joined = _clean(join_lines(item))
            if joined:
                blocks.append(Block("item", item_level, joined))
            item = []

    for raw in text.splitlines():
        stripped = raw.strip()
        indent = _indent(raw)
        if fence is not None:
            if indent <= 3 and stripped.startswith(fence[0] * fence[1]) and not stripped.lstrip(fence[0]):
                fence = None
            elif stripped:
                blocks.append(Block("code", 0, _clean(stripped)))
            continue
        if not stripped:
            flush()
            continue
        if indent <= 3:
            opened = _fence(stripped)
            if opened is not None:
                flush()
                fence = opened
                continue
            atx = _ATX.match(stripped)
            if atx is not None:
                flush()
                heading = _clean(_heading_text(stripped[atx.end():]))
                if heading:
                    blocks.append(Block("heading", len(atx.group(1)), heading))
                continue
            if len(para) == 1 and not item and len(stripped) >= 3 and set(stripped) in ({"="}, {"-"}):
                heading = _clean(para[0])
                para = []
                if heading:
                    blocks.append(Block("heading", 1 if stripped[0] == "=" else 2, heading))
                continue
            if _is_break(stripped):
                flush()
                continue
            if stripped.startswith("|"):
                flush()
                if not _is_table_separator(stripped):
                    inner = stripped[1:-1] if stripped.endswith("|") and len(stripped) > 1 else stripped[1:]
                    row = " | ".join(cell.strip() for cell in inner.split("|"))
                    row = _clean(row)
                    if row:
                        blocks.append(Block("cell", 0, row))
                continue
        bullet = _BULLET.match(stripped)
        if bullet is not None:
            flush()
            item = [stripped[bullet.end():]]
            item_level = min(1 + indent // 2, MAX_HEADING_LEVEL)
            continue
        if _ORDERED.match(stripped) is not None:
            flush()
            item = [stripped]
            item_level = min(1 + indent // 2, MAX_HEADING_LEVEL)
            continue
        if item:
            item.append(stripped)
        else:
            para.append(stripped)
    flush()
    return blocks
