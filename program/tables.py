"""Tables: reads a CSV, TSV, XLSX or a ZIP that holds them, and does a few fixed operations on it.

Only the standard library, no network, and nothing that a file or an agent says is ever run: an operation is a choice of
columns, equalities, ranges and names of sums. Rows are read one at a time. A file is untrusted: a ZIP or XLSX is opened
only within limits of size, ratio and parts, and XML with a document type (the door to entities) is refused.
"""

from __future__ import annotations

import codecs
import csv
import heapq
import itertools
import os
import posixpath
import re
import struct
import zipfile
import zlib
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from xml.parsers import expat

MAX_DATA = 1_000_000_000            # bytes of one part, once unpacked
MAX_RATIO, FREE_BYTES = 200, 10_000_000      # unpacked bytes for each packed one, counted after the first ten million
MAX_PARTS, MAX_DIRECTORY = 5_000, 5_000_000
MAX_STRINGS, MAX_STRING_CHARS = 3_000_000, 200_000_000       # the shared texts of an XLSX, which must be in memory
MAX_CELL, MAX_COLUMNS = 1_000_000, 2_000
MAX_GROUPS = 100_000
SAMPLE, HEAD = 5_000, 30            # rows looked at to learn the decimal mark, and to find the names of the columns
FIRST, ROWS, MOST_ROWS = 5, 40, 200
CHUNK = 65_536
YEAR = re.compile(r"(?:19|20)[0-9]{2}")      # it can be the name of a column
TABLES = (".csv", ".tsv", ".tab", ".txt", ".xlsx", ".xlsm")
OPERATIONS = ("sum", "mean", "min", "max", "share")       # share: percent of the sum of all the rows after the filters
FACTOR = re.compile(r"([0-9]{1,20}(?:\.[0-9]{1,20})?)(?:/([0-9]{1,20}(?:\.[0-9]{1,20})?))?")
MARKS = {"comma": ",", "point": "."}


class Unusable(Exception):
    """Why this file or operation gives nothing, in words for the agent."""


class Num(str):
    """A cell that an XLSX holds as a number: its decimal mark is always a point."""


# ---------------------------------------------------------------- packed files


def _open_zip(path: str) -> zipfile.ZipFile:
    """The ZIP, once its directory is known to be small: zipfile reads the whole of it into memory."""
    try:
        with open(path, "rb") as handle:
            end = zipfile._EndRecData(handle)            # what zipfile itself will believe, a ZIP64 record included
    except (zipfile.BadZipFile, OSError, struct.error):
        end = None
    if not end:
        raise Unusable("broken file: the ZIP has no end, it may be cut")
    if end[zipfile._ECD_ENTRIES_TOTAL] > MAX_PARTS or end[zipfile._ECD_SIZE] > MAX_DIRECTORY:
        raise Unusable("refused: the ZIP holds too many parts")
    try:
        packed = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError, struct.error):
        raise Unusable("broken file: the ZIP cannot be read") from None
    if len(packed.infolist()) > MAX_PARTS:
        raise Unusable("refused: the ZIP holds too many parts")
    return packed


def _unpacked(packed: zipfile.ZipFile, name: str, tick):
    """The bytes of a part, in pieces, counted as they come: what the ZIP says of its sizes is not believed."""
    try:
        info = packed.getinfo(name)
    except KeyError:
        raise Unusable("broken file: a part of it is missing") from None
    if info.flag_bits & 1:
        raise Unusable("this ZIP asks for a password: leave it")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise Unusable("this ZIP uses a compression that is not read here")
    most = min(MAX_DATA, max(FREE_BYTES, info.compress_size * MAX_RATIO))
    if info.file_size > most:
        raise Unusable("refused: a part of the file unpacks to too much")
    total = 0
    try:
        with packed.open(info) as handle:
            while piece := handle.read(CHUNK):
                total += len(piece)
                if total > most:
                    raise Unusable("refused: a part of the file unpacks to too much")
                tick()
                yield piece
    except (zipfile.BadZipFile, EOFError, OSError, ValueError, NotImplementedError, zlib.error):
        raise Unusable("broken file: a part of it cannot be unpacked") from None


def _parse(pieces, start=None, end=None, text=None):
    """Feeds XML to the handlers; yields after each piece, so that what they gathered can be taken."""
    parser = expat.ParserCreate()

    def refuse(*_given):
        raise Unusable("refused: its XML declares a document type or entities, which no spreadsheet needs")

    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = parser.ExternalEntityRefHandler = refuse
    if start:
        parser.StartElementHandler = lambda name, attrs: start(name.rpartition(":")[2], attrs)
    if end:
        parser.EndElementHandler = lambda name: end(name.rpartition(":")[2])
    if text:
        parser.CharacterDataHandler = text
    try:
        for piece in pieces:
            parser.Parse(piece, False)
            yield
        parser.Parse(b"", True)
        yield
    except expat.ExpatError:
        raise Unusable("broken file: its XML cannot be read") from None


class Book:
    """An XLSX: its sheets by name, and the rows of one."""

    def __init__(self, path: str, tick) -> None:
        self.tick, self.packed = tick, _open_zip(path)
        self.names = set(self.packed.namelist())
        self.sheets, self.first, self.shared = {}, datetime(1899, 12, 30), None
        self.hidden, self.merged, self.unseen, self.unsaved = set(), [], 0, 0     # the last three, of the last reading
        targets, found = {}, []

        def relation(name, attrs):
            if name == "Relationship":
                targets[attrs.get("Id")] = posixpath.normpath(posixpath.join("/xl", attrs.get("Target") or "")).lstrip("/")

        def sheet(name, attrs):
            if name == "sheet":
                found.append((attrs.get("name") or "", next((v for k, v in attrs.items() if k.endswith(":id")), None)))
                if attrs.get("state") in ("hidden", "veryHidden"):
                    self.hidden.add(attrs.get("name") or "")
            elif name == "workbookPr" and attrs.get("date1904") in ("1", "true"):
                self.first = datetime(1904, 1, 1)

        self._all("xl/_rels/workbook.xml.rels", relation)
        self._all("xl/workbook.xml", sheet)
        for name, relation_id in found:
            if targets.get(relation_id) in self.names and "/chartsheets/" not in targets[relation_id]:
                self.sheets.setdefault(name, targets[relation_id])
        if not self.sheets:
            raise Unusable("broken file: the XLSX has no sheet that can be read")

    def _all(self, part: str, start, end=None, text=None) -> None:
        for _ in _parse(_unpacked(self.packed, part, self.tick), start, end, text):
            pass

    def _strings(self) -> list[str]:
        out, words, size, skip = [], [], 0, 0

        def start(name, _attrs):
            nonlocal skip
            if name == "si":
                words.clear()
            elif name == "rPh":                              # how a Japanese word is said, not a part of the text
                skip += 1

        def end(name):
            nonlocal skip
            if name == "si":
                out.append("".join(words))
                if len(out) > MAX_STRINGS:
                    raise Unusable("refused: the XLSX holds too much text")
            elif name == "rPh":
                skip -= 1

        def text(data):
            nonlocal size
            size += len(data)
            if size > MAX_STRING_CHARS:
                raise Unusable("refused: the XLSX holds too much text")
            if not skip:
                words.append(data)

        if "xl/sharedStrings.xml" in self.names:
            self._all("xl/sharedStrings.xml", start, end, text)
        return out

    def _styles(self) -> tuple[set[int], set[int]]:
        """The styles that show a number as a date, and those that show it as a percentage."""
        custom, dates, percents, inside, count = {}, set(), set(), False, 0

        def start(name, attrs):
            nonlocal inside, count
            if name == "numFmt":
                custom[attrs.get("numFmtId")] = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", attrs.get("formatCode") or "")
            elif name == "cellXfs":
                inside = True
            elif name == "xf" and inside:
                form = attrs.get("numFmtId") or "0"
                if re.search(r"[dy]", custom[form], re.I) if form in custom else form in (
                        "14", "15", "16", "17", "22"):
                    dates.add(count)
                if "%" in custom[form] if form in custom else form in ("9", "10"):
                    percents.add(count)
                count += 1

        def end(name):
            nonlocal inside
            inside = inside and name != "cellXfs"

        if "xl/styles.xml" in self.names:
            self._all("xl/styles.xml", start, end)
        return dates, percents

    def rows(self, sheet: str):
        self.shared = self.shared or (self._strings(), *self._styles())
        (strings, dates, percents), ready = self.shared, []
        cells, words = {}, []
        column, form, style, taking, held, formula = 0, "", "", False, 0, False
        self.merged, self.unseen, self.unsaved, self.percent = [], 0, 0, 0

        def start(name, attrs):
            nonlocal column, form, style, taking, held, formula
            if name == "row":
                cells.clear()
                column = 0
                self.unseen += attrs.get("hidden") in ("1", "true")
            elif name == "c":
                place = re.match(r"[A-Z]{1,3}", attrs.get("r") or "")
                if place:
                    column = 0
                    for letter in place.group(0):
                        column = column * 26 + ord(letter) - 64
                else:
                    column += 1
                form, style, held = attrs.get("t") or "n", attrs.get("s") or "", 0
                formula = False
                words.clear()
            elif name == "f":
                formula = True
            elif name == "mergeCell":
                ends = re.findall(r"[0-9]+", attrs.get("ref") or "")
                if len(ends) == 2 and ends[0] != ends[1]:
                    self.merged.append(attrs["ref"])
            elif name in ("v", "t"):
                taking = True

        def text(data):
            nonlocal held
            if taking and held < MAX_CELL:
                words.append(data[:MAX_CELL - held])
                held += len(data)

        def end(name):
            nonlocal taking
            if name in ("v", "t"):
                taking = False
            elif name == "c" and words:
                if column > MAX_COLUMNS:
                    raise Unusable("refused: more than %d columns" % MAX_COLUMNS)
                cells[column] = value("".join(words))
                words.clear()
            elif name == "c":
                self.unsaved += formula
            elif name == "row" and cells:
                ready.append([cells.get(n, "") for n in range(1, max(cells) + 1)])

        def value(said):
            if form == "s":
                return strings[int(said)] if said.strip().isdecimal() and int(said) < len(strings) else ""
            if form == "b":
                return "TRUE" if said.strip() == "1" else "FALSE"
            if form != "n":
                return said
            if style.isdecimal() and int(style) in dates:
                try:
                    day = self.first + timedelta(seconds=round(float(said) * 86_400))
                    return day.isoformat(" ") if day.time() != day.min.time() else day.date().isoformat()
                except (ValueError, OverflowError):
                    pass
            self.percent += style.isdecimal() and int(style) in percents
            return Num(said.strip())

        for _ in _parse(_unpacked(self.packed, self.sheets[sheet], self.tick), start, end, text):
            yield from ready
            ready.clear()


# ---------------------------------------------------------------- text files


def _encoding(path: str, tick) -> str:
    """By its byte-order mark; else UTF-8 if the whole file is, else Windows-1252."""
    with open(path, "rb") as handle:
        first = handle.read(CHUNK)
        for mark, name in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
            if first.startswith(mark):
                return name
        if b"\0" in first:
            raise Unusable("not a table: the file is not text, XLSX or ZIP")
        decoder = codecs.getincrementaldecoder("utf-8")()
        try:
            while first:
                decoder.decode(first)
                tick()
                first = handle.read(CHUNK)
            decoder.decode(b"", True)
        except UnicodeDecodeError:
            return "cp1252"
    return "utf-8"


class _Lines:
    """The lines of a file, and how many of them the last row took."""

    def __init__(self, handle) -> None:
        self.handle, self.taken = handle, 0

    def __iter__(self):
        for line in self.handle:
            self.taken += 1
            yield line


def _csv_rows(handle, delimiter: str):
    csv.field_size_limit(MAX_CELL)
    try:
        yield from csv.reader(handle, delimiter=delimiter)
    except csv.Error:
        raise Unusable("broken file: a cell of the text has no end") from None


def _delimiter(path: str, encoding: str) -> str:
    """The mark that parts most of the first lines in the same number of cells; between two that do, the one that parts so
    from an earlier line: decimal commas part the figures and not the names above them. Then a comma gives way to the others,
    since names and figures hold commas of their own: it is no mark at all when another parts nearly every line and each
    comma is a decimal one or stands in a phrase."""
    best = (0.0, 0, False, 0, ",")
    for mark in (";", "\t", "|", ","):
        with open(path, encoding=encoding, errors="replace", newline="") as handle:
            if mark == "," and best[0] >= 0.9 and not re.search(
                    r",(?![\d\s])|(?<!\d),(?=\d)", "".join(itertools.islice(handle, 200))):
                continue
            handle.seek(0)
            widths, since = Counter(), {}
            try:
                for number, row in enumerate(_csv_rows(handle, mark)):
                    widths[len(row)] += bool(row)
                    since.setdefault(len(row), number)
                    if number >= 200:
                        break
            except Unusable:
                continue
        several = [(count, width) for width, count in widths.items() if width > 1]
        if several:
            count, width = max(several)
            best = max(best, (round(count / sum(widths.values()), 1), -since[width], mark != ",", width, mark))
    return best[-1]


# ---------------------------------------------------------------- one table


NAMES = {",": "comma", ";": "semicolon", "\t": "tab", "|": "bar"}


def kind(path: str) -> str:
    """xlsx, zip or text; Unusable for what is certainly no table."""
    with open(path, "rb") as handle:
        first = handle.read(1024)
    if first.startswith(b"PK"):
        with _open_zip(path) as packed:
            return "xlsx" if "xl/workbook.xml" in packed.namelist() else "zip"
    if first.startswith(b"\xd0\xcf\x11\xe0"):
        raise Unusable("an old .xls or a locked workbook, which is not read here: look for a CSV or XLSX of the same table")
    if first.startswith(b"%PDF"):
        raise Unusable("not a table: it is a PDF. Use: read")
    if re.match(rb"(?:\xef\xbb\xbf)?\s*(?:<[!?a-z]|[{\[])", first, re.I):
        raise Unusable("not a table: it is a web page, XML or JSON. Use: read, or links to find the file")
    if not first.strip():
        raise Unusable("not a table: the file is empty")
    return "text"


class Table:
    """One table of a file: the names of its columns, its rows, and what was assumed to read it."""

    def __init__(self, path: str, tick, part: str | None = None, sheet: str | None = None, header: int | None = None,
                 room: int | None = None) -> None:
        self.path, self.tick, self.assumed, self.parts, self.sheets = path, tick, [], [], []
        self.wide = self.short = self.broken = 0             # rows of the last reading: with cells too many, too few, or on
        self.longest, self.doubts, self.room = 0, [], room   # several lines; room: the bytes that a part may still take
        form = kind(path)
        if form == "zip":
            self._part(part)
            form = kind(self.path)
            if form == "zip":
                raise Unusable("a ZIP inside a ZIP is not opened")
        elif part:
            raise Unusable("this file has no parts: leave --part out")
        if form == "xlsx":
            self.book = Book(self.path, tick)
            self.sheets = list(self.book.sheets)
            seen = [name for name in self.sheets if name not in self.book.hidden]
            self.sheet = self._choose(sheet, self.sheets if sheet is not None else seen or self.sheets, "sheet")
            if self.book.hidden:
                self.doubts.append("sheets hidden in the workbook: %s. The one read is %s" % (
                    "; ".join(clean(name) for name in self.sheets if name in self.book.hidden)[:400], clean(self.sheet)))
        else:
            if sheet:
                raise Unusable("this file has no sheets: leave --sheet out")
            self.book = None
            self.encoding = _encoding(self.path, tick)
            self.delimiter = _delimiter(self.path, self.encoding)
            self.assumed.append("text in %s, cells parted by %s" % (self.encoding, NAMES[self.delimiter]))
        self._head(header)

    def _choose(self, asked: str | None, there: list[str], what: str) -> str:
        if asked is None:
            if len(there) > 1:
                self.assumed.append("the first %s of %d" % (what, len(there)))
            return there[0]
        found = [name for name in there if name == asked] or [name for name in there if _plain(name) == _plain(asked)]
        if not found:
            raise Unusable("no %s with that name. There are: %s" % (what, "; ".join(map(clean, there[:40]))))
        return found[0]

    def _part(self, asked: str | None) -> None:
        """Unpacks the part beside the file, once."""
        with _open_zip(self.path) as packed:
            self.parts = [i.filename for i in packed.infolist() if i.filename.lower().endswith(TABLES) and
                          not i.filename.startswith("__MACOSX")]
            if not self.parts:
                raise Unusable("the ZIP holds no CSV, TSV or XLSX")
            name = self._choose(asked, self.parts, "part")
            place = "%s.%d" % (self.path, packed.namelist().index(name))
            if not os.path.exists(place):
                new = "%s.%d.new" % (place, os.getpid())
                try:
                    with open(new, "wb") as out:
                        for piece in _unpacked(packed, name, self.tick):
                            if self.room is not None:
                                self.room -= len(piece)
                                if self.room < 0:
                                    raise Unusable("no room: the files of this run take all the space they may")
                            out.write(piece)
                    os.replace(new, place)
                finally:
                    if os.path.exists(new):
                        os.remove(new)
        self.path = place

    def _raw(self):
        """The rows that hold something."""
        if self.book:
            source = self.book.rows(self.sheet)
        else:
            source = self._text()
        for number, row in enumerate(source):
            if number % 512 == 0:
                self.tick()
            if any(row):
                if len(row) > MAX_COLUMNS:
                    raise Unusable("refused: more than %d columns" % MAX_COLUMNS)
                yield row

    def _text(self):
        with open(self.path, encoding=self.encoding, errors="replace", newline="") as handle:
            lines = _Lines(handle)
            for row in _csv_rows(lines, self.delimiter):
                if lines.taken > 1 and any("\n" in cell and self.delimiter in cell for cell in row):
                    self.broken += 1
                    self.longest = max(self.longest, lines.taken)
                lines.taken = 0
                yield row

    def _head(self, asked: int | None) -> None:
        """The row with the names: the first that fills most of the table's width with words, or the one asked for."""
        top = []
        for row in self._raw():
            top.append(row)
            if len(top) >= max(HEAD, asked or 0):
                break
        if not top or asked and len(top) < asked:
            raise Unusable("not a table: it has no rows" if not top else "it has only %d rows" % len(top))
        if not self.book and self.delimiter == "," and len(top[0]) == 1 and any(len(row) == 2 for row in top) and all(
                len(row) < 3 and re.fullmatch(r"\s*[-+]?\d+\s*", row[0]) and all(re.fullmatch(r"\d+\s*", cell) for cell in row[1:])
                for row in top[1:]):
            self.doubts.append("this may be one column of figures with commas inside, and not two columns: then any sum here is false")
        if asked is None:
            width = max(sum(1 for cell in row if cell.strip()) for row in top)
            asked = next((n for n, row in enumerate(top, 1) if sum(
                1 for cell in row if cell.strip() and (number(cell, ".") is None or YEAR.fullmatch(cell.strip()))) >= 0.6 * width), 1)
        self.header, self.names, self.bare, seen = asked, [], [], Counter()
        width = max(len(row) for row in top[asked - 1:])
        for place, cell in enumerate(top[asked - 1] + [""] * (width - len(top[asked - 1])), 1):
            name = clean(cell, 200) or "column %d" % place
            seen[name] += 1
            self.bare.append(_plain(name))
            self.names.append(name if seen[name] == 1 else "%s (%d)" % (name, seen[name]))
        self.assumed.append("the names of the columns are in row %d of those that are not empty" % asked)

    def rows(self):
        width, self.wide, self.short, self.broken, self.longest = len(self.names), 0, 0, 0, 0
        for place, row in enumerate(self._raw(), 1):
            if place > self.header:
                if len(row) < width:
                    self.short += 1
                    row += [""] * (width - len(row))
                elif len(row) > width:
                    self.wide += any(row[width:])
                yield row

    def column(self, asked: str) -> int:
        """A column by its name, or by its place as #3."""
        place = re.fullmatch(r"#(\d{1,4})", asked.strip())
        if place and 1 <= int(place.group(1)) <= len(self.names):
            return int(place.group(1)) - 1
        for same in (lambda name: name == asked, lambda name: _plain(name) == _plain(asked)):
            found = [n for n, name in enumerate(self.names) if same(name)]
            if found:
                twins = [n for n, name in enumerate(self.bare) if name == self.bare[found[0]]]
                if len(twins) > 1:
                    said = "%d columns are called %s: the one used is #%d, and the others are %s" % (
                        len(twins), self.names[twins[0]], found[0] + 1, ", ".join("#%d" % (n + 1) for n in twins if n != found[0])[:200])
                    self.doubts += [said] if said not in self.doubts else []
                return found[0]
        raise Unusable("no column called %s. The columns: %s" % (clean(asked), "; ".join(self.names[:100])))


def clean(value: object, most: int = 80) -> str:
    """A cell on one line, without what could be taken for the form of this program's own output."""
    text = "".join(sign if sign.isprintable() else " " for sign in str(value)[:most * 4])
    text = " ".join(text.replace("|", "¦").split())
    return text if len(text) <= most else text[:most - 1] + "…"


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


# ---------------------------------------------------------------- numbers


WHOLE = re.compile(r"[+-]?[0-9]{1,40}")
FORM = re.compile(r"[+-]?(?:[0-9]{1,40}(?:\.[0-9]{0,40})?|\.[0-9]{1,40})(?:[eE][+-]?[0-9]{1,3})?")
GROUPED = {",": re.compile(r"[+-]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]*)?"),
           ".": re.compile(r"[+-]?[1-9][0-9]{0,2}(?:\.[0-9]{3})+(?:,[0-9]*)?")}
SPACED = re.compile(r"(?<=[0-9])[ \u00a0\u202f\u2009](?=[0-9]{3}(?:\D|$))")


def number(text: str, mark: str) -> Decimal | None:
    """The number of a cell, or None. mark: the decimal one."""
    if type(text) is Num:
        mark = "."
    text = text.strip()
    if WHOLE.fullmatch(text):
        return Decimal(text)
    if not text or len(text) > 60:
        return None
    text = SPACED.sub("", text.replace("\u2212", "-"))
    other = "," if mark == "." else "."
    if other in text:
        if not GROUPED[other].fullmatch(text):
            return None
        text = text.replace(other, "")
    text = text.replace(mark, ".")
    return Decimal(text) if FORM.fullmatch(text) else None


def evidence(values) -> tuple[Counter, bool]:
    """What a column's cells tell of their decimal mark, and whether one of them could be read in both ways."""
    votes, unsure = Counter(), False
    for text in values:
        if type(text) is Num:
            continue
        text = SPACED.sub("", text.strip())
        if not re.fullmatch(r"[+-]?[0-9.,]{1,40}", text) or not re.search("[0-9]", text):      # ".." is a missing value
            continue
        marks = [sign for sign in text if sign in ".,"]
        if not marks:
            continue
        before, _, after = text.lstrip("+-").rpartition(marks[-1])
        if len(set(marks)) == 2:
            votes[marks[-1]] += 1
        elif len(marks) > 1:
            votes["," if marks[0] == "." else "."] += 1
        elif len(after) != 3 or len(before) > 3 or before in ("", "0"):
            votes[marks[0]] += 1
        else:
            unsure = True
    return votes, unsure


def written(value: Decimal) -> str:
    """Without exponent or useless zeros, with six decimals at most."""
    if value != value.to_integral_value():
        value = value.quantize(Decimal("0.000001")) if abs(value) < Decimal(10) ** 27 else value.to_integral_value()
    text = format(value, "f")
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return "0" if text == "-0" else text


def _order(cell: object, mark: str, desc: object = False) -> tuple:
    """Numbers first, by value; then words; the empty ones last. desc: the same when the order is turned around."""
    sign = -1 if desc else 1
    if cell is None or not isinstance(cell, Decimal) and not cell.strip():
        return (2 * sign, 0, "")
    value = cell if isinstance(cell, Decimal) else number(cell, mark)
    return (0, value, "") if value is not None else (sign, 0, cell.casefold())


# ---------------------------------------------------------------- operations


DAY_FIRST = re.compile(r"[0-9]{1,2}([/.-])(?:[0-9]{1,2}|[^\W\d_]{3,10})\1[0-9]{2,4}(?:[T ].{0,20})?")
# "17 December 2026", "17 de diciembre de 2026" and "December 17, 2026", also after the day of the week.
MONTH_IN_WORDS = re.compile(r"(?:[^\W\d_]{3,10}\.?,? )?(?:[0-9]{1,2}(?:st|nd|rd|th|\.|\u00ba)? (?:de )?[^\W\d_]{3,10}\.?,? (?:del? )?|"
                            r"[^\W\d_]{3,10}\.? [0-9]{1,2}(?:st|nd|rd|th)?,? )[0-9]{4}(?:[T ,].{0,20})?")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?(?:[T ][0-9:.Z+-]*)?")


class Work:
    """One operation on one table. ask holds the options: part, sheet, header, decimal, where, select, by, sum, mean, min,
    max, share, times, count, sort, desc, limit."""

    def __init__(self, table: Table, ask) -> None:
        self.table, self.ask, self.notes, self.as_text = table, ask, [], ""
        self.strange, self.examples, self.empty = Counter(), {}, Counter()
        self.by = [table.column(name) for name in ask.by or []]
        self.sums = [(name, table.column(column)) for name in OPERATIONS for column in getattr(ask, name) or []]
        self.select = [table.column(name) for name in ask.select or []]
        if len(self.by) > 3 or len(self.sums) > 8:
            raise Unusable("at most three --by, and eight sums, means, minima, maxima and shares together")
        self.factor = self._factor(ask.times) if ask.times else None
        self.grouped = bool(self.by or self.sums or ask.count)
        if self.grouped and self.select:
            raise Unusable("--select shows rows as they are: with --by, --sum or --count leave it out")
        if ask.desc and not ask.sort:
            raise Unusable("--desc goes with --sort 'column'")
        self.limit = ask.limit or ROWS
        if not 1 <= self.limit <= MOST_ROWS:
            raise Unusable("--limit takes a number from 1 to %d" % MOST_ROWS)
        self.marks, self.untold, self.unsure = {}, set(), set()
        self._marks(ask.decimal)
        self.where = [self._where(text) for text in ask.where or []]

    def _factor(self, asked: str) -> Decimal:
        """A constant for a change of units or an average per day: '1000' or '1000/365'."""
        found = FACTOR.fullmatch(asked.strip())
        over = Decimal(found.group(2) or 1) if found else 0
        if not over or all(name == "share" for name, _column in self.sums):
            raise Unusable("--times takes a number or a division, with a decimal point, such as '1000/365', beside a --sum, --mean, "
                           "--min or --max")
        self.table.assumed.append("the results are multiplied by %s, but not the shares nor the count" % asked.strip())
        with localcontext() as context:
            context.prec = 40
            return Decimal(found.group(1)) / over

    def _marks(self, asked: str | None) -> None:
        """The decimal mark of each column, from its own first cells; with none that tells, from those of the others."""
        names = self.table.names
        if asked:
            self.marks = dict.fromkeys(range(len(names)), MARKS[asked])
            return
        cells = [[] for _ in names]
        for number_, row in enumerate(self.table.rows()):
            if number_ >= SAMPLE:
                break
            for place, cell in enumerate(row[:len(names)]):
                cells[place].append(cell)
        found = [evidence(column) for column in cells]
        whole = sum((votes for votes, _unsure in found), Counter())
        for place, (votes, unsure) in enumerate(found):
            told = votes or whole
            self.marks[place] = "," if told[","] > told["."] else "."
            if not votes:
                self.untold.add(place)
            if place in {column for _name, column in self.sums} and (unsure and not votes or votes[","] and votes["."]):
                self.unsure.add(place)
        used = {self.marks[column] for _name, column in self.sums}
        if used:
            self.table.assumed.append("decimal mark: " + " and ".join("comma" if mark == "," else "point" for mark in sorted(used)))
            self.table.assumed.append("the results are written with a decimal point and no mark for thousands")

    def _value(self, column: int, cell: str) -> Decimal | None:
        """The number of a cell. When the first cells of its column did not tell the decimal mark, this one may, or may show
        that it matters."""
        mark = self.marks[column]
        value = number(cell, mark)
        if column in self.untold and value is not None and type(cell) is not Num and ("." in cell or "," in cell):
            votes, unsure = evidence([cell])
            if votes[mark]:
                self.untold.discard(column)
            elif unsure:
                self.unsure.add(column)
        return value

    def _where(self, text: str):
        """(column, test) of 'column=value' or 'column=from..to'."""
        cuts = [m.start() for m in re.finditer("=", text)]
        if not cuts:
            raise Unusable("--where takes 'column=value' or 'column=from..to'")
        for at in cuts:                                      # a name may hold the sign too
            try:
                column = self.table.column(text[:at])
                break
            except Unusable:
                if at == cuts[-1]:
                    raise
        value, mark = text[at + 1:].strip(), self.marks[column]
        low, dots, high = value.partition("..")
        if not dots:
            wanted, same = number(value, mark), _plain(value)
            return column, lambda cell: _plain(cell) == same or wanted is not None and number(cell, mark) == wanted
        low, high = low.strip(), high.strip()
        if (low or high) and all(not end or DAY.fullmatch(end) for end in (low, high)):
            def between(cell):
                cell = cell.strip()
                if not DAY.fullmatch(cell):
                    self._odd(column, cell, "a date such as 2025-01-31")
                    return False
                return (not low or cell >= low) and (not high or cell[:len(high)] <= high)
            return column, between
        ends = [number(end, mark) for end in (low, high)]
        if not (low or high) or any(end and value is None for end, value in zip((low, high), ends)):
            raise Unusable("a range takes numbers or dates such as 2025-01-31: 'column=2020..2025'")

        years = all(not end or YEAR.fullmatch(end) for end in (low, high))

        def within(cell):
            value = self._value(column, cell[:4] if years and DAY.fullmatch(cell.strip()) else cell)
            if value is None:
                self._odd(column, cell, "a number")
                return False
            return (ends[0] is None or value >= ends[0]) and (ends[1] is None or value <= ends[1])
        return column, within

    def _odd(self, column: int, cell: str, wanted: str) -> None:
        if cell.strip():
            self.strange[column, wanted] += 1
            said, seen = clean(cell, 40), self.examples.setdefault((column, wanted), [])
            if len(seen) < 3 and said not in seen:
                seen.append(said)
        else:
            self.empty[column] += 1

    def _kept(self):
        self.read = self.kept = 0
        for row in self.table.rows():
            self.read += 1
            if all(test(row[column]) for column, test in self.where):
                self.kept += 1
                yield row

    def do(self) -> dict:
        """{columns, rows, total, read, kept, notes}: the rows shown, and how many the result has."""
        names = self.table.names
        with localcontext() as context:
            context.prec = 40
            if self.grouped:
                columns = [names[n] for n in self.by] + ["%s of %s" % (name, names[n]) for name, n in self.sums] + (
                    ["count"] if self.ask.count or not self.sums else [])
                rows, marks = self._groups(), [self.marks[n] for n in self.by] + ["."] * (len(self.sums) + 1)
                total = len(rows)
                key = self._sort(columns, marks)
                rows = sorted(rows, key=key or (lambda row: [_order(c, m) for c, m in zip(row[:len(self.by)], marks)]),
                              reverse=bool(key and self.ask.desc))[:self.limit]
            else:
                chosen = self.select or range(len(names))
                columns, marks = [names[n] for n in chosen], [self.marks[n] for n in chosen]
                asked, limit = bool(self.ask.select or self.ask.where or self.ask.sort or self.ask.limit), self.limit
                if not asked:
                    limit = FIRST
                place = self.table.column(self.ask.sort) if self.ask.sort else None
                rows = []
                if place is None:
                    for row in self._kept():
                        if len(rows) < limit:
                            rows.append(row)
                else:
                    pick = heapq.nlargest if self.ask.desc else heapq.nsmallest

                    def order(row):
                        value = self._value(place, row[place])
                        if value is None:
                            self._words(row[place])
                        return _order(row[place] if value is None else value, self.marks[place], self.ask.desc)
                    rows = pick(limit, self._kept(), key=order)
                rows, total = [[row[n] for n in chosen] for row in rows], self.kept
        if self.as_text:
            self.notes.append("%s was sorted as text, not by date or value: it holds cells such as %s" % (
                clean(self.ask.sort), clean(self.as_text, 40)))
        self.notes += self.table.doubts + [
            "in %s the decimal mark is not certain: it was read as a %s. To read it otherwise: --decimal %s" % (
                (names[n],) + (("comma", "point") if self.marks[n] == "," else ("point", "comma"))) for n in sorted(self.unsure)]
        for (column, wanted), count in self.strange.items():
            self.notes.append("%d cells of %s are not %s and were left out, such as: %s" % (
                count, names[column], wanted, "; ".join(self.examples[column, wanted])))
        self.notes += ["%d cells of %s are empty and were left out" % (n, names[c]) for c, n in self.empty.items()]
        if self.table.wide:
            self.notes.append("%d rows have more cells than there are columns: what is left over was not read" % self.table.wide)
        if self.table.broken:
            self.notes.append("%d rows hold a cell of several lines with separators inside, the longest of %d lines: if a quotation "
                              "mark was left open there, those lines are rows that were not counted" % (
                                  self.table.broken, self.table.longest))
        if any(isinstance(cell, Decimal) and cell and written(cell) == "0" for row in rows for cell in row):
            self.notes.append("a result shown as 0 is not 0: only six decimals are written")
        if self.table.short:
            self.table.assumed.append("%d rows have fewer cells than there are columns: the missing ones count as empty" %
                                      self.table.short)
        book = self.table.book
        if book and book.merged:
            self.notes.append("%d merged areas take several rows, such as %s: only the first cell of each holds the value, and the "
                              "others count as empty, also for --where and --by" % (
                                  len(book.merged), "; ".join(clean(area, 30) for area in book.merged[:3])))
        if book and book.unseen:
            self.notes.append("%d rows are hidden in the workbook, and they were read too" % book.unseen)
        if book and book.percent:
            self.notes.append("%d cells of the sheet are shown there as percentages and are given here as fractions: 0.125 is 12.5%%" %
                              book.percent)
        if book and book.unsaved:
            self.notes.append("%d formulas have no saved result, and count as empty" % book.unsaved)
        return {"columns": columns, "total": total, "read": self.read, "kept": self.kept, "notes": self.notes,
                "rows": [[written(c) if isinstance(c, Decimal) else clean(c if c is not None else "-") for c in row] for row in rows]}

    def _sort(self, columns: list[str], marks: list[str]):
        if not self.ask.sort:
            return None
        asked = _plain(self.ask.sort)
        # The name of a column that was summed is enough when there is only one result of it.
        found = [n for n, name in enumerate(columns) if _plain(name) == asked] or [
            len(self.by) + n for n, (_name, column) in enumerate(self.sums) if _plain(self.table.names[column]) == asked]
        if len(found) != 1:
            raise Unusable("--sort takes one of the columns of the result: " + "; ".join(columns))

        def order(row):
            cell = row[found[0]]
            if isinstance(cell, str) and number(cell, marks[found[0]]) is None:
                self._words(cell)
            return _order(cell, marks[found[0]], self.ask.desc)
        return order

    def _words(self, cell: str) -> None:
        """Keeps the first cell of the sorted column that looks like a date and is put in the order of its letters."""
        if not self.as_text and (DAY_FIRST.fullmatch(cell.strip()) or MONTH_IN_WORDS.fullmatch(cell.strip())):
            self.as_text = cell

    def _groups(self) -> list[list]:
        groups, columns = {}, sorted({column for _name, column in self.sums})
        for row in self._kept():
            key = tuple([row[n].strip() for n in self.by])
            state = groups.get(key)
            if state is None:
                if len(groups) >= MAX_GROUPS:
                    raise Unusable("more than %d groups: group by a column with fewer values" % MAX_GROUPS)
                state = groups[key] = [0, {n: [0, Decimal(0), None, None] for n in columns}]
            state[0] += 1
            for n in columns:
                value = self._value(n, row[n])
                if value is None:
                    self._odd(n, row[n], "a number")
                    continue
                have = state[1][n]
                have[0] += 1
                have[1] += value
                have[2] = value if have[2] is None or value < have[2] else have[2]
                have[3] = value if have[3] is None or value > have[3] else have[3]

        whole = {n: sum(held[n][1] for _count, held in groups.values()) for n in columns}
        if any(name == "share" for name, _n in self.sums):
            self.table.assumed.append("a share is the percent of the sum of all the rows that pass the filters")

        def result(name, n, have):
            if not have[0] or name == "share" and not whole[n]:
                return None
            if name == "share":
                return 100 * have[1] / whole[n]
            value = {"sum": have[1], "mean": have[1] / have[0], "min": have[2], "max": have[3]}[name]
            return value if self.factor is None else value * self.factor
        return [list(key) + [result(name, n, held[n]) for name, n in self.sums] + (
            [Decimal(count)] if self.ask.count or not self.sums else []) for key, (count, held) in groups.items()]


def run(path: str, ask, tick, room: int | None = None) -> dict:
    """What an operation gives, with what was assumed to read the table; Unusable tells why it gives nothing."""
    try:
        table = Table(path, tick, ask.part, ask.sheet, ask.header, room)
        got = Work(table, ask).do()
    except (InvalidOperation, MemoryError, RecursionError, ValueError):
        raise Unusable("the table is too large or its numbers cannot be handled") from None
    return dict(got, assumed=table.assumed, names=table.names, parts=table.parts, sheets=table.sheets)
