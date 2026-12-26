"""Transcripts and captions that a publisher, an author or the user gives, as text with the time of each block.

Reads WebVTT, SubRip, SubViewer (SBV) and TTML files, JSON made of timed segments (podcasts, speech recognition), plain
text with a time before each passage, and what a person copied from a page that shows a transcript. JSON and plain text
are taken for a transcript only when that is clear: they say so, or their times start near zero, never go back and fit the
length of the words. In doubt (minutes, logs, timetables, results) they stay as they are. A file that says it is a
transcript and has other times or fields keeps the mark and its own text, whole. Pure helpers: nothing here opens a file or
a connection. The files are untrusted data, so every pattern is fixed, a few passes over the text are enough, and a file
without cues gives None.

In doubt about who spoke, nobody is named; about the minute, none is given.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

import quotes

TYPES = ("text/vtt", "application/x-subrip", "application/srt", "application/x-srt", "text/srt", "text/x-srt",
         "text/x-subrip", "application/ttml+xml", "application/ttaf+xml")
# Types that say nothing about the content: the address or the first lines decide.
PLAIN_TYPES = ("", "text/plain", "application/octet-stream", "binary/octet-stream")
SUFFIXES = (".vtt", ".srt", ".sbv", ".ttml", ".dfxp")

# Stands for whoever speaks when the file stops saying it: the words after a named voice are not hers.
NOBODY = "(speaker not named)"

BLOCK_SECONDS = 30
BLOCK_CHARS = 1500
MAX_HOURS = 999
# A repeated line this long is no accident: a short one ("No.") is said twice in earnest.
LONG_REPEAT = 12
HEAD_CHARS = 2000
# A first time later than this may be the hour of a clock: it gives no minute. A text that does not say what it is must
# start nearer to zero.
LATE_START, NEAR_START = 600, 60
# Letters a second that a person speaks, between the slowest and the fastest; a sign of an unspaced script counts as three.
SLOWEST, FASTEST = 3, 40
# The same for a whole passage of talk.
TALK = 8
# Between two times of a text with wrapped lines, a longer leap may be an hour that somebody said.
LONG_LEAP = 300

_TIME = r"(?:(\d{1,4}):)?(\d{1,2}):(\d{1,2})(?:[.,]\d{1,3})?"
_CUE = re.compile(r"\s{0,20}" + _TIME + r"\s{0,20}-->\s{0,20}(?:\d{1,4}:)?\d{1,2}:\d{1,2}(?![\d:])(?:[.,]\d{1,3})?")
_SETTINGS = re.compile(r"(?:\s{1,20}\w{1,20}:\S{1,100}){0,12}\s{0,20}")
_SBV = re.compile(r"\s{0,20}(\d{1,4}):(\d{1,2}):(\d{1,2})\.\d{3},\d{1,4}:\d{1,2}:\d{1,2}\.\d{3}\s{0,20}\Z")
_NUMBER = re.compile(r"\s{0,20}\d{1,9}\s{0,20}\Z")
_WORD_TIME = re.compile(r"<(?:\d{1,4}:)?\d{1,2}:\d{1,2}[.,]\d{1,3}>")
# A voice with its name; one without a name that can be read, or the end of a voice, gives no name.
_VOICE = re.compile(r"<(?:v(?:\.[^\s<>]{1,60})?\s{1,5}([^<>\n]{1,100})|/?v(?:[.\s][^<>\n]{0,400})?)>", re.IGNORECASE)
_TAG = re.compile(r"</?(?:b|i|u|s|c|v|lang|ruby|rt|font|span)(?:[.\s][^<>\n]{0,200})?>|<[\d:.,]{4,20}>", re.IGNORECASE)
_STYLE = re.compile(r"\{\\[^{}\n]{0,100}\}")
_ASIDE = ("NOTE", "STYLE", "REGION", "WEBVTT")
# The programs that write down speech, named as the maker of the text.
_SPEECH_TOOL = (r"(?:https?://)?(?:www\.)?(?:openai[- ]?|open ai |faster-)?(?:whisper|otter|descript|trint|sonix|deepgram|assemblyai"
                r"|turboscribe|fireflies)(?:x\b|\.cpp\b|\.(?:ai|com|io)\b(?:/\S{0,100})?)?(?![\w'\u2019])")
_ANY_MACHINE = r"(?:an? )?(?:ai|ia|artificial intelligence|(?:la )?inteligencia artificial|asr|speech recognition|reconocimiento de voz)\b"
# One line of a transcript as text: a time, or the range of a passage, alone or before its words.
_COPIED = re.compile(r"\s{0,20}([\[(])?" + _TIME + r"(?:\s{0,5}(-->)\s{0,5}(?:\d{1,4}:)?\d{1,2}:\d{1,2}(?:[.,]\d{1,3})?)?"
                     r"[\])]?(?:(?:(?<=[\])])|\s{1,20})(\S.*))?\s{0,20}\Z")
# The words after an hour of the clock ("10:30 p.m. we voted").
_OF_CLOCK = re.compile(r"(?:[ap]\.?\s?m\b|h\b|hs\b|hrs?\b|hours\b|horas\b|o'clock\b)", re.IGNORECASE)
# What a plain text says of itself in the lines around its passages: a heading, or the program that wrote it down.
_DECLARES = re.compile(
    r"\A\W{0,5}(?:(?:this|the|full|complete|official|verbatim|edited|unedited|rough|raw|draft|video|audio|podcast|episode|interview"
    r"|automatic|automated|auto-generated|machine|machine-generated|ai|ai-generated|english|spanish|esta|este|la|el|los|estos) ){0,4}"
    r"(?:transcripts?|transcription|captions|subtitles|transcripci\u00f3n|subt\u00edtulos|desgrabaci\u00f3n)\b"
    r"(?! (?:of|de) (?:records?|grades|notas)\b)"
    r"|[-\u2013\u2014:|(]\s{0,5}(?:full |video |audio )?(?:transcript|captions|subtitles|transcripci\u00f3n|subt\u00edtulos|desgrabaci\u00f3n)\W{0,5}\Z"
    r"|\A\W{0,5}(?:\u5b57\u5e55|\u6587\u5b57\u7a3f|\u9010\u5b57\u7a3f|\u8f6c\u5f55|\u8f49\u9304)"
    r"|speech[- ]recognition|speech[- ]to[- ]text|reconocimiento de voz|\u8bed\u97f3\u8bc6\u522b|\u8a9e\u97f3\u8b58\u5225"
    r"|\bopenai[- ]?whisper\b|\bfaster-whisper\b|\bwhisper(?:x\b|\.cpp\b)|\botter\.ai\b|\bASR\b"
    r"|\b(?:transcribed|captioned|subtitled) (?:by|with|using|automatically)\b|\bautomatically (?:transcribed|captioned|subtitled)\b"
    r"|\b(?:transcrit|subtitulad)[oa]s? (?:con|por|mediante|autom\w{1,12}|de forma autom\w{1,12})\b", re.IGNORECASE)
# A whole line in which a text says that a machine wrote it down. An article on such programs names them in other sentences.
_TEXT_NAME = r"(?:transcripts?|transcription|captions|subtitles|transcripci\u00f3n|transcripto|subt\u00edtulos|desgrabaci\u00f3n)"
_THIS_TEXT = (r"(?:(?:this|the|esta|este|la|estos|los) )?(?:(?:full|audio|video|interview|meeting|podcast|episode) ){0,2}" + _TEXT_NAME
              + r"(?: (?:was|were|is|are|has been|have been|fue|fueron|ha sido|est\u00e1))?")
_MADE_VERB = (r"(?:automatically |auto-)?(?:made|created|generated|produced|transcribed|captioned|subtitled"
              r"|(?:hech|cread|generad|producid|transcrit|subtitulad|realizad)[oa]s?)(?: automatically| autom\u00e1ticamente)?")
_BY = r" (?:by|with|using|via|con|por|mediante) "
_ERRORS = r"(?:,? (?:and|y) (?:may|might|can|puede|pueden) (?:contain|have|contener|tener) (?:errors|mistakes|errores))?"
_MAKER = re.compile(
    r"\W{0,5}(?:(?:" + _THIS_TEXT + r" )?" + _MADE_VERB + _BY + _SPEECH_TOOL + r"|" + _THIS_TEXT + _BY + _SPEECH_TOOL + r")" + _ERRORS
    + r"(?:\W{0,5}|[.!|]\s.{0,100})"
    r"|\W{0,5}(?:" + _THIS_TEXT + r" " + _MADE_VERB + r"|(?:automatically )?(?:transcribed|captioned|subtitled|(?:transcrit|subtitulad)[oa]s?))"
    + _BY + _ANY_MACHINE + _ERRORS + r"\W{0,5}"
    r"|\W{0,5}(?:this|esta|estos) " + _TEXT_NAME + r" (?:was|were|is|are|has been|have been|fue|fueron|ha sido) (?:(?:automatically |auto-|computer[- ]"
    r"|machine[- ])(?:generated|created|produced)|(?:generated|created|produced) automatically"
    r"|(?:generad|cread|producid|realizad)[oa]s? (?:autom\u00e1ticamente|de forma autom\u00e1tica))" + _ERRORS + r"(?:\W{0,5}|[.!|]\s.{0,100})",
    re.IGNORECASE)
_FRACTION = re.compile(r"\s{0,20}[\d:]{3,10}[.,]\d")
_COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.DOTALL)
_ROOT = re.compile(r"<(?![?!])([^<>]{1,6000})>")
_MARKUP = re.compile(r"<(/?)(?:[A-Za-z][\w-]{0,40}:)?([A-Za-z]{1,20})\b([^<>]{0,6000})>")
_BEGIN = re.compile(r"(?<![\w:-])begin\s{0,5}=\s{0,5}[\"']([^\"']{1,40})[\"']")
_CLOCK_VALUE = re.compile(_TIME + r"(?::\d{1,3})?")
_OFFSET = re.compile(r"(\d{1,9}(?:\.\d{1,9})?)(h|ms|m|s)")
_OFFSET_UNIT = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
# What a page reads aloud beside each time ("1 minute, 5 seconds"), which a copy carries along.
_SPOKEN_TIME = re.compile(
    r"\s{0,20}(?:\d{1,4}\s{0,3}(?:hours?|minutes?|seconds?|horas?|minutos?|segundos?|\u5c0f\u65f6|\u5c0f\u6642"
    r"|\u5206\u949f|\u5206\u9418|\u5206|\u79d2\u949f|\u79d2\u9418|\u79d2)(?:, | y | and |\s{0,3})){1,3}", re.IGNORECASE)
_SPOKEN_PART = re.compile(r"(\d{1,4})\s{0,3}([hms\u5c0f\u5206\u79d2])", re.IGNORECASE)
_UNIT = {"h": 3600, "\u5c0f": 3600, "m": 60, "\u5206": 60, "s": 1, "\u79d2": 1}
_FEED = re.compile(r"<(item|entry)\b|<title\b[^<>]{0,300}>\s{0,50}(?:<!\[CDATA\[)?([^<\]]{1,500})"
                   r"|<podcast:transcript\b([^<>]{1,4000})>", re.IGNORECASE)
_ATTRIBUTE = re.compile(r"\b(url|type|language)\s{0,5}=\s{0,5}(?:\"([^\"]{1,3000})\"|'([^']{1,3000})')", re.IGNORECASE)


@dataclass
class Transcript:
    """parts are (second or None, text) in the order of the file; without any, the file says it is a transcript and its own
    text has to stay as it is. notes is what the file says beside the speech."""

    parts: list = field(default_factory=list)
    notes: str = ""

    def lines(self) -> list[str]:
        """The text, with the time of each part on a line of its own before it."""
        found = []
        for second, text in self.parts:
            if second is not None:
                found.append(quotes.time_mark(second))
            found.append(text)
        return found


# ---------------------------------------------------------------- what is a transcript

def _suffix(address: object) -> bool:
    return isinstance(address, str) and re.split(r"[?#]", address, maxsplit=1)[0].lower().endswith(SUFFIXES)


def expected(content_type: str | None, addresses) -> bool:
    """True when the type of an answer, or a plain type with the address, says that it is a caption file."""
    kind = content_type or ""
    return kind in TYPES or kind in PLAIN_TYPES and any(_suffix(address) for address in addresses)


def looks_like(text: str) -> bool:
    """True when a plain text opens as a caption file does: its signature, or the times of a cue in the form that only such
    a file writes, with thousandths or after a number. "10:00 --> 10:30" opens an agenda too."""
    head = [line for line in text[:HEAD_CHARS].lstrip("\ufeff").splitlines() if line.strip()][:2]
    if not head:
        return False
    if re.match(r"WEBVTT(?:\s|\Z)", head[0]):
        return True
    if _SBV.match(head[0]):
        return len(head) == 1 or _SBV.match(head[1]) is None
    line = head[-1] if _NUMBER.match(head[0]) else head[0]
    found = _CUE.match(line)
    return found is not None and _SETTINGS.fullmatch(line, found.end()) is not None and (
        _NUMBER.match(head[0]) is not None or _FRACTION.match(line) is not None)


def _cue(line: str):
    """The times of a cue in any of the forms of a caption file, or None."""
    return _CUE.match(line) or _SBV.match(line)


# ---------------------------------------------------------------- caption files

def _seconds(hours, minutes, seconds) -> int | None:
    value = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return value if value < (MAX_HOURS + 1) * 3600 else None


def _clean(line: str) -> str:
    """The words of a line of a cue. A time in brackets that the file itself wrote is taken out: only the program
    writes the marks that a citation's minute is read from."""
    line = html.unescape(_TAG.sub("", _STYLE.sub("", line)))
    return " ".join(quotes.without_marks(line).split())


def _voiced(said: str, speaker: str | None, named: str | None) -> str:
    """The words, after the name of who says them when it is not the one named last."""
    return said if speaker == named else (speaker or NOBODY) + ": " + said


def read(text: str) -> Transcript | None:
    """A WebVTT or SubRip file; None when it holds no cue with words."""
    cues, notes, cue, words = [], [], None, False
    speaker, named, aside = None, None, False
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for at, line in enumerate(lines):
        found = _cue(line)
        if found is not None:
            # A name holds inside its own cue only: the next one, when it names nobody, may be anybody's.
            cue, aside, speaker = (_seconds(*found.groups()), []), False, None
            cues.append(cue)
            beside = line[found.end():]
            if beside.strip() and _SETTINGS.fullmatch(beside) is None and _clean(beside):
                cue[1].append(_clean(beside))      # words on the line of the times are words
        elif not line:
            cue, aside = None, False
        elif cue is None:
            aside = aside or line.startswith(_ASIDE)
            if aside or _NUMBER.match(line) is None:
                notes.append(line)
        elif not (_NUMBER.match(line) and at + 1 < len(lines) and _cue(lines[at + 1])):
            words = words or _WORD_TIME.search(line) is not None
            # What each voice says stands after its name: a line may hold two, and a name may stand before its line.
            pieces, said = _VOICE.split(line), []
            for n in range(0, len(pieces), 2):
                if n:
                    speaker = _clean(pieces[n - 1] or "") or None
                spoken = _clean(pieces[n])
                if spoken:
                    said.append(_voiced(spoken, speaker, named))
                    named = speaker
            if said:
                cue[1].append(" ".join(said))
    cues = [cue for cue in cues if cue[1]]
    if not cues:
        return None
    return Transcript(_joined(_once(cues, words)), "\n".join(notes))


def _grown(before: str, after: str) -> str | None:
    """What a line adds to the one it repeats from its start ("we sold", then "we sold 300"), or None."""
    if len(after) <= len(before) or not after.startswith(before):
        return None
    rest = after[len(before):]
    return rest.strip() if rest[0].isspace() or quotes.unspaced(rest[0]) else None


def _repeat(before: list, after: list) -> tuple[int, str | None]:
    """How many lines of a cue repeat the end of the one before it; else what its first line adds to the last one."""
    for size in range(min(len(before), len(after), 8), 0, -1):
        if before[-size:] == after[:size]:
            return size, None
    return 0, _grown(before[-1], after[0])


def _once(cues: list, rolling: bool) -> list:
    """The cues without the repeats of captions that roll up the screen, where each cue shows the last line again. In
    a file that does not roll, a line said twice stays twice."""
    pairs = [_repeat(before[1], after[1]) for before, after in zip(cues, cues[1:])]
    if not rolling:
        same = [n for n, (size, rest) in enumerate(pairs) if size or rest is not None]
        long = any(len(cues[n][1][-1]) >= LONG_REPEAT for n in same)
        rolling = long and len(same) >= max(1, len(pairs) // 4)
    if not rolling:
        return cues
    found = [cues[0]]
    for (second, said), (size, rest) in zip(cues[1:], pairs):
        kept = [rest] + said[1:] if rest is not None else said[size:]
        if any(kept):
            found.append((second, kept))
    return found


def _timed(cues: list) -> list:
    """The cues, or the same without any time when one that has none stands after one that has, unless the next time
    comes within the same half minute: its words would be told at a minute that is not theirs."""
    before, waiting = None, False
    for second, _said in cues:
        if second is None:
            waiting = before is not None
        elif waiting and not 0 <= second - before < BLOCK_SECONDS:
            break
        else:
            before, waiting = second, False
    return [(None, said) for _second, said in cues] if waiting else cues


def _joined(cues: list, every: bool = False) -> list:
    """The cues as parts of about half a minute, each with the time at which it starts; with every, one part for each
    time, so that no time of the file is lost."""
    cues = _timed(cues)
    parts: list = []
    pieces: list = []
    start, size = None, 0
    for second, said in cues:
        late = second is not None and (start is None or not start <= second < start + BLOCK_SECONDS)
        if pieces and (late or size >= BLOCK_CHARS or every and second is not None):
            parts.append((start, "".join(pieces)))
            pieces, size = [], 0
        if not pieces:
            start = second
        for line in said:
            if pieces and not (quotes.unspaced(pieces[-1][-1:]) and quotes.unspaced(line[:1])):
                pieces.append(" ")
            pieces.append(line)
            size += len(line) + 1
    if pieces:
        parts.append((start, "".join(pieces)))
    return parts


# ---------------------------------------------------------------- other forms

def _fits(texts: list, seconds: float) -> bool:
    """True when a person could say these words in this time."""
    letters = sum(3 if quotes.unspaced(char) else 1 for text in texts for char in text)
    return seconds > 0 and SLOWEST <= letters / seconds <= FASTEST


# The names of the fields in the JSON forms that are read; those that only a speech recogniser writes; and those that may
# stand in a segment without another content being lost with them.
_WORDS_KEYS, _START_KEYS, _END_KEYS = ("body", "text"), ("startTime", "start"), ("endTime", "end")
_RECOGNISER_KEYS = frozenset(("avg_logprob", "no_speech_prob", "compression_ratio"))
_SEGMENT_KEYS = frozenset((*_WORDS_KEYS, *_START_KEYS, *_END_KEYS, "duration", "id", "speaker", "words"))
_MEASURE_KEYS = _RECOGNISER_KEYS | {"seek", "tokens", "temperature", "confidence"}


def _of(segment: dict, keys: tuple) -> object:
    return next((segment[key] for key in keys if key in segment), None)


def _moment(value: object) -> int | None:
    """The second that a field gives, as a number or as a clock time; None when it is neither."""
    if isinstance(value, str):
        found = _CLOCK_VALUE.fullmatch(value.strip()[:40])
        return _seconds(*found.groups()) if found is not None else None
    plain = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < (MAX_HOURS + 1) * 3600
    return int(value) if plain else None


def _instant(value: object) -> float | None:
    """The time of a segment: a number, or a text with hours, minutes and seconds. "09:30" may be the hour of an event."""
    if isinstance(value, str):
        return _moment(value) if value.count(":") >= 2 else None
    return float(value) if _moment(value) is not None else None


def from_json(value: object) -> Transcript | None:
    """JSON made of timed segments: the transcript of a podcast ({"segments": [{"speaker", "startTime", "body"}]}), or what
    speech recognition writes ({"segments": [{"start", "end", "text"}]}, or that list alone). None for any other JSON, also
    for one that could be a transcript or data. When its form says what it is and its times or fields are not those of one,
    a transcript without parts: the mark alone."""
    segments = value.get("segments") if isinstance(value, dict) else value
    if not isinstance(segments, list):
        return None
    spoken = [one for one in segments if isinstance(one, dict) and isinstance(_of(one, _WORDS_KEYS), str)]
    machine = any(not _RECOGNISER_KEYS.isdisjoint(one) for one in spoken)
    says = machine or any(isinstance(one.get("body"), str) and ("startTime" in one or isinstance(one.get("speaker"), str))
                          for one in spoken)
    keys = _SEGMENT_KEYS | _MEASURE_KEYS if says else _SEGMENT_KEYS
    whole = all(isinstance(one, dict) and keys.issuperset(one) for one in segments)
    if not spoken or not says and not whole:
        return None
    cues, named, slow, bad, starts, lasting, texts = [], None, 0, False, [], 0.0, []
    for one in spoken:
        said = _clean(_of(one, _WORDS_KEYS))
        given = _of(one, _START_KEYS)
        start, end = _instant(given), _instant(_of(one, _END_KEYS))
        lasts = _instant(one.get("duration")) if end is None else end - start if start is not None else None
        bad = bad or given is not None and start is None
        if start is not None:
            starts.append(start)
        speaker = _clean(one["speaker"][:100]) or None if isinstance(one.get("speaker"), str) else None
        if not said:
            continue
        if lasts is None:
            bad = bad or not says and start is not None
        else:
            lasting += lasts
            slow += lasts > max(BLOCK_SECONDS, len(said))
        texts.append(said)
        cues.append((None if start is None else int(start), [_voiced(said, speaker, named)]))
        named = speaker
    if not cues:
        return None
    # Nobody speaks less than a letter a second: such times are thousandths, or something else.
    bad = bad or slow * 2 > len(cues) or starts != sorted(starts) or bool(starts) and starts[0] >= LATE_START
    untimed = len(spoken) - len(starts)
    if not says and (bad or untimed * 10 > len(spoken) or starts[0] >= NEAR_START or not _fits(texts, lasting)):
        return None
    return Transcript(_joined(cues) if whole and not bad and (says or not untimed) else [])


def _tt_root(text: str) -> str | None:
    """The first element of a TTML document, or None for any other text."""
    found = _ROOT.search(_COMMENT.sub(" ", text))
    root = found.group(1) if found is not None else ""
    return root if re.match(r"(?:[A-Za-z][\w-]{0,40}:)?tt\s", root) and re.search(r"ns/ttml|/ttaf1", root) else None


def looks_like_ttml(head: str) -> bool:
    return _tt_root(head) is not None


def _tt_second(value: str) -> int | None:
    offset = _OFFSET.fullmatch(value.strip())
    if offset is None:
        return _moment(value)
    return _moment(float(offset.group(1)) * _OFFSET_UNIT[offset.group(2)])


def from_ttml(text: str) -> Transcript | None:
    """A TTML caption file: one cue for each paragraph. Nobody is named, since who speaks stands apart, and times that count
    from another element are none."""
    root = _tt_root(text)
    if root is None:
        return None
    notes = [found.group(1) for found in _COMMENT.finditer(text)]
    text = _COMMENT.sub(" ", text)
    cues, cue, at, nested = [], None, 0, False
    for tag in _MARKUP.finditer(text):
        said, at = text[at:tag.start()], tag.end()
        if cue is not None:
            cue[1].append(said)
        elif said.strip():
            notes.append(said)
        name, attributes = tag.group(2).lower(), tag.group(3)
        begin = _BEGIN.search(attributes) if not tag.group(1) else None
        second = _tt_second(begin.group(1)) if begin is not None else None
        if name == "p":
            cue = None
            if not tag.group(1) and not attributes.endswith("/"):
                cue = [second, []]
                cues.append(cue)
        elif name == "br" and cue is not None:
            cue[1].append(" ")
        elif name in ("body", "div") and begin is not None and second != 0:
            nested = True
    cues = [(None if nested else second, [_clean("".join(said))]) for second, said in cues]
    cues = [cue for cue in cues if cue[1][0]]
    if not cues:
        return None
    notes = [" ".join(html.unescape(note).split()) for note in notes]
    return Transcript(_joined(_once(cues, False)), "\n".join(notes))


def _unspoken(line: str, second: int | None) -> str:
    """The line without the time read aloud at its start, when it is the time of the mark above it; "2 minutes of silence"
    under another time is speech."""
    found = _SPOKEN_TIME.match(line)
    if found is None or second != sum(int(n) * _UNIT[unit.lower()] for n, unit in _SPOKEN_PART.findall(found.group())):
        return line
    return line[found.end():]


def _whole(line: str) -> str:
    """A line that stays as it is, with a time in brackets in another form, since only the program writes those marks."""
    return _clean(re.sub(r"\[(\d{2,3}:[0-5]\d:[0-5]\d)\]", r"(\1)", line))


def _marks(lines: list) -> dict:
    """The lines that open with a time of the recording: {number of the line: (second, its words)}. An hour that somebody
    said ("10:30 was the hour of the vote") is none: a time without brackets before words counts only when most times of
    the text stand so, and no time that goes back counts at all."""
    sure, inline = {}, {}
    for number, line in enumerate(lines):
        found = _COPIED.match(line)
        second = _seconds(*found.groups()[1:4]) if found is not None else None
        if second is None:
            continue
        words = found.group(6) or ""
        if not words or found.group(1) or found.group(5):
            sure[number] = (second, words)
        elif _OF_CLOCK.match(words) is None:
            inline[number] = (second, words)
    every = {number: (sure.get(number) or inline.get(number)) for number in sorted([*sure, *inline])}
    seconds = [second for second, _words in every.values()]
    # Where lines are wrapped, one of them may open with an hour that was said: a long leap shows it.
    first = next(iter(every), len(lines))
    wrapped = any(line.strip() and number > first and number not in every for number, line in enumerate(lines))
    leaps = wrapped and any(after - before > LONG_LEAP for before, after in zip(seconds, seconds[1:]))
    for chosen in ([every] if len(inline) > max(1, len(sure)) and not leaps else []) + [sure]:
        seconds = [second for second, _words in chosen.values()]
        if seconds == sorted(seconds):
            return chosen
    return {}


def _from_lines(lines: list, marks: dict, every: bool = False) -> Transcript | None:
    cues: list = []
    for number, line in enumerate(lines):
        if number in marks:
            second, line = marks[number]
            cues.append((second, []))
        elif cues and cues[-1][0] is not None and not cues[-1][1]:
            line = _unspoken(line, cues[-1][0])
        said = _whole(line)
        if said and cues and cues[-1][0] is not None:
            cues[-1][1].append(said)
        elif said:
            cues.append((None, [said]))
    cues = [cue for cue in cues if cue[1]]
    if not cues:
        return None
    return Transcript(_joined(cues, every))


def from_plain(text: str) -> Transcript | None:
    """A plain text of the web that is a transcript: it says so, or writes the range of each passage as a recogniser does, or
    its times start near zero, never go back, fit the words between them, and open a third of its lines or passages of talk. In doubt None, and
    the text stays an ordinary one: minutes, logs, timetables and results have times too. One that says it is a transcript
    and has times of another kind gives a transcript without parts: the mark alone."""
    lines = text.lstrip("\ufeff").splitlines()
    shown = [line.strip() for line in lines if line.strip()]
    # The usual footer of a program ("Transcribed by https://otter.ai") is enough, whatever the form of the times.
    machine = any(len(line) <= 200 and _MAKER.fullmatch(line) for line in shown[:3] + shown[-3:])
    timed = {}
    for number, line in enumerate(lines):
        found = _COPIED.match(line)
        second = _seconds(*found.groups()[1:4]) if found is not None else None
        if second is not None:
            timed[number] = (second, found)
    if len(timed) < 2:
        return Transcript() if machine else None
    first, last = min(timed), max(timed)
    around = [line.strip() for line in lines[:first] if line.strip()][:5] + [line.strip() for line in lines[last + 1:]
                                                                              if line.strip()][-2:]
    says = machine or any(len(line) <= 200 and _DECLARES.search(line) for line in around) or sum(
        1 for _second, found in timed.values() if found.group(1) and found.group(5)) * 2 > len(timed)
    seconds = [second for second, _found in timed.values()]
    marks = _marks(lines)
    # A time without brackets and with a fraction is a result ("0:21.30 Dressel"), and the program would lose the fraction.
    clear = seconds[0] < LATE_START and seconds == sorted(seconds) and len(marks) == len(timed) and not any(
        not found.group(1) and _FRACTION.match(lines[number]) for number, (_second, found) in timed.items())
    if not says:
        said = [(timed[n][1].group(6) or "") if n in timed else lines[n].strip() for n in range(first, last)]
        if (not clear or len(timed) < 3 or seconds[0] >= NEAR_START
                or len(timed) * 3 < len(shown) and not _passages(lines, timed)
                or not _fits(said, seconds[-1] - seconds[0])):
            return None
    found = _from_lines(lines, marks if clear else {}, True)
    if found is not None and not clear:
        found.parts = []
    return found


def _passages(lines: list, timed: dict) -> bool:
    """True when each time stands alone on its line and at least three of four passages, however many lines they have, are as
    long as what a person says until the next time. A summary under the times of a video's chapters is shorter."""
    if any(found.group(6) for _second, found in timed.values()):
        return False
    numbers = list(timed)
    good = 0
    for here, after in zip(numbers, numbers[1:]):
        seconds = timed[after][0] - timed[here][0]
        said = [line.strip() for line in lines[here + 1:after]]
        good += _fits(said, seconds) and sum(map(len, said)) >= TALK * seconds
    return good * 4 >= (len(numbers) - 1) * 3


def without_marks_alone(text: str) -> str:
    """An ordinary text with its times in brackets, alone on a line, in another form: only the program writes those marks."""
    return re.sub(r"(?m)^([^\S\n]{0,20})\[(\d{2,3}:[0-5]\d:[0-5]\d)\]([^\S\n]{0,20})$", r"\1(\2)\3", text)


def feed_lines(text: str) -> list[str]:
    """One line for each transcript that a feed links with <podcast:transcript>, after the title of its episode."""
    found, title = [], ""
    for match in _FEED.finditer(text):
        if match.group(1):
            title = ""
        elif match.group(2):
            title = title or " ".join(html.unescape(match.group(2)).split())
        else:
            values = {name.lower(): html.unescape(one or other)
                      for name, one, other in _ATTRIBUTE.findall(match.group(3))}
            if values.get("url"):
                about = "; ".join(values[name] for name in ("type", "language") if values.get(name))
                found.append("Transcript of the episode \"%s\": %s%s" % (
                    title or "untitled", values["url"], " (%s)" % about if about else ""))
    return found
