"""Pages that are sent in parts, as React does: the slow ones come after the rest, each in a hidden box, and small scripts of the same page
put them in their place at once. Who opens the page sees them. Without this, the whole article may count as hidden text.

    <!--$?--><template id="B:0"></template> what is shown meanwhile <!--/$-->     ... <div hidden id="S:0"> the article </div>
                                                                                   <script> $RC("B:0","S:0") </script>
A box fills the place of a template ("P:", with $RS) or of all that is shown meanwhile ("B:", with $RC or $RR). The parts of a table come
inside a hidden table, as a browser wants; of those of a drawing or a formula, which stay where they are, only the beginning is known."""

from __future__ import annotations

import itertools
import re

MOST_PARTS, MOST_DEPTH, MOST_MEANWHILE = 2_000, 40, 200_000
_BOX = re.compile(r'<(?:(div|table) hidden(?:="")?|table hidden(?:="")?><(tbody|tr|colgroup)) id="([^"<>]{0,60}S:[0-9a-f]{1,8})">')
_ANY_BOX = re.compile(r' id="[^"<>]{0,60}S:[0-9a-f]{1,8}"')      # also one of a form that is not known
_CALL = re.compile(r'\$R([SCR])\("([^"<>]{1,80})","([^"<>]{1,80})"')
_PLACE = re.compile(r'<template id="([^"<>]{0,60}[BP]:[0-9a-f]{1,8})"></template>')
_BOUND = re.compile(r"<!--(/?)\$[?!~&]?-->")


def in_place(text: str) -> str:
    """The page with each part where its script puts it. A part without a script, or without a place, stays hidden where it was."""
    if _BOX.search(text) is None:
        return text
    script = {}                                              # box -> (its place, where the call stands)
    for call in _CALL.finditer(text):
        box, place = (call.group(2), call.group(3)) if call.group(1) == "S" else (call.group(3), call.group(2))
        script.setdefault(box, (place, call.start()))
    parts, kept, at = {}, [], 0
    for box in itertools.islice(_BOX.finditer(text), MOST_PARTS):
        place, called = script.get(box.group(3), (None, -1))
        # It ends before the next box, or before the script that calls it, whichever comes first.
        script_at = text.rfind("<script", box.end(), called) if called > box.end() else -1
        following = _ANY_BOX.search(text, box.end(), max(script_at, 0))
        close = "</%s>" % (box.group(1) or box.group(2) + "></table")
        end = _last(close, text, box.end(), following.start() if following is not None else script_at)
        if end < 0 or place in parts:
            continue
        kept.append(text[at:box.start()])
        parts[place], at = text[box.end():end], end + len(close)
    whole = _filled("".join(kept) + text[at:], parts, 0)
    return whole + "".join("<div hidden>%s</div>" % part for part in parts.values())      # those whose place is not there


def _last(close: str, text: str, start: int, end: int) -> int:
    """Where the last closing mark stands, or -1. One written inside a script or a style closes nothing."""
    found = -1
    for one in re.finditer(r"<(script|style)\b.*?(?:</\1>|\Z)|" + close, text[start:max(start, end)], re.DOTALL):
        found = found if one.group(1) else start + one.start()
    return found


def _filled(text: str, parts: dict, depth: int) -> str:
    out, at = [], 0
    for place in _PLACE.finditer(text):
        if place.start() < at or place.group(1) not in parts or depth > MOST_DEPTH:
            continue
        out += [text[at:place.start()], _filled(parts.pop(place.group(1)), parts, depth + 1)]
        at = _end(text, place.end()) if "B:" in place.group(1) else place.end()
    return "".join(out) + text[at:]


def _end(text: str, start: int) -> int:
    """Where what is shown meanwhile ends."""
    depth = 0
    for mark in _BOUND.finditer(text, start, start + MOST_MEANWHILE):
        if mark.group(1) and depth == 0:
            return mark.start()
        depth += -1 if mark.group(1) else 1
    return start
