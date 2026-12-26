"""Where a sentence ends: split_sentences, which survives abbreviations, dates, quotes and brackets."""

from __future__ import annotations

import re
import facts

_BREAK = re.compile(r"[.!?。！？][ \t]+")
# A quote, from its opening to its closing mark; a straight mark opens after a space and closes before none.
_QUOTE = re.compile(r"«[^«»]{1,4000}»|“[^“”]{1,4000}”|„[^„“”]{1,4000}[“”]|「[^「」]{1,4000}」|"
                    r"(?<![^\s(\[«“])\"(?=\S)[^\"]{1,4000}(?<=\S)\"(?!\w)")
# Stops that end no sentence: the number of a clause ("1.5. Your use"), a case ("hiQ v. LinkedIn": the name before
# has a capital), "EE. UU.", and an abbreviation with what must follow it.
_CLAUSE = re.compile(r"[\"“«„(]?[0-9]{1,3}(?:\.[0-9]{1,3}){0,4}\.\Z")
_VERSUS = re.compile(r"(\S{1,40})[ \t]+v\.\Z")
_DOUBLED = re.compile(r"(?<![^\W_])([A-Z])\1\.")
_ABBREVIATED = (
    (re.compile(r"(?<![^\W_])[NSEWCM]\.[ ]?D\.\Z"), re.compile(
        r"(?:Ala|Ark|Cal|Fla|Flo|Ga\.|Geo|Ill|Ind|Iowa|K[ye]|La\.|Lou|Mich|Miss|Mo\.|N\.|New|North|Ohio|Okla|P[ae]|Tenn|Tex|"
        r"V[ai]|W\.|Wash|West|Wis)")),
    (re.compile(r"(?<![^\W_])et al\.\Z"), re.compile(r"\(")),
    (re.compile(r"(?<![^\W_])(?:[A-Z]\.){2,6}\Z"), re.compile(r"§")),
)
# Abbreviations that end no sentence, as the last word before a break ("HTTP/1.1 vs. HTTP/2").
_ABBREVIATION = re.compile(r"(?i)(?<![^\W_])(?:vs|cf|e\.g|i\.e|p\.[ \t]?ej|[ap]\.[ \t]?m|dr|mr|mrs|prof|fig)\.\Z")


def _quoted(line: str) -> list:
    """(start, end) of each quote and bracket of the line whose stops end no sentence: it is closed, and its
    sentence goes on after it. One that ends in a stop before another sentence is none."""
    spans = [found.span() for found in _QUOTE.finditer(line)]
    opened: list = []
    for at, char in enumerate(line):
        if char == "(":
            opened.append(at)
        elif char == ")" and opened:
            spans.append((opened.pop(), at + 1))
    held = []
    for start, end in spans:
        after = line[end:].lstrip()
        closed = line[end - 2] in ".!?…。！？" and after and not (
            after[0].islower() or after[0] in ".,;:)]»”")
        if not closed:
            held.append((start, end))
    return held


def _abbreviated(line: str, start: int, stop: int, following: int) -> bool:
    """True when the full stop at stop ends no sentence: it closes an abbreviation, or the number of a clause that opens
    the sentence begun at start. One that may as well end a sentence ("the U.S. The court") counts as its end."""
    before, after = line[max(start, stop - 40):stop + 1], line[following:following + 12]
    if _ABBREVIATION.search(line[max(0, stop - 8):stop + 1]) or _CLAUSE.match(line[start:stop + 1].strip()):
        return True
    versus = _VERSUS.search(before)
    return bool(versus and any(char.isupper() for char in versus.group(1))) or any(
        first.search(before) and then.match(after) for first, then in _ABBREVIATED) or bool(
            (twice := _DOUBLED.search(before)) and (more := _DOUBLED.match(after)) and twice.group(1) != more.group(1))


def split_sentences(line: str) -> list:
    """Sentences of a line: a break after . ! ? and their full-width forms followed by white space and then
    neither a lower-case letter nor a digit, unless the stop closes an abbreviation that ends no sentence
    ("vs.", "e.g.", "a.m.", "hiQ v. LinkedIn") or stands inside a quote or a
    bracket."""
    pieces = []
    start = 0
    # "12. Februar": the stop of a day inside a date ends no sentence.
    inside = [(a, b) for _iso, a, b in list(facts.dates(line)) + list(facts.partial_dates(line))] + _quoted(line)
    for match in _BREAK.finditer(line):
        following = match.end()
        if any(a < match.start() < following < b for a, b in inside):
            continue
        if following < len(line) and not (line[following].islower() or line[following].isdigit()) \
                and not (line[match.start()] == "." and _abbreviated(line, start, match.start(), following)):
            pieces.append(line[start:match.start() + 1])
            start = following
    pieces.append(line[start:])
    return [piece.strip() for piece in pieces if piece.strip()]
